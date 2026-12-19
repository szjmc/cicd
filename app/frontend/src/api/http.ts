import axios, { type AxiosInstance, type AxiosRequestConfig } from 'axios'
import { ElMessage } from 'element-plus'

export interface ApiResponse<T = any> {
  code: number
  message: string
  data: T
  request_id: string
}

const http: AxiosInstance = axios.create({
  baseURL: '/api/v1',
  // 数据库在公网隧道上（单次往返约 1 秒），接口耗时远高于内网部署。
  // 60 秒会在慢接口上被前端主动掐断，表现为「页面没数据」。
  timeout: 180000
})

let refreshing: Promise<string | null> | null = null

function getToken() {
  return localStorage.getItem('cb_access_token') || ''
}

function setTokens(access: string, refresh?: string) {
  localStorage.setItem('cb_access_token', access)
  if (refresh) localStorage.setItem('cb_refresh_token', refresh)
}

export function clearTokens() {
  localStorage.removeItem('cb_access_token')
  localStorage.removeItem('cb_refresh_token')
  localStorage.removeItem('cb_user')
}

http.interceptors.request.use((config) => {
  const token = getToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
    // 沙箱预览网关可能消费标准 Authorization，备用头携带同一个令牌。
    config.headers['X-App-Authorization'] = `Bearer ${token}`
  }
  return config
})

async function doRefresh(): Promise<string | null> {
  const rt = localStorage.getItem('cb_refresh_token')
  if (!rt) return null
  try {
    const resp = await axios.post<ApiResponse>('/api/v1/auth/refresh', { refresh_token: rt })
    const data = resp.data.data
    // 登录或退出期间，旧的刷新请求不能覆盖新会话或恢复已退出的会话。
    if (localStorage.getItem('cb_refresh_token') !== rt) return getToken() || null
    setTokens(data.access_token, data.refresh_token)
    return data.access_token
  } catch {
    return null
  }
}

http.interceptors.response.use(
  (resp) => {
    const body = resp.data as ApiResponse
    if (body && typeof body.code === 'number' && body.code !== 200) {
      ElMessage.error(body.message || '请求失败')
      return Promise.reject(new Error(body.message))
    }
    return resp
  },
  async (error) => {
    const status = error?.response?.status
    const body = error?.response?.data as ApiResponse | undefined
    const original = error.config as AxiosRequestConfig & { _retried?: boolean }
    if (status === 401 && original && !original.url?.includes('/auth/login')) {
      if (!original._retried) {
        original._retried = true
        const sent = String((original.headers as any)?.Authorization || '').replace(/^Bearer\s+/i, '')
        // 另一个请求可能已经刷新了令牌，优先使用最新令牌重试。
        let newToken = getToken() && getToken() !== sent ? getToken() : null
        if (!newToken) {
          refreshing = refreshing || doRefresh()
          newToken = await refreshing
          refreshing = null
        }
        if (newToken) {
          original.headers = original.headers || {}
          ;(original.headers as any).Authorization = `Bearer ${newToken}`
          return http(original)
        }
      }
      // 如果用户在请求期间切换了会话，旧请求不能清除新的登录状态。
      const rejectedToken = String((original.headers as any)?.Authorization || '').replace(/^Bearer\s+/i, '')
      if (rejectedToken && getToken() && rejectedToken !== getToken()) return Promise.reject(error)
      // 刷新失败或刷新后仍被拒绝，不能继续把鉴权问题显示为数据错误。
      clearTokens()
      if (location.pathname !== '/login') location.href = `/login?redirect=${encodeURIComponent(location.pathname)}`
      return Promise.reject(error)
    }
    if (status === 403) {
      ElMessage.error(body?.message || '没有权限执行该操作')
    } else if (status === 422) {
      ElMessage.error(body?.message || '参数校验失败')
    } else if (status >= 500) {
      ElMessage.error(body?.message || '服务器内部错误')
    } else {
      ElMessage.error(body?.message || error?.message || '请求失败')
    }
    return Promise.reject(error)
  }
)

export async function apiGet<T = any>(url: string, params?: Record<string, any>): Promise<T> {
  const r = await http.get<ApiResponse<T>>(url, { params })
  return r.data.data
}

export async function apiPost<T = any>(url: string, data?: any, params?: Record<string, any>, timeout?: number): Promise<T> {
  const r = await http.post<ApiResponse<T>>(url, data ?? {}, { params, ...(timeout ? { timeout } : {}) })
  return r.data.data
}

export async function apiPut<T = any>(url: string, data?: any): Promise<T> {
  const r = await http.put<ApiResponse<T>>(url, data ?? {})
  return r.data.data
}

export async function apiPatch<T = any>(url: string, data?: any, params?: Record<string, any>): Promise<T> {
  const r = await http.patch<ApiResponse<T>>(url, data ?? {}, { params })
  return r.data.data
}

export async function apiDelete<T = any>(url: string): Promise<T> {
  const r = await http.delete<ApiResponse<T>>(url)
  return r.data.data
}

export function setSession(access: string, refresh: string) {
  setTokens(access, refresh)
}

export default http
