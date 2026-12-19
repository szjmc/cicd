"""
训练 SQL 分支（Vanna 式「问题 → 训练样例 → SQL」）。

海报《智能问数 Agent v1.1》承诺：

* 「复杂问题可选 Vanna 2 训练 SQL 分支，仍受只读校验约束」；
* 「指标数据问题优先走确定性规则，不盲目让模型改写数字」。

本模块落地这条**可选**分支：

* **训练**：把「问题 + 正确的只读 SQL」存成训练样例（可审核、可停用）；
* **命中**：问数时先用确定性规则（``plan_query``）；规则覆盖不到的问题，
  才用训练样例做**相似度匹配**（确定性字符/词元重叠打分，不依赖向量库）；
* **只读约束**：命中的 SQL 仍然过**同一套** ``sql_guard`` 校验 —— 训练样例里
  写了 ``DELETE`` 也会被拒绝；
* **可解释**：每次命中都返回「命中了哪条训练样例、相似度多少、用了什么 SQL」，
  便于复核；
* **隔离**：训练样例按组织隔离，跨组织不可见。

为什么不用真的 Vanna 2：Vanna 需要向量库 + LLM 训练链路，且当前环境没有该依赖。
这里实现的是**同样的业务语义**（用训练样例生成 SQL）而**不引入未验证的依赖**；
等 Vanna 真正接入时，可以把它作为 ``provider=VANNA`` 的另一种实现挂进同一套校验。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models.bi import BiTrainedSql

# 训练样例的最小相似度阈值：低于它就宁可用确定性规则，也不硬套一条不相干的 SQL。
MATCH_THRESHOLD = 0.45

# 匹配时忽略的词（疑问词、礼貌词等），它们不携带业务语义。
STOPWORDS = {
    "的", "了", "吗", "呢", "请", "帮我", "一下", "多少", "怎么样", "如何",
    "什么", "哪些", "哪个", "查询", "查一下", "统计", "看看", "一下",
    "the", "a", "an", "of", "for", "in", "on", "to", "and", "is", "are",
    "what", "how", "many", "much", "show", "me", "please", "can", "you",
}


class TrainedSqlError(ValueError):
    """训练样例配置错误（对外返回 400）。"""


@dataclass
class MatchResult:
    matched: bool
    example: BiTrainedSql | None
    score: float
    sql: str | None
    reason: str


# 英文停用词（按词切分后过滤）。
EN_STOPWORDS = {w for w in STOPWORDS if re.fullmatch(r"[a-z ]+", w)}

# 中文停用词短语（先从文本里整体去掉，再按字切）。
ZH_STOPWORDS = sorted((w for w in STOPWORDS if re.search(r"[\u4e00-\u9fff]", w)),
                      key=len, reverse=True)


def _tokenize(text: str) -> set[str]:
    """
    把问题切成词元：中文按字 + 英文按词。

    中文停用词是**短语**（「帮我」「查一下」），要先从文本里整体去掉，
    否则按字切分后只剩「帮」「我」「一」这些单字噪声，匹配会被拉低。
    """
    text = (text or "").lower()
    for phrase in ZH_STOPWORDS:
        text = text.replace(phrase, " ")
    tokens: set[str] = set()
    for word in re.findall(r"[a-z0-9_]+", text):
        if word and word not in EN_STOPWORDS:
            tokens.add(word)
    for ch in re.findall(r"[\u4e00-\u9fff]", text):
        tokens.add(ch)
    return tokens


def similarity(a: str, b: str) -> float:
    """两段文本的词元 Jaccard 相似度（确定性，可复现）。"""
    ta, tb = _tokenize(a), _tokenize(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    return round(inter / union, 4) if union else 0.0


def list_examples(db: Session, org_id: int, only_active: bool = True) -> list[BiTrainedSql]:
    q = db.query(BiTrainedSql).filter(BiTrainedSql.org_id == org_id)
    if only_active:
        q = q.filter(BiTrainedSql.is_active.is_(True))
    return q.order_by(BiTrainedSql.id.desc()).all()


def create_example(db: Session, org_id: int, payload: dict,
                   user_id: int | None = None) -> BiTrainedSql:
    """新增一条训练样例。SQL 必须先过只读校验，**不合格的存不进来**。"""
    question = str(payload.get("question") or "").strip()
    sql = str(payload.get("sql") or "").strip()
    if not question or not sql:
        raise TrainedSqlError("question 与 sql 必填")
    _validate_readonly(sql, org_id)
    row = BiTrainedSql(org_id=org_id, question=question, sql=sql,
                       description=payload.get("description"),
                       chart_type=payload.get("chart_type") or "table",
                       is_active=bool(payload.get("is_active", True)),
                       created_by=user_id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_example(db: Session, org_id: int, example_id: int, payload: dict,
                   user_id: int | None = None) -> BiTrainedSql:
    row = (db.query(BiTrainedSql).filter(BiTrainedSql.id == example_id,
                                          BiTrainedSql.org_id == org_id).first())
    if not row:
        raise TrainedSqlError("训练样例不存在")
    if "sql" in payload and payload["sql"]:
        _validate_readonly(str(payload["sql"]), org_id)
        row.sql = str(payload["sql"]).strip()
    if "question" in payload and payload["question"]:
        row.question = str(payload["question"]).strip()
    if "description" in payload:
        row.description = payload["description"]
    if "chart_type" in payload and payload["chart_type"]:
        row.chart_type = payload["chart_type"]
    if "is_active" in payload:
        row.is_active = bool(payload["is_active"])
    row.updated_by = user_id
    db.commit()
    db.refresh(row)
    return row


def delete_example(db: Session, org_id: int, example_id: int) -> dict:
    row = (db.query(BiTrainedSql).filter(BiTrainedSql.id == example_id,
                                          BiTrainedSql.org_id == org_id).first())
    if not row:
        raise TrainedSqlError("训练样例不存在")
    db.delete(row)
    db.commit()
    return {"id": example_id, "deleted": True}


def match(db: Session, org_id: int, question: str,
          threshold: float = MATCH_THRESHOLD) -> MatchResult:
    """
    用训练样例匹配一个问题。

    返回最高分样例；低于阈值视为未命中（让确定性规则继续处理）。
    """
    candidates = list_examples(db, org_id)
    if not candidates:
        return MatchResult(False, None, 0.0, None, "没有启用中的训练样例")
    best: BiTrainedSql | None = None
    best_score = 0.0
    for row in candidates:
        score = similarity(question, row.question)
        if best is None or score > best_score:
            best, best_score = row, score
    if best_score < threshold:
        return MatchResult(False, best, best_score, None,
                           f"最高相似度 {best_score:.2f} 低于阈值 {threshold:.2f}，不使用训练 SQL")
    return MatchResult(True, best, best_score, best.sql,
                       f"命中训练样例 #{best.id}（相似度 {best_score:.2f}）")


def _validate_readonly(sql: str, org_id: int = 1) -> None:
    """训练 SQL 必须过只读校验 —— 与实际执行时用的是同一套 ``sql_guard``。"""
    from app.agents.business_intelligence.sql_guard import validate_sql
    result = validate_sql(sql, org_id)
    if not result.is_valid:
        raise TrainedSqlError(f"SQL 未通过只读校验：{result.error}")


def run_trained_query(db: Session, org_id: int, question: str, days: int = 30) -> dict:
    """
    走训练 SQL 分支执行一次查询。

    * 命中后**仍然**过一遍只读校验；
    * 返回命中样例、相似度、SQL、行数与数据截止时间，便于复核；
    * 未命中或校验不通过时明确返回失败原因，**不执行任何语句**。
    """
    from app.agents.business_intelligence.bi_dao import BiDAO

    found = match(db, org_id, question)
    if not found.matched:
        return {"success": False, "reason": found.reason, "matched": False,
                "score": found.score,
                "notice": "训练分支未命中，已回退到确定性问数规则。"}
    sql = found.sql or ""
    from app.agents.business_intelligence.sql_guard import validate_sql
    check = validate_sql(sql, org_id)
    if not check.is_valid:
        return {"success": False, "matched": True, "score": found.score,
                "reason": f"训练 SQL 未通过只读校验：{check.error}",
                "notice": "未执行任何语句。"}
    dao = BiDAO(db, org_id)
    result = dao.run_readonly(sql)
    return {
        "success": bool(result.get("success")),
        "matched": True,
        "score": found.score,
        "example_id": found.example.id if found.example else None,
        "example_question": found.example.question if found.example else None,
        "sql": sql,
        "chart_type": found.example.chart_type if found.example else "table",
        "columns": result.get("columns", []),
        "rows": result.get("rows", []),
        "row_count": result.get("row_count", 0),
        "error": result.get("error"),
        "notice": "训练 SQL 分支：命中训练样例，仍受只读校验约束，执行结果与普通问数同源。",
    }
