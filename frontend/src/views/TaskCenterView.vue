<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { fetchAppIdRules, type AppIdRule } from '@/api/appIds'
import { fetchDashboardStats } from '@/api/dashboard'
import {
  fetchTestGroupPlan,
  fetchTestGroups,
  stopTestGroup,
  type TestGroup,
  type TestGroupPlan,
} from '@/api/testGroups'
import TestGroupDetailDialog from '@/components/TestGroupDetailDialog.vue'
import StartNewTestWizard from '@/components/StartNewTestWizard.vue'

interface TaskRow extends TestGroup {
  appName: string
  progressPercent: number
  passRate: number | null
  scenarioTotal: number
}

const route = useRoute()
const loading = ref(false)
const apps = ref<AppIdRule[]>([])
const tasks = ref<TaskRow[]>([])
const planCache = ref<Record<string, TestGroupPlan>>({})
const idleRobots = ref(0)
const totalRobots = ref(0)

const statusFilter = ref('all')
const appFilter = ref('all')
const keyword = ref('')

const detailVisible = ref(false)
const detailGroup = ref<TestGroup | null>(null)
const detailAppName = ref('')
const startWizardVisible = ref(false)

let pollTimer: ReturnType<typeof setInterval> | null = null

const metrics = computed(() => {
  const total = tasks.value.length
  const finished = tasks.value.filter((t) => t.status === 'completed').length
  const running = tasks.value.filter((t) => t.status === 'running').length
  const waiting = tasks.value.filter((t) => t.status === 'forming' || t.status === 'ready').length
  const pct = (n: number) => (total ? Math.round((n / total) * 100) : 0)
  return {
    total,
    finished,
    running,
    waiting,
    idleRobots: idleRobots.value,
    totalBar: 100,
    finishedBar: pct(finished),
    runningBar: pct(running),
    waitingBar: pct(waiting),
    idleBar: totalRobots.value ? Math.round((idleRobots.value / totalRobots.value) * 100) : 0,
  }
})

const filteredTasks = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return tasks.value.filter((task) => {
    if (statusFilter.value === 'waiting') {
      if (task.status !== 'forming' && task.status !== 'ready') return false
    } else if (statusFilter.value !== 'all' && task.status !== statusFilter.value) {
      return false
    }
    if (appFilter.value !== 'all' && task.app_id !== appFilter.value) return false
    if (!kw) return true
    const hay = `${task.id} ${task.name} ${task.appName} ${task.test_case_title}`.toLowerCase()
    return hay.includes(kw)
  })
})

function statusLabel(status: string) {
  const map: Record<string, string> = {
    forming: '凑组中',
    ready: '等待中',
    running: '进行中',
    completed: '完成',
    cancelled: '已停止',
  }
  return map[status] || status
}

function statusClass(status: string) {
  if (status === 'running') return 'running'
  if (status === 'ready') return 'ready'
  if (status === 'forming') return 'forming'
  if (status === 'completed') return 'completed'
  if (status === 'cancelled') return 'cancelled'
  return 'ready'
}

function computeProgress(group: TestGroup, plan?: TestGroupPlan): number {
  if (group.status === 'completed') return 100
  if (group.status === 'forming' || group.status === 'ready') return 0
  const bound = group.bound_scenarios?.length || 0
  if (!bound) return group.status === 'running' ? 35 : 0
  if (plan?.scenarios?.length) {
    const done = plan.scenarios.filter((s) => s.is_completed).length
    const current = plan.scenarios.find((s) => s.is_current)
    let base = (done / bound) * 100
    if (current && current.full_play_sequence?.length) {
      const stepPct = (current.current_step / Math.max(current.full_play_sequence.length, 1)) * (100 / bound)
      base += stepPct
    }
    return Math.min(99, Math.round(base))
  }
  return group.status === 'running' ? 45 : 0
}

function computePassRate(plan?: TestGroupPlan): number | null {
  if (!plan?.scenarios?.length) return null
  let pass = 0
  let total = 0
  for (const sc of plan.scenarios) {
    for (const sr of sc.step_results || []) {
      if (sr.status !== 'done' && sr.status !== 'failed') continue
      total += 1
      if (sr.compare_result === 'pass' || sr.compare_result?.startsWith('auto_')) pass += 1
    }
  }
  if (!total) return null
  return Math.round((pass / total) * 100)
}

function formatRuntime(task: TaskRow) {
  const start = task.started_at || task.created_at
  if (!start) return { total: '—', range: '—' }
  const startShort = start.slice(5, 16).replace('T', ' ')
  if (task.status === 'running') {
    return { total: '运行中', range: `${startShort} → 现在` }
  }
  if (task.status === 'ready' || task.status === 'forming') {
    return { total: '等待调度', range: `${startShort} → 等待中` }
  }
  const end = task.ready_at || start
  return { total: '已结束', range: `${startShort} → ${end.slice(11, 16) || end.slice(5, 16)}` }
}

