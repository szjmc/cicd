"""初始化 D3 可信度阈值 + D5 四情景默认参数（幂等，可反复执行）。

这两类都是**配置**不是常量：本脚本只负责在库为空时写入一套可用的初始值，
之后一律在界面/接口改（每次修改生成新版本 + 原因 + 审计）。

D5 起四情景默认参数存放在 `scenario_profiles`，代码里的 `SCENARIO_DEFAULTS`
只作为本脚本的引导值来源，运行期不再读取。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.infrastructure.database.session import init_db, new_session  # noqa: E402
from app.models import Organization  # noqa: E402
from app.services import credibility_service as cred  # noqa: E402
from app.services.scenario_service import ScenarioService  # noqa: E402


def main() -> int:
    init_db()
    # 用 new_session()：双库模式下按表归属路由（credibility_rules / scenario_profiles 都在 MySQL）
    db = new_session()
    try:
        for org in db.query(Organization).all():
            created = cred.ensure_defaults(db, org.id)
            rows = cred.list_rules(db, org.id)
            print(f"[{org.code}] 新增 {created} 条规则，当前生效 {len(rows)} 条")
            for r in rows:
                print(f"  - {r.scope:<11} {str(r.scope_key or '-'):<22} gate={float(r.gate):.2f} v{r.version}")
            # D5 四情景（每个业务线一套；已存在则不动）
            for line in ("SELECTION", "RND"):
                out = ScenarioService(db, org.id, None, "seed").ensure_defaults(line)
                profs = ScenarioService(db, org.id, None, "seed").profiles(business_line=line)
                print(f"  [情景/{line}] 新增 {out['created']}，当前 "
                      + "，".join(f"{k} v{v['version']}" for k, v in profs.items()))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
