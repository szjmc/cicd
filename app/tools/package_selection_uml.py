from docx import Document
from docx.shared import Cm,Pt
from docx.oxml.ns import qn
from pathlib import Path
p=Path('/home/user/docs/attachments/selection-uml');d=Document();normal=d.styles['Normal'];normal.font.name='宋体';normal._element.rPr.rFonts.set(qn('w:eastAsia'),'宋体');normal.font.size=Pt(10.5)
d.add_heading('商品选品 Agent UML 图集',0);d.add_paragraph('版本：设计评审草案。图 1–7、9–10 以当前研究评分代码为基线；图 8 为规划，尚未实现。源文件、SVG 与 PNG 均位于 docs/attachments/selection-uml/，由 PlantUML 1.2025.3 本地渲染。')
items=[('01-usecase','1 用例图','明确选品人员、评审人与只读用户的用例边界；人工评审是独立接口。'),('02-class','2 类图','显示页面、API、LangGraph、Skill、Service 与实体；外键关系不代表 ORM 已实现 Repository。'),('03-sequence-score','3 评分时序图','区分正常评分、无事实或混币与抛出异常；标明业务结果和运行记录的独立提交。'),('04-sequence-review','4 评审时序图','展示独立业务 API、权限检查、异常返回及提交边界；当前评审不经过 LangGraph。'),('05-activity','5 评分活动图','按五层泳道描述权限、事实、成本与数据返回分支。'),('06-state','6 研究档案状态图','根据当前状态赋值绘制；不存在严格起始状态守卫，PRODUCE 只检查有无评审记录。'),('07-component-current','7 现状五层组件图','当前选品单 Skill 顺序执行，其他六个 Agent 并非其专家子节点。'),('08-component-target','8 规划五层协作组件图','规划的 Supervisor、专家并行、检查点与人工确认均未实现，需评审后开发。'),('09-deployment','9 部署图','区分单库和可配置双库；生产拓扑及 TLS 待确认。'),('10-entity-relationship','10 实体关系图','展示实际外键关系；运行与研究档案未声明直接外键。')]
for id,title,desc in items:
 d.add_heading(title,level=1);d.add_paragraph(desc);d.add_picture(str(p/(id+'.png')),width=Cm(16));d.add_paragraph('源文件：docs/attachments/selection-uml/'+id+'.puml；矢量图：'+id+'.svg。')
out=Path('/home/user/docs/商品选品Agent-UML图集.docx');d.save(out);print(out)
