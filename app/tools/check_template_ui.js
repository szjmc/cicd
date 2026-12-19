/**
 * 验证「下载导入模板 / 模板说明 / 爬虫脚本抽屉」在浏览器里真的能用。
 * 用法：cd frontend && NODE_PATH=$PWD/node_modules node /home/user/tools/check_template_ui.js
 */
const { chromium } = require('playwright')
const fs = require('fs')
const path = require('path')

const BASE = process.env.APP_BASE || 'http://127.0.0.1:5180'
const OUT = '/home/user/shots'

;(async () => {
  const browser = await chromium.launch()
  const ctx = await browser.newContext({ viewport: { width: 1680, height: 1050 }, acceptDownloads: true })
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', (e) => errs.push(String(e)))
  page.on('console', (m) => { if (m.type() === 'error') errs.push('console: ' + m.text()) })

  const result = { login: false, download: null, drawer: false, crawlDrawer: false, errs }

  await page.goto(BASE + '/login', { waitUntil: 'networkidle' })
  await page.getByPlaceholder(/^admin$/).fill('admin')
  await page.fill('input[type="password"]', 'admin123456')
  await page.getByRole('button', { name: '登 录' }).click()
  await page.waitForURL((u) => !u.pathname.includes('/login'), { timeout: 20000 }).catch(() => {})
  result.login = !page.url().includes('/login')

  // 1) 文件导入 → 下载 xlsx 模板
  await page.goto(BASE + '/data-hub/import', { waitUntil: 'networkidle' })
  // blob 下载在 Chromium 里 suggestedFilename 恒为 "download"，
  // 真正决定文件名的是 <a download>，所以这里记录它。
  await page.evaluate(() => {
    window.__dlNames = []
    const orig = HTMLAnchorElement.prototype.click
    HTMLAnchorElement.prototype.click = function () {
      if (this.download) window.__dlNames.push(this.download)
      return orig.call(this)
    }
  })
  await page.getByRole('button', { name: /下载导入模板/ }).click()
  const [dl] = await Promise.all([
    page.waitForEvent('download', { timeout: 20000 }).catch(() => null),
    page.getByRole('menuitem', { name: /Excel/ }).click()
  ])
  if (dl) {
    const p = path.join(OUT, 'template-downloaded.xlsx')
    await dl.saveAs(p)
    const names = await page.evaluate(() => window.__dlNames || [])
    result.download = { anchorName: names[0] || null, bytes: fs.statSync(p).size }
  }

  // 2) 模板说明抽屉
  await page.getByRole('button', { name: '模板说明' }).click()
  await page.waitForSelector('.el-drawer__body .tpl-table', { timeout: 15000 })
  const cols = await page.locator('.el-drawer__body .tpl-table tbody tr').count()
  result.drawer = cols
  await page.screenshot({ path: path.join(OUT, 'datahub-import-template-drawer.png') })
  await page.keyboard.press('Escape')

  // 3) 爬虫采集 → 脚本抽屉
  await page.goto(BASE + '/data-hub/crawl', { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: '爬虫脚本与用法' }).click()
  await page.waitForSelector('.el-drawer__body .cmd', { timeout: 15000 })
  const cmd = await page.locator('.el-drawer__body .cmd').innerText()
  result.crawlDrawer = cmd.includes('scripts.crawlers.runner')
  await page.screenshot({ path: path.join(OUT, 'datahub-crawl-script-drawer.png') })

  await browser.close()
  console.log(JSON.stringify(result, null, 2))
  if (errs.length || !result.login || !result.download || !result.drawer || !result.crawlDrawer) process.exit(1)
})()
