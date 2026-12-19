from PIL import Image,ImageDraw,ImageFont
from docx import Document
from docx.shared import Cm,Pt
from docx.oxml.ns import qn
import os,json
out='/home/user/工程文档/04-商品选品分析Agent';os.makedirs(out,exist_ok=True)
font='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc';F=ImageFont.truetype(font,23);FB=ImageFont.truetype(font,25);FS=ImageFont.truetype(font,18)
def fig(name,title,rows,subtitle):
 im=Image.new('RGB',(1800,1030),'white');d=ImageDraw.Draw(im);d.text((40,20),title,font=ImageFont.truetype(font,32),fill='#12264a');d.text((40,68),subtitle,font=FS,fill='#a04423')
 labels=['接入层','网关鉴权路由层','工作流调度层','7个Agent执行层','数据持久&向量知识库层']
 for i,(lab,boxes) in enumerate(zip(labels,rows)):
  y=115+i*168;d.rounded_rectangle((25,y,1770,y+150),15,fill=['#ecf4ff','#f0f6ff','#edf8f6','#f8f3ff','#fff7ed'][i],outline='#c7d2e3',width=2);d.text((42,y+15),lab,font=FB,fill='#234d7a')
  for j,t in enumerate(boxes):
   x=295+j*352;d.rounded_rectangle((x,y+36,x+320,y+118),8,fill='white',outline='#7793b0',width=2)
   for k,line in enumerate(t.split('\n')):d.text((x+10,y+43+25*k),line,font=FS,fill='#17283c')
   if j: d.line((x-30,y+77,x-3,y+77),fill='#3567a0',width=3);d.polygon([(x-3,y+77),(x-12,y+72),(x-12,y+82)],fill='#3567a0')
  if i<4:
   d.line((1660,y+150,1660,y+166),fill='#3567a0',width=3);d.polygon([(1660,y+167),(1655,y+158),(1665,y+158)],fill='#3567a0')
 d.text((35,970),'蓝色箭头：正常请求/处理向下；错误按调用链向上返回页面。虚线/规划以文字明确标示。',font=FS,fill='#42536b');im.save(out+'/'+name+'.png')
