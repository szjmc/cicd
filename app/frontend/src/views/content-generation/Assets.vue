<template>
  <div class="cb-page">
    <PageHeader title="素材库" description="所有生成素材记录在数据库并校验文件真实存在。文件访问受组织隔离保护，越权访问返回 404。">
      <template #actions><el-button @click="load" :loading="loading">刷新</el-button></template>
    </PageHeader>

    <div v-if="!assets.length && !loading" class="cb-card"><EmptyState title="还没有素材" description="在内容创作工作台生成图片后显示" /></div>

    <div class="asset-grid">
      <div v-for="a in assets" :key="a.id" class="asset-card cb-card">
        <div class="asset-preview">
          <FileImage v-if="a.asset_type === 'IMAGE'" :path="a.file_path" :url="a.file_url" :alt="a.file_path" />
          <div v-else class="asset-file"><el-icon :size="26"><VideoCamera /></el-icon></div>
        </div>
        <div class="asset-meta">
          <div class="asset-line">
            <el-tag size="small">{{ a.asset_type }}</el-tag>
            <span class="cb-muted" style="font-size: 11px">{{ (a.file_size / 1024).toFixed(1) }} KB</span>
          </div>
          <div class="asset-path cb-mono">{{ a.file_path }}</div>
          <div class="asset-gen" v-if="a.generation_params">
            mode: {{ a.generation_params.mode || '—' }} · seed: {{ a.generation_params.seed ?? '—' }}
          </div>
          <div style="display: flex; gap: 6px; margin-top: 6px">
            <el-button size="small" text @click="open(a)">查看原图</el-button>
            <el-tag size="small" :type="a.is_real_file ? 'success' : 'danger'">{{ a.is_real_file ? '文件已验证' : '文件缺失' }}</el-tag>
          </div>
        </div>
      </div>
    </div>

    <el-dialog v-model="previewVisible" title="素材预览" width="640px">
      <FileImage v-if="current" :path="current.file_path" :url="current.file_url" style="border-radius: 6px" />
      <pre v-if="current" class="cb-pre" style="margin-top: 10px">{{ JSON.stringify(current.generation_params, null, 2) }}</pre>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import EmptyState from '@/components/EmptyState.vue'
import FileImage from '@/components/FileImage.vue'
import { contentApi } from '@/api'

const assets = ref<any[]>([])
const loading = ref(false)
const previewVisible = ref(false)
const current = ref<any>(null)

function open(a: any) {
  current.value = a
  previewVisible.value = true
}

async function load() {
  loading.value = true
  try {
    assets.value = await contentApi.assets()
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<style scoped>
.asset-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; }
.asset-card { overflow: hidden; }
.asset-preview { height: 150px; background: #f5f6f8; display: flex; align-items: center; justify-content: center; overflow: hidden; }
.asset-preview img { width: 100%; height: 100%; object-fit: cover; }
.asset-file { color: var(--cb-text-muted); }
.asset-meta { padding: 10px 12px; }
.asset-line { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.asset-path { font-size: 10.5px; color: var(--cb-text-muted); word-break: break-all; }
.asset-gen { font-size: 10.5px; color: var(--cb-text-secondary); margin-top: 4px; }
</style>
