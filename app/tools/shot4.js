const { chromium } = require('playwright')
const BASE = 'http://127.0.0.1:5180', OUT = '/home/user/shots'
async function main() {
  const b = await chromium.launch()
  const p = await b.newPage({ viewport: { width: 1680, height: 1050 } })
  const errs = []; const fails = []
  p.on('pageerror', e => errs.push(e.message.slice(0, 150)))
  p.on('response', r => { if (r.url().includes('/api/v1/') && r.status() >= 400) fails.push(r.status() + ' ' + r.url().split('/api/v1')[1]) })
  await p.goto(BASE + '/login', { waitUntil: 'networkidle' })
  await p.getByPlaceholder(/^admin$/).fill('admin'); await p.fill('input[type="password"]', 'admin123456')
  await p.getByRole('button', { name: '登 录' }).click()
  await p.waitForURL(u => !u.pathname.includes('/login'), { timeout: 20000 }).catch(() => {})
  await p.goto(BASE + '/product-selection/workbench', { waitUntil: 'networkidle' })
  await p.waitForTimeout(1800)
  await p.locator('.tab', { hasText: '已排除' }).click()
  await p.waitForTimeout(1200)
  await p.screenshot({ path: OUT + '/workbench-excluded.png', fullPage: true })
  // 用「排除原因」筛 LOW_MARGIN
  const sel = p.locator('.fld').filter({ hasText: '排除原因' }).locator('.el-select')
  await sel.click(); await p.waitForTimeout(400)
  await p.getByRole('option', { name: /利润不足/ }).first().click()
  await p.waitForTimeout(1400)
  await p.screenshot({ path: OUT + '/workbench-excluded-filtered.png', fullPage: true })
  const summary = await p.locator('.filter-summary').innerText().catch(() => '')
  await b.close()
  console.log(JSON.stringify({ summary, errs, fails: [...new Set(fails)] }, null, 2))
}
main().catch(e => { console.error('FAIL', e.message); process.exit(1) })
