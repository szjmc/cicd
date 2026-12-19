<template>
  <img v-if="isExternal" :src="props.url" :alt="alt" @error="imgFailed = true" />
  <img v-else-if="blobUrl" :src="blobUrl" :alt="alt" />
  <div v-else class="file-placeholder">
    <el-icon v-if="loading" class="is-loading"><Loading /></el-icon>
    <span v-else>无法加载</span>
  </div>
</template>

<script setup lang="ts">
/**
 * Files are protected by JWT + org isolation, so a plain <img src> would 401.
 * We fetch with the Authorization header and render a blob URL instead.
 *
 * Assets may live in object storage (`file_path = storage/objects/{id}/content`,
 * exposed at `/api/v1/storage/objects/{id}/content`) or in the legacy file
 * channel (`file_path = xxx.png`, exposed at `/api/v1/files/xxx.png`).
 * Pass `url` (the API's `file_url`) when available; `path` stays as the fallback.
 *
 * **外部图片**（如 Amazon 商品图）走普通 <img src>：这类图片不需要鉴权，
 * 而用 XHR 去取会触发 CORS 预检 —— Amazon 的 CDN 不返回
 * Access-Control-Allow-Origin，结果图片一律加载失败。浏览器加载 <img>
 * 本身不受 CORS 限制，所以直接给 src 就能显示。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import http from '@/api/http'

const props = defineProps<{ path?: string; url?: string; alt?: string }>()
const blobUrl = ref('')
const loading = ref(false)
const imgFailed = ref(false)

/** 是不是外部绝对地址（http/https 开头）—— 这类要走普通 <img src> */
const isExternal = computed(() => /^https?:\/\//i.test(props.url || ''))

function endpoint(): string {
  if (props.url) return props.url.replace(/^\/api\/v1/, '')
  const p = props.path || ''
  if (p.startsWith('storage/')) return `/${p}`
  return `/files/${p}`
}

async function load() {
  imgFailed.value = false
  if (isExternal.value) return   // 外部图片不需要取，交给 <img src>
  if (!props.path && !props.url) return
  loading.value = true
  try {
    const resp = await http.get(endpoint(), { responseType: 'blob' })
    if (blobUrl.value) URL.revokeObjectURL(blobUrl.value)
    blobUrl.value = URL.createObjectURL(resp.data as Blob)
  } catch {
    blobUrl.value = ''
  } finally {
    loading.value = false
  }
}

watch(() => [props.path, props.url], load, { immediate: true })
onBeforeUnmount(() => { if (blobUrl.value) URL.revokeObjectURL(blobUrl.value) })
</script>

<style scoped>
img { width: 100%; display: block; }
.file-placeholder {
  display: flex; align-items: center; justify-content: center; min-height: 120px;
  color: var(--cb-text-muted); font-size: 11.5px; background: #f5f6f8;
}
</style>
