const { chromium } = require('playwright')

const BASE = process.env.BASE || 'http://127.0.0.1:5180'
const OUT = process.env.OUT || '/home/user/shots'

async function main() {
  const browser = await chromium.launch()
  const page = await browser.newPage({ viewport: { width: 1680, height: 1050 } })
  const errors = []
  const apiFail = []
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text().slice(0, 160)) })
  page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message.slice(0, 160)))
  page.on('response', (r) => {
    const u = r.url()
    if (u.includes('/api/v1/') && r.status() >= 400) apiFail.push(`${r.status()} ${u.split('/api/v1')[1]}`)
  })

  await page.goto(BASE + '/login', { waitUntil: 'networkidle' })
  await page.getByPlaceholder(/^admin$/).fill('admin')
  await page.fill('input[type="password"]', 'admin123456')
  await page.getByRole('button', { name: '登 录' }).click()
  await page.waitForURL((u) => !u.pathname.includes('/login'), { timeout: 20000 }).catch(() => {})
  await page.waitForTimeout(1500)

  const shots = []
  const notes = {}

  await page.goto(BASE + '/product-selection', { waitUntil: 'networkidle' })
  await page.waitForTimeout(2000)
  await page.locator('.cb-card .el-table__row').first().click()
  await page.waitForTimeout(1800)
  await page.screenshot({ path: `${OUT}/index.png`, fullPage: true })
  shots.push(`${OUT}/index.png`)
  notes.indexKpi = await page.locator('.kpi-row').innerText().catch(() => '')
  notes.indexFacts = await page.locator('.fact-kpis').innerText().catch(() => '')

  await page.goto(BASE + '/product-selection/env', { waitUntil: 'networkidle' })
  await page.waitForTimeout(2500)
  await page.screenshot({ path: `${OUT}/env.png`, fullPage: true })
  shots.push(`${OUT}/env.png`)
  notes.envKpi = await page.locator('.kpis').innerText().catch(() => '')

  await page.getByText('时间轴', { exact: true }).click()
  await page.waitForTimeout(900)
  await page.screenshot({ path: `${OUT}/env-timeline.png`, fullPage: true })
  shots.push(`${OUT}/env-timeline.png`)
  notes.timeline = (await page.locator('.timeline').innerText().catch(() => '')).slice(0, 160)

  await page.getByRole('tab', { name: '重算任务' }).click()
  await page.waitForTimeout(1200)
  await page.screenshot({ path: `${OUT}/env-recalc.png`, fullPage: true })
  shots.push(`${OUT}/env-recalc.png`)

  await browser.close()
  console.log(JSON.stringify({ shots, notes, apiFail: [...new Set(apiFail)], errors: [...new Set(errors)] }, null, 2))
}
main().catch((e) => { console.error('FAIL', e.message); process.exit(1) })
