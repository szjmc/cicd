/**
 * 界面排版审计：遍历全部路由，检测
 *  1) 页面级横向溢出（整页出现横向滚动条）
 *  2) 内容区横向溢出
 *  3) 表格单元格文字被硬截断（无 tooltip，悬停也看不到全文）
 *  4) 省略号截断但没有 title 提示的元素
 * 用法： node scripts/ui-audit.cjs [width] [height]
 */
const { chromium } = require('playwright')

const BASE = process.env.AUDIT_BASE || 'http://127.0.0.1:3307'
const WIDTH = Number(process.argv[2] || 1366)
const HEIGHT = Number(process.argv[3] || 810)

const ROUTES = [
  '/', '/profile',
  '/customer-service/console', '/customer-service/knowledge', '/customer-service/tickets',
  '/dashboards', '/bi/ask', '/bi/sql-logs', '/bi/metrics',
  '/product-selection', '/product-selection/workbench', '/product-selection/env', '/product-selection/import',
  '/cost-control/credibility', '/cost-control/recalc', '/cost-control/duty', '/cost-control/quotes',
  '/cost-control/scenarios', '/cost-control/rd', '/cost-control/fx',
  '/sales-forecast', '/sales-forecast/models', '/sales-forecast/runs', '/sales-forecast/backtests', '/sales-forecast/engine',
  '/sales-forecast/actuals',
  '/replenishment', '/replenishment/new', '/replenishment/plans', '/replenishment/approval',
  '/replenishment/planner', '/replenishment/fulfillment', '/replenishment/routes',
  '/content-generation', '/content-generation/assets', '/content-generation/workflows', '/content-generation/reviews',
  '/supply/suppliers', '/supply/warehouses', '/commerce/skus', '/commerce/products', '/commerce/orders', '/commerce/inventory',
  '/system/tasks', '/system/agents', '/system/storage', '/system/agent-runs', '/system/knowledge-bases',
  '/system/users', '/system/roles', '/system/user-roles', '/system/permissions', '/system/menus',
  '/system/organizations', '/system/metrics', '/system/metric-data', '/system/connectors', '/system/audit', '/system/service-status',
  '/data-hub/overview', '/data-hub/pool-outside', '/data-hub/pool-domestic', '/data-hub/datasets',
  '/data-hub/import', '/data-hub/connectors', '/data-hub/crawl', '/data-hub/enterprise-db',
  '/data-hub/standards', '/data-hub/cleaning', '/data-hub/products', '/data-hub/quality',
  '/data-hub/lineage', '/data-hub/permission'
]

