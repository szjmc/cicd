import { chromium } from 'playwright'
const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1100 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message))

await page.goto(BASE + '/login', { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })

const shots = [
  ['/sales-forecast/backtests', 'shot-backtests.png', 2000],
  ['/supply/suppliers', 'shot-suppliers.png', 1200],
  ['/supply/warehouses', 'shot-warehouses.png', 1200],
  ['/commerce/skus', 'shot-skus.png', 1200],
  ['/system/storage', 'shot-storage.png', 1400]
]

for (const [path, file, wait] of shots) {
  errors.length = 0
  await page.goto(BASE + path, { waitUntil: 'networkidle' })
  await page.waitForTimeout(Number(wait))
  await page.screenshot({ path: `scripts/${file}` })
  console.log(path, '->', file, 'errors:', errors.length)
}
await browser.close()
