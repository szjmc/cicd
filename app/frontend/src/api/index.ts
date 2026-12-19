import { apiGet, apiPost, apiPut, apiPatch, apiDelete, setSession, clearTokens } from './http'

/** 表单上传（multipart）统一入口，返回解包后的 data。 */
async function fileUpload<T = any>(path: string, fd: FormData): Promise<T> {
  const { default: http } = await import('./http')
  const r = await http.post(path, fd, { headers: { 'Content-Type': 'multipart/form-data' } })
  return r.data.data as T
}


/** 带鉴权的文件下载：axios 拿 blob → 触发浏览器保存（模板/错误行这类接口需要 token，不能用裸 <a>）。 */
export async function fileDownload(path: string, fallbackName = 'download.bin'): Promise<string> {
  const { default: http } = await import('./http')
  const r = await http.get(path, { responseType: 'blob' })
  const disp = String(r.headers['content-disposition'] || '')
  const m = /filename\*=UTF-8''([^;]+)/.exec(disp)
  const name = m ? decodeURIComponent(m[1]) : fallbackName
  const url = URL.createObjectURL(r.data as Blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 4000)
  return name
}

export interface LoginResult {
  access_token: string
  refresh_token: string
  token_type: string
  user: {
    id: number
    username: string
    display_name?: string
    org_id: number
    email?: string
    roles: string[]
    permissions: string[]
  }
}

export interface PageResult<T> {
  items: T[]
  total: number
  page: number
  page_size: number
  pages: number
}

export const authApi = {
  async login(username: string, password: string, orgCode?: string): Promise<LoginResult> {
    const r = await apiPost<LoginResult>('/auth/login', { username, password, org_code: orgCode || undefined })
    setSession(r.access_token, r.refresh_token)
    return r
  },
  me: () => apiGet<LoginResult['user']>('/auth/me'),
  logout: () => apiPost('/auth/logout'),
  changePassword: (old_password: string, new_password: string) =>
    apiPost('/auth/change-password', { old_password, new_password }),
  clear: clearTokens
}

export const systemApi = {
  health: () => apiGet('/health'),
  serviceStatus: () => apiGet('/service-status'),
  users: (p: Record<string, any>) => apiGet<PageResult<any>>('/users', p),
  createUser: (b: any) => apiPost('/users', b),
  toggleUser: (id: number, is_active: boolean) => apiPatch(`/users/${id}/status`, {}, { is_active }),
  roles: () => apiGet<any[]>('/roles'),
  permissions: () => apiGet<any[]>('/permissions'),
  auditLogs: (p: Record<string, any>) => apiGet<PageResult<any>>('/audit-logs', p),
  // 系统管理写接口（用户角色分配 / 角色权限分配 / 组织维护 / 外部应用接入）
  setUserRoles: (id: number, roleCodes: string[]) =>
    apiPut(`/users/${id}/roles`, { role_codes: roleCodes }),
  setRolePermissions: (id: number, permissionCodes: string[]) =>
    apiPut(`/roles/${id}/permissions`, { permission_codes: permissionCodes }),
  createOrg: (b: { name: string; code: string }) => apiPost('/organizations', b),
  updateOrg: (id: number, b: { name?: string; is_active?: boolean }) =>
    apiPatch(`/organizations/${id}`, b),
  createConnector: (b: { name: string; connector_type: string; status?: string; config?: any }) =>
    apiPost('/connectors', b),
  updateConnector: (id: number, b: { name?: string; status?: string; config?: any }) =>
    apiPatch(`/connectors/${id}`, b),
  deleteConnector: (id: number) => apiDelete(`/connectors/${id}`),
  agents: () => apiGet<any[]>('/agents'),
  skills: () => apiGet<any[]>('/skills'),
  connectors: () => apiGet<any[]>('/connectors'),
  organizations: () => apiGet<any[]>('/organizations'),
  // 阶段六：Agent 运行时（LangGraph）
  agentGraphs: () => apiGet<any[]>('/agents/graphs'),
  agentGraph: (agentId: string) => apiGet<any>(`/agents/${agentId}/graph`),
  agentRuns: (p: Record<string, any>) => apiGet<PageResult<any>>('/agents/runs', p),
  agentRun: (id: number) => apiGet<any>(`/agents/runs/${id}`),
  runAgent: (agentId: string, body: any) => apiPost(`/agents/${agentId}/runs`, body)
}

// 阶段六：RAG 知识库（MinIO 原文 → 解析 → 切片 → Embedding → 向量库）
export const knowledgeApi = {
  stats: () => apiGet<any>('/knowledge/stats'),
  bases: () => apiGet<any[]>('/knowledge/bases'),
  createBase: (b: any) => apiPost('/knowledge/bases', b),
  documents: (p?: Record<string, any>) => apiGet<any[]>('/knowledge/documents', p),
  document: (id: number) => apiGet<any>(`/knowledge/documents/${id}`),
  ingest: (b: any) => apiPost('/knowledge/documents', b),
  remove: (id: number) => apiDelete(`/knowledge/documents/${id}`),
  search: (b: any) => apiPost<any>('/knowledge/search', b)
}

