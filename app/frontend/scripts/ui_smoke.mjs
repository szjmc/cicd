// Browser-level UI smoke test: logs in, visits every page, asserts key content rendered
// and that there are no console/page errors. Run: node scripts/ui_smoke.mjs [baseUrl]
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const ROUTES = [
  ['/', '经营总览'],
  ['/customer-service/console', '客服工作台'],
  ['/customer-service/knowledge', '商品知识库'],
  ['/customer-service/tickets', '售后工单与统计'],
  ['/dashboards', '驾驶舱'],
  ['/bi/ask', '智能问数'],
  ['/product-selection', '商品选品分析'],
  ['/cost-control/credibility', '可信度闸门与阈值'],
  ['/cost-control/recalc', '重算任务与快照'],
  ['/cost-control/duty', '关税规则与计税'],
  ['/cost-control/quotes', '报价偏离审核'],
  ['/cost-control/scenarios', '成本四情景'],
  ['/cost-control/rd', '研发成本摊销'],
  ['/cost-control/fx', '汇率中心'],
  ['/sales-forecast', '销量预测工作台'],
  ['/sales-forecast/models', '预测模型管理'],
  ['/sales-forecast/runs', '预测结果与评估'],
  ['/sales-forecast/engine', '预测引擎'],
  ['/sales-forecast/backtests', '回测与多模型对比'],
  ['/replenishment', '补货总览'],
  ['/replenishment/new', '发起补货'],
  ['/replenishment/plans', '补货计划'],
  ['/replenishment/planner', '智能补货引擎'],
  ['/replenishment/approval', '审批中心'],
  ['/replenishment/fulfillment', '采购履约'],
  ['/content-generation', '内容创作工作台'],
  ['/content-generation/assets', '素材库'],
  ['/content-generation/workflows', 'ComfyUI 工作流'],
  ['/content-generation/reviews', '合规与人工审核'],
  ['/commerce/skus', 'SKU 管理'],
  ['/supply/suppliers', '供应商与产能'],
  ['/supply/warehouses', '仓库管理'],
  ['/commerce/products', '商品与 SKU'],
  ['/commerce/orders', '订单'],
  ['/commerce/inventory', '库存'],
  ['/system/tasks', '任务中心'],
  ['/system/storage', '文件与对象存储'],
  ['/system/agents', 'Agent 与 Skills'],
  ['/system/agent-runs', 'Agent 运行记录'],
  ['/system/knowledge-bases', 'RAG 知识库'],
  ['/system/users', '用户管理'],
  ['/system/roles', '角色权限'],
  ['/system/audit', '审计日志'],
  ['/system/service-status', '服务状态']
]

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message))

let failures = 0
function check(name, cond, detail = '') {
  console.log((cond ? 'PASS ' : 'FAIL ') + name + (cond ? '' : ' :: ' + String(detail).slice(0, 160)))
  if (!cond) failures++
}

await page.goto(BASE + '/login', { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })
check('login redirects to home', true)

for (const [path, expect] of ROUTES) {
  errors.length = 0
  await page.goto(BASE + path, { waitUntil: 'networkidle' })
  await page.waitForTimeout(700)
  const body = await page.innerText('body')
  check(`${path} renders "${expect}"`, body.includes(expect), body.slice(0, 100))
  if (errors.length) check(`${path} no console errors`, false, errors.slice(0, 2).join(' | '))
}

// interactive: BI question against the real database
await page.goto(BASE + '/bi/ask', { waitUntil: 'networkidle' })
await page.fill('input[placeholder^="例如"]', '最近30天销量最高的商品有哪些？')
await page.click('button:has-text("提问")')
await page.waitForTimeout(2500)
const biBody = await page.innerText('body')
check('BI question returns real data rows', /行/.test(biBody) && /商品|SKU|销售额/.test(biBody), biBody.slice(0, 160))