async function loadPlan(groupId: string) {
  if (planCache.value[groupId]) return planCache.value[groupId]
  try {
    const { data } = await fetchTestGroupPlan(groupId)
    planCache.value[groupId] = data
    return data
  } catch {
    return undefined
  }
}

async function loadTasks(silent = false) {
  if (!silent && !tasks.value.length) loading.value = true
  try {
    if (!apps.value.length) {
      const { data } = await fetchAppIdRules()
      apps.value = data
    }
    const appMap = Object.fromEntries(apps.value.map((a) => [a.id, a.name]))
    const groups: TestGroup[] = []
    for (const app of apps.value) {
      const { data } = await fetchTestGroups(app.id, true)
      groups.push(...data)
    }
    groups.sort((a, b) => (b.started_at || b.created_at).localeCompare(a.started_at || a.created_at))

    const rows: TaskRow[] = []
    for (const g of groups) {
      const plan = g.status === 'running' || g.status === 'completed' ? await loadPlan(g.id) : undefined
      rows.push({
        ...g,
        appName: appMap[g.app_id] || g.app_id,
        progressPercent: computeProgress(g, plan),
        passRate: g.status === 'completed' ? computePassRate(plan) : null,
        scenarioTotal: g.bound_scenarios?.length || 0,
      })
    }
    tasks.value = rows

    const { data: dash } = await fetchDashboardStats()
    totalRobots.value = dash.total_devices
    idleRobots.value = dash.offline_devices
  } catch (e: unknown) {
    const msg = (e as { message?: string })?.message
    ElMessage.error(msg || '加载任务失败')
  } finally {
    loading.value = false
  }
}

function openTaskDetail(task: TaskRow) {
  detailGroup.value = task
  detailAppName.value = task.appName
  detailVisible.value = true
}

async function onTestStarted(group: TestGroup) {
  await loadTasks(true)
  const appName = apps.value.find((a) => a.id === group.app_id)?.name || group.app_id
  const row = tasks.value.find((t) => t.id === group.id)
  if (row) {
    openTaskDetail(row)
  } else {
    detailGroup.value = group
    detailAppName.value = appName
    detailVisible.value = true
  }
}

async function tryOpenDetailFromQuery() {
  const qId = typeof route.query.testGroupId === 'string' ? route.query.testGroupId : ''
  if (!qId) return
  const task = tasks.value.find((t) => t.id === qId)
  if (task) openTaskDetail(task)
}

async function handleStop(task: TaskRow) {
  try {
    await ElMessageBox.confirm(`确定停止任务「${task.name}」？`, '停止任务', { type: 'warning' })
    await stopTestGroup(task.id, '任务中心手动停止')
    ElMessage.success('任务已停止')
    await loadTasks(true)
  } catch {
    /* cancelled */
  }
}

function startPolling() {
  pollTimer = setInterval(() => {
    if (tasks.value.some((t) => t.status === 'running' || t.status === 'ready')) {
      loadTasks(true)
    }
  }, 12000)
}

onMounted(async () => {
  await loadTasks()
  await tryOpenDetailFromQuery()
  startPolling()
})

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
})

watch([statusFilter, appFilter], () => {
  /* reactive filter */
})
</script>

