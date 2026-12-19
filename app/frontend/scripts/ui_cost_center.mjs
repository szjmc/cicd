// 阶段 3「成本与风险」7 个页面的浏览器级验收：真登录、真接口、真渲染、无 console 错误。
// 用法：node scripts/ui_cost_center.mjs [baseUrl]
import { chromium } from 'playwright'
import { mkdirSync } from 'node:fs'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const SHOT = 'screenshots/cost-center'
mkdirSync(SHOT, { recursive: true })

const PAGES = [
  ['/cost-control/credibility', '可信度闸门与阈值', '现行生效阈值'],
  ['/cost-control/recalc', '重算任务与快照', '重算任务'],
  ['/cost-control/duty', '关税规则与计税', '报关档案'],
  ['/cost-control/quotes', '报价偏离审核', '待审核的偏离'],
  ['/cost-control/scenarios', '成本四情景', '现行四档参数'],
  ['/cost-control/rd', '研发成本摊销', '一次性成本合计'],
  ['/cost-control/fx', '汇率中心', '汇率历史']
]

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1100 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message))
page.on('response', (r) => { if (r.status() >= 400) errors.push(`HTTP ${r.status()} ${r.url()}`) })

let failures = 0
const check = (name, cond, detail = '') => {
  console.log((cond ? 'PASS ' : 'FAIL ') + name + (cond ? '' : ' :: ' + String(detail).slice(0, 200)))
  if (!cond) failures++
}

await page.goto(BASE + '/login', { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })
check('登录成功', true)

// ---------------------------------------------------------------- 逐页渲染
for (const [path, title, probe] of PAGES) {
  errors.length = 0
  await page.goto(BASE + path, { waitUntil: 'networkidle' })
  await page.waitForTimeout(900)
  const body = await page.innerText('body')
  check(`${path} 渲染“${title}”`, body.includes(title), body.slice(0, 120))
  check(`${path} 出现真实数据区“${probe}”`, body.includes(probe), body.slice(0, 160))
  check(`${path} 无 console 错误`, errors.length === 0, errors.slice(0, 2).join(' | '))
  await page.screenshot({ path: `${SHOT}/${path.replace(/\//g, '_').slice(1)}.png`, fullPage: true })
}

// ---------------------------------------------------------------- 侧栏入口
const navText = await page.innerText('.nav')
check('侧栏出现“成本与风险”分组与 7 个入口',
  navText.includes('成本与风险') && ['可信度闸门', '重算任务与快照', '关税规则与计税', '报价偏离审核', '成本四情景', '研发成本摊销', '汇率中心']
    .every((t) => navText.includes(t)), navText.slice(0, 200))

// ---------------------------------------------------------------- D7 汇率：真实取数 + 影响预览
await page.goto(BASE + '/cost-control/fx', { waitUntil: 'networkidle' })
await page.waitForTimeout(800)
await page.click('button:has-text("取实时行情")')
await page.waitForTimeout(4500)
const fxBody = await page.innerText('body')
check('汇率中心：取实时行情后提示成功', /已从|取到|API_PROVIDER|exchangerate/.test(fxBody), fxBody.slice(0, 200))
// 切币种对过滤器到 CNY/USD，验证交叉汇率也在表里
await page.locator('.filters .el-select').first().click()
await page.waitForTimeout(500)
await page.locator('.el-select-dropdown__item:has-text("CNY/USD")').first().click()
await page.waitForTimeout(900)
const pairBody = await page.innerText('body')
const crossRow = /0\.1[4-5]\d{2,}/.test(pairBody)
check('汇率中心：切到 CNY/USD 后显示交叉汇率记录（约 0.1497）', crossRow, pairBody.slice(0, 200))
await page.locator('.filters .el-select').first().click()
await page.waitForTimeout(500)
await page.locator('.el-select-dropdown__item:has-text("USD/CNY")').first().click()
await page.waitForTimeout(800)

await page.click('button:has-text("算影响")')
await page.waitForTimeout(2500)
const impBody = await page.innerText('body')
check('汇率中心：影响预览给出分币种口径与错误口径对照',
  /分币种口径/.test(impBody) && /错误口径/.test(impBody), impBody.slice(0, 200))
check('汇率中心：平台佣金标记为“不受影响”', /平台佣金 不受影响/.test(impBody), impBody.slice(0, 200))
await page.screenshot({ path: `${SHOT}/fx-impact.png`, fullPage: true })

// ---------------------------------------------------------------- D2 关税：真实计税
await page.goto(BASE + '/cost-control/duty', { waitUntil: 'networkidle' })
await page.waitForTimeout(900)
await page.click('button:has-text("按档案计税")')
await page.waitForTimeout(2500)
const dutyBody = await page.innerText('body')
check('关税页：点「按档案计税」得到税额与计税明细',
  /最近一次计税结果/.test(dutyBody) && /BASE/.test(dutyBody) && /申报价值/.test(dutyBody), dutyBody.slice(0, 200))

// ---------------------------------------------------------------- D5 四情景：真实模拟
await page.goto(BASE + '/cost-control/scenarios', { waitUntil: 'networkidle' })
await page.waitForTimeout(900)
await page.click('button:has-text("四情景模拟")')
await page.waitForTimeout(3000)
const scBody = await page.innerText('body')
check('四情景：乐观/基准/悲观/极端四张卡都出数',
  ['乐观情景', '基准情景', '悲观情景', '极端情景'].every((t) => scBody.includes(t)) && /净利率|盈亏平衡价/.test(scBody),
  scBody.slice(0, 200))
await page.screenshot({ path: `${SHOT}/scenarios-result.png`, fullPage: true })

// ---------------------------------------------------------------- D6 摊销：真实期次
await page.goto(BASE + '/cost-control/rd', { waitUntil: 'networkidle' })
await page.waitForTimeout(1000)
const rdBody = await page.innerText('body')
check('研发摊销：显示一次性成本合计与单件摊销',
  /一次性成本合计/.test(rdBody) && /单件摊销/.test(rdBody), rdBody.slice(0, 200))
check('研发摊销：摊销期次记录出现 BATCH-1', /BATCH-1/.test(rdBody), rdBody.slice(0, 200))

// ---------------------------------------------------------------- D1/D3 阈值：真实试算
await page.goto(BASE + '/cost-control/credibility', { waitUntil: 'networkidle' })
await page.waitForTimeout(900)
await page.click('button:has-text("判定")')
await page.waitForTimeout(1500)
const credBody = await page.innerText('body')
check('可信度：试算给出过闸/拦截结论与阈值', /过闸|拦截/.test(credBody) && /阈值/.test(credBody), credBody.slice(0, 200))

// ---------------------------------------------------------------- D1 统一重算：详情抽屉
await page.goto(BASE + '/cost-control/recalc', { waitUntil: 'networkidle' })
await page.waitForTimeout(1200)
const recalcRows = await page.locator('.el-table__row').count()
check('重算任务：列表有真实任务', recalcRows > 0, String(recalcRows))
await page.locator('.el-table__row').first().click()
await page.waitForTimeout(1200)
const drawerBody = await page.innerText('body')
check('重算任务：详情抽屉显示幂等键与参数版本',
  /幂等键|本次生效的参数版本|执行信息/.test(drawerBody), drawerBody.slice(0, 200))
await page.screenshot({ path: `${SHOT}/recalc-detail.png`, fullPage: true })

check('全程无 console 错误遗留', errors.length === 0, errors.slice(0, 2).join(' | '))

console.log(`\n${failures === 0 ? 'ALL PASS' : failures + ' FAILURES'}`)
await browser.close()
process.exit(failures === 0 ? 0 : 1)
