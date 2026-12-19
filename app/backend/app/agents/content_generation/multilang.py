"""
多语言文案批量生成。

海报《商品内容创作 Agent v1.1》承诺「多语言文案 —— 支持中/英等多语言，
适配不同市场与平台」。这里把它落成：

* **一次请求生成多语言**：不要求用户为每个语言点一次；
* **每个语言独立合规检查**：违规词在某个语言命中只影响该语言；
* **每个语言独立留痕**：每个语言一条任务 + 一条结果，可回溯；
* **失败不静默**：某个语言生成失败，该语言标 ``FAILED``，其它语言照常产出，
  调用方能看到哪一条没成功。

与全项目一致的原则：**不伪造**。LLM 未配置时返回的是**明确的未配置状态**，
而不是把模板文案假装成多语言译文。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.agents.content_generation.service import PLATFORM_RULES, ContentGenerationService

# 支持的目标语言（与平台可售市场对应）。
SUPPORTED_LANGUAGES: dict[str, str] = {
    "en": "英语",
    "zh": "中文（简体）",
    "zh-TW": "中文（繁体）",
    "ja": "日语",
    "de": "德语",
    "fr": "法语",
    "es": "西班牙语",
    "it": "意大利语",
}

# 海报里出现的五个市场旗帜（美/英/德/法/西）对应的默认语言。
DEFAULT_MARKET_LANGUAGES: dict[str, str] = {
    "US": "en", "UK": "en", "DE": "de", "FR": "fr", "ES": "es",
}

# 各语言的合规提示语（给 LLM 的额外约束）。
LANGUAGE_HINTS: dict[str, str] = {
    "en": "Write in natural US marketplace English. Keep the tone professional and factual.",
    "zh": "使用简体中文表达，符合中国电商平台习惯，语句自然简洁。",
    "zh-TW": "使用繁體中文表達，符合台灣電商平台用語習慣。",
    "ja": "日本語で記述し、日本のECプラットフォームの表現に合わせる。",
    "de": "Auf Deutsch verfassen; auf den deutschen Markt zugeschnittene, sachliche Formulierungen.",
    "fr": "Rédiger en français, avec un ton professionnel adapté au marché français.",
    "es": "Redactar en español, con un tono profesional orientado al mercado español.",
    "it": "Scrivere in italiano, con un tono professionale adatto al mercato italiano.",
}


class MultiLanguageError(ValueError):
    """多语言生成参数错误（对外返回 400）。"""


def normalize_languages(payload: dict) -> list[str]:
    """
    解析请求里的语言列表。

    支持三种写法：
    * ``languages: ["en", "de"]``；
    * ``markets: ["US", "DE"]``（按 ``DEFAULT_MARKET_LANGUAGES`` 映射）；
    * ``language: "en"``（单语言，兼容旧接口）。
    """
    languages: list[str] = []
    raw = payload.get("languages")
    if isinstance(raw, str):
        raw = [x.strip() for x in raw.split(",") if x.strip()]
    for item in raw or []:
        code = str(item).strip()
        if not code:
            continue
        if code.upper() in DEFAULT_MARKET_LANGUAGES:
            code = DEFAULT_MARKET_LANGUAGES[code.upper()]
        if code not in SUPPORTED_LANGUAGES:
            raise MultiLanguageError(
                f"不支持的语言 {code}；可用：{', '.join(SUPPORTED_LANGUAGES)}")
        if code not in languages:
            languages.append(code)
    if not languages:
        markets = payload.get("markets")
        if isinstance(markets, str):
            markets = [x.strip() for x in markets.split(",") if x.strip()]
        for market in markets or []:
            code = DEFAULT_MARKET_LANGUAGES.get(str(market).strip().upper())
            if code and code not in languages:
                languages.append(code)
    if not languages:
        single = (payload.get("language") or "en").strip()
        if single not in SUPPORTED_LANGUAGES:
            raise MultiLanguageError(f"不支持的语言 {single}")
        languages.append(single)
    return languages


def generate_multi_language_listing(db: Session, org_id: int, user_id: int | None,
                                    payload: dict) -> dict:
    """
    一次生成多语言 Listing。

    返回每个语言一条结果，含：语言、标题、正文、合规问题、任务 ID、状态。
    某个语言失败只标记该语言 ``FAILED``，不影响其它语言。
    """
    languages = normalize_languages(payload)
    service = ContentGenerationService(db, org_id, user_id)
    platform = (payload.get("platform_code") or "AMAZON").upper()
    rules = PLATFORM_RULES.get(platform, PLATFORM_RULES["AMAZON"])

    results: list[dict] = []
    for language in languages:
        item = dict(payload)
        item["language"] = language
        item["platform_code"] = platform
        try:
            outcome = service.generate_listing(item, language_hint=LANGUAGE_HINTS.get(language, ""))
        except Exception as exc:              # noqa: BLE001 —— 单条失败不影响其它语言
            results.append({"language": language, "language_name": SUPPORTED_LANGUAGES[language],
                            "status": "FAILED", "error": f"{type(exc).__name__}: {exc}",
                            "task_id": None, "title": None, "content": None,
                            "compliance_issues": []})
            continue
        results.append({
            "language": language,
            "language_name": SUPPORTED_LANGUAGES[language],
            "status": "SUCCESS",
            "task_id": outcome["task_id"],
            "title": outcome["title"],
            "content": outcome["content"],
            "compliance_issues": outcome["compliance_issues"],
            "compliance_passed": len(outcome["compliance_issues"]) == 0,
            "is_mock": outcome.get("is_mock", False),
            "notice": outcome.get("notice"),
        })

    succeeded = [r for r in results if r["status"] == "SUCCESS"]
    failed = [r for r in results if r["status"] != "SUCCESS"]
    return {
        "product_id": payload.get("product_id"),
        "platform_code": platform,
        "languages": languages,
        "results": results,
        "succeeded": len(succeeded),
        "failed": len(failed),
        "title_limit": rules["max_title"],
        "bullets_limit": rules["max_bullets"],
        "notice": ("每种语言独立生成与独立合规检查；生成成功不代表已发布，"
                   "也不代表平台审核通过。"),
    }


def translate_content(db: Session, org_id: int, user_id: int | None, payload: dict) -> dict:
    """
    翻译既有文案到多语言（不重新生成卖点）。

    用于「已有中文文案 → 需要英文/德文版本」的场景；保留原文用于追溯。
    """
    languages = normalize_languages(payload)
    source_text = (payload.get("text") or "").strip()
    if not source_text:
        raise MultiLanguageError("text 必填：没有原文可翻译")
    service = ContentGenerationService(db, org_id, user_id)
    platform = (payload.get("platform_code") or "AMAZON").upper()

    results: list[dict] = []
    for language in languages:
        task = service._create_task({**payload, "platform_code": platform, "language": language},
                                    "TRANSLATION")
        resp = service.llm.chat([
            {"role": "system", "content": f"你是跨境电商文案翻译。"
                                          f"{LANGUAGE_HINTS.get(language, '')} "
                                          f"只输出译文，不要解释，不要编造原文没有的信息。"},
            {"role": "user", "content": f"原文：\n{source_text}\n\n译文："},
        ], task="translation")
        content = resp["content"]
        issues = service._check_text(content, platform)
        service._finish(task, content, {"language": language, "source_text": source_text,
                                         "compliance_issues": issues}, resp)
        results.append({
            "language": language,
            "language_name": SUPPORTED_LANGUAGES[language],
            "status": "SUCCESS",
            "task_id": task.id,
            "content": content,
            "compliance_issues": issues,
            "compliance_passed": len(issues) == 0,
            "is_mock": resp.get("mock", False),
            "notice": resp.get("notice"),
        })
    return {"platform_code": platform, "languages": languages, "results": results,
            "notice": "译文仅供上架前人工复核；生成成功不代表已发布或已通过平台审核。"}
