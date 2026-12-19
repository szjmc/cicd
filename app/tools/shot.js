// 页面实测截图：登录 → 逐页截图 → 收集控制台错误与接口失败
const { chromium } = require('playwright')

const BASE = process.env.BASE || 'http://127.0.0.1:5180'
const OUT = process.env.OUT || '/workspace/shots'

async function main() {
  const browser = await chromium.launch()
  const page = await browser.newPage({ viewport: { width: 1680, height: 1050 }, deviceScaleFactor: 1 })
  const errors = []
  const apiFail = []
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)) })
  page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message.slice(0, 200)))
  page.on('response', (r) => {
    const u = r.url()
    if (u.includes('/api/v1/') && r.status() >= 400) apiFail.push(`${r.status()} ${u.replace(BASE, '')}`)
  })

  await page.goto(BASE + '/login', { waitUntil: 'networkidle' })
  await page.getByPlaceholder(/^admin$/).fill('admin')
  await page.fill('input[type="password"]', 'admin123456')
  await page.getByRole('button', { name: '登 录' }).click()
  await page.waitForURL((u) => !u.pathname.includes('/login'), { timeout: 20000 }).catch(() => {})
  await page.waitForTimeout(2000)

  const shots = []
  async function shot(path, name, wait = 2200, full = true) {
    await page.goto(BASE + path, { waitUntil: 'networkidle' })
    await page.waitForTimeout(wait)
    const f = `${OUT}/${name}.png`
    await page.screenshot({ path: f, fullPage: full })
    shots.push(f)
  }

  await shot('/product-selection/workbench', 'workbench')

  // 打开某个商品详情抽屉（点第一张卡片）
  await page.locator('.card').first().click()
  await page.waitForTimeout(1800)
  await page.screenshot({ path: `${OUT}/workbench-detail.png` })
  shots.push(`${OUT}/workbench-detail.png`)

  // 切到「利润测算」页签
  await page.getByRole('tab', { name: /利润测算/ }).first().click()
  await page.waitForTimeout(900)
  await page.screenshot({ path: `${OUT}/workbench-detail-cost.png` })
  shots.push(`${OUT}/workbench-detail-cost.png`)
  await page.keyboard.press('Escape')

  // 用筛选项过滤：站点 DE + 净利率 ≥35%
  await page.waitForTimeout(500)
  await page.locator('.fld').filter({ hasText: '站点' }).locator('.el-select').click()
  await page.waitForTimeout(400)
  await page.getByRole('option', { name: /^DE/ }).first().click()
  await page.waitForTimeout(1500)
  await page.screenshot({ path: `${OUT}/workbench-filtered.png` })
  shots.push(`${OUT}/workbench-filtered.png`)
  const summary = await page.locator('.filter-summary').innerText().catch(() => '')

  await shot('/product-selection', 'index')
  await shot('/product-selection/env', 'env')

  const body = await page.evaluate(() => document.body.innerText.slice(0, 400))
  await browser.close()
  console.log(JSON.stringify({ shots, summary, apiFail: [...new Set(apiFail)], errors: [...new Set(errors)], body }, null, 2))
}

main().catch((e) => { console.error('FAIL', e.message); process.exit(1) })
