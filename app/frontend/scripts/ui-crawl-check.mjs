// 浏览器验收：/data-hub/crawl
// 重点验证用户反馈的问题：「超管也提示无采集权限」已不复现，
// 且页面能分清「部署配置未启用」「组织不允许」「已启用」三种状态。
// Run: node scripts/ui-crawl-check.mjs [baseUrl]
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const USER = process.env.U_NAME || 'admin'
const PASS = process.env.U_PASS || 'admin123456'

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1100 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message))

let failures = 0
function check(name, cond, detail = '') {
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${detail ? ' — ' + detail : ''}`)
  if (!cond) failures++
}

await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', USER)
await page.fill('input[type="password"]', PASS)
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })
await page.waitForTimeout(1200)

await page.goto(`${BASE}/data-hub/crawl`, { waitUntil: 'networkidle' })
await page.waitForTimeout(2500)

const body = await page.innerText('body')

// 1) 不能再出现「无采集权限」这类误报
check('页面不再出现「无采集权限」', !body.includes('无采集权限'),
  body.includes('无采集权限') ? '仍显示无采集权限' : '')

// 2) 沙箱能力提示必须出现且是「已启用」
check('显示沙箱已启用', body.includes('沙箱页面采集已启用') || body.includes('沙箱快照查看已启用'),
  '未找到沙箱能力提示')

// 3) 采集策略区存在
check('存在畅销榜采集入口', body.includes('畅销榜') || body.includes('Best Sellers'))
check('存在热门畅销词采集入口', body.includes('自然流量词') || body.includes('热门畅销词'))

// 4) 不得出现把部署配置说成权限的措辞
check('未把未启用说成账号权限问题',
  !body.includes('当前账号无采集权限'))

// 5) 布局无溢出
const overflow = await page.evaluate(() => {
  const d = document.documentElement
  return Math.max(0, d.scrollWidth - d.clientWidth)
})
check('页面无横向溢出', overflow === 0, `overflow=${overflow}px`)

// 6) 无脚本错误
check('无控制台/页面错误', errors.length === 0, errors.slice(0, 3).join(' | '))

await page.screenshot({ path: 'scripts/shot-crawl-center.png', fullPage: false })
console.log(`\n截图：scripts/shot-crawl-center.png`)
console.log(failures ? `\n${failures} 项未通过` : '\n全部通过')
await browser.close()
process.exit(failures ? 1 : 0)
