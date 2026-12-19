"""演示数据的「身份」生成：组织名、组织编码、员工姓名。

为什么单独抽一层：
1. 之前种子里写死了「示例跨境电商有限公司 / 第二测试组织 / 运营小王」这类占位名，
   演示时一眼假，而且多组织场景下名字与角色对不上；
2. 组织编码（``code``）被 verify 脚本与测试当作登录参数用（``org_code``），
   必须集中定义，不能各处硬编码字符串。

口径：
- **确定性**：默认用固定随机种子（``DEFAULT_SEED = 20261119``），同一份代码在任何机器上
  重建出来的组织/人名一致，便于截图、文档与回归测试对得上；需要换一套就传 ``--identity-seed``。
- **只说事实**：生成的是「仿真的演示身份」，不会冒充真实企业；组织里带 ``is_demo`` 标记
  （Organization 无此字段时靠 code 前缀识别），用户 ``data_source`` 一并标 TEST/MOCK。
- **权限**：超管只有一个（平台侧），组织侧最高是组织管理员（``ORG_ADMIN``）。
"""
from __future__ import annotations

import random

DEFAULT_SEED = 20261119

#: 城市 / 品牌 / 行业后缀，组合出「像真的」公司名
CITIES = ("杭州", "深圳", "广州", "宁波", "厦门", "义乌", "苏州", "东莞", "青岛", "成都")
BRANDS = ("云帆", "恒益", "拾光", "锦程", "博达", "锐成", "嘉衡", "沐远", "原野", "启明")
INDUSTRIES = (
    ("跨境电子商务有限公司", "CB"),
    ("供应链管理有限公司", "SCM"),
    ("国际贸易有限公司", "IT"),
    ("进出口贸易有限公司", "IE"),
)

#: 品牌 → 编码前缀（拼音大写），保证组织编码可读且稳定
BRAND_PINYIN = {
    "云帆": "YUNFAN", "恒益": "HENGYI", "拾光": "SHIGUANG", "锦程": "JINCHENG",
    "博达": "BODA", "锐成": "RUICHENG", "嘉衡": "JIAHENG", "沐远": "MUYUAN",
    "原野": "YUANYE", "启明": "QIMING",
}

SURNAMES = ("张", "王", "李", "赵", "陈", "刘", "杨", "黄", "周", "吴",
            "徐", "孙", "马", "朱", "胡", "林", "郭", "何", "高", "罗")
GIVEN = ("嘉铭", "若彤", "文轩", "思远", "嘉怡", "宇航", "子墨", "雨欣", "明哲", "书瑶",
         "亦辰", "语桐", "鹤年", "清越", "欣冉", "知远", "慕青", "行舟", "辰逸", "婉宁")


def person(rng: random.Random) -> str:
    """一个中文姓名（姓 + 双字名）。"""
    return rng.choice(SURNAMES) + rng.choice(GIVEN)


def companies(seed: int = DEFAULT_SEED, count: int = 2) -> list[dict]:
    """生成 ``count`` 个互不重名的组织（名称 + 编码 + 行业）。

    编码形如 ``YUNFAN-CB``：品牌拼音 + 行业缩写，可直接作为登录时的 ``org_code``。
    """
    rng = random.Random(seed)
    used_cities: set[str] = set()
    used_brands: set[str] = set()
    out: list[dict] = []
    for _ in range(count):
        city = rng.choice([c for c in CITIES if c not in used_cities] or list(CITIES))
        brand = rng.choice([b for b in BRANDS if b not in used_brands] or list(BRANDS))
        suffix, abbr = rng.choice(INDUSTRIES)
        used_cities.add(city)
        used_brands.add(brand)
        out.append({
            "name": f"{city}{brand}{suffix}",
            "code": f"{BRAND_PINYIN[brand]}-{abbr}",
            "city": city,
            "brand": brand,
            "industry": suffix,
        })
    return out


_ORGS = companies(DEFAULT_SEED, 2)

#: 主组织（演示主库、绝大多数接口验算都在这上面）
ORG_PRIMARY = _ORGS[0]
#: 第二个组织（只用于租户隔离测试：跨组织读不到对方的商品/任务）
ORG_SECONDARY = _ORGS[1]

ORG_PRIMARY_CODE = ORG_PRIMARY["code"]
ORG_SECONDARY_CODE = ORG_SECONDARY["code"]