export const commerceApi = {
  products: (p: Record<string, any>) => apiGet<PageResult<any>>('/products', p),
  createProduct: (b: any) => apiPost('/products', b),
  updateProduct: (id: number, b: any) => apiPut(`/products/${id}`, b),
  deleteProduct: (id: number) => apiDelete(`/products/${id}`),
  skus: (product_id?: number) => apiGet<any[]>('/skus', product_id ? { product_id } : undefined),
  createSku: (b: any) => apiPost('/skus', b),
  orders: (p: Record<string, any>) => apiGet<PageResult<any>>('/orders', p),
  orderDetail: (id: number) => apiGet<any>(`/orders/${id}`),
  inventory: () => apiGet<any[]>('/inventory'),
  platforms: () => apiGet<any[]>('/platforms'),
  stores: () => apiGet<any[]>('/stores')
}

// 阶段七：供应链主数据（仓库 / 供应商 / 供货关系）
export const supplyApi = {
  warehouses: () => apiGet<any[]>('/warehouses'),
  createWarehouse: (b: any) => apiPost('/warehouses', b),
  suppliers: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/suppliers', p),
  createSupplier: (b: any) => apiPost('/suppliers', b),
  updateSupplier: (id: number, b: any) => apiPatch(`/suppliers/${id}`, b),
  supplierSkus: (id: number) => apiGet<any[]>(`/suppliers/${id}/skus`),
  linkSku: (id: number, b: any) => apiPost(`/suppliers/${id}/skus`, b),
  // 事实与数据面
  syncOrders: (b: any = {}) => apiPost<any>('/orders/sync', b),
  syncLogs: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/orders/sync-logs', p),
  aggregate: (b: any = {}) => apiPost<any>('/sales/aggregate', b),
  dailySales: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/sales/daily', p),
  dataQuality: (days = 30) => apiGet<any>('/sales/data-quality', { days }),
  series: (skuId: number, days = 90) => apiGet<any>(`/sales/series/${skuId}`, { days })
}

// 阶段七：对象存储（MinIO）文件管理
export const storageApi = {
  status: () => apiGet<any>('/storage/status'),
  ensureBuckets: () => apiPost<any>('/storage/buckets/ensure'),
  objects: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/storage/objects', p),
  object: (id: number) => apiGet<any>(`/storage/objects/${id}`),
  verify: (id: number) => apiGet<any>(`/storage/objects/${id}/verify`),
  remove: (id: number) => apiDelete(`/storage/objects/${id}`),
  accessLogs: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/storage/access-logs', p),
  cleanup: (minutes = 60) => apiPost<any>('/storage/cleanup', {}, { older_than_minutes: minutes }),
  upload: async (file: File, meta?: { bucket?: string; category?: string }) => {
    const fd = new FormData()
    fd.append('file', file)
    if (meta?.bucket) fd.append('bucket', meta.bucket)
    if (meta?.category) fd.append('category', meta.category)
    return fileUpload('/storage/upload', fd)
  },
  downloadUrl: (id: number) => `/api/v1/storage/objects/${id}/download`
}

export const csApi = {
  conversations: () => apiGet<any[]>('/customer-service/conversations'),
  messages: (cid: number) => apiGet<any[]>(`/customer-service/conversations/${cid}/messages`),
  ingest: (b: any) => apiPost('/customer-service/messages', b),
  send: (mid: number, final_content?: string) => apiPost(`/customer-service/messages/${mid}/send`, { final_content }),
  translate: (text: string, target_language: string) =>
    apiPost('/customer-service/translate', { text, target_language }),
  knowledge: () => apiGet<any[]>('/customer-service/knowledge'),
  addKnowledge: (b: any) => apiPost('/customer-service/knowledge', b),
  searchKnowledge: (query: string, top_k = 4) =>
    apiPost(`/customer-service/knowledge/search?query=${encodeURIComponent(query)}&top_k=${top_k}`),
  tickets: () => apiGet<any[]>('/customer-service/tickets'),
  createTicket: (b: any) => apiPost('/customer-service/tickets', b),
  approveTicket: (id: number, decision: string, comment = '') =>
    apiPost(`/customer-service/tickets/${id}/approve`, { decision, comment }),
  stats: () => apiGet<any>('/customer-service/stats'),
  recommendProducts: (b: { query?: string; budget?: number; store_code?: string; limit?: number }) =>
    apiPost<any>('/customer-service/recommend-products', b)
}

