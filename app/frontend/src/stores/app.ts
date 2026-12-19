import { defineStore } from 'pinia'
import { systemApi } from '@/api'

export const useAppStore = defineStore('app', {
  state: () => ({
    sidebarCollapsed: false,
    serviceStatus: null as any,
    agents: [] as any[]
  }),
  actions: {
    toggleSidebar() {
      this.sidebarCollapsed = !this.sidebarCollapsed
    },
    async loadStatus() {
      try {
        this.serviceStatus = await systemApi.serviceStatus()
      } catch {
        this.serviceStatus = null
      }
    },
    async loadAgents() {
      try {
        this.agents = await systemApi.agents()
      } catch {
        this.agents = []
      }
    }
  }
})
