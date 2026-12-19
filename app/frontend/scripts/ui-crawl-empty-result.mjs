// 复现用户反馈的场景：「类目 slug 留空 → 执行采集 → 结果表全是空的」。
// 现在应当：返回**类目索引**并用专门的表展示，可一键选择类目再抓榜单。
// Run: node scripts/ui-crawl-empty-result.mjs [baseUrl]
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:3307'

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1200 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message))

let failures = 0
function check(name, cond, detail = '') {
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${detail ? ' — ' + detail : ''}`)
  if (!cond) failures++
}

await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })

await page.goto(`${BASE}/data-hub/crawl`, { waitUntil: 'networkidle' })
await page.waitForTimeout(2000)

// 场景：类目 slug 留空，点「执行采集」
await page.click('button:has-text("执行采集")')
await page.waitForTimeout(20000)

const body = await page.innerText('body')
await page.screenshot({ path: 'scripts/shot-crawl-category-index.png', fullPage: false })

check('提示说明这是类目索引', body.includes('类目索引'), '')
check('提示说明类目索引不写入观测', body.includes('不写入观测'))
check('展示「可抓类目」清单', body.includes('可抓类目'))
check('展示类目 slug', /fashion|electronics|kitchen/.test(body))
check('提供一键抓该类目榜单', body.includes('抓这个类目的榜单'))

// 关键回归：不能再出现「畅销榜结果」表里全是「未采集」的行
const emptyRow = await page.evaluate(() => {
  const cards = Array.from(document.querySelectorAll('.cb-card'))
  // 按**卡片标题**精确定位（正文里也会出现「畅销榜结果」这几个字，不能用 innerText 包含匹配）
  const card = cards.find((c) => (c.querySelector('.cb-card-title')?.innerText || '').trim() === '畅销榜结果')
  if (!card) return null
  const rows = Array.from(card.querySelectorAll('.el-table__row'))
  return rows.filter((r) => (r.innerText || '').includes('未采集')).length
})
check('不再出现「畅销榜结果」空行（返回的是类目索引，不该用榜单表渲染）',
  emptyRow === null || emptyRow === 0, `空行数=${emptyRow}`)

// 点「抓这个类目的榜单」→ 应自动填入 slug 并抓到真实榜单条目
const picked = await page.evaluate(() => {
  const btn = Array.from(document.querySelectorAll('button'))
    .find((b) => (b.innerText || '').includes('抓这个类目的榜单'))
  if (!btn) return null
  btn.click()
  return true
})
check('存在「抓这个类目的榜单」按钮', picked === true)
await page.waitForTimeout(25000)
const body2 = await page.innerText('body')
check('选择类目后抓到了榜单条目', body2.includes('畅销榜结果'))
const realRow = await page.evaluate(() => {
  const cards = Array.from(document.querySelectorAll('.cb-card'))
  const card = cards.find((c) => (c.querySelector('.cb-card-title')?.innerText || '').trim() === '畅销榜结果')
  if (!card) return null
  const rows = Array.from(card.querySelectorAll('.el-table__row'))
  return { total: rows.length, empty: rows.filter((r) => (r.innerText || '').includes('未采集')).length }
})
check('榜单行有真实名次/ASIN', realRow && realRow.total > 0 && realRow.empty < realRow.total,
  JSON.stringify(realRow))

check('无控制台/页面错误', errors.length === 0, errors.slice(0, 3).join(' | '))

await page.screenshot({ path: 'scripts/shot-crawl-empty-result.png', fullPage: false })
console.log(`\n截图：scripts/shot-crawl-empty-result.png`)
console.log(failures ? `\n${failures} 项未通过` : '\n全部通过')
await browser.close()
process.exit(failures ? 1 : 0)