// interactive: replenishment preview (smart, uses saved forecast)
await page.goto(BASE + '/replenishment/new', { waitUntil: 'networkidle' })
await page.waitForTimeout(800)
await page.click('button:has-text("预览计算")')
await page.waitForTimeout(1500)
const replBody = await page.innerText('body')
check('replenishment preview computes', /建议补货数量/.test(replBody), replBody.slice(0, 160))

// interactive: 阶段五补货引擎试算（多 SKU + 约束收敛）
await page.goto(BASE + '/replenishment/planner', { waitUntil: 'networkidle' })
await page.waitForTimeout(1200)
const plannerBody = await page.innerText('body')
check('replenishment engine page shows SS/ROP/S columns', /D_prot/.test(plannerBody) && /ROP/.test(plannerBody), plannerBody.slice(0, 160))

// interactive: 阶段七 SKU 管理（真实列表 + 客户端筛选）
await page.goto(BASE + '/commerce/skus', { waitUntil: 'networkidle' })
await page.waitForTimeout(900)
const skuRowsBefore = await page.locator('.el-table__row').count()
const skuBody = await page.innerText('body')
check('sku page lists real skus', skuRowsBefore > 0 && /平均毛利率/.test(skuBody), String(skuRowsBefore))
await page.fill('input[placeholder="搜索 SKU / 规格 / 商品"]', 'SKU1001')
await page.waitForTimeout(500)
const skuRowsAfter = await page.locator('.el-table__row').count()
check('sku filter narrows rows', skuRowsAfter > 0 && skuRowsAfter <= skuRowsBefore, `${skuRowsBefore} -> ${skuRowsAfter}`)

// interactive: 阶段七 供应商页（约束字段来自真实接口）
await page.goto(BASE + '/supply/suppliers', { waitUntil: 'networkidle' })
await page.waitForTimeout(900)
const supBody = await page.innerText('body')
check('supplier page shows replenishment constraints',
  /平均交期/.test(supBody) && /MOQ/.test(supBody) && /月产能/.test(supBody), supBody.slice(0, 160))

// interactive: 阶段七 对象存储哈希校验（真实 MinIO/test_stub 内容）
await page.goto(BASE + '/system/storage', { waitUntil: 'networkidle' })
await page.waitForTimeout(1000)
const objRows = await page.locator('.el-table__row').count()
if (objRows > 0) {
  await page.locator('.el-table__row').first().locator('button:has-text("校验")').click()
  await page.waitForTimeout(1200)
  const toast = await page.innerText('body')
  check('storage hash verify reports result', /哈希校验通过|哈希不一致/.test(toast), toast.slice(0, 160))
} else {
  check('storage hash verify reports result', false, 'no objects listed')
}

// interactive: 阶段七 回测与多模型对比
await page.goto(BASE + '/sales-forecast/backtests', { waitUntil: 'networkidle' })
await page.waitForTimeout(1800)
const btBody = await page.innerText('body')
check('backtest page compares candidate models',
  /候选算法/.test(btBody) && /选中/.test(btBody) && /选型理由/.test(btBody), btBody.slice(0, 200))

// evidence screenshots
await page.goto(BASE + '/', { waitUntil: 'networkidle' })
await page.waitForTimeout(1500)
await page.screenshot({ path: 'scripts/shot-overview.png' })
await page.goto(BASE + '/bi/ask', { waitUntil: 'networkidle' })
await page.fill('input[placeholder^="例如"]', '最近30天销量最高的商品有哪些？')
await page.click('button:has-text("提问")')
await page.waitForTimeout(2500)
await page.screenshot({ path: 'scripts/shot-ask.png' })
await page.goto(BASE + '/content-generation', { waitUntil: 'networkidle' })
await page.waitForTimeout(1000)
await page.screenshot({ path: 'scripts/shot-content.png' })

await browser.close()
console.log(failures === 0 ? '\nUI SMOKE: ALL PASSED' : `\nUI SMOKE: ${failures} FAILURES`)
process.exit(failures === 0 ? 0 : 1)
