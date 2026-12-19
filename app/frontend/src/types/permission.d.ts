import type { Directive } from 'vue'
import type { PermissionRule } from '@/directives/permission'

declare module 'vue' {
  interface GlobalDirectives {
    vPermission: Directive<HTMLElement, PermissionRule>
  }
}

export {}