fig('现状架构','选品 Agent 现状架构（已实现）',[['选品分析页\n运行评分','档案 / 周事实\n来源录入','结果 / 运行记录'],['POST /agents/\nproduct_selection/runs','鉴权 + org_id\nAgent 和 Skill 权限','业务 API\n可绕过 Agent 图'],['guard → plan → route','selection.analyze\n→ route → finalize','异常 → failed'],['ProductSelectionAgent','SelectionAnalyzeSkill','ProductSelectionService'],['profiles / sources\nweekly_facts','selection_results\nreviews / decisions','agent_runs / messages\nskill_executions']], '现状：一个评分技能节点；不是多 Agent 协作。')
fig('规划架构','选品协作架构（规划，未实现）',[['选品分析页\n查看证据与审批','数据缺口确认','人工评审'],['鉴权、租户隔离','任务创建 / 状态查询','幂等键与审批授权'],['Supervisor 路由\n明确子任务','并行汇合\n超时 / 结果归并','中断 / 恢复\n需要 checkpoint'],['市场专家（规划）','成本专家（规划）','合规专家（规划）','结论汇总（规划）'],['证据快照 / 数据血缘','专家结果 / 决策记录','checkpoint（规划）','知识库（可选）']], '规划不是已交付能力：无数据不推断，无审批不执行。')
fig('活动图','UML 活动图：研究档案评分（现状）',[['选择档案','录入周度事实 / 来源','点击运行评分'],['组织与权限校验','POST Agent run','不通过 → 拒绝'],['guard → plan → route','调用 selection.analyze','异常 → failed'],['检查档案 / 事实','缺事实 / 混币 → 返回','成本和分项评分'],['读取事实与来源','有数据 → 写评分结果','记录运行 / 技能执行']], '缺事实与混币为业务结果 has_data=false，并非必然是图执行失败。')
fig('时序图','UML 时序图：评分请求与异常返回（现状）',[['用户 → 页面：运行评分','页面 ← 返回结果','无事实：显示提示'],['页面 → API：action / profile_id','API：检查访问身份','失败 → 返回错误'],['API → LangGraph：run','guard → plan → route','技能异常 → failed'],['Skill → service.analyze','检查事实和币种','计算并汇总'],['DB → service：事实 / 成本来源','service → DB：评分结果','记录 run 与 skill']], '从上到下为调用跨层路径，返回反向；业务数据和运行记录事务需分别验证。')
fig('原型图','选品分析页原型与跨层交互（现状）',[['档案列表：名称 / 来源','详情：目标市场 / 周事实','按钮：运行评分 / 录入','评分分项 / 警告 / 节点'],['查看权限 product:view','执行需 agent:selection','技能需 selection:manage'],['analyze → 图运行','过程与 run_id 返回','无数据 → 页面提示'],['评分：趋势 / 竞争 / 毛利','人工评审独立操作','不自动执行采购'],['来源 / 周事实','评分结果 / 评审','运行轨迹']], '示意原型非屏幕截图；按钮可见性与服务端授权以代码为准。')
fig('类图','UML 类图：选品对象与关系（现状）',[['Index.vue','selectionApi / systemApi'],['product_selection API','Agent runs API'],['AgentGraphRunner','RunRecorder'],['ProductSelectionAgent','SelectionAnalyzeSkill','ProductSelectionService','calculate_score / profit'],['ProductResearchProfile','ProductWeeklyFact / Source','ProductSelectionResult','AgentRun / SkillExecution']], '关系：Profile 关联事实、来源与结果；Agent 运行记录以运行ID关联执行记录。')
schema=json.load(open('/home/user/tools/schema_doc.json'))
def new(title):
 d=Document();sec=d.sections[0];sec.top_margin=sec.bottom_margin=Cm(2);sec.left_margin=sec.right_margin=Cm(2);style=d.styles['Normal'];style.font.name='宋体';style._element.rPr.rFonts.set(qn('w:eastAsia'),'宋体');style.font.size=Pt(10.5);d.add_heading(title,0);d.add_paragraph('核查依据：当前工作区代码；已实现与规划分别标注。文档中的测试用例为设计，不代表已执行。');return d
def H(d,s):d.add_heading(s,level=1)
def P(d,s):d.add_paragraph(s)
def T(d,heads,rows):
 t=d.add_table(rows=1,cols=len(heads));t.style='Table Grid'
 for c,v in zip(t.rows[0].cells,heads):c.text=str(v)
 for row in rows:
  for c,v in zip(t.add_row().cells,row):c.text=str(v)