export const biApi = {
  ask: (question: string, conversation_id?: number) =>
    apiPost<any>('/bi/ask', { question, conversation_id }),
  conversations: () => apiGet<any[]>('/bi/conversations'),
  conversation: (id: number) => apiGet<any>(`/bi/conversations/${id}`),
  sqlLogs: (limit = 50) => apiGet<any[]>('/bi/sql-logs', { limit }),
  metrics: () => apiGet<any[]>('/bi/metrics'),
  metricData: (code: string, days = 30) => apiGet<any>(`/bi/metrics/${code}/data`, { days }),
  quickQuestions: () => apiGet<string[]>('/bi/quick-questions'),

  // ── 指标管理 / 数据绑定 / 模拟应用系统（智能问数 v1.1）
  createMetric: (b: any) => apiPost<any>('/bi/metrics', b),
  updateMetric: (code: string, b: any) => apiPut<any>(`/bi/metrics/${code}`, b),
  deleteMetric: (code: string) => apiDelete(`/bi/metrics/${code}`),
  metricBindings: (code: string) => apiGet<any[]>(`/bi/metrics/${code}/bindings`),
  saveMetricBinding: (code: string, b: any) => apiPut<any>(`/bi/metrics/${code}/bindings`, b),
  deleteMetricBinding: (id: number) => apiDelete(`/bi/metric-bindings/${id}`),
  metricPoints: (code: string) => apiGet<any[]>(`/bi/metrics/${code}/points`),
  addMetricPoint: (code: string, b: any) => apiPost<any>(`/bi/metrics/${code}/points`, b),
  syncMetric: (code: string) => apiPost<any>(`/bi/metrics/${code}/sync`),
  metricSyncList: () => apiGet<any[]>('/bi/metrics/sync-list'),
  trainedSqls: () => apiGet<any[]>('/bi/trained-sqls'),
  createTrainedSql: (b: any) => apiPost<any>('/bi/trained-sqls', b),
  updateTrainedSql: (id: number, b: any) => apiPut<any>(`/bi/trained-sqls/${id}`, b),
  deleteTrainedSql: (id: number) => apiDelete(`/bi/trained-sqls/${id}`),
  runTrainedSql: (question: string) => apiPost<any>('/bi/trained-sqls/run', { question }),
  simulations: () => apiGet<any[]>('/bi/simulations'),
  saveSimulation: (b: any) => apiPut<any>('/bi/simulations', b),
  deleteSimulation: (code: string) => apiDelete(`/bi/simulations/${code}`),
  testSimulation: (code: string) => apiPost<any>(`/bi/simulations/${code}/test`)
}

export const dashboardApi = {
  list: () => apiGet<any[]>('/dashboards'),
  create: (b: any) => apiPost('/dashboards', b),
  detail: (id: number) => apiGet<any>(`/dashboards/${id}`),
  saveCards: (id: number, cards: any[]) => apiPut(`/dashboards/${id}/cards`, { cards }),
  publish: (id: number) => apiPost(`/dashboards/${id}/publish`),
  run: (id: number, days = 30) => apiGet<any>(`/dashboards/${id}/run`, { days }),
  display: (id: number, days = 30) => apiGet<any>(`/dashboards/${id}/display`, { days }),
  cardTypes: () => apiGet<any[]>('/dashboards/card-types'),
  plan: (description: string) => apiPost<any>('/dashboards/plan', { description }),
  describeCard: (card_type: string, days = 30, config?: any) =>
    apiPost<any>('/dashboards/cards/describe', { card_type, days, config }),
  versions: (id: number) => apiGet<any[]>(`/dashboards/${id}/versions`),
  revertVersion: (id: number, version: number) =>
    apiPost<any>(`/dashboards/${id}/versions/${version}/revert`)
}

export const selectionApi = {
  profiles: () => apiGet<any[]>('/product-selection/profiles'),
  createProfile: (b: any) => apiPost('/product-selection/profiles', b),
  detail: (id: number) => apiGet<any>(`/product-selection/profiles/${id}`),
  updateProfileMedia: (id: number, b: any) => apiPut<any>(`/product-selection/profiles/${id}/media`, b),
  sources: (profile_id?: number) =>
    apiGet<any[]>('/product-selection/sources', profile_id ? { profile_id } : undefined),
  addSource: (id: number, b: any) => apiPost(`/product-selection/profiles/${id}/sources`, b),
  addFact: (id: number, b: any) => apiPost(`/product-selection/profiles/${id}/facts`, b),
  analyze: (id: number, weights?: any) => apiPost(`/product-selection/profiles/${id}/analyze`, { weights }),
  results: () => apiGet<any[]>('/product-selection/results'),
  review: (id: number, decision: string, comment = '') =>
    apiPost(`/product-selection/profiles/${id}/review`, { decision, comment }),
  decide: (id: number, decision: string, reason = '') =>
    apiPost(`/product-selection/profiles/${id}/decision`, { decision, reason }),
  profitCalc: (b: any) => apiPost('/product-selection/profit-calc', b),

  // ── 选品数据导入（CSV / XLSX 异步导入与去重覆盖）
  importTemplateUrl: () => '/product-selection/imports/template?format=csv',
  previewImport: (profileId: number, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return fileUpload<any>(`/product-selection/profiles/${profileId}/imports/preview`, fd)
  },
  runImport: (profileId: number, file: File, sourceType = 'INTERNAL') => {
    const fd = new FormData()
    fd.append('file', file)
    return fileUpload<any>(
      `/product-selection/profiles/${profileId}/imports?source_type=${sourceType}`, fd)
  },
  importSummary: (profileId: number) =>
    apiGet<any>(`/product-selection/profiles/${profileId}/imports/summary`),

  // ── 选品工作台 v2（需求 §3~§8）
  workspace: (runId?: number) =>
    apiGet<any>('/product-selection/workspace/overview' + (runId ? `?run_id=${runId}` : '')),
  runs: () => apiGet<any[]>('/product-selection/runs'),
  runDetail: (id: number) => apiGet<any>(`/product-selection/runs/${id}`),
  items: (params: Record<string, any> = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, String(v)) })
    const qs = q.toString()
    return apiGet<any>(`/product-selection/items${qs ? `?${qs}` : ''}`)
  },
  competitionAnalysis: (params: Record<string, any> = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, String(v)) })
    const qs = q.toString()
    return apiGet<any>(`/product-selection/competition-analysis${qs ? `?${qs}` : ''}`)
  },
  dataHubSavedSourcing: (item_ids: number[]) =>
    apiPost<any>('/product-selection/datahub-sourcing', { item_ids }),
  item: (id: number) => apiGet<any>(`/product-selection/items/${id}`),
  snapshots: (id: number) => apiGet<any>(`/product-selection/items/${id}/snapshots`),
  ingestItem: (b: any) => apiPost('/product-selection/items', b),
  addOffer: (id: number, b: any) => apiPost(`/product-selection/items/${id}/offers`, b),
  selectOffer: (id: number, offerId: number) =>
    apiPost(`/product-selection/items/${id}/offers/${offerId}/select`),
  computeProfit: (id: number, b: any) => apiPost(`/product-selection/items/${id}/profit`, b),
  addRisk: (id: number, b: any) => apiPost(`/product-selection/items/${id}/risks`, b),
  decideItem: (id: number, decision: string, reason = '') =>
    apiPost(`/product-selection/items/${id}/decision`, { decision, reason }),
  recheck: (id: number, newPrice?: number) =>
    apiPost(`/product-selection/items/${id}/recheck`, { new_price: newPrice }),
  questions: (status = 'OPEN', runId?: number) => {
    const q = new URLSearchParams({ status })
    if (runId) q.set('run_id', String(runId))
    return apiGet<any[]>(`/product-selection/questions?${q.toString()}`)
  },
  resolveQuestion: (qid: number, answer: string, waived = false) =>
    apiPost(`/product-selection/questions/${qid}/resolve`, { answer, waived })
}

