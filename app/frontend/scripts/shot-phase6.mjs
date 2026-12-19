import { chromium } from 'playwright'
const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1100 } })
await page.goto(BASE + '/login', { waitUntil: 'networkidle' })
await page.fill('input[placeholder="admin"]', 'admin')
await page.fill('input[type="password"]', 'admin123456')
await page.click('button:has-text("登 录")')
await page.waitForURL(BASE + '/', { timeout: 20000 })

// ---- Agent 运行记录 ----
await page.goto(BASE + '/system/agent-runs', { waitUntil: 'networkidle' })
await page.waitForTimeout(1200)
await page.screenshot({ path: 'scripts/shot-agent-runs.png' })
const runsRow = page.locator('.el-table__row').first()
if (await runsRow.count()) {
  await runsRow.click()
  await page.waitForTimeout(1200)
  await page.screenshot({ path: 'scripts/shot-agent-run-detail.png' })
  await page.keyboard.press('Escape')
  await page.waitForTimeout(400)
}
const runsBody = await page.innerText('body')

// ---- RAG 知识库 ----
await page.goto(BASE + '/system/knowledge-bases', { waitUntil: 'networkidle' })
await page.waitForTimeout(1200)
await page.fill('input[placeholder^="例如：30 天内"]', '几天内可以退货？')
await page.click('button:has-text("检索")')
await page.waitForTimeout(1500)
await page.screenshot({ path: 'scripts/shot-knowledge.png' })
const kbBody = await page.innerText('body')

console.log('agent runs page ok:', /Run No/.test(runsBody) && /langgraph/.test(runsBody))
console.log('knowledge page ok:', /向量/.test(kbBody) && /事实回查/.test(kbBody))
await browser.close()
