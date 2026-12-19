import catalog from '../../../shared/menu_permission_catalog.json'

export interface MenuAction {
  key: string
  label: string
  apiPermission: string
}

export interface MenuItem {
  path: string
  title: string
  icon: string
  /** 旧的后端 API 权限；保存页面访问权时会一并授予。 */
  perm?: string
  /** 按页面路径生成的独立二级菜单权限。 */
  menuPermission?: string
  actions: MenuAction[]
}

export interface MenuGroup {
  name: string
  items: MenuItem[]
}

interface CatalogItem {
  path: string
  title: string
  icon: string
  apiPermission: string | null
  actions: MenuAction[]
}

interface CatalogGroup {
  name: string
  items: CatalogItem[]
}

function slug(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
}

export function menuPermissionCode(path: string): string | undefined {
  if (path === '/') return undefined
  const routeSlug = slug(path.replace(/^\/+|\/+$/g, ''))
  return routeSlug ? `menu:${routeSlug}:view` : undefined
}

export function buttonPermissionCode(path: string, key: string): string {
  const routeSlug = slug(path.replace(/^\/+|\/+$/g, ''))
  return `button:${routeSlug}:${slug(key)}`
}

export const MENU_GROUPS: MenuGroup[] = (catalog.groups as CatalogGroup[]).map((group) => ({
  name: group.name,
  items: group.items.map((item) => ({
    path: item.path,
    title: item.title,
    icon: item.icon,
    perm: item.apiPermission || undefined,
    menuPermission: menuPermissionCode(item.path),
    actions: item.actions || []
  }))
}))

export const MENU_PATHS: string[] = MENU_GROUPS.flatMap((group) => group.items.map((item) => item.path))
export const MENU_ITEM_COUNT = MENU_PATHS.length

/** 页面 → 最长匹配菜单项，子路由继承其所属的二级菜单权限。 */
export function findMenuItem(path: string): MenuItem | undefined {
  let best: MenuItem | undefined
  for (const group of MENU_GROUPS) {
    for (const item of group.items) {
      if (path === item.path) return item
      if (item.path !== '/' && path.startsWith(item.path + '/')) {
        if (!best || item.path.length > best.path.length) best = item
      }
    }
  }
  return best
}