<template>
  <div class="wb-page">
    <div class="wb-stack">
      <section class="wb-metrics" aria-label="任务指标">
        <article class="wb-metric">
          <div class="wb-metric-head">总任务数</div>
          <div class="wb-metric-value primary">{{ metrics.total }}</div>
          <div class="wb-bar"><span :style="{ width: `${metrics.totalBar}%` }" /></div>
        </article>
        <article class="wb-metric">
          <div class="wb-metric-head">已完成</div>
          <div class="wb-metric-value success">{{ metrics.finished }}</div>
          <div class="wb-bar"><span class="success" :style="{ width: `${metrics.finishedBar}%` }" /></div>
        </article>
        <article class="wb-metric">
          <div class="wb-metric-head">进行中</div>
          <div class="wb-metric-value primary">{{ metrics.running }}</div>
          <div class="wb-bar"><span :style="{ width: `${metrics.runningBar}%` }" /></div>
        </article>
        <article class="wb-metric">
          <div class="wb-metric-head">等待中</div>
          <div class="wb-metric-value warning">{{ metrics.waiting }}</div>
          <div class="wb-bar"><span class="warning" :style="{ width: `${metrics.waitingBar}%` }" /></div>
        </article>
        <article class="wb-metric">
          <div class="wb-metric-head">空闲机器人池</div>
          <div class="wb-metric-value idle">{{ metrics.idleRobots }}</div>
          <div class="wb-bar"><span class="idle" :style="{ width: `${metrics.idleBar}%` }" /></div>
        </article>
      </section>

      <section class="wb-panel" aria-label="任务中心">
        <div class="wb-panel-toolbar">
          <div class="wb-panel-title">任务中心</div>
          <button class="wb-primary-btn" type="button" @click="startWizardVisible = true">
            <span aria-hidden="true">▶</span>
            开始新测试
          </button>
        </div>

        <div class="wb-filter-bar">
          <div class="wb-filters">
            <select v-model="statusFilter" class="wb-select" aria-label="任务状态筛选">
              <option value="all">状态: 全部</option>
              <option value="running">进行中</option>
              <option value="waiting">等待中</option>
              <option value="completed">完成</option>
              <option value="cancelled">已停止</option>
            </select>
            <select v-model="appFilter" class="wb-select" aria-label="应用筛选">
              <option value="all">应用: 全部</option>
              <option v-for="app in apps" :key="app.id" :value="app.id">{{ app.name }}</option>
            </select>
            <input
              v-model="keyword"
              class="wb-search"
              type="search"
              placeholder="搜索任务 ID 或名称..."
            >
          </div>
        </div>

        <div v-loading="loading" class="wb-table-wrap">
          <table class="wb-table">
            <colgroup>
              <col style="width: 18%">
              <col style="width: 12%">
              <col style="width: 10%">
              <col style="width: 18%">
              <col style="width: 8%">
              <col style="width: 8%">
              <col style="width: 14%">
              <col style="width: 12%">
            </colgroup>
            <thead>
              <tr>
                <th>任务名称</th>
                <th>状态 / 进度</th>
                <th>应用</th>
                <th>绑定场景</th>
                <th>场景数</th>
                <th>通过率</th>
                <th>运行时间</th>
                <th style="text-align: right">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="task in filteredTasks" :key="task.id">
                <td>
                  <div class="wb-task-name" :title="task.name">{{ task.name || '未命名测试组' }}</div>
                  <div class="wb-task-id">{{ task.id }}</div>
                </td>
                <td>
                  <div class="wb-status-progress">
                    <span class="wb-status-pill" :class="statusClass(task.status)">
                      {{ statusLabel(task.status) }}
                    </span>
                    <div v-if="task.status === 'running'" class="wb-progress-cell">
                      <span>{{ task.progressPercent }}%</span>
                      <div class="wb-mini-bar">
                        <span :style="{ width: `${task.progressPercent}%` }" />
                      </div>
                    </div>
                  </div>
                </td>
                <td>{{ task.appName }}</td>
                <td>
                  <div class="wb-task-name">{{ task.test_case_title || '—' }}</div>
                  <div v-if="task.bound_scenarios?.length" class="wb-case-preview">
                    {{ task.bound_scenarios.slice(0, 2).map((s) => s.title).join(' / ') }}
                    <template v-if="task.bound_scenarios.length > 2"> 等 {{ task.bound_scenarios.length }} 个</template>
                  </div>
                </td>
                <td>{{ task.scenarioTotal }}</td>
                <td>
                  <span
                    v-if="task.passRate != null"
                    class="wb-pass-rate"
                    :class="{ success: task.passRate >= 80, warning: task.passRate < 80 }"
                  >
                    {{ task.passRate }}%
                  </span>
                  <span v-else>—</span>
                </td>
                <td>
                  <div>{{ formatRuntime(task).total }}</div>
                  <div class="wb-time-range">{{ formatRuntime(task).range }}</div>
                </td>
                <td>
                  <div class="wb-task-actions">
                    <button class="wb-action-link" type="button" @click="openTaskDetail(task)">详情</button>
                    <button
                      v-if="task.status === 'running' || task.status === 'ready'"
                      class="wb-action-link"
                      type="button"
                      @click="handleStop(task)"
                    >
                      停止
                    </button>
                    <button
                      v-if="task.status === 'completed' || task.status === 'cancelled'"
                      class="wb-action-link"
                      type="button"
                      @click="openTaskDetail(task)"
                    >
                      历史
                    </button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
          <div v-if="!filteredTasks.length && !loading" class="wb-empty">没有匹配的任务。</div>
        </div>
      </section>
    </div>

    <TestGroupDetailDialog
      v-model="detailVisible"
      :group="detailGroup"
      :app-name="detailAppName"
    />

    <StartNewTestWizard
      v-model="startWizardVisible"
      :apps="apps"
      @started="onTestStarted"
    />
  </div>
</template>

<style scoped>
@import '@/styles/workbench.css';
</style>
