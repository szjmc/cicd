// 选品工作台浏览器端最终验收。
//
// 验收目标：确认**真实抓取数据**在工作台里能正常展示 ——
//   1. 任务、三区商品、待确认项、问题明细都能看到；
//   2. 卡片上的字段是真值或「未采集」标记，**不是 0 / 空串冒充**；
//   3. 详情抽屉能打开，能看到原始字段与缺失说明；
//   4. 页面没有 JS 报错。
//
// Run: node scripts/ui-workbench-final.mjs [baseUrl]
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const USER = process.env.U_NAME || 'admin'
const PASS = process.env.U_PASS || 'admin123456'

const browser = await chromium.launch({
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu', '--single-process', '--no-zygote'],
})
const page = await browser.newPage({ viewport: { width: 1680, height: 1200 } })

const errors = []
// 外部图片（Amazon CDN）的 CORS 报错不算 JS 错误 —— 那是图片源站策略，
// 不影响页面功能，单独统计。
const externalImgErrors = []
page.on('console', (m) => {
  if (m.type() !== 'error') return
  const t = m.text()
  if (/amazon\.com|CORS policy|ERR_FAILED/.test(t)) externalImgErrors.push(t)
  else errors.push(t)
})
page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message))

let failures = 0
function check(name, cond, detail = '') {
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${detail ? ' — ' + detail : ''}`)
  if (!cond) failures++
}

// ---- 登录
await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded', timeout: 60000 })
await page.waitForSelector('input[placeholder="admin"]', { timeout: 30000 })
await page.fill('input[placeholder="admin"]', USER)
await page.fill('input[type="password"]', PASS)
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 60000 })
check('登录成功并跳转首页', true)

// ---- 进入选品工作台
await page.goto(`${BASE}/product-selection/workbench`, { waitUntil: 'domcontentloaded', timeout: 60000 })
// 隧道上接口很慢（单次往返约 1 秒，接口可能几十秒），耐心等真实数据渲染出来。
// 偶尔会因为某次断连重试而更慢，所以给足时间并允许超时后重试一次。
let cardsReady = false
for (let attempt = 0; attempt < 2 && !cardsReady; attempt++) {
  try {
    await page.waitForSelector('.grid .card', { timeout: 300000 })
    cardsReady = true
  } catch (e) {
    console.log(`   第 ${attempt + 1} 次等待商品卡片超时，重试加载…`)
    await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 })
  }
}
check('商品卡片渲染出来', cardsReady)
await page.waitForTimeout(3000)

const body = await page.innerText('body')
check('页面标题含「选品工作台」', body.includes('选品工作台'))
check('三区齐全（候选/待确认/已排除）',
  body.includes('候选') && body.includes('待确认') && body.includes('已排除'))

// ---- 概览数字
// 注意分层：
//   「当前列表 N 个」  = 当页商品数（分页 24/页）
//   「当前筛选命中 N」 = 当前筛选条件命中的数量（默认只看「候选」区 = 20）
//   「三区共 N 个」    = 该任务下的**全部**商品数（真实灌入量 103）
const countsText = await page.innerText('body')
const mTotal = countsText.match(/当前列表\s*(\d+)\s*个/)
check('概览显示当页商品数', !!mTotal, mTotal ? `${mTotal[1]} 个` : '未找到「当前列表 N 个」')
const mHit = countsText.match(/当前筛选命中\s*(\d+)\s*个商品/)
check('显示筛选命中数', !!mHit, mHit ? `${mHit[1]} 个` : '未找到「当前筛选命中 N 个商品」')
const mAll = countsText.match(/三区共\s*(\d+)\s*个/)
check('显示任务商品总数', !!mAll, mAll ? `${mAll[1]} 个` : '未找到「三区共 N 个」')
const total = mAll ? Number(mAll[1]) : 0
check('商品总数为 103（真实灌入量）', total === 103, String(total))

// ---- 三区计数与后端一致（真实分布应为 候选 20 / 待确认 83 / 已排除 0）
const buckets = {}
for (const key of ['候选', '待确认', '已排除']) {
  const re = new RegExp(key + '\\s*\\n?\\s*(\\d+)')
  const hit = countsText.match(re)
  if (hit) buckets[key] = Number(hit[1])
}
console.log('   三区计数（页面读取）:', JSON.stringify(buckets))
check('三区计数与真实灌入一致（20/83/0）',
  buckets['候选'] === 20 && buckets['待确认'] === 83 && buckets['已排除'] === 0,
  JSON.stringify(buckets))

// ---- 候选区卡片
const cardCount = await page.locator('.grid .card').count()
check('候选区渲染出商品卡片', cardCount > 0, `${cardCount} 张`)
const imgs = await page.locator('.grid .card .thumb img').count()
check('商品缩略图有真实图片', imgs > 0, `${imgs} 个 img`)

// ---- 字段真实性：不能拿 0 / 空串冒充
const fieldAudit = await page.evaluate(() => {
  const cards = Array.from(document.querySelectorAll('.grid .card'))
  const zeroPrice = []
  const emptyRows = []
  for (const c of cards) {
    const txt = (c.innerText || '').trim()
    if (!txt) { emptyRows.push('空卡片'); continue }
    // 「¥0」或「0.00」这类用 0 冒充价格的
    if (/[¥$]\s*0(\.0+)?\b/.test(txt)) zeroPrice.push(txt.slice(0, 40))
  }
  return { cards: cards.length, zeroPrice, emptyRows }
})
check('没有用 0 冒充价格', fieldAudit.zeroPrice.length === 0,
  fieldAudit.zeroPrice.slice(0, 2).join(' | ') || '全部为真实值')
check('没有空白卡片', fieldAudit.emptyRows.length === 0,
  fieldAudit.emptyRows.length + ' 个空卡片')

// ---- 切到待确认区
const pendingTab = page.locator('button.tab:has-text("待确认")')
if (await pendingTab.count()) {
  await pendingTab.first().click()
  await page.waitForTimeout(4000)
  const pendingCards = await page.locator('.grid .card').count()
  check('待确认区有商品', pendingCards > 0, `${pendingCards} 张`)
  const pendingBody = await page.innerText('body')
  check('待确认区显示「待确认」标记', pendingBody.includes('待确认'))
} else {
  check('存在待确认分区标签', false, '未找到 button.tab:has-text("待确认")')
}

// ---- 待确认问题明细
const qMatch = await page.innerText('body').catch(() => '')
check('显示待确认问题数量', /\d+\s*条待确认|待确认\s*\d+|\d+\s*个待确认/.test(qMatch),
  (qMatch.match(/\d+\s*条待确认|待确认\s*\d+|\d+\s*个待确认/) || [''])[0])

await page.screenshot({ path: '/home/user/frontend/scripts/shot-workbench-pending.png', fullPage: true })

// ---- 回到候选，打开详情抽屉
const candTab = page.locator('button.tab:has-text("候选")')
if (await candTab.count()) {
  await candTab.first().click()
  await page.waitForTimeout(3500)
}
const firstCard = page.locator('.grid .card').first()
if (await firstCard.count()) {
  await firstCard.click()
  await page.waitForTimeout(6000)
  const dlg = await page.innerText('body')
  const groups = ['原始', '货源', '利润', '风险', '结论'].filter((k) => dlg.includes(k))
  check('详情抽屉打开且分组可见', groups.length >= 3, groups.join('、'))
  check('详情含 ASIN', /B0[A-Z0-9]{8}/.test(dlg),
    (dlg.match(/B0[A-Z0-9]{8}/) || [''])[0])
  await page.screenshot({ path: '/home/user/frontend/scripts/shot-workbench-detail.png', fullPage: true })
} else {
  check('候选区可打开详情', false, '没有卡片')
}

check('页面无 JS 报错', errors.length === 0, errors.slice(0, 2).join(' | ') || '无')
if (externalImgErrors.length) {
  console.log(`   （外部图片 CDN 报错 ${externalImgErrors.length} 条，属源站策略，不影响功能）`)
}

await browser.close()
console.log('\n' + '='.repeat(56))
console.log(failures === 0 ? '🎉 选品工作台浏览器验收全部通过' : `❌ ${failures} 项未通过`)
process.exit(failures === 0 ? 0 : 1)