const AUDIT = () => {
  const issues = []
  const de = document.documentElement
  if (de.scrollWidth - de.clientWidth > 2) {
    issues.push({ type: 'page-overflow-x', detail: `document scrollWidth ${de.scrollWidth} > ${de.clientWidth}` })
  }
  const content = document.querySelector('.content')
  if (content && content.scrollWidth - content.clientWidth > 2) {
    issues.push({ type: 'content-overflow-x', detail: `.content scrollWidth ${content.scrollWidth} > ${content.clientWidth}` })
  }
  // 表格单元格文字被硬截断
  const cells = Array.from(document.querySelectorAll('.el-table .cell'))
  for (const cell of cells) {
    const over = cell.scrollWidth - cell.clientWidth
    if (over <= 2) continue
    const td = cell.closest('.el-table__cell')
    const hasTooltip = (td && td.classList.contains('el-tooltip')) || cell.classList.contains('el-tooltip')
    const hasTitle = cell.hasAttribute('title') || (td && td.hasAttribute('title'))
    if (hasTooltip || hasTitle) continue
    issues.push({
      type: 'clipped-cell',
      detail: `${(cell.innerText || '').trim().slice(0, 40)} (+${over}px)`,
      table: (cell.closest('.el-table')?.getAttribute('class') || '').includes('border') ? 'border' : 'plain'
    })
  }
  // 表格列总宽超出容器：右侧列被裁掉且无法滚动到（空表时最明显）
  const tables = Array.from(document.querySelectorAll('.el-table'))
  for (const t of tables) {
    const wrap = t.querySelector('.el-scrollbar__wrap')
    const cols = Array.from(t.querySelectorAll('.el-table__header th'))
    const total = cols.reduce((a, th) => a + th.offsetWidth, 0)
    if (total - t.clientWidth > 2) {
      const bar = t.querySelector('.el-scrollbar__bar.is-horizontal')
      issues.push({
        type: 'table-cols-overflow',
        detail: `列宽合计 ${total} > 容器 ${t.clientWidth}（差 ${total - t.clientWidth}px，${cols.length} 列）`,
        scrollbar: bar ? getComputedStyle(bar).display : 'none'
      })
    }
    if (wrap && wrap.scrollWidth - wrap.clientWidth > 2) {
      const bar = t.querySelector('.el-scrollbar__bar.is-horizontal')
      const barVisible = bar && getComputedStyle(bar).display !== 'none'
      if (!barVisible) issues.push({ type: 'table-no-scrollbar', detail: `内容宽 ${wrap.scrollWidth} > 容器 ${wrap.clientWidth}，但横向滚动条不可见` })
    }
  }
  // 单元格文字被折行拆开（ASIN / 编码 / 英文标签被拆成两半）
  // 中文长句没有空格、正常换行不算问题；只有“不可断的标识符被折断”才报告。
  for (const cell of document.querySelectorAll('.el-table td .cell')) {
    const txt = (cell.innerText || '').trim()
    if (!txt) continue
    const lines = Math.round(cell.offsetHeight / 19)
    if (lines <= 1) continue
    const words = txt.split(/\s+/).filter(Boolean)
    // 单元格内容全部由中日韩文字构成时，换行是正常排版（中文可在任意字符间断行）。
    const cjkOnly = /^[\u3000-\u9fff\uff00-\uffef\s]+$/.test(txt)
    if (cjkOnly) continue
    const singleWord = words.length === 1
    const identifier = /^[A-Z0-9][A-Z0-9_-]{5,}$/.test(txt)
    if (singleWord || identifier) {
      issues.push({ type: 'word-split', detail: `${txt.slice(0, 32)} 被拆成 ${lines} 行`, width: cell.offsetWidth })
    }
  }
  // 省略号截断且没有 title
  const clipped = Array.from(document.querySelectorAll('.content *')).filter(el => {
    if (el.children.length) return false
    const st = getComputedStyle(el)
    if (st.textOverflow !== 'ellipsis') return false
    if (st.overflow !== 'hidden' && st.overflowX !== 'hidden') return false
    if (el.scrollWidth - el.clientWidth <= 2) return false
    return !el.hasAttribute('title')
  })
  for (const el of clipped.slice(0, 12)) {
    issues.push({ type: 'ellipsis-no-title', detail: (el.innerText || '').trim().slice(0, 40), cls: el.className?.toString().slice(0, 60) })
  }
  return issues
}

;(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: WIDTH, height: HEIGHT } })
  await page.goto(`${BASE}/login`)
  await page.getByPlaceholder('admin', { exact: true }).fill('admin')
  await page.getByPlaceholder('••••••••').fill('admin123456')
  await page.getByRole('button', { name: '登 录' }).click()
  await page.waitForURL(u => !u.pathname.includes('login'), { timeout: 20000 })

  let total = 0
  for (const route of ROUTES) {
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    try {
      await page.goto(BASE + route, { waitUntil: 'domcontentloaded', timeout: 25000 })
      await page.waitForTimeout(2400)
      const issues = await page.evaluate(AUDIT)
      const byType = issues.reduce((acc, i) => { acc[i.type] = (acc[i.type] || 0) + 1; return acc }, {})
      if (issues.length || errors.length) {
        total += issues.length
        console.log(`\n### ${route}  ${JSON.stringify(byType)}  ${errors.length ? 'JS_ERROR:' + errors[0] : ''}`)
        issues.slice(0, 8).forEach(i => console.log('   -', i.type, '|', i.detail, i.cls ? '| cls=' + i.cls : ''))
        if (issues.length > 8) console.log(`   ... 共 ${issues.length} 条`)
      } else {
        console.log(`OK  ${route}`)
      }
    } catch (e) {
      console.log(`FAIL ${route}: ${e.message.split('\n')[0]}`)
    }
  }
  console.log(`\nTOTAL ISSUES: ${total}`)
  await browser.close()
})()