export const forecastApi = {
  models: () => apiGet<any[]>('/sales-forecast/models'),
  createModel: (b: any) => apiPost('/sales-forecast/models', b),
  toggleModel: (id: number, is_enabled: boolean) =>
    apiPatch(`/sales-forecast/models/${id}`, { is_enabled }),
  skus: () => apiGet<any[]>('/sales-forecast/skus'),
  history: (skuId: number, days = 90) => apiGet<any>(`/sales-forecast/skus/${skuId}/history`, { days }),
  run: (b: any) => apiPost<any>('/sales-forecast/runs', b),
  runs: () => apiGet<any[]>('/sales-forecast/runs'),
  runDetail: (id: number) => apiGet<any>(`/sales-forecast/runs/${id}`),
  evaluations: () => apiGet<any[]>('/sales-forecast/evaluations'),

  // ── 预测闭环：实际订单采集 / 人工修正 / JSON 导出
  collectActuals: (runId: number) => apiPost<any>(`/sales-forecast/runs/${runId}/collect-actuals`),
  correctActual: (result_id: number, actual_qty: number | null, reason: string) =>
    apiPost<any>('/sales-forecast/results/correct', { result_id, actual_qty, reason }),
  exportJsonUrl: (runId: number) => `/sales-forecast/runs/${runId}/export.json`
}

export const replenishmentApi = {
  overview: () => apiGet<any>('/replenishment/overview'),
  preview: (b: any) => apiPost<any>('/replenishment/preview', b),
  submit: (b: any) => apiPost<any>('/replenishment/plans', b),
  plans: (status?: string) => apiGet<any[]>('/replenishment/plans', status ? { status } : undefined),
  planDetail: (id: number) => apiGet<any>(`/replenishment/plans/${id}`),
  approve: (id: number, approve: boolean, reason = '') =>
    apiPost(`/replenishment/plans/${id}/approve`, { approve, reason }),
  transition: (id: number, target: string, note = '', evidence_url?: string) =>
    apiPost(`/replenishment/plans/${id}/transition`, { target, note, evidence_url }),
  inspect: (id: number, b: any) => apiPost(`/replenishment/plans/${id}/inspections`, b),
  ship: (id: number, b: any) => apiPost(`/replenishment/plans/${id}/shipments`, b),
  aiNote: (id: number) => apiPost(`/replenishment/plans/${id}/ai-note`),
  purchaseOrders: () => apiGet<any[]>('/replenishment/purchase-orders'),
  shipments: () => apiGet<any[]>('/replenishment/shipments'),
  costCards: () => apiGet<any[]>('/replenishment/cost-cards'),
  createCostCard: (b: any) => apiPost('/replenishment/cost-cards', b),
  routeComparison: (b: any) => apiPost<any>('/replenishment/route-comparison', b)
}

// 阶段五：智能补货引擎（/replenishments，与 legacy /replenishment 并存）
export const replenishmentEngineApi = {
  rules: () => apiGet<any[]>('/replenishments/rules'),
  saveRule: (b: any) => apiPost<any>('/replenishments/rules', b),
  preview: (b: any) => apiPost<any>('/replenishments/preview', b),
  createTask: (b: any) => apiPost<any>('/replenishments/tasks', b),
  tasks: (params?: Record<string, any>) => apiGet<PageResult<any>>('/replenishments/tasks', params),
  taskDetail: (id: number) => apiGet<any>(`/replenishments/tasks/${id}`),
  submit: (id: number) => apiPost<any>(`/replenishments/tasks/${id}/submit`),
  decide: (id: number, approve: boolean, comment = '') =>
    apiPost<any>(`/replenishments/tasks/${id}/decide`, { approve, comment }),
  transition: (id: number, target: string, payload: any = {}) =>
    apiPost<any>(`/replenishments/tasks/${id}/transition`, { target, ...payload }),
  snapshots: (id: number) => apiGet<any[]>(`/replenishments/tasks/${id}/snapshots`),
  verify: (id: number) => apiPost<any>(`/replenishments/tasks/${id}/verify-reproducible`),
  overview: () => apiGet<any>('/replenishments/overview')
}

