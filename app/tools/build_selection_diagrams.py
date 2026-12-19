from pathlib import Path
import html
p=Path('/home/user/docs/attachments');p.mkdir(parents=True,exist_ok=True)
def svg(name,title,items,lines,notes):
 s=['<svg xmlns="http://www.w3.org/2000/svg" width="1400" height="760" viewBox="0 0 1400 760"><defs><marker id="a" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 Z" fill="#315a8a"/></marker></defs><rect width="1400" height="760" fill="white"/>',f'<text x="35" y="45" font-family="Noto Sans CJK SC,sans-serif" font-size="26" fill="#162a48">{html.escape(title)}</text>']
 for x,y,w,h,t in items:
  s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#edf5ff" stroke="#6f8fac" stroke-width="2"/>')
  for i,line in enumerate(t.split('\n')):s.append(f'<text x="{x+12}" y="{y+27+i*24}" font-family="Noto Sans CJK SC,sans-serif" font-size="17" fill="#152e4b">{html.escape(line)}</text>')
 for x1,y1,x2,y2,l in lines:
  s.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#315a8a" stroke-width="2" marker-end="url(#a)"/>');s.append(f'<text x="{(x1+x2)/2+4}" y="{(y1+y2)/2-6}" font-family="Noto Sans CJK SC,sans-serif" font-size="14" fill="#693a26">{html.escape(l)}</text>')
 s.append(f'<text x="35" y="724" font-family="Noto Sans CJK SC,sans-serif" font-size="16" fill="#9a3a22">{html.escape(notes)}</text></svg>');(p/(name+'.svg')).write_text(''.join(s))
