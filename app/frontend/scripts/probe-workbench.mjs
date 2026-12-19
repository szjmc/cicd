import { chromium } from 'playwright'

const args = ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu', '--single-process', '--no-zygote', '--disable-extensions']
const browser = await chromium.launch({ args })
const page = await browser.newPage({ viewport: { width: 1680, height: 1100 } })

await page.goto('http://127.0.0.1:5173/login', { waitUntil: 'domcontentloaded', timeout: 25000 })
await page.waitForSelector('input[placeholder="admin"]', { timeout: 15000 })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL('http://127.0.0.1:5173/', { timeout: 20000 })
const menu = await page.innerText('body').catch(() => '')
console.log('侧栏是否含「选品工作台」:', /选品工作台/.test(menu))

await page.goto('http://127.0.0.1:5173/product-selection/workbench', { waitUntil: 'domcontentloaded', timeout: 25000 })
await page.waitForTimeout(2500)
let body = await page.innerText('body')
console.log('页面标题:', /选品工作台/.test(body), '| 三区:', /候选/.test(body) && /待确认/.test(body) && /已排除/.test(body))
console.log('候选卡片数:', await page.locator('.grid .card').count())
console.log('缩略图是否出图:', await page.locator('.grid .card .thumb img').count())
await page.screenshot({ path: '/home/user/docs/截图/选品工作台-实际界面.png', fullPage: true })

// 待确认区
await page.click('button.tab:has-text("待确认")')
await page.waitForTimeout(1800)
console.log('待确认卡片数:', await page.locator('.grid .card').count())
await page.screenshot({ path: '/home/user/docs/截图/选品工作台-待确认区.png', fullPage: true })

// 回到候选，打开详情抽屉
await page.click('button.tab:has-text("候选")')
await page.waitForTimeout(1200)
await page.locator('.grid .card').first().click()
await page.waitForTimeout(2200)
const dlg = await page.innerText('body')
console.log('详情含分组:', ['利润测算', '货源', '风险', '追溯', '原始'].filter(k => dlg.includes(k)).join(','))
await page.screenshot({ path: '/home/user/docs/截图/选品工作台-商品详情.png' })

await browser.close()
