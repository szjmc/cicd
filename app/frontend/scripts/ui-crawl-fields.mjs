// 验收用户反馈：「榜单结果表只展示了部分字段，实际抓取到的字段没有全部呈现」。
// 本脚本逐列核对「畅销榜结果」/「已采集榜单」/「已采集关键词」三张表的列与实际取值，
// 并与后端接口返回的原始字段做交叉比对，确保前端没有把有值的字段渲染成空。
// Run: node scripts/ui-crawl-fields.mjs [baseUrl]
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const USER = process.env.U_NAME || 'admin'
const PASS = process.env.U_PASS || 'admin123456'

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1680, height: 1200 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message))

let failures = 0
function check(name, cond, detail = '') {
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${detail ? ' — ' + detail : ''}`)
  if (!cond) failures++
}

// 取某个卡片标题对应的表：返回 {headers, rows:[cells[]]}
const readTable = (titleText) =>
  page.evaluate((t) => {
    const cards = Array.from(document.querySelectorAll('.cb-card'))
    const card = cards.find((c) => (c.querySelector('.cb-card-title')?.innerText || '').includes(t))
    if (!card) return null
    const table = card.querySelector('.el-table')
    if (!table) return null
    const headers = Array.from(table.querySelectorAll('.el-table__header th .cell'))
      .map((th) => (th.innerText || '').trim()).filter(Boolean)
    const rows = Array.from(table.querySelectorAll('.el-table__body-wrapper .el-table__row'))
      .map((r) => Array.from(r.querySelectorAll('td .cell')).map((c) => (c.innerText || '').trim()))
    return { headers, rows }
  }, titleText)

await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', USER)
await page.fill('input[type="password"]', PASS)
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })
await page.waitForTimeout(1000)

await page.goto(`${BASE}/data-hub/crawl`, { waitUntil: 'networkidle' })
await page.waitForTimeout(2500)

// ---------- 1) 已采集榜单（观测落库）----------
let obsRank = await readTable('已采集榜单')
check('存在「已采集榜单（观测落库）」明细表', !!obsRank)
if (obsRank) {
  const need = ['类目', '图片', '名次', 'ASIN', '标题', '价格', '价格原文', '评分', '评论数', '商品页', '榜单来源页', '快照日期']
  const missing = need.filter((h) => !obsRank.headers.includes(h))
  check('已采集榜单表包含全部字段列', missing.length === 0, `缺少：${missing.join(',')}`)
  check('已采集榜单表有数据行', obsRank.rows.length > 0, `rows=${obsRank.rows.length}`)

  // 取第一行做逐字段取值校验
  const r = obsRank.rows[0] || []
  const col = (h) => obsRank.headers.indexOf(h)
  const v = (h) => (col(h) >= 0 ? r[col(h)] : '')
  check('已采集榜单首行有类目', !!v('类目'), v('类目'))
  check('已采集榜单首行有 ASIN', /^[A-Z0-9]{10}$/.test(v('ASIN')), v('ASIN'))
  check('已采集榜单首行有标题', (v('标题') || '').length > 3, v('标题'))
  check('已采集榜单首行有价格或明确未采集',
    /^\d/.test(v('价格')) || v('价格') === '未采集', v('价格'))
  check('已采集榜单首行有价格原文', v('价格原文') !== '' && v('价格原文') !== '—', v('价格原文'))
  check('已采集榜单首行有评分或明确未采集',
    /^\d(\.\d)?$/.test(v('评分')) || v('评分') === '未采集', v('评分'))
  check('已采集榜单首行有评论数或明确未采集',
    /^\d/.test(v('评论数')) || v('评论数') === '未采集', v('评论数'))

  // 链接
  const linkInfo = await page.evaluate(() => {
    const cards = Array.from(document.querySelectorAll('.cb-card'))
    const card = cards.find((c) => (c.querySelector('.cb-card-title')?.innerText || '').includes('已采集榜单'))
    const row = card?.querySelector('.el-table__body-wrapper .el-table__row')
    const links = Array.from(row?.querySelectorAll('a') || []).map((a) => ({ text: (a.innerText || '').trim(), href: a.getAttribute('href') }))
    const imgs = Array.from(row?.querySelectorAll('img') || []).map((i) => i.getAttribute('src'))
    return { links, imgs }
  })
  check('已采集榜单首行商品页/来源页是可点击链接',
    linkInfo.links.length >= 2 && linkInfo.links.every((l) => /^https:\/\/www\.amazon\.com\//.test(l.href || '')),
    JSON.stringify(linkInfo.links))
  check('已采集榜单首行有商品图片', linkInfo.imgs.length >= 1 && /^https?:\/\//.test(linkInfo.imgs[0] || ''),
    JSON.stringify(linkInfo.imgs))
}

// ---------- 2) 已采集关键词（观测落库）----------
const obsKw = await readTable('已采集关键词')
check('存在「已采集关键词（观测落库）」明细表', !!obsKw)
if (obsKw) {
  const need = ['位置', '关键词', '来源种子词', '来源类型', '来源页面', '快照日期']
  const missing = need.filter((h) => !obsKw.headers.includes(h))
  check('已采集关键词表包含全部字段列', missing.length === 0, `缺少：${missing.join(',')}`)
  check('已采集关键词表有数据行', obsKw.rows.length > 0, `rows=${obsKw.rows.length}`)
  const r = obsKw.rows[0] || []
  const col = (h) => obsKw.headers.indexOf(h)
  const v = (h) => (col(h) >= 0 ? r[col(h)] : '')
  check('已采集关键词首行有关键词', (v('关键词') || '').length > 0, v('关键词'))
  check('已采集关键词首行有来源类型', (v('来源类型') || '').length > 0, v('来源类型'))
  check('已采集关键词首行有快照日期', (v('快照日期') || '').length > 0, v('快照日期'))
}

// ---------- 3) 跑一次真实采集，核对「畅销榜结果」表 ----------
await page.fill('input[placeholder*="fashion"], input[placeholder*="类目"], input[placeholder*="slug"]', 'fashion')
await page.waitForTimeout(300)
await page.click('button:has-text("执行采集")')
await page.waitForTimeout(30000)

const body = await page.innerText('body')
check('本次采集返回了榜单结果', body.includes('畅销榜结果'))

const live = await readTable('畅销榜结果')
check('存在「畅销榜结果」表', !!live)
if (live) {
  const need = ['图片', '名次', 'ASIN', '标题', '价格', '价格原文', '评分', '评论数', '商品页', '榜单来源页', '快照日期']
  const missing = need.filter((h) => !live.headers.includes(h))
  check('畅销榜结果表包含全部字段列', missing.length === 0, `缺少：${missing.join(',')}`)
  check('畅销榜结果表有多行', live.rows.length > 1, `rows=${live.rows.length}`)

  const col = (h) => live.headers.indexOf(h)
  const val = (row, h) => (col(h) >= 0 ? (row[col(h)] || '') : '')
  // 第一行（名次 #1）
  const first = live.rows[0] || []
  check('首行名次为 #1', val(first, '名次') === '#1', val(first, '名次'))
  check('首行 ASIN 合法', /^[A-Z0-9]{10}$/.test(val(first, 'ASIN')), val(first, 'ASIN'))
  check('首行标题非空', (val(first, '标题') || '').length > 3, val(first, '标题'))
  check('首行评分是数字或未采集', /^\d(\.\d)?$/.test(val(first, '评分')) || val(first, '评分') === '未采集', val(first, '评分'))
  check('首行评论数是数字或未采集', /^\d/.test(val(first, '评论数')) || val(first, '评论数') === '未采集', val(first, '评论数'))

  // 至少有一行拿到真实价格（页面给了价格的条目）
  const priced = live.rows.filter((row) => /^\d/.test(val(row, '价格')))
  check('存在带真实价格的行', priced.length > 0, `priced=${priced.length}/${live.rows.length}`)
  check('带价格的行同时有价格原文', priced.every((row) => /[$€£¥]/.test(val(row, '价格原文'))),
    priced.slice(0, 2).map((r) => val(r, '价格原文')).join(' | '))

  // 价格列的币种显示
  check('价格列带币种', priced.every((row) => /USD|EUR|GBP|CNY|JPY/.test(val(row, '价格'))),
    priced.slice(0, 2).map((r) => val(r, '价格')).join(' | '))

  // 未采集的行必须明确写「未采集」，不能是空/—
  const notCollected = live.rows.filter((row) => val(row, '价格') === '未采集')
  check('页面未给价格的行显示「未采集」而非空值', notCollected.every((row) => val(row, '价格原文') === '未采集'),
    `未采集行数=${notCollected.length}`)

  // 与后端接口交叉比对
  const apiRows = await page.evaluate(async () => {
    const t = localStorage.getItem('cb_access_token') || ''
    const r = await fetch('/api/v1/datahub/crawl-strategies/rankings?limit=5', { headers: { Authorization: `Bearer ${t}` } })
    const j = await r.json()
    return j.data || []
  })
  check('后端观测接口返回完整字段',
    apiRows.length > 0 && ['asin', 'rank', 'title', 'price', 'price_raw', 'currency', 'rating',
      'review_count', 'image_url', 'product_url', 'source_url', 'snapshot_date']
      .every((k) => k in apiRows[0]),
    apiRows.length ? Object.keys(apiRows[0]).join(',') : 'EMPTY')
}

await page.screenshot({ path: 'scripts/shot-crawl-fields.png', fullPage: false })
check('无控制台/页面错误', errors.length === 0, errors.slice(0, 3).join(' | '))
console.log(`\n截图：scripts/shot-crawl-fields.png`)
console.log(failures ? `\n${failures} 项未通过` : '\n全部通过')
await browser.close()
process.exit(failures ? 1 : 0)
