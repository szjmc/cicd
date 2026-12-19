// 定位 /data-hub/crawl 上被 ui-audit 报告为 word-split 的具体单元格。
// Run: node scripts/ui-audit-detail.mjs [baseUrl] [route]
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:3307'
const ROUTE = process.argv[3] || '/data-hub/crawl'

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1100 } })
await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })
await page.goto(`${BASE}${ROUTE}`, { waitUntil: 'networkidle' })
await page.waitForTimeout(2500)

const hits = await page.evaluate(() => {
  const out = []
  for (const cell of document.querySelectorAll('.el-table td .cell')) {
    const txt = (cell.innerText || '').trim()
    if (!txt) continue
    const lines = Math.round(cell.offsetHeight / 19)
    if (lines <= 1) continue
    const words = txt.split(/\s+/).filter(Boolean)
    const cjkOnly = /^[\u3000-\u9fff\uff00-\uffef\s]+$/.test(txt)
    if (cjkOnly) continue
    const singleWord = words.length === 1
    const identifier = /^[A-Z0-9][A-Z0-9_-]{5,}$/.test(txt)
    if (singleWord || identifier) {
      out.push({
        text: txt.slice(0, 60),
        lines,
        width: cell.offsetWidth,
        height: cell.offsetHeight,
        colIndex: cell.parentElement ? [...cell.parentElement.children].indexOf(cell.parentElement) : -1
      })
    }
  }
  return out
})
console.log(JSON.stringify(hits, null, 2))
console.log('total:', hits.length)
await browser.close()