architecture='''@startuml
left to right direction
actor 选品用户 as U
package 接入层 { component "选品页面" as UI }
package 网关鉴权路由层 { component "FastAPI / 权限 / org_id" as API }
package 工作流调度层 { component "LangGraph guard-plan-route" as G }
package "7个Agent执行层" { component "选品 Agent + selection.analyze" as A }
package "数据持久&向量知识库层" { database "研究事实、结果及运行记录" as DB }
U --> UI
UI --> API
API --> G : Agent 入口
G --> A
A --> DB
API --> A : 业务直连 analyze
A --> UI : 业务结果或失败沿调用链返回
@enduml'''
usecase='''@startuml
left to right direction
actor "选品人员" as O
actor "评审人员" as R
rectangle "选品研究评分边界" {
 usecase "维护档案、来源、周事实" as U1
 usecase "执行评分" as U2
 usecase "检查权限和组织" as U3
 usecase "检查事实与币种" as U4
 usecase "查看缺数/未知成本" as U5
 usecase "人工评审" as U6
 usecase "查看运行记录" as U7
}
O --> U1
O --> U2
O --> U7
R --> U6
U2 ..> U3 : <<include>>
U2 ..> U4 : <<include>>
U5 ..> U2 : <<extend>>
@enduml'''
seq='''@startuml
actor 用户
participant 页面
participant "FastAPI /agents" as API
participant "LangGraph Runner" as G
participant "selection.analyze" as S
participant "ProductSelectionService" as B
database "业务与运行数据" as DB
用户 -> 页面 : 点击运行评分
页面 -> API : POST action=analyze + profile_id
API -> G : run(ctx,payload)
G -> S : guard → plan → route；权限校验
S -> B : analyze(profile_id,weights)
B -> DB : 按org读取档案、事实、来源
alt 无事实或多币种
 B --> S : has_data=false（不新增评分）
else 可评分
 B -> DB : 保存结果并commit
 B --> S : score、profit、warnings
end
S --> G : 返回业务结果
G -> DB : 记录技能及运行（独立提交）
G --> API : SUCCESS + data
API --> 页面 : 结果 / 业务缺数
alt Skill异常
 S --> G : 异常
 G -> DB : 失败记录
 G --> API : failed
 API --> 页面 : HTTP错误
end
@enduml'''
classes='''@startuml
class ProductSelectionAgent { +agent_id : string\n+run(ctx,payload) }
class AgentGraphRunner { +run(payload)\n-_guard(state)\n-_plan(state) }
class SelectionAnalyzeSkill { +execute(ctx,params) }
class ProductSelectionService { +analyze(profile_id,weights)\n+review(profile_id,decision,comment) }
class ProductResearchProfile { +id : int\n+org_id : int\n+status : string }
class ProductWeeklyFact { +profile_id : int\n+currency : string\n+net_revenue : decimal }
class ProductResearchSource { +profile_id : int\n+payload : JSON }
class ProductSelectionResult { +profile_id : int\n+total_score : float }
class AgentRun { +id : int\n+status : string }
class SkillExecution { +run_id : int\n+status : string }
ProductSelectionAgent --> AgentGraphRunner : 创建
AgentGraphRunner --> SelectionAnalyzeSkill : 调用
SelectionAnalyzeSkill --> ProductSelectionService : 委派
ProductResearchProfile "1" -- "0..*" ProductWeeklyFact
ProductResearchProfile "1" -- "0..*" ProductResearchSource
ProductResearchProfile "1" -- "0..*" ProductSelectionResult
AgentRun "1" -- "0..*" SkillExecution
@enduml'''
for n,s in [('architecture-selection-current',architecture),('usecase-selection',usecase),('sequence-selection-analyze',seq),('class-selection',classes)]: (p/(n+'.puml')).write_text(s)
svg('architecture-selection-current','五层现状架构：选品评分',[(20,120,210,95,'接入层\nVue 选品页面'),(285,120,210,95,'网关鉴权路由层\nFastAPI / 组织权限'),(550,120,220,95,'工作流调度层\nLangGraph 路由'),(825,120,225,95,'7个Agent执行层\n选品 Skill + Service'),(1100,120,270,95,'数据持久&向量知识库层\n事实 / 结果 / 运行记录')],[(230,165,285,165,''),(495,165,550,165,''),(770,165,825,165,''),(1050,165,1100,165,''),(390,215,870,320,'业务直连 /analyze 不经过图'),(870,320,1020,215,'调用 service')],'异常沿调用链返回；此路径不使用向量知识库，不代表其他 Agent。')
svg('usecase-selection','选品研究评分用例图',[(30,270,140,70,'选品人员'),(30,500,140,70,'评审人员'),(250,90,1070,540,'系统边界：选品研究评分'),(320,160,250,65,'维护档案 / 来源 / 事实'),(320,300,250,65,'执行评分'),(650,170,260,65,'权限与组织检查'),(650,290,260,65,'事实与币种检查'),(970,290,260,65,'缺数 / 未知成本提示'),(650,450,260,65,'人工评审'),(970,450,260,65,'查看运行记录')],[(170,300,320,192,''),(170,300,320,330,''),(170,535,650,483,''),(570,330,650,203,'include'),(570,330,650,322,'include'),(970,322,570,330,'extend'),(170,300,970,483,'')],'包含与扩展关系仅描述业务用例，不表示所有检查均为独立 LangGraph 节点。')
svg('sequence-selection-analyze','评分时序：正常及业务异常',[(20,100,190,65,'用户 / 页面'),(250,100,190,65,'FastAPI Agent API'),(490,100,190,65,'LangGraph Runner'),(730,100,190,65,'Skill / Service'),(970,100,320,65,'业务数据库 / 运行记录'),(20,220,190,65,'1 点击评分'),(250,280,190,65,'2 鉴权与运行'),(490,340,190,65,'3 guard / plan / route'),(730,400,190,65,'4 查询事实 / 校验'),(970,460,320,65,'5 读取；可评分则写结果'),(730,540,430,65,'6 缺事实或混币：has_data=false'),(250,620,650,65,'7 返回 data、run_id 或异常；记录独立提交')],[(210,252,250,312,''),(440,312,490,372,''),(680,372,730,432,''),(920,432,970,492,''),(970,492,920,560,'返回'),(730,572,680,372,'返回'),(490,372,440,312,'最终返回')],'简化可视化时序；完整成功/异常序列见同名 PlantUML 源。')
svg('class-selection','选品评分类关系图',[(60,110,280,90,'ProductSelectionAgent\n+run(ctx,payload)'),(400,110,300,90,'AgentGraphRunner\n+run(payload)'),(760,110,300,90,'SelectionAnalyzeSkill\n+execute(ctx,params)'),(1060,300,310,90,'ProductSelectionService\n+analyze / review'),(80,300,300,90,'ProductResearchProfile\n+id / org_id / status'),(70,510,300,90,'ProductWeeklyFact\n+profile_id / currency'),(430,510,300,90,'ProductResearchSource\n+profile_id / payload'),(790,510,300,90,'ProductSelectionResult\n+profile_id / total_score')],[(340,155,400,155,'创建'),(700,155,760,155,'调用'),(1060,155,1160,300,'委派'),(230,390,220,510,'1 → 0..*'),(300,390,550,510,'1 → 0..*'),(380,345,930,510,'1 → 0..*')],'表实体关系以外键为依据；运行记录关系见正文和 PlantUML 源。')
print('saved',p)
