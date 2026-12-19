from PIL import Image,ImageDraw,ImageFont
F='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'; f=ImageFont.truetype(F,20); sm=ImageFont.truetype(F,16); title=ImageFont.truetype(F,30);out='/home/user/工程文档/04-商品选品分析Agent/'
def arrow(d,a,b,color='#244b7c'):
 d.line((a,b),fill=color,width=3);x,y=b
 if b[0]>a[0]:tri=[(x,y),(x-10,y-6),(x-10,y+6)]
 elif b[0]<a[0]:tri=[(x,y),(x+10,y-6),(x+10,y+6)]
 else:tri=[(x,y),(x-6,y-10),(x+6,y-10)]
 d.polygon(tri,fill=color)
labels=['接入层\n选品页面','网关鉴权路由层\nAgent API','工作流调度层\nLangGraph','7个Agent执行层\n选品 Skill / Service','数据持久&向量知识库层\n业务表 / 运行表']
im=Image.new('RGB',(1900,1100),'white');d=ImageDraw.Draw(im);d.text((30,12),'UML 时序图：选品评分（当前实现）',font=title,fill='#172a46');xs=[180,560,940,1320,1700]
for x,label in zip(xs,labels):
 d.rounded_rectangle((x-155,70,x+155,145),8,fill='#eef4fc',outline='#6e89a6',width=2)
 for i,line in enumerate(label.split('\n')):d.text((x-145,80+i*27),line,font=f,fill='#173555')
 for y in range(145,990,22):d.line((x,y,x,y+11),fill='#a7b4c5',width=2)
msgs=[(0,1,'POST /agents/product_selection/runs'),(1,2,'鉴权通过：run(action=analyze)'),(2,3,'guard → plan → route → selection.analyze'),(3,4,'按 org_id 查询档案、事实、来源'),(4,3,'事实 / 来源；无事实或混币返回提示'),(3,4,'可评分：写 ProductSelectionResult'),(3,2,'返回 has_data / score / warnings'),(2,4,'写 agent_runs / skill_executions'),(2,1,'finalize：返回 run_id 与 data'),(1,0,'页面显示评分或业务缺数提示')]
for i,(a,b,t) in enumerate(msgs):
 y=175+i*75;arrow(d,(xs[a],y),(xs[b],y));d.text((min(xs[a],xs[b])+8,y-25),t,font=sm,fill='#173555')
d.text((35,1000),'异常：鉴权失败或技能抛错 → failed/HTTP 错误沿调用链返回；has_data=false 不等于图执行失败。',font=sm,fill='#a33b25');im.save(out+'时序图.png')
im=Image.new('RGB',(1900,1050),'white');d=ImageDraw.Draw(im);d.text((30,8),'UML 活动图：选品评分（当前实现）',font=title,fill='#172a46')
for i,label in enumerate(labels):
 x=i*380;d.rectangle((x+2,60,x+378,1010),outline='#b9c7d5',width=2);d.multiline_text((x+12,68),label,font=sm,fill='#25496c',spacing=3)
boxes=[(0,160,'选择档案\n点击运行评分'),(1,280,'鉴权 / Agent 权限'),(2,400,'guard → plan → route'),(3,520,'查询档案和事实'),(4,640,'读取事实和来源'),(3,770,'判断：无事实或混币？'),(3,900,'计算并写评分 / 返回缺数')]
coords=[]
for col,y,text in boxes:
 x=col*380+190;coords.append((x,y));d.rounded_rectangle((x-150,y-38,x+150,y+38),10,fill='#eef5ff',outline='#42658a',width=2);d.multiline_text((x-140,y-27),text,font=sm,fill='#162c44',spacing=3)
for (x1,y1),(x2,y2) in zip(coords,coords[1:]):arrow(d,(x1,y1+38),(x2,y2-38))
d.text((30,1015),'异常分支：权限拒绝或 Skill 异常经 failed 返回；无事实/混币直接返回 has_data=false。',font=sm,fill='#a33b25');im.save(out+'活动图.png')
