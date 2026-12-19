import { defineStore } from 'pinia'
import { authApi, type LoginResult } from '@/api'

interface UserState {
  id: number
  username: string
  display_name?: string
  org_id: number
  email?: string
  roles: string[]
  permissions: string[]
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    user: null as UserState | null,
    loaded: false
  }),
  getters: {
    isLoggedIn: (s) => !!s.user,
    isAdmin: (s) => !!s.user?.permissions?.includes('system:admin'),
    displayName: (s) => s.user?.display_name || s.user?.username || ''
  },
  actions: {
    has(perm: string) {
      if (!this.user) return false
      if (this.user.permissions.includes('system:admin')) return true
      return this.user.permissions.includes(perm)
    },
    hasAny(perms: string[]) {
      if (!this.user) return false
      if (this.user.permissions.includes('system:admin')) return true
      return perms.some((p) => this.user!.permissions.includes(p))
    },
    async login(username: string, password: string, orgCode?: string) {
      const r: LoginResult = await authApi.login(username, password, orgCode)
      this.user = r.user
      this.loaded = true
      localStorage.setItem('cb_user', JSON.stringify(r.user))
    },
    async bootstrap() {
      if (this.loaded) return
      const token = localStorage.getItem('cb_access_token')
      if (!token) {
        this.loaded = true
        return
      }
      try {
        const cached = localStorage.getItem('cb_user')
        if (cached) this.user = JSON.parse(cached)
        const fresh = await authApi.me()
        this.user = fresh as any
        localStorage.setItem('cb_user', JSON.stringify(fresh))
      } catch {
        this.user = null
      } finally {
        this.loaded = true
      }
    },
    async logout() {
      try {
        await authApi.logout()
      } catch {
        /* ignore */
      }
      authApi.clear()
      this.user = null
    }
  }
})