export const contentApi = {
  status: () => apiGet<any>('/content-generation/status'),
  salesPoints: (product_id: number) => apiPost<any>('/content-generation/sales-points', { product_id }),
  listing: (b: any) => apiPost<any>('/content-generation/listing', b),
  keywords: (product_id: number) => apiPost<any>('/content-generation/keywords', { product_id }),
  imagePrompt: (product_id: number) => apiPost<any>('/content-generation/image-prompt', { product_id }),
  image: (b: any) => apiPost<any>('/content-generation/image', b),
  video: (product_id: number) => apiPost<any>('/content-generation/video', { product_id }),
  tasks: (task_type?: string) =>
    apiGet<any[]>('/content-generation/tasks', task_type ? { task_type } : undefined),
  assets: () => apiGet<any[]>('/content-generation/assets'),
  compliance: (task_id: number) => apiPost(`/content-generation/tasks/${task_id}/compliance`),
  review: (task_id: number, decision: string, comment = '') =>
    apiPost(`/content-generation/tasks/${task_id}/review`, { decision, comment }),
  reviews: () => apiGet<any[]>('/content-generation/reviews'),
  listingMultiLanguage: (b: any) => apiPost<any>('/content-generation/listing/multi-language', b),
  translate: (b: any) => apiPost<any>('/content-generation/translate', b),
  languages: () => apiGet<any>('/content-generation/languages'),
  workflows: () => apiGet<any[]>('/content-generation/workflows'),
  createWorkflow: (b: any) => apiPost('/content-generation/workflows', b),
  updateWorkflow: (id: number, b: any) => apiPut(`/content-generation/workflows/${id}`, b),
  deleteWorkflow: (id: number) => apiDelete(`/content-generation/workflows/${id}`),
  asyncGenerate: (b: any) => apiPost('/content-generation/tasks/async', b)
}

export const taskApi = {
  list: (p: Record<string, any>) => apiGet<PageResult<any>>('/tasks', p),
  detail: (id: number) => apiGet<any>(`/tasks/${id}`),
  create: (b: any) => apiPost('/tasks', b),
  retry: (id: number) => apiPost(`/tasks/${id}/retry`),
  cancel: (id: number) => apiPost(`/tasks/${id}/cancel`)
}

export const fileApi = {
  list: () => apiGet<any[]>('/files'),
  upload: async (file: File, meta?: { bucket?: string; category?: string }) => {
    const fd = new FormData()
    fd.append('file', file)
    if (meta?.bucket) fd.append('bucket', meta.bucket)
    if (meta?.category) fd.append('category', meta.category)
    return fileUpload('/storage/upload', fd)
  }
}

/**
 * 阶段四预测引擎：多算法回测 + 自动选型 + 模型版本（产物在 MinIO）。
 * 任务默认异步执行，创建后立即返回 task_id，前端轮询任务状态。
 */
export const forecastEngineApi = {
  algorithms: () => apiGet<any>('/forecasts/algorithms'),
  skus: () => apiGet<any>('/forecasts/skus'),
  profile: (sku_id: number, history_days?: number) =>
    apiGet<any>(`/forecasts/profile/${sku_id}`, history_days ? { history_days } : undefined),
  createTask: (b: any) => apiPost<any>('/forecasts/tasks', b),
  tasks: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/forecasts/tasks', p),
  task: (id: number) => apiGet<any>(`/forecasts/tasks/${id}`),
  rerun: (id: number) => apiPost<any>(`/forecasts/tasks/${id}/rerun`),
  models: (algorithm?: string) =>
    apiGet<any[]>('/forecasts/models', algorithm ? { algorithm } : undefined),
  train: (b: any) => apiPost<any>('/forecasts/models/train', b),
  publish: (id: number) => apiPost<any>(`/forecasts/models/${id}/publish`),
  predict: (id: number, horizon_days = 7) =>
    apiPost<any>(`/forecasts/models/${id}/predict`, { horizon_days }),
  // 阶段七：回测与评估（多模型对比）
  backtests: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/forecasts/backtests', p),
  evaluations: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/forecasts/evaluations', p),
  results: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/forecasts/results', p)
}

