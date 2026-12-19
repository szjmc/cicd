from PIL import Image, ImageDraw, ImageFont
import math
W,H=2600,2440
im=Image.new('RGB',(W,H),'#f4f7fc'); d=ImageDraw.Draw(im)
reg='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'; bold='/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'
def font(size,b=False): return ImageFont.truetype(bold if b else reg,size,index=2)
F={n:font(n) for n in (21,23,25,27,29,31,34,38,46)}; B={n:font(n,True) for n in (21,23,25,27,29,31,34,38,46)}
C={'ink':'#172743','sub':'#596b86','blue':'#346de4','border':'#dbe5f3','line':'#6781ac','teal':'#119a94','amber':'#c48215','purple':'#765bc5'}
def text(x,y,s,size=27,color=None,b=False): d.text((x,y),s,font=(B if b else F)[size],fill=color or C['ink'])
def rr(x,y,w,h,fill='white',outline=C['border'],r=18,width=2): d.rounded_rectangle((x,y,x+w,y+h),radius=r,fill=fill,outline=outline,width=width)
def txtbox(x,y,w,h,title,lines, accent='blue',fill='white',ts=29,sz=23):
 rr(x,y,w,h,fill); d.rounded_rectangle((x+17,y+21,x+25,y+55),radius=4,fill=C[accent]); text(x+39,y+16,title,ts,b=True)
 for i,line in enumerate(lines): text(x+40,y+65+i*36,line,sz,C['sub'])
def panel(y,h,step,title,subtitle):
 rr(50,y,2500,h,fill='#ffffff',outline='#e2e9f3',r=22); rr(78,y+23,52,44,fill='#eaf1ff',outline='#eaf1ff',r=12); text(91,y+24,step,23,C['blue'],True); text(148,y+19,title,34,b=True); text(148,y+66,subtitle,23,C['sub'])
