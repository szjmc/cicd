const { chromium } = require('playwright')
const BASE = 'http://127.0.0.1:5180'
const OUT = '/home/user/shots'

const PAGES = [
  ['overview', '/data-hub/overview', 'datahub-overview'],
  ['pool-outside', '/data-hub/pool-outside', 'datahub-pool-outside'],
  ['pool-domestic', '/data-hub/pool-domestic', 'datahub-pool-domestic'],
  ['datasets', '/data-hub/datasets', 'datahub-datasets'],
  ['import', '/data-hub/import', 'datahub-import'],
  ['connectors', '/data-hub/connectors', 'datahub-connectors'],
  ['crawl', '/data-hub/crawl', 'datahub-crawl'],
  ['enterprise-db', '/data-hub/enterprise-db', 'datahub-enterprise-db'],
  ['standards', '/data-hub/standards', 'datahub-standards'],
  ['cleaning', '/data-hub/cleaning', 'datahub-cleaning'],
  ['products', '/data-hub/products', 'datahub-products'],
  ['quality', '/data-hub/quality', 'datahub-quality'],
  ['lineage', '/data-hub/lineage', 'datahub-lineage'],
  ['permission', '/data-hub/permission', 'datahub-permission']
]

async function main () {
  const b = await chromium.launch()
  const p = await b.newPage({ viewport: { width: 1680, height: 1050 } })
  const errs = []
  const fails = []
  p.on('pageerror', (e) => errs.push(e.message.slice(0, 200)))
  p.on('response', (r) => {
    if (r.url().includes('/api/v1/') && r.status() >= 400) fails.push(r.status() + ' ' + r.url().split('/api/v1')[1])
  })
  await p.goto(BASE + '/login', { waitUntil: 'networkidle' })
  await p.getByPlaceholder(/^admin$/).fill('admin')
  await p.fill('input[type="password"]', 'admin123456')
  await p.getByRole('button', { name: '登 录' }).click()
  await p.waitForURL((u) => !u.pathname.includes('/login'), { timeout: 20000 }).catch(() => {})

  const report = []
  for (const [slug, url] of PAGES) {
    await p.goto(BASE + url, { waitUntil: 'networkidle' })
    await p.waitForTimeout(1500)
    const rows = await p.locator('.el-table__body tr').count()
    const menu = await p.locator('.el-menu, aside').first().innerText().catch(() => '')
    await p.screenshot({ path: `${OUT}/datahub-${slug}.png`, fullPage: true })
    report.push({ slug, url, tableRows: rows, hasMenuGroup: menu.includes('全球数据中心') })
  }
  await b.close()
  console.log(JSON.stringify({ pages: report, errs, fails: [...new Set(fails)] }, null, 2))
}
main().catch((e) => { console.error('FAIL', e.message); process.exit(1) })