// ── 动态经营环境分析与智能选品策略调整中心（需求 §2~§9）
export const envApi = {
  overview: () => apiGet<any>('/env-analysis/overview'),
  paramLabels: () => apiGet<any>('/env-analysis/param-labels'),
  sources: () => apiGet<any>('/env-analysis/sources'),
  createSource: (b: any) => apiPost('/env-analysis/sources', b),
  documents: () => apiGet<any>('/env-analysis/documents'),
  uploadDocument: (b: any) => apiPost('/env-analysis/documents', b),
  events: (params: Record<string, any> = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, String(v)) })
    const qs = q.toString()
    return apiGet<any>(`/env-analysis/events${qs ? `?${qs}` : ''}`)
  },
  confirmEvent: (id: number, note: string) => apiPost(`/env-analysis/events/${id}/confirm`, { note }),
  rejectEvent: (id: number, note: string) => apiPost(`/env-analysis/events/${id}/reject`, { note }),
  recalcFromEvent: (id: number) => apiPost(`/env-analysis/events/${id}/recalc`, {}),
  proposeChange: (id: number) => apiPost(`/env-analysis/events/${id}/change-request`, {}),
  supplierQuote: (b: any) => apiPost('/env-analysis/supplier-quotes', b),
  applySupplierQuote: (id: number, note: string) => apiPost(`/env-analysis/supplier-quotes/${id}/apply`, { note }),
  params: (params: Record<string, any> = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, String(v)) })
    const qs = q.toString()
    return apiGet<any>(`/env-analysis/params${qs ? `?${qs}` : ''}`)
  },
  resolveParams: (params: Record<string, any> = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, String(v)) })
    const qs = q.toString()
    return apiGet<any>(`/env-analysis/params/resolve${qs ? `?${qs}` : ''}`)
  },
  paramHistory: (key: string) => apiGet<any>(`/env-analysis/params/${key}/history`),
  changeRequests: (status?: string) =>
    apiGet<any>('/env-analysis/change-requests' + (status ? `?status=${status}` : '')),
  approveChange: (id: number, note: string) => apiPost(`/env-analysis/change-requests/${id}/approve`, { note }),
  rejectChange: (id: number, note: string) => apiPost(`/env-analysis/change-requests/${id}/reject`, { note }),
  recalcTasks: () => apiGet<any>('/env-analysis/recalc-tasks'),
  recalcTask: (id: number) => apiGet<any>(`/env-analysis/recalc-tasks/${id}`),
  runScenario: (b: any) => apiPost('/env-analysis/scenarios', b),
  scenarios: (itemId?: number) =>
    apiGet<any>('/env-analysis/scenarios' + (itemId ? `?item_id=${itemId}` : '')),
  strategies: () => apiGet<any>('/env-analysis/strategies'),
  createStrategy: (b: any) => apiPost('/env-analysis/strategies', b),
  submitStrategy: (id: number) => apiPost(`/env-analysis/strategies/${id}/submit`, {}),
  approveStrategy: (id: number, note: string) => apiPost(`/env-analysis/strategies/${id}/approve`, { note }),
  score: (params: Record<string, any> = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, String(v)) })
    const qs = q.toString()
    return apiGet<any>(`/env-analysis/strategies/score${qs ? `?${qs}` : ''}`)
  },
  profitHistory: (itemId: number) => apiGet<any>(`/env-analysis/items/${itemId}/profit-history`),
}

/** 阶段 3（D1–D7）成本与风险：全部走真实接口，不做前端假数据。 */
const qs = (params: Record<string, any> = {}) => {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') q.set(k, String(v))
  })
  const s = q.toString()
  return s ? `?${s}` : ''
}

export const costApi = {
  // D3 可信度阈值
  rules: () => apiGet<any>('/cost-control/credibility-rules'),
  saveRule: (b: any) => apiPost('/cost-control/credibility-rules', b),
  ruleHistory: (params: Record<string, any> = {}) =>
    apiGet<any>(`/cost-control/credibility-rules/history${qs(params)}`),
  evaluate: (b: any) => apiPost<any>('/cost-control/credibility/evaluate', b),
  // 统一重算引擎
  tasks: (params: Record<string, any> = {}) => apiGet<any>(`/cost-control/recalc/tasks${qs(params)}`),
  task: (id: number) => apiGet<any>(`/cost-control/recalc/tasks/${id}`),
  taskAction: (id: number, action: string) => apiPost(`/cost-control/recalc/tasks/${id}/${action}`),
  trigger: (b: any) => apiPost<any>('/cost-control/recalc/trigger', b),
  snapshots: (itemId: number, params: Record<string, any> = {}) =>
    apiGet<any>(`/cost-control/snapshots/${itemId}${qs(params)}`)
}

export const dutyApi = {
  rules: (params: Record<string, any> = {}) => apiGet<any>(`/duty/rules${qs(params)}`),
  saveRule: (b: any) => apiPost<any>('/duty/rules', b),
  approveRule: (id: number, note = '') => apiPost(`/duty/rules/${id}/approve`, { note }),
  revokeRule: (id: number, note = '') => apiPost(`/duty/rules/${id}/revoke`, { note }),
  profiles: (itemId: number) => apiGet<any>(`/duty/customs-profiles${qs({ item_id: itemId })}`),
  saveProfile: (b: any) => apiPost<any>('/duty/customs-profiles', b),
  calculate: (b: any) => apiPost<any>('/duty/calculate', b),
  simulate: (b: any) => apiPost<any>('/duty/simulate', b),
  calculations: (params: Record<string, any> = {}) => apiGet<any>(`/duty/calculations${qs(params)}`),
  matches: (b: any) => apiPost<any>('/duty/matches', b)
}

export const quoteApi = {
  quotes: (params: Record<string, any> = {}) => apiGet<any>(`/supplier-quotes/quotes${qs(params)}`),
  submit: (b: any) => apiPost<any>('/supplier-quotes/quotes', b),
  reviews: (params: Record<string, any> = {}) => apiGet<any>(`/supplier-quotes/reviews${qs(params)}`),
  decide: (id: number, b: any) => apiPost<any>(`/supplier-quotes/reviews/${id}/decide`, b),
  thresholds: () => apiGet<any>('/supplier-quotes/thresholds'),
  saveThresholds: (b: any) => apiPost<any>('/supplier-quotes/thresholds', b)
}