def arrow(points,color=None,width=4,dash=False):
 color=color or C['line']
 for a,b in zip(points,points[1:]):
  if dash:
   dx,dy=b[0]-a[0],b[1]-a[1]; length=math.hypot(dx,dy)
   if not length: continue
   n=int(length//20)
   for i in range(0,n+1,2):
    st=i*20/length; en=min((i+1)*20/length,1)
    if st<1: d.line((a[0]+dx*st,a[1]+dy*st,a[0]+dx*en,a[1]+dy*en),fill=color,width=width)
  else:d.line((a,b),fill=color,width=width)
 a,b=points[-2:]; angle=math.atan2(b[1]-a[1],b[0]-a[0]); L=14
 pts=[b,(b[0]-L*math.cos(angle-.55),b[1]-L*math.sin(angle-.55)),(b[0]-L*math.cos(angle+.55),b[1]-L*math.sin(angle+.55))]
 d.polygon(pts,fill=color)
# header
text(70,37,'CrossBorder AI Hub',29,C['blue'],True)
text(70,85,'整体数据链路图',46,b=True)
text(70,153,'按当前代码与沙箱实现绘制  ·  实线：已有路径  /  虚线：未自动打通',25,C['sub'])
rr(2040,80,480,90,fill='#ebf3ff',outline='#ebf3ff',r=16)
text(2070,91,'现状基线  ·  全系统视角',25,C['blue'],True);text(2070,128,'公开数据 ≠ 销量或历史销量',23,C['sub'])
# source
panel(225,290,'01','数据来源','按来源分别接入；公开页观测、企业数据和模拟数据不可混淆。')
txtbox(95,340,730,140,'企业与业务数据',['商品 / SKU / 订单 / 库存','供应商、采购、客户消息及知识文档'],accent='blue')
txtbox(935,340,730,140,'外部与文件数据',['CSV / Excel / JSON / 已授权接口','公开页及已有外部脚本回传'],accent='teal')
txtbox(1775,340,730,140,'Amazon 公开页面',['Search 搜索  ·  PDP 详情  ·  Offers 报价','robots 及站点协议约束；不登录、不打码'],accent='amber')
# connectors
arrow([(460,515),(460,561)]);arrow([(1300,515),(1300,561)]);arrow([(2140,515),(2140,561)])
# ingestion
panel(565,420,'02','接入与采集','业务写入与数据中心导入并行；Amazon 独立采集为沙箱技术调研路径。')
txtbox(95,680,730,226,'业务 API / 业务服务',['Vue → FastAPI → Service / ORM','组织上下文 + RBAC 权限检查','业务数据直接写入所属业务表'],accent='blue')
txtbox(935,680,730,226,'全球商品数据中心接入',['模板文件导入、API / DB 连接器','已有爬虫回传 / 沙箱回放（标记数据状态）','映射 → 校验 → 去重 → 导入批次'],accent='teal')
txtbox(1775,680,730,226,'Amazon 独立调度与解析',['串行 Search → PDP → 可选 Offers','curl_cffi  ·  JSON-LD 优先 / XPath 兜底','错误留痕；robots 禁止时不请求'],accent='amber')
# processing down
arrow([(1300,985),(1300,1024)]);arrow([(2140,985),(2140,1024)])
# datahub split
panel(1028,445,'03','数据中心处理与 Amazon 快照','人工确认导入与普通数据中心流水线是两条不同路径，不能视为自动资产同步。')
txtbox(95,1150,380,154,'原始接入',['文件 / 页面数据','批次、来源与时间'],accent='teal',ts=27)
txtbox(525,1150,380,154,'标准化记录',['字段映射、质量标记','异常 / 缺失值'],accent='teal',ts=27)
txtbox(955,1150,380,154,'统一商品资产',['已有常规导入路径','统一匹配与血缘'],accent='teal',ts=27)
arrow([(475,1227),(520,1227)],C['teal']);arrow([(905,1227),(950,1227)],C['teal'])
rr(95,1330,1240,94,fill='#f1faf9',outline='#ceeae6',r=14);text(120,1344,'权限与追溯：数据池 / 数据集版本、导入批次、质量、血缘',25,C['teal'],True);text(120,1380,'普通接入可经统一资产服务访问；是否可用取决于具体权限与接入状态。',21,C['sub'])
txtbox(1420,1150,535,154,'独立快照库',['同 ASIN + 日期 upsert','字段来源：search / pdp / offers'],accent='amber',ts=27)
txtbox(2005,1150,500,154,'人工选择导入',['授权数据集 + 权限 + 用户确认','仅写标准化记录与血缘'],accent='amber',ts=27)
arrow([(1955,1227),(2000,1227)],C['amber'])
rr(1420,1330,1085,94,fill='#fff8e9',outline='#f5dfba',r=14);text(1445,1344,'沙箱 SQLite 仅预览；独立 PostgreSQL 为另一存储',25,C['amber'],True);text(1445,1380,'人工导入不自动更新统一商品资产；两个快照库不自动同步。',21,C['sub'])
# cross connection manual arrow via below gutter, explicit
arrow([(2255,1304),(2255,1453),(715,1453),(715,1307)],C['amber'],3,True)
# storage
arrow([(390,1473),(390,1510)],C['blue']); arrow([(1300,1473),(1300,1510)],C['purple'])
panel(1515,298,'04','持久化与同步','示意当前双库模式；也支持 PostgreSQL 单库，跨库不是同一原子事务。')
txtbox(95,1635,670,132,'MySQL 业务主库',['业务表、数据中心配置、任务及审计'],accent='blue',ts=27)
txtbox(965,1635,680,132,'PostgreSQL 分析库',['销售历史、预测结果、分析事实'],accent='purple',ts=27)
txtbox(1845,1635,660,132,'可选基础设施',['对象存储 / Redis / 向量库：视配置'],accent='teal',ts=27)
arrow([(765,1700),(960,1700)],C['purple']);rr(795,1658,144,34,fill='#f0ecfa',outline='#f0ecfa',r=10);text(813,1661,'Outbox 同步',21,C['purple'],True)
# agent
arrow([(390,1813),(390,1850)],C['blue']); arrow([(1300,1813),(1300,1850)],C['purple'])
panel(1855,370,'05','Agent 与业务应用','运行时为 LangGraph 顺序 Skill 工作流；图中并非声称七个 Agent 已自动协作。')
txtbox(95,1970,600,158,'业务 API / 手动操作',['组织与角色权限校验','研究档案、周度事实、SKU、库存等'],accent='blue',ts=27)
txtbox(755,1970,810,158,'LangGraph 运行时',['guard → plan → route → Skill','finalize / failed；运行、消息、技能留痕'],accent='purple',ts=27)
txtbox(1625,1970,880,158,'七大 Agent / 用户界面',['客服 · 看板 · 问数 · 选品','预测 · 补货 · 内容 → 页面 / 人工审核'],accent='blue',ts=27)
arrow([(695,2050),(750,2050)],C['blue']);arrow([(1565,2050),(1620,2050)],C['purple'])
# storage→agent connectors separated outside panels? footer labels
text(95,2162,'注：选品读取研究档案、周度事实和成本；数据中心 → 选品档案 / 周销量尚未自动映射。',23,C['amber'],True)
# global guard footer
rr(50,2260,2500,130,fill='#172b4c',outline='#172b4c',r=22)
text(85,2280,'贯穿全链路',29,'#ffffff',True)
text(300,2282,'组织隔离  ·  权限控制  ·  来源与时间  ·  审计与血缘  ·  缺失值不造数',27,'#e7efff')
text(85,2335,'边界：模拟数据明确标识；价格不代表销量；未经许可的数据不进入正式用途。',23,'#b8c9e6')
im.save('/home/user/docs/数据链路图/整体数据链路图.png',optimize=True)
