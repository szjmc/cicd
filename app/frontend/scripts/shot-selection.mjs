// 选品工作台 UI 冒烟 + 截图：登录 → 工作台 → 卡片详情（五组）→ 成本页 → 待确认清单
// 运行：node scripts/shot-selection.mjs [baseUrl]
import { chromium } from 'playwright'
import fs from 'fs'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const OUT = '../docs/截图'
fs.mkdirSync(OUT, { recursive: true })

const errors = []
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1680, height: 1100 } })
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push(String(e)))

await page.goto(BASE + '/login', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('input[placeholder="admin"]', { timeout: 20000 })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })

await page.goto(BASE + '/product-selection/workbench', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('.grid .card', { timeout: 25000 })
await page.waitForTimeout(1200)
const body1 = await page.innerText('body')
const okMain = /选品工作台/.test(body1) && /候选/.test(body1) && /待确认/.test(body1) && /已排除/.test(body1)
const counts = (body1.match(/候选\s*(\d+)/) || [])[1] + '/' + (body1.match(/待确认\s*(\d+)/) || [])[1]
await page.screenshot({ path: `${OUT}/选品工作台-三区总览.png`, fullPage: true })
console.log('main rendered:', okMain, 'buckets:', counts)

// 打开第一个候选商品的详情
await page.click('.grid .card >> nth=0')
await page.waitForTimeout(1200)
const body2 = await page.innerText('body')
const okGroups = ['原始商品', '货源与规格', '成本与利润', '风险检查', '处理结论'].every((t) => body2.includes(t))
await page.screenshot({ path: `${OUT}/选品工作台-审核资料.png` })
console.log('detail 5 groups:', okGroups)

// 切到「成本与利润」
await page.click('.el-tabs__item:has-text("成本与利润")')
await page.waitForTimeout(800)
const body3 = await page.innerText('body')
const okCost = /净利率/.test(body3) && /(FBM|FBA)/.test(body3)
await page.screenshot({ path: `${OUT}/选品工作台-成本测算.png` })
console.log('cost tab rendered:', okCost)

// 切到「处理结论」——待确认事项 + 决策历史
await page.click('.el-tabs__item:has-text("处理结论")')
await page.waitForTimeout(800)
await page.screenshot({ path: `${OUT}/选品工作台-处理结论.png` })
console.log('decision tab ok:', /决策历史/.test(await page.innerText('body')))

await page.keyboard.press('Escape')
await page.waitForTimeout(400)

// 待确认清单
await page.click('button:has-text("待确认清单")')
await page.waitForTimeout(1000)
await page.screenshot({ path: `${OUT}/选品工作台-待确认清单.png` })
console.log('questions drawer ok:', /需补充|待确认/.test(await page.innerText('body')))

console.log('console errors:', errors.length, errors.slice(0, 3))
await browser.close()
