import type { Directive } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { buttonPermissionCode } from '@/router/menu'

export type PermissionRule = string | string[] | { path: string; key: string }

const originalDisplay = new WeakMap<HTMLElement, string>()

function allowed(rule: PermissionRule | undefined): boolean {
  const auth = useAuthStore()
  if (!rule) return false
  if (Array.isArray(rule)) return auth.hasAny(rule)
  if (typeof rule === 'string') return auth.has(rule)
  return auth.has(buttonPermissionCode(rule.path, rule.key))
}

function apply(el: HTMLElement, rule: PermissionRule | undefined) {
  if (!originalDisplay.has(el)) originalDisplay.set(el, el.style.display)
  if (allowed(rule)) {
    el.style.display = originalDisplay.get(el) || ''
    el.removeAttribute('aria-hidden')
  } else {
    el.style.display = 'none'
    el.setAttribute('aria-hidden', 'true')
  }
}

export const permissionDirective: Directive<HTMLElement, PermissionRule> = {
  mounted(el, binding) { apply(el, binding.value) },
  updated(el, binding) { apply(el, binding.value) },
  unmounted(el) { originalDisplay.delete(el) }
}
