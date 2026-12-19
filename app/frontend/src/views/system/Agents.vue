<template>
  <div class="cb-page">
    <PageHeader title="Agent 与 Skills" description="统一 Agent 运行框架：身份认证 → 权限校验 → 意图识别 → Agent 选择 → 任务规划 → Skill 选择 → 参数校验 → 工具执行 → 业务规则校验 → 人工审批 → 结果保存。">
      <template #actions><el-button @click="loadBoth">刷新</el-button></template>
    </PageHeader>

    <div class="agent-grid">
      <div v-for="a in agents" :key="a.agent_id" class="cb-card agent-card">
        <div class="agent-head">
          <div>
            <div class="agent-name">{{ a.agent_name }}</div>
            <div class="agent-id cb-mono">{{ a.agent_id }}</div>
          </div>
          <el-tag size="small" :type="auth.has(a.required_permission) ? 'success' : 'info'">
            {{ auth.has(a.required_permission) ? '有权使用' : '无权限' }}
          </el-tag>
        </div>
        <div class="agent-desc">{{ a.description }}</div>
        <div class="agent-skills">
          <el-tag v-for="s in a.skills" :key="s" size="small" type="info" style="margin: 0 4px 4px 0">{{ s }}</el-tag>
        </div>
        <div class="agent-perm cb-mono">required_permission: {{ a.required_permission || '—' }}</div>
      </div>
    </div>

    <section class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">已注册 Skills</h3>
        <span class="cb-muted">{{ skills.length }} 个</span></div>
      <div class="cb-card-body tight">
        <el-table :data="skills" size="small" max-height="420">
          <el-table-column prop="skill_id" label="Skill ID" width="230" />
          <el-table-column prop="skill_name" label="名称" width="180" />
          <el-table-column prop="description" label="说明" min-width="260" show-overflow-tooltip />
          <el-table-column label="所需权限" min-width="180">
            <template #default="{ row }">
              <span class="cb-mono">{{ (row.required_permissions || []).join(', ') || '—' }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import { systemApi } from '@/api'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const agents = ref<any[]>([])
const skills = ref<any[]>([])

async function loadBoth() {
  const [a, s] = await Promise.all([systemApi.agents(), systemApi.skills()])
  agents.value = a
  skills.value = s
}
onMounted(loadBoth)
</script>

<style scoped>
.agent-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
.agent-card { padding: 14px 16px; display: flex; flex-direction: column; gap: 10px; }
.agent-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
.agent-name { font-size: 14px; font-weight: 600; }
.agent-id { font-size: 10.5px; color: var(--cb-text-muted); margin-top: 2px; }
.agent-desc { font-size: 12px; color: var(--cb-text-secondary); line-height: 1.65; min-height: 40px; }
.agent-skills { display: flex; flex-wrap: wrap; }
.agent-perm { font-size: 10.5px; color: var(--cb-text-muted); border-top: 1px dashed var(--cb-border); padding-top: 8px; }
</style>
