import { chromium } from 'playwright'
const BASE = 'http://127.0.0.1:3307'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1200 } })
const bad = []
page.on('response', (r) => { if (r.status() >= 400) bad.push(`${r.status()} ${r.url()}`) })
page.on('console', (m) => { if (m.type() === 'error') console.log('CONSOLE ERR:', m.text()) })
page.on('pageerror', (e) => console.log('PAGEERROR:', e.message))
await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })
await page.goto(`${BASE}/data-hub/crawl`, { waitUntil: 'networkidle' })
await page.waitForTimeout(3000)
await page.click('button:has-text("执行采集")')
await page.waitForTimeout(20000)
console.log('FAILED REQUESTS:', JSON.stringify(bad, null, 2))
await browser.close()