def I(d,name,caption):d.add_paragraph(caption);d.add_picture(out+'/'+name+'.png',width=Cm(16))
def save(d,n):d.save(out+'/'+n+'.docx')
d=new('商品选品分析 Agent｜需求分析');H(d,'1 业务概述');P(d,'选品分析针对研究档案的周度销量、收入、竞争指数、趋势分和来源成本计算辅助评分，输出建议及数据质量警告。它不等同于选品工作台 v2 的候选区、报价、利润模型和风险检查；两条链路共属选品模块，但不能假定自动互通。')
H(d,'2 涉众与权限');T(d,['角色','目标','当前权限边界'],[['选品人员','创建档案、维护事实与来源','selection:manage'],['查看者','查看档案、来源和事实','product:view'],['Agent 使用者','通过图执行评分','agent:selection 且 Skill 需要 selection:manage'],['评审人','提交通过、驳回或修改','selection:review；以接口守卫为准']])
H(d,'3 业务价值与功能细项');T(d,['编号','功能','输入','输出/验收'],[['FR01','建立档案','名称、类目、市场、来源','保存组织内研究档案'],['FR02','登记来源','来源类型、名称、参考、payload.unit_cost','可追溯成本来源'],['FR03','录入周事实','周起始日、净销量、净收入、币种、趋势与竞争','保存事实供评分'],['FR04','运行评分','档案ID、可选权重','趋势、竞争、利润分项和覆盖率'],['FR05','人工评审','APPROVE / REJECT / REVISE','新增评审并更新档案状态'],['FR06','利润单算','收入、销量、成本、费率、物流','返回利润或未知成本警告'],['FR07','审计轨迹','Agent run ID','运行、消息、技能执行记录']])
H(d,'4 非功能需求');P(d,'安全：按服务端组织与权限过滤，禁止跨组织读取；性能：对评分、档案列表和运行记录分别建立可观测指标，当前没有经本轮压测确认的 SLA；可用性：缺事实、混币、未知成本分别展示，不能伪造利润；兼容性：使用现有 /api/v1 与 Vue 路由，具体浏览器兼容性需要验证。')
H(d,'5 业务规则与限制');P(d,'无周事实时返回 has_data=false；存在多币种时拒绝直接汇总；成本取来源 payload 中首个非空 unit_cost，缺失时利润字段为 null；事实中出现 MOCK 时给出警告。默认权重趋势 0.35、竞争 0.35、利润 0.30；仅可用维度参与平均。当前算法缺少权重合法性约束：负数、额外键及全零等应列为待整改，而不是宣称已校验。')
H(d,'6 前置与范围');P(d,'已登录并具有权限；已有本组织档案，评分需要同币种周事实。数据中心商品与公开价格观测当前不会自动成为选品周销量事实。真实历史销量须以合法来源录入，不应把公开挂牌价格当销量。多专家协作、持久化中断审批和自动数据映射为规划，未实现。')
save(d,'01-需求分析')
d=new('商品选品分析 Agent｜原型设计');H(d,'1 页面清单及入口');T(d,['页面','路由','职责'],[['选品分析','/product-selection','研究档案、来源、事实、评分与评审'],['选品工作台','/product-selection/workbench','候选、核价、利润、风险与决策'],['动态经营环境','/product-selection/env','政策事件、参数与情景'],['Agent 运行记录','/system/agent-runs','运行、节点与技能记录']]);I(d,'原型图','图1 选品分析原型与五层链路示意')
H(d,'2 控件与交互');T(d,['控件','输入/动作','成功','异常'],[['档案列表','选择一行','加载档案详情；不应因选中自动产生评分','请求失败显示错误'],['新建研究档案','名称、类目、目标平台/市场','创建后刷新列表','名称缺失提示'],['录入周度事实','日期、销量、收入、币种、竞争和趋势','保存后刷新详情','日期缺失提示'],['记录数据来源','来源名称、类型、链接及单位成本','保存并更新详情','名称缺失提示'],['运行评分','当前档案ID','展示结果、节点与 run_id','无权限按钮不可用；无事实显示业务提示'],['提交评审','APPROVE/REJECT/REVISE','记录评审','缺 selection:review 不可提交']])
H(d,'3 状态与跳转');P(d,'进入选品分析→选择档案→补录来源/周度事实→运行评分→查看分项、警告、执行节点→有权限者提交评审。查看运行记录进入 /system/agent-runs。运行成功但 has_data=false 时属于业务缺数，不应显示为有评分。页面列出的可用功能以当前路由与接口权限为准。')
H(d,'4 绘图提示词');P(d,'【图片：四化五层规范图】绘制五泳道原型图：接入层突出档案列表、事实与来源表单、评分结果和评审按钮；网关展示身份、组织与两级权限；工作流画 guard→plan→route→技能→finalize/failed；执行层突出选品 Agent 和评分 Skill，其余六个 Agent 灰显；数据层展示档案、事实、来源、结果及运行记录。正常箭头向下、结果与失败向上返回；以虚线标规划。')
save(d,'02-原型设计')
d=new('商品选品分析 Agent｜测试用例');H(d,'1 测试数据与边界');P(d,'所有用例独立于演示库执行。用户A与B属于不同组织；A具备 product:view、agent:selection、selection:manage；评审另配置 selection:review。所有期望是测试设计，尚非本轮执行结果。')
cases=[('S01','A有同币种事实、unit_cost=20、销量10、收入1000、趋势80、竞争0.2','运行评分','has_data=true；竞争分80；毛利率0.8，利润分100；默认综合分86；结果持久化'),('S02','档案无周事实','运行评分','has_data=false；不创建评分结果；页面展示缺数'),('S03','同档案事实 CNY 与 USD','运行评分','has_data=false；提示多币种，不能汇总'),('S04','事实有趋势和竞争但无成本来源','运行评分','成本/利润为空并有警告；高分 PRODUCE 被结果建议降级 REVIEW'),('S05','事实来源为 MOCK','运行评分','has_mock_data=true 且包含 MOCK 警告'),('S06','用户A持有B组织档案ID','调用分析和详情','不泄漏B组织数据；不能新增其评分结果'),('S07','用户有查看但无 agent:selection','直接POST Agent runs','服务端拒绝，不应依赖前端禁用'),('S08','用户有 Agent 权限但无 selection:manage','执行分析','Skill 权限检查失败，不写评分结果'),('S09','准备不同自定义权重','经 Agent API 提交 weights','确认 Skill 参数和 calculate_score 使用该权重；与默认输出可区分'),('S10','已选中存在评分结果的档案','反复点击列表行','仅加载详情，不应自动生成新的评分记录'),('S11','收入为零且成本已知','运行利润测算','gross_margin 为 null；不除零'),('S12','权重负数、额外键、全部为零','提交评分','目标要求拒绝非法权重；当前未见完整约束，预期记录缺陷，不假设通过'),('S13','有效档案且无 selection:review','调用评审接口','权限拒绝，不创建评审'),('S14','合法运行完成','GET /agents/runs/{id}','显示运行、节点、技能摘要且属于当前组织'),('S15','重复提交同一评分请求','重复 POST 两次','检查实际是否产生两条结果；当前未声明幂等，不假定只写一条')]
T(d,['用例ID','模块','前置环境','操作步骤','预期结果','严重等级','分类','备注'],[[id,'商品选品',a,b,c,'高' if id not in ('S06','S07','S08','S13') else '严重','功能/边界','待执行'] for id,a,b,c in cases]);save(d,'03-测试用例')
d=new('商品选品分析 Agent｜概要设计');H(d,'1 定位及边界');P(d,'ProductSelectionAgent 通过注册的 selection.analyze 和 selection.profit_calc 提供选品评分与利润计算；工作台 v2 使用 SelectionService 维护报价、风险和候选决策，不等同于此 Agent 内部的多个专家。')
I(d,'现状架构','图1 已实现五层架构');I(d,'规划架构','图2 规划五层协作架构：未实现');I(d,'类图','图3 UML 类及职责关系')
H(d,'2 核心依赖');P(d,'前端 Index.vue；API /api/v1/agents/product_selection/runs 和 /api/v1/product-selection；执行依赖 AgentGraphRunner、Skill 注册表与 ProductSelectionService；数据依赖研究档案、周度事实、来源与运行记录。数据中心商品与价格目前不自动转化为销量事实。')
H(d,'3 核心接口');T(d,['方法及路径（/api/v1）','作用','权限/边界'],[['POST /agents/product_selection/runs','调用 LangGraph','agent:selection + selection:manage'],['GET /agents/product_selection/graph','查看图定义','登录'],['GET /agents/runs/{id}','查看运行详情','当前组织'],['GET /product-selection/profiles/{pid}','读取档案、来源与事实','product:view'],['POST /product-selection/profiles/{pid}/analyze','直接业务评分，不经 Agent 图','selection:manage'],['POST /product-selection/profiles/{pid}/review','提交评审','selection:review']])
H(d,'4 协作范式及迁移边界');P(d,'当前是 guard→plan→route→单 Skill→finalize 的顺序条件路由，不是多 Agent。目标建议 Supervisor 将有证据的市场、成本和合规任务分发后汇总；各分支必须独立数据库会话，限制超时并保留缺口，且需要实现持久化 checkpoint 与人工审批恢复。该目标未实现，不影响当前评分的事实状态。')
save(d,'04-概要设计')
d=new('商品选品分析 Agent｜详细设计');H(d,'1 评分调用链与 UML');I(d,'活动图','图1 UML 活动图');I(d,'时序图','图2 UML 跨层时序示意');P(d,'Agent 输入 action=analyze，params.profile_id，params.weights 可选；路由器扁平化为 payload，计划选中 selection.analyze，Skill 检查 selection:manage 后调用 ProductSelectionService.analyze。find profile 时按 org_id 过滤，事实同样按 org_id 和 profile_id 过滤。无事实及混币返回 has_data=false，不写评分；非异常业务返回可以使 Agent 运行状态为 SUCCESS，因此调用方须检查 data.has_data。')
H(d,'2 计算公式与实例');P(d,'goods_cost=unit_cost×units_sold；platform_fee=net_revenue×platform_fee_rate；total_cost=goods_cost+platform_fee+logistics_cost；gross_profit=net_revenue−goods_cost；operating_profit=net_revenue−total_cost；gross_margin=gross_profit/net_revenue，收入为零时 null。趋势分裁剪到 0–100；竞争分=max(0,min(100,100−competition_index×100))；利润分将毛利率 0–0.6 线性映射到 0–100。评分=有效维度加权和/有效权重。阈值 ≥75 PRODUCE，≥55 SUPPLEMENT，≥40 REVIEW，否则 DELIST。')
P(d,'例：收入1000、销量10、单位成本20、默认费率15%、物流0、趋势80、竞争指数0.2：货成本200、平台费150、总成本350、毛利800、经营利润650、毛利率0.8；利润分100、竞争分80、默认加权总分86。此算法使用 float，仅为估算，不应误作财务结算。')
H(d,'3 分支与状态');P(d,'未找到档案：抛 ValueError；无事实与多币种：返回 has_data=false；成本缺失：利润字段 null、警告，若算法建议 PRODUCE 则持久化建议 REVIEW；注意 score.recommendation 与顶层 recommendation 可能不同。可用评分保存 ProductSelectionResult 并将档案置 SCREENED。评审通过或修改置 REVIEWED，驳回置 RESEARCH。')
H(d,'4 数据库结构');P(d,'以下取自当前 SQLAlchemy 元数据；详细索引、约束及迁移以仓库 ORM 和迁移为准。')
for name in ['product_research_profiles','product_research_sources','product_weekly_facts','product_selection_results','product_reviews','product_test_decisions','agent_runs','agent_messages','skill_executions']:
 d.add_heading(name,level=2);T(d,['字段','类型','约束'],[[c['name'],c['type'],('主键；' if c['pk'] else '')+('可空' if c['nullable'] else '非空')+('；外键 '+','.join(c['fk']) if c['fk'] else '')] for c in schema.get(name,[])])
H(d,'5 错误与事务');P(d,'Agent guard 捕获权限/输入异常并进入 failed；技能节点捕获异常记录 FAILED。注意 service.analyze 内部直接 commit，运行记录的写入与业务评分不应假设为同一原子事务；失败后可能已持久化业务结果，重试前需核对。当前没有统一重试、熔断、幂等键或图级 checkpoint；生产改造需另行实现，严禁盲目重复写入。')
H(d,'6 调度与后续改造');P(d,'已实现：analyze→selection.analyze；profit_calc→selection.profit_calc，均为单节点技能计划。规划：Supervisor、专家并行、聚合和人工中断恢复，需独立会话、证据契约、失败和超时策略、授权及 checkpoint，均未实现。')
save(d,'05-详细设计')
print(out)