export const scenarioApi = {
  profiles: (params: Record<string, any> = {}) => apiGet<any>(`/scenarios/profiles${qs(params)}`),
  saveProfile: (b: any) => apiPost<any>('/scenarios/profiles', b),
  profileHistory: (params: Record<string, any> = {}) =>
    apiGet<any>(`/scenarios/profiles/history${qs(params)}`),
  simulate: (b: any) => apiPost<any>('/scenarios/simulate', b),
  simulateBatch: (b: any) => apiPost<any>('/scenarios/simulate-batch', b),
  runs: (params: Record<string, any> = {}) => apiGet<any>(`/scenarios/runs${qs(params)}`),
  run: (id: number) => apiGet<any>(`/scenarios/runs/${id}`)
}

export const rdApi = {
  costTypes: () => apiGet<any>('/rd/cost-types'),
  projects: (params: Record<string, any> = {}) => apiGet<any>(`/rd/projects${qs(params)}`),
  project: (id: number) => apiGet<any>(`/rd/projects/${id}`),
  createProject: (b: any) => apiPost<any>('/rd/projects', b),
  updateProject: (id: number, b: any) => apiPost<any>(`/rd/projects/${id}/update`, b),
  terminate: (id: number, reason: string) => apiPost<any>(`/rd/projects/${id}/terminate`, { reason }),
  costItems: (id: number) => apiGet<any>(`/rd/projects/${id}/cost-items`),
  addCostItem: (id: number, b: any) => apiPost<any>(`/rd/projects/${id}/cost-items`, b),
  voidCostItem: (id: number, reason: string) => apiPost<any>(`/rd/cost-items/${id}/void`, { reason }),
  amortize: (id: number) => apiPost<any>(`/rd/projects/${id}/amortize`, {}),
  amortization: (id: number) => apiGet<any>(`/rd/projects/${id}/amortization`),
  unitCost: (itemId: number) => apiGet<any>(`/rd/unit-cost${qs({ item_id: itemId })}`)
}

export const fxApi = {
  config: () => apiGet<any>('/fx/config'),
  saveConfig: (values: any, reason: string) => apiPost<any>('/fx/config', { values, reason }),
  rates: (params: Record<string, any> = {}) => apiGet<any>(`/fx/rates${qs(params)}`),
  latest: (base = 'USD', quote = 'CNY', maxAge = 24) =>
    apiGet<any>(`/fx/rates/latest${qs({ base, quote, max_age_hours: maxAge })}`),
  rate: (id: number) => apiGet<any>(`/fx/rates/${id}`),
  create: (b: any) => apiPost<any>('/fx/rates', b),
  import: (rows: any[]) => apiPost<any>('/fx/rates/import', { rows }),
  fetch: (b: any) => apiPost<any>('/fx/rates/fetch', b),
  review: (id: number, result: string, note = '') =>
    apiPost<any>(`/fx/rates/${id}/review`, { result, note }),
  impact: (params: Record<string, any> = {}) => apiGet<any>(`/fx/impact${qs(params)}`),
  recalc: (b: any) => apiPost<any>('/fx/recalc', b),
  alerts: (params: Record<string, any> = {}) => apiGet<any>(`/fx/alerts${qs(params)}`)
}

// 全球商品数据中心（M8）：14 个页面共用
function dq(params: Record<string, any> = {}) {
  const parts = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
  return parts.length ? `?${parts.join('&')}` : ''
}

// 去掉空字符串 / null 参数：否则 axios 会发出 region_id= 这种空值，后端 int 校验直接 422
function pick (params: Record<string, any> = {}) {
  const out: Record<string, any> = {}
  for (const [k, v] of Object.entries(params)) {
    if (v === '' || v === null || v === undefined) continue
    out[k] = v
  }
  return out
}