#: 平台超管（全库唯一一个 SUPER_ADMIN），不属于任何业务角色
SUPER_ADMIN_USERNAME = "admin"

#: 主组织员工：登录名（稳定，前端演示账号/脚本/文档都用它）→ 角色 → 口令
#:
#: 登录名不是随便起的：``frontend/src/views/Login.vue`` 的演示账号快捷按钮、
#: ``tests/test_replenishment_api.py`` 的 purchaser 夹具、``docs/产品文档/05-信息架构与权限矩阵.md``
#: 都写死了这些名字，改名等于把这些地方全打碎。**姓名**才走随机生成。
PRIMARY_STAFF = (
    ("orgadmin", "ORG_ADMIN", "orgadmin123"),
    ("operator", "OPERATIONS", "operator123"),
    ("cs_agent", "CUSTOMER_SERVICE", "cs_agent123"),
    ("purchaser", "PURCHASER", "purchaser123"),
    ("analyst", "DATA_ANALYST", "analyst123"),
    ("viewer", "VIEWER", "viewer123"),
    ("risk_owner", "RISK_OWNER", "risk123456"),
    ("quote_owner", "PROCUREMENT_OWNER", "quote123456"),
    ("customs_owner", "CUSTOMS_OWNER", "customs123456"),
    ("finance_owner", "FINANCE_OWNER", "finance123456"),
    ("selection_owner", "SELECTION_OWNER", "selection123456"),
)

#: 第二个组织员工：只有一个组织管理员（不设超管）
SECONDARY_STAFF = (
    ("admin", "ORG_ADMIN", "admin123456"),
)


def team_names(seed: int = DEFAULT_SEED, n: int = 16) -> list[str]:
    """一批不重名、名字也不重复用字的中文姓名（确定性）。

    做法：先把名字池打乱后顺序取（同一批里不重复），再给每个名字配一个姓。
    """
    rng = random.Random(seed + 7)
    givens = list(GIVEN)
    rng.shuffle(givens)
    out: list[str] = []
    i = 0
    while len(out) < n:
        g = givens[i % len(givens)]
        attempt = 0
        while True:
            name = rng.choice(SURNAMES) + g
            if name not in out:
                out.append(name)
                break
            attempt += 1
            if attempt > 40:          # 姓池够大，正常不会走到这里
                g = givens[(i + attempt) % len(givens)]
        i += 1
    return out


def staff_plan(seed: int = DEFAULT_SEED, extra_org_admins: int = 0) -> dict:
    """一次给出「超管 + 主组织员工 + 第二组织管理员 + 额外组织管理员」的完整名单。

    三处消费方必须用同一份名单，否则种子建库与 SQL 灌库的姓名/角色会对不上：
    ``seed_service.seed_all``、``scripts/gen_mock_sql.py``、``scripts/sync_d1d7_rbac.py``。

    返回::

        {
          "super_admin": {"username", "password", "display_name", "role"},
          "primary":  [{"username", "password", "display_name", "role"}, ...],
          "secondary":[ ... ],
          "extra_org_admins": ["姓名", ...],   # 长度 = extra_org_admins
        }
    """
    names = team_names(seed, len(PRIMARY_STAFF) + len(SECONDARY_STAFF) + extra_org_admins + 1)
    super_admin = {
        "username": SUPER_ADMIN_USERNAME,
        "password": "admin123456",
        "display_name": f"{names[0]}（平台运维）",
        "role": "SUPER_ADMIN",
    }
    primary = [
        {"username": u, "password": p, "display_name": names[1 + i], "role": r}
        for i, (u, r, p) in enumerate(PRIMARY_STAFF)
    ]
    base = 1 + len(PRIMARY_STAFF)
    secondary = [
        {"username": u, "password": p, "display_name": names[base + i], "role": r}
        for i, (u, r, p) in enumerate(SECONDARY_STAFF)
    ]
    start = base + len(SECONDARY_STAFF)
    return {
        "super_admin": super_admin,
        "primary": primary,
        "secondary": secondary,
        "extra_org_admins": names[start:start + extra_org_admins],
    }


def display_names(seed: int = DEFAULT_SEED) -> dict[str, str]:
    """登录名 → 展示姓名（主组织口径，含平台超管）。"""
    plan = staff_plan(seed)
    out = {plan["super_admin"]["username"]: plan["super_admin"]["display_name"]}
    out.update({p["username"]: p["display_name"] for p in plan["primary"]})
    return out
