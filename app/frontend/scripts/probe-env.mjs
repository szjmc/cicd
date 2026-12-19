import { chromium } from 'playwright'

const args = ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu', '--single-process', '--no-zygote', '--disable-extensions']
const browser = await chromium.launch({ args })
const page = await browser.newPage({ viewport: { width: 1680, height: 1150 } })
const logs = []
page.on('console', (m) => { if (m.type() === 'error') logs.push(m.text().slice(0, 200)) })

await page.goto('http://127.0.0.1:5173/login', { waitUntil: 'domcontentloaded', timeout: 25000 })
await page.waitForSelector('input[placeholder="admin"]', { timeout: 15000 })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL('http://127.0.0.1:5173/', { timeout: 20000 })

await page.goto('http://127.0.0.1:5173/product-selection/env', { waitUntil: 'domcontentloaded', timeout: 25000 })
await page.waitForTimeout(3000)
const body = await page.innerText('body')
console.log('侧栏含「动态经营环境」:', body.includes('动态经营环境'))
console.log('标题存在:', body.includes('动态经营环境中心'))
console.log('KPI 数:', await page.locator('.kpi').count())
console.log('事件行数:', await page.locator('.tbl .el-table__row').count())
await page.screenshot({ path: '/home/user/docs/截图/环境中心-事件.png', fullPage: true })

await page.click('.el-tabs__item:has-text("参数与审批")')
await page.waitForTimeout(1500)
console.log('变更申请行:', await page.locator('.el-table__row').count())
await page.screenshot({ path: '/home/user/docs/截图/环境中心-参数与审批.png', fullPage: true })

await page.click('.el-tabs__item:has-text("重算任务")')
await page.waitForTimeout(1200)
await page.getByText('明细', { exact: true }).first().click()
await page.waitForTimeout(1800)
console.log('重算明细抽屉/弹窗出现:', await page.locator('.el-dialog').count() > 0)
await page.screenshot({ path: '/home/user/docs/截图/环境中心-重算明细.png' })
await page.keyboard.press('Escape')
await page.waitForTimeout(600)

await page.click('.el-tabs__item:has-text("情景模拟")')
await page.waitForTimeout(1000)
await page.click('button:has-text("跑四情景")')
await page.waitForTimeout(2500)
const scTxt = await page.innerText('body')
// D5 起四情景规范名为 BASELINE（老名称 NORMAL 在后端映射为 BASELINE）
console.log('四情景出现:', ['BASELINE', 'OPTIMISTIC', 'PESSIMISTIC', 'EXTREME'].every((k) => scTxt.includes(k)))
console.log('盈亏平衡价出现:', scTxt.includes('盈亏平衡价'))
await page.screenshot({ path: '/home/user/docs/截图/环境中心-情景模拟.png', fullPage: true })

await page.click('.el-tabs__item:has-text("策略与评分")')
await page.waitForTimeout(1800)
const stTxt = await page.innerText('body')
console.log('两条业务线策略:', ['现有商品选品线', '自研研发线'].every((k) => stTxt.includes(k)))
console.log('综合评分列出现:', stTxt.includes('综合'))
await page.screenshot({ path: '/home/user/docs/截图/环境中心-策略评分.png', fullPage: true })

if (logs.length) console.log('页面报错:', logs.slice(0, 3))
await browser.close()
