"""仅初始化空白预览库的登录账号及字典；无商品或伪造许可，不覆盖已有数据。"""
from sqlalchemy.engine import make_url
from app.infrastructure.database.session import engine, Base, SessionLocal
from app.models import __all__
from app.models.user import Organization, User, Role, Permission, RolePermission, UserRole
from app.models.datahub import DataPool, DataRegion, DataCountry, DataPlatform
from app.services.seed_service import PERMISSIONS
from app.core.security import hash_password

if make_url(str(engine.url)).database != 'crossborder_preview':
    raise RuntimeError('仅允许初始化独立 crossborder_preview 数据库')
Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    if db.query(Organization.id).first():
        print('已有组织，不初始化、不覆盖'); raise SystemExit(0)
    org=Organization(name='跨境电商 AI 中枢',code='EMPTY-PREVIEW');db.add(org);db.flush()
    role=Role(org_id=org.id,name='超级管理员',code='SUPER_ADMIN',is_system=True); db.add(role);db.flush()
    for code,name,resource,action in PERMISSIONS:
        p=Permission(code=code,name=name,resource=resource,action=action);db.add(p);db.flush();db.add(RolePermission(role_id=role.id,permission_id=p.id))
    user=User(org_id=org.id,username='admin',display_name='管理员',password_hash=hash_password('admin123456'));db.add(user);db.flush();db.add(UserRole(user_id=user.id,role_id=role.id))
    db.add_all([DataPool(org_id=org.id,code='OUTSIDE',name='国外数据池',pool_type='OUTSIDE',access_scope='ORG',created_by=user.id),
                DataPool(org_id=org.id,code='DOMESTIC',name='国内数据池',pool_type='DOMESTIC',access_scope='ORG',created_by=user.id)])
    region=DataRegion(org_id=org.id,code='NA',name='北美',created_by=user.id);db.add(region);db.flush()
    db.add(DataCountry(org_id=org.id,code='US',name='美国',region_id=region.id,currency='USD',market_site='amazon.com',created_by=user.id))
    db.add(DataPlatform(org_id=org.id,code='AMAZON_US',name='Amazon US',platform_type='MARKETPLACE',homepage='https://www.amazon.com',api_capability='UNKNOWN',created_by=user.id))
    db.commit()
    print('空白预览初始化完成：无历史业务记录、数据集、采集授权')
