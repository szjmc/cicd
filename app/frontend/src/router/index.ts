import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { findMenuItem } from '@/router/menu'

const routes: RouteRecordRaw[] = [
  { path: '/login', name: 'login', component: () => import('@/views/Login.vue'), meta: { public: true, title: '登录' } },
  {
    path: '/',
    component: () => import('@/layouts/MainLayout.vue'),
    children: [
      { path: 'profile', name: 'profile', component: () => import('@/views/Profile.vue'), meta: { title: '个人中心', group: '账户' } },
      { path: '', name: 'home', component: () => import('@/views/dashboard/Overview.vue'), meta: { title: '经营总览', group: '工作台' } },

      { path: 'customer-service/console', name: 'cs-console', component: () => import('@/views/customer-service/Console.vue'), meta: { title: '客服工作台', group: 'M1 智能客服', perm: 'cs:console:view' } },
      { path: 'customer-service/knowledge', name: 'cs-knowledge', component: () => import('@/views/customer-service/Knowledge.vue'), meta: { title: '商品知识库', group: 'M1 智能客服', perm: 'cs:console:view' } },
      { path: 'customer-service/tickets', name: 'cs-tickets', component: () => import('@/views/customer-service/Tickets.vue'), meta: { title: '售后工单与统计', group: 'M1 智能客服', perm: 'cs:console:view' } },

      { path: 'dashboards', name: 'dashboards', component: () => import('@/views/business-intelligence/DashboardList.vue'), meta: { title: '驾驶舱列表', group: 'M2 智能 BI', perm: 'dashboard:view' } },
      { path: 'dashboards/:id/design', name: 'dashboard-design', component: () => import('@/views/business-intelligence/DashboardDesigner.vue'), meta: { title: '驾驶舱设计器', group: 'M2 智能 BI', perm: 'dashboard:manage' } },
      { path: 'dashboards/:id/display', name: 'dashboard-display', component: () => import('@/views/business-intelligence/DashboardDisplay.vue'), meta: { title: '大屏展示', group: 'M2 智能 BI', perm: 'dashboard:view', fullscreen: true } },

      { path: 'bi/ask', name: 'bi-ask', component: () => import('@/views/business-intelligence/Ask.vue'), meta: { title: '智能问数', group: 'M3 智能问数', perm: 'bi:query:view' } },
      { path: 'bi/sql-logs', name: 'bi-sql', component: () => import('@/views/business-intelligence/SqlLogs.vue'), meta: { title: '查询追踪', group: 'M3 智能问数', perm: 'bi:query:sql' } },
      { path: 'bi/metrics', name: 'bi-metrics', component: () => import('@/views/business-intelligence/MetricCenter.vue'), meta: { title: '指标与接入', group: 'M3 智能问数', perm: 'bi:query:view' } },

      { path: 'product-selection', name: 'selection', component: () => import('@/views/product-selection/Index.vue'), meta: { title: '选品分析与测款', group: 'M4 商品选品', perm: 'product:view' } },
      { path: 'product-selection/research', name: 'selection-research', component: () => import('@/views/product-selection/ResearchArchive.vue'), meta: { title: '研究档案', group: 'M4 商品选品', perm: 'product:view' } },
      { path: 'product-selection/workbench', name: 'selection-workbench', component: () => import('@/views/product-selection/Workbench.vue'), meta: { title: '选品工作台', group: 'M4 商品选品', perm: 'product:view' } },
      { path: 'product-selection/competitors', name: 'selection-competitors', component: () => import('@/views/product-selection/CompetitorAnalysis.vue'), meta: { title: '竞品分析', group: 'M4 商品选品', perm: 'product:view' } },
      { path: 'product-selection/env', name: 'selection-env', component: () => import('@/views/product-selection/EnvCenter.vue'), meta: { title: '动态经营环境', group: 'M4 商品选品', perm: 'product:view' } },
      { path: 'product-selection/import', name: 'selection-import', component: () => import('@/views/product-selection/ImportCenter.vue'), meta: { title: '选品数据导入', group: 'M4 商品选品', perm: 'product:view' } },

      // ---------------------------------------------------------------- 阶段 3：成本与风险（D1–D7）
      { path: 'cost-control/credibility', name: 'cost-credibility', component: () => import('@/views/cost-control/Credibility.vue'), meta: { title: '可信度闸门与阈值', group: '成本与风险', perm: 'cost:snapshot:view' } },
      { path: 'cost-control/recalc', name: 'cost-recalc', component: () => import('@/views/cost-control/Recalc.vue'), meta: { title: '重算任务与快照', group: '成本与风险', perm: 'cost:snapshot:view' } },
      { path: 'cost-control/duty', name: 'cost-duty', component: () => import('@/views/cost-control/Duty.vue'), meta: { title: '关税规则与计税', group: '成本与风险', perm: 'cost:snapshot:view' } },
      { path: 'cost-control/quotes', name: 'cost-quotes', component: () => import('@/views/cost-control/Quotes.vue'), meta: { title: '报价偏离审核', group: '成本与风险', perm: 'cost:snapshot:view' } },
      { path: 'cost-control/scenarios', name: 'cost-scenarios', component: () => import('@/views/cost-control/Scenarios.vue'), meta: { title: '成本四情景', group: '成本与风险', perm: 'cost:snapshot:view' } },
      { path: 'cost-control/rd', name: 'cost-rd', component: () => import('@/views/cost-control/Rd.vue'), meta: { title: '研发成本摊销', group: '成本与风险', perm: 'cost:snapshot:view' } },
      { path: 'cost-control/fx', name: 'cost-fx', component: () => import('@/views/cost-control/Fx.vue'), meta: { title: '汇率中心', group: '成本与风险', perm: 'cost:snapshot:view' } },

      { path: 'sales-forecast', name: 'forecast', component: () => import('@/views/sales-forecast/Workspace.vue'), meta: { title: '销量预测', group: 'M5 销量预测', perm: 'forecast:manage' } },
      { path: 'sales-forecast/models', name: 'forecast-models', component: () => import('@/views/sales-forecast/Models.vue'), meta: { title: '模型管理', group: 'M5 销量预测', perm: 'forecast:manage' } },
      { path: 'sales-forecast/runs', name: 'forecast-runs', component: () => import('@/views/sales-forecast/Runs.vue'), meta: { title: '预测结果与评估', group: 'M5 销量预测', perm: 'forecast:manage' } },
      { path: 'sales-forecast/backtests', name: 'forecast-backtests', component: () => import('@/views/sales-forecast/Backtests.vue'), meta: { title: '回测与多模型对比', group: 'M5 销量预测', perm: 'forecast:manage' } },
      { path: 'sales-forecast/engine', name: 'forecast-engine', component: () => import('@/views/sales-forecast/Engine.vue'), meta: { title: '预测引擎', group: 'M5 销量预测', perm: 'forecast:manage' } },
      { path: 'sales-forecast/actuals', name: 'forecast-actuals', component: () => import('@/views/sales-forecast/ActualClosure.vue'), meta: { title: '预测闭环', group: 'M5 销量预测', perm: 'forecast:manage' } },

      { path: 'replenishment', name: 'replenishment', component: () => import('@/views/replenishment/Overview.vue'), meta: { title: '补货总览', group: 'M6 智能补货', perm: 'replenishment:manage' } },
      { path: 'replenishment/new', name: 'replenishment-new', component: () => import('@/views/replenishment/NewPlan.vue'), meta: { title: '发起补货', group: 'M6 智能补货', perm: 'replenishment:manage' } },
      { path: 'replenishment/plans', name: 'replenishment-plans', component: () => import('@/views/replenishment/Plans.vue'), meta: { title: '补货计划', group: 'M6 智能补货', perm: 'replenishment:manage' } },
      { path: 'replenishment/approval', name: 'replenishment-approval', component: () => import('@/views/replenishment/Approval.vue'), meta: { title: '审批中心', group: 'M6 智能补货', perm: 'replenishment:approve' } },
      { path: 'replenishment/planner', name: 'replenishment-planner', component: () => import('@/views/replenishment/Planner.vue'), meta: { title: '智能补货引擎', group: 'M6 智能补货', perm: 'replenishment:manage' } },
      { path: 'replenishment/fulfillment', name: 'replenishment-fulfillment', component: () => import('@/views/replenishment/Fulfillment.vue'), meta: { title: '采购履约', group: 'M6 智能补货', perm: 'replenishment:fulfill' } },
      { path: 'replenishment/routes', name: 'replenishment-routes', component: () => import('@/views/replenishment/RouteCompare.vue'), meta: { title: '运输路线对比', group: 'M6 智能补货', perm: 'replenishment:manage' } },

      { path: 'content-generation', name: 'content', component: () => import('@/views/content-generation/Workspace.vue'), meta: { title: '内容创作', group: 'M7 内容创作', perm: 'content:manage' } },
      { path: 'content-generation/assets', name: 'content-assets', component: () => import('@/views/content-generation/Assets.vue'), meta: { title: '素材库', group: 'M7 内容创作', perm: 'content:manage' } },
      { path: 'content-generation/workflows', name: 'content-workflows', component: () => import('@/views/content-generation/Workflows.vue'), meta: { title: 'ComfyUI 工作流', group: 'M7 内容创作', perm: 'content:manage' } },
      { path: 'content-generation/reviews', name: 'content-reviews', component: () => import('@/views/content-generation/Reviews.vue'), meta: { title: '合规与人工审核', group: 'M7 内容创作', perm: 'content:manage' } },

      { path: 'supply/suppliers', name: 'suppliers', component: () => import('@/views/supply/Suppliers.vue'), meta: { title: '供应商与产能', group: '基础数据', perm: 'replenishment:manage' } },
      { path: 'supply/warehouses', name: 'warehouses', component: () => import('@/views/supply/Warehouses.vue'), meta: { title: '仓库管理', group: '基础数据', perm: 'inventory:view' } },
      { path: 'commerce/skus', name: 'skus', component: () => import('@/views/commerce/Skus.vue'), meta: { title: 'SKU 管理', group: '基础数据', perm: 'product:view' } },
      { path: 'commerce/products', name: 'products', component: () => import('@/views/commerce/Products.vue'), meta: { title: '商品与 SKU', group: '基础数据', perm: 'product:view' } },
      { path: 'commerce/orders', name: 'orders', component: () => import('@/views/commerce/Orders.vue'), meta: { title: '订单', group: '基础数据', perm: 'order:view' } },
      { path: 'commerce/inventory', name: 'inventory', component: () => import('@/views/commerce/Inventory.vue'), meta: { title: '库存', group: '基础数据', perm: 'inventory:view' } },

      { path: 'system/tasks', name: 'tasks', component: () => import('@/views/system/Tasks.vue'), meta: { title: '任务中心', group: '系统管理', perm: 'task:view' } },
      { path: 'system/agents', name: 'agents', component: () => import('@/views/system/Agents.vue'), meta: { title: 'Agent 与 Skills', group: '系统管理' } },
      { path: 'system/storage', name: 'storage', component: () => import('@/views/system/Storage.vue'), meta: { title: '文件与对象存储', group: '系统管理' } },
      { path: 'system/agent-runs', name: 'agent-runs', component: () => import('@/views/system/AgentRuns.vue'), meta: { title: 'Agent 运行记录', group: '系统管理' } },
      { path: 'system/knowledge-bases', name: 'knowledge-bases', component: () => import('@/views/system/KnowledgeBases.vue'), meta: { title: 'RAG 知识库', group: '系统管理' } },
      { path: 'system/users', name: 'users', component: () => import('@/views/system/Users.vue'), meta: { title: '用户管理', group: '系统管理', perm: 'system:user:manage' } },
      { path: 'system/roles', name: 'roles', component: () => import('@/views/system/Roles.vue'), meta: { title: '角色权限', group: '系统管理' } },
      { path: 'system/user-roles', name: 'user-roles', component: () => import('@/views/system/UserRoles.vue'), meta: { title: '用户角色分配', group: '系统管理', perm: 'system:user:manage' } },
      { path: 'system/permissions', name: 'permissions', component: () => import('@/views/system/Permissions.vue'), meta: { title: '权限分配', group: '系统管理', perm: 'system:role:manage' } },
      { path: 'system/menus', name: 'menus', component: () => import('@/views/system/Menus.vue'), meta: { title: '菜单管理', group: '系统管理' } },
      // —— 全球商品数据中心（M8）：14 个二级页 ——
      { path: 'data-hub/overview', name: 'datahub-overview', component: () => import('@/views/data-hub/Overview.vue'), meta: { title: '数据中心总览', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/pool-outside', name: 'datahub-pool-outside', component: () => import('@/views/data-hub/PoolOutside.vue'), meta: { title: '国外数据池', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/pool-domestic', name: 'datahub-pool-domestic', component: () => import('@/views/data-hub/PoolDomestic.vue'), meta: { title: '国内数据池', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/datasets', name: 'datahub-datasets', component: () => import('@/views/data-hub/Datasets.vue'), meta: { title: '数据集与版本', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/import', name: 'datahub-import', component: () => import('@/views/data-hub/FileImport.vue'), meta: { title: '文件导入', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/connectors', name: 'datahub-connectors', component: () => import('@/views/data-hub/ApiConnectors.vue'), meta: { title: 'API 连接器', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/crawl', name: 'datahub-crawl', component: () => import('@/views/data-hub/CrawlCenter.vue'), meta: { title: '爬虫采集', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/enterprise-db', name: 'datahub-enterprise-db', component: () => import('@/views/data-hub/EnterpriseDb.vue'), meta: { title: '企业库连接', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/standards', name: 'datahub-standards', component: () => import('@/views/data-hub/Standards.vue'), meta: { title: '数据标准', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/cleaning', name: 'datahub-cleaning', component: () => import('@/views/data-hub/Cleaning.vue'), meta: { title: '数据清洗', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/products', name: 'datahub-products', component: () => import('@/views/data-hub/ProductAssets.vue'), meta: { title: '商品资产', group: '全球数据中心', perm: 'datahub:view' } },
      { path: 'data-hub/quality', name: 'datahub-quality', component: () => import('@/views/data-hub/Quality.vue'), meta: { title: '数据质量', group: '全球数据中心', perm: 'datahub:quality:view' } },
      { path: 'data-hub/lineage', name: 'datahub-lineage', component: () => import('@/views/data-hub/Lineage.vue'), meta: { title: '数据血缘', group: '全球数据中心', perm: 'datahub:lineage:view' } },
      { path: 'data-hub/permission', name: 'datahub-permission', component: () => import('@/views/data-hub/DataPermission.vue'), meta: { title: '数据权限', group: '全球数据中心', perm: 'datahub:view' } },

      { path: 'system/organizations', name: 'organizations', component: () => import('@/views/system/Organizations.vue'), meta: { title: '组织机构管理', group: '系统管理', perm: 'system:user:manage' } },
      { path: 'system/metrics', name: 'metrics', component: () => import('@/views/system/Metrics.vue'), meta: { title: '指标管理', group: '系统管理', perm: 'bi:query:view' } },
      { path: 'system/metric-data', name: 'metric-data', component: () => import('@/views/system/MetricData.vue'), meta: { title: '指标数据', group: '系统管理', perm: 'bi:query:view' } },
      { path: 'system/connectors', name: 'connectors', component: () => import('@/views/system/Connectors.vue'), meta: { title: '模拟应用系统', group: '系统管理', perm: 'system:user:manage' } },
      { path: 'system/audit', name: 'audit', component: () => import('@/views/system/Audit.vue'), meta: { title: '系统操作日志', group: '系统管理', perm: 'system:audit:view' } },
      { path: 'system/service-status', name: 'service-status', component: () => import('@/views/system/ServiceStatus.vue'), meta: { title: '服务状态', group: '系统管理' } }
    ]
  },
  { path: '/:pathMatch(.*)*', redirect: '/' }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (to.meta.public) return true
  if (!auth.loaded) await auth.bootstrap()
  if (!auth.user) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  const menuItem = findMenuItem(to.path)
  if (menuItem?.menuPermission && !auth.has(menuItem.menuPermission)) {
    return { path: '/' }
  }
  const requiredPerms = new Set([menuItem?.perm, to.meta.perm as string | undefined].filter(Boolean) as string[])
  if ([...requiredPerms].some((permission) => !auth.has(permission))) {
    return { path: '/' }
  }
  return true
})

router.afterEach((to) => {
  document.title = `${(to.meta.title as string) || 'CrossBorder AI Hub'} · CrossBorder AI Hub`
})

export default router