export const datahubApi = {
  overview: () => apiGet<any>('/datahub/overview'),
  catalog: () => apiGet<any>('/datahub/catalog'),
  pools: () => apiGet<any[]>('/datahub/pools'),
  regions: () => apiGet<any>('/datahub/regions'),
  platforms: () => apiGet<any[]>('/datahub/platforms'),
  sources: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/datahub/sources', pick(p)),
  createSource: (b: any) => apiPost<any>('/datahub/sources', b),
  createPool: (b: any) => apiPost<any>('/datahub/pools', b),
  updateDataset: (id: number, b: any) => apiPut<any>(`/datahub/datasets/${id}`, b),
  deleteDataset: (id: number) => apiDelete<any>(`/datahub/datasets/${id}`),
  updateSource: (id: number, b: any) => apiPut<any>(`/datahub/sources/${id}`, b),
  deleteSource: (id: number) => apiDelete<any>(`/datahub/sources/${id}`),
  metaFields: () => apiGet<any>('/datahub/datasets/meta-fields'),
  datasets: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/datahub/datasets', pick(p)),
  dataset: (id: number) => apiGet<any>(`/datahub/datasets/${id}`),
  createDataset: (b: any) => apiPost<any>('/datahub/datasets', b),
  imports: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/datahub/imports', pick(p)),
  importTemplateMeta: () => apiGet<any>('/datahub/imports/template/meta'),
  downloadImportTemplate: (format: 'xlsx' | 'csv' = 'xlsx') =>
    fileDownload(`/datahub/imports/template?format=${format}`,
      format === 'csv' ? '商品导入模板.csv' : '商品导入模板.xlsx'),
  importTask: (id: number) => apiGet<any>(`/datahub/imports/${id}`),
  upload: (file: File, params: Record<string, any> = {}) => {
    const fd = new FormData()
    fd.append('file', file)
    return apiPost<any>(`/datahub/imports/upload${dq(params)}`, fd, undefined)
  },
  saveMapping: (id: number, items: any[], saveTemplate = false) =>
    apiPut<any>(`/datahub/imports/${id}/mapping`, { items, save_template: saveTemplate }),
  validate: (id: number) => apiPost<any>(`/datahub/imports/${id}/validate`),
  commit: (id: number) => apiPost<any>(`/datahub/imports/${id}/commit`),
  retry: (id: number) => apiPost<any>(`/datahub/imports/${id}/retry`),
  errorsCsvUrl: (id: number) => `/api/v1/datahub/imports/${id}/errors.csv`,
  connectors: (p: Record<string, any> = {}) => apiGet<any[]>('/datahub/connectors', pick(p)),
  createConnector: (b: any) => apiPost<any>('/datahub/connectors', b),
  authorize: (id: number) => apiPost<any>(`/datahub/connectors/${id}/authorize`),
  sync: (id: number) => apiPost<any>(`/datahub/connectors/${id}/sync`),
  syncTasks: (id: number) => apiGet<any[]>(`/datahub/connectors/${id}/sync-tasks`),
  crawlTasks: () => apiGet<any[]>('/datahub/crawl-tasks'),
  // enabled：只读快照预览是否可用；run_enabled：是否允许在页面触发真实抓取。
  // reason / hint / missing_config 说明「为什么不可用」——区分部署配置缺失与组织无权限。
  amazonPreview: () => apiGet<{ enabled: boolean; run_enabled?: boolean; source?: string; items: any[];
    import_token?: string; import_asins?: string[];
    reason?: string; hint?: string; missing_config?: string[] }>('/datahub/crawl-preview/amazon'),
  runAmazonSandbox: (b: { action: string; asin?: string; keyword?: string; page?: number; max_asins?: number; with_offers?: boolean }) =>
    apiPost<any>('/datahub/crawl-preview/amazon/run', b, undefined, b.action === 'chain' ? 1530000 : 85000),
  amazonImportTargets: () => apiGet<{ targets: any[]; blocked: any[] }>('/datahub/crawl-preview/amazon/import-targets'),
  amazonObservations: (datasetId: number) => apiGet<any[]>(`/datahub/crawl-preview/amazon/observations/${datasetId}`),
  importAmazonResults: (b: { dataset_id: number; token: string; asins: string[]; rights_confirmed: boolean }) =>
    apiPost<any>('/datahub/crawl-preview/amazon/import', b),
  crawlStrategies: () => apiGet<any[]>('/datahub/crawl-strategies'),
  runBestsellers: (b: any) => apiPost<any>('/datahub/crawl-strategies/bestsellers/run', b, undefined, 180000),
  runKeywords: (b: any) => apiPost<any>('/datahub/crawl-strategies/keywords/run', b, undefined, 300000),
  observedKeywords: (seed?: string) => apiGet<any[]>(`/datahub/crawl-strategies/keywords${seed ? `?seed=${encodeURIComponent(seed)}` : ''}`),
  keywordSummary: () => apiGet<any>('/datahub/crawl-strategies/keywords/summary'),
  observedRankings: (category?: string) => apiGet<any[]>(`/datahub/crawl-strategies/rankings${category ? `?category=${encodeURIComponent(category)}` : ''}`),
  createCrawl: (b: any) => apiPost<any>('/datahub/crawl-tasks', b),
  runCrawl: (id: number) => apiPost<any>(`/datahub/crawl-tasks/${id}/run`),
  crawlRecords: (id: number) => apiGet<any[]>(`/datahub/crawl-tasks/${id}/records`),
  standards: () => apiGet<any>('/datahub/standards'),
  pipeline: () => apiGet<any>('/datahub/pipeline'),
  exceptions: (p: Record<string, any> = {}) => apiGet<any[]>('/datahub/exceptions', pick(p)),
  fixException: (id: number, patch: any) => apiPost<any>(`/datahub/exceptions/${id}/fix`, { patch }),
  products: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/datahub/products', pick(p)),
  product: (id: number) => apiGet<any>(`/datahub/products/${id}`),
  mappings: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/datahub/identity/mappings', pick(p)),
  identities: () => apiGet<any[]>('/datahub/identity/identities'),
  confirmMapping: (id: number, action: string, note = '') =>
    apiPost<any>(`/datahub/identity/mappings/${id}/confirm`, { action, note }),
  quality: (p: Record<string, any> = {}) => apiGet<any>('/datahub/quality', pick(p)),
  lineageList: (p: Record<string, any> = {}) => apiGet<PageResult<any>>('/datahub/lineage', pick(p)),
  lineage: (id: number) => apiGet<any>(`/datahub/lineage/${id}`),
  permissions: () => apiGet<any[]>('/datahub/permissions'),
  grant: (b: any) => apiPost<any>('/datahub/permissions', b),
  accessProducts: (p: Record<string, any> = {}) => apiGet<any>('/datahub/access/products', pick(p)),
  tenantIsolation: () => apiGet<any>('/datahub/access/test-tenant-isolation')
}
