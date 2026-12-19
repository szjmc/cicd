// 终稿截图：/data-hub/crawl 三张表（本次结果 + 已落库榜单 + 已落库关键词）
import { chromium } from 'playwright'
const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1680, height: 1400 } })
await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })
await page.goto(`${BASE}/data-hub/crawl`, { waitUntil: 'networkidle' })
await page.waitForTimeout(2500)

// 滚到「已采集榜单」卡片
const y = await page.evaluate(() => {
  const cards = Array.from(document.querySelectorAll('.cb-card'))
  const c = cards.find((x) => (x.querySelector('.cb-card-title')?.innerText || '').includes('已采集榜单'))
  if (!c) return 0
  c.scrollIntoView({ block: 'start' })
  return 0
})
await page.waitForTimeout(900)
await page.screenshot({ path: 'scripts/shot-crawl-final.png' })

// 再截一次关键词表
const y2 = await page.evaluate(() => {
  const cards = Array.from(document.querySelectorAll('.cb-card'))
  const c = cards.find((x) => (x.querySelector('.cb-card-title')?.innerText || '').includes('已采集关键词'))
  if (!c) return 0
  c.scrollIntoView({ block: 'start' })
  return 0
})
await page.waitForTimeout(900)
await page.screenshot({ path: 'scripts/shot-crawl-final-keywords.png' })
console.log('截图完成')
await browser.close()
