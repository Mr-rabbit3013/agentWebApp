<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { fetchAppIdRules, type AppIdRule } from '@/api/appIds'
import { fetchTestCaseDetail, fetchTestReport, type TestReport } from '@/api/testCases'

const router = useRouter()
const loading = ref(false)
const apps = ref<AppIdRule[]>([])
const selectedAppId = ref('')
const report = ref<TestReport | null>(null)
const keyword = ref('')
const page = ref(1)
const pageSize = 8

const detailVisible = ref(false)
const detailLoading = ref(false)
const activeCaseId = ref('')
const activeScenarioId = ref('')
const caseDetail = ref<Awaited<ReturnType<typeof fetchTestCaseDetail>>['data'] | null>(null)

const appMap = computed(() => Object.fromEntries(apps.value.map((a) => [a.id, a.name])))

const filteredRows = computed(() => {
  const rows = report.value?.rows || []
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return rows
  return rows.filter((row) => {
    const hay = `${row.case_id} ${row.title} ${row.prompt} ${(row.tags || []).join(' ')}`.toLowerCase()
    return hay.includes(kw)
  })
})

const totalPages = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / pageSize)))

const pagedRows = computed(() => {
  const start = (page.value - 1) * pageSize
  return filteredRows.value.slice(start, start + pageSize)
})

const activeCaseRow = computed(() =>
  report.value?.rows.find((r) => r.case_id === activeCaseId.value) || null,
)

const activeScenario = computed(() => {
  if (!caseDetail.value) return null
  return caseDetail.value.scenarios.find((s) => s.id === activeScenarioId.value) || null
})

const caseMetaText = computed(() => {
  if (!report.value) return '共 0 个测试用例'
  return `共 ${filteredRows.value.length} 个测试用例 · ${report.value.summary.total_scenarios} 个场景`
})

function scenarioStatusLabel(status: string) {
  const map: Record<string, string> = {
    draft: '草稿',
    ready: '就绪',
    running: '执行中',
    done: '已完成',
    failed: '失败',
  }
  return map[status] || status || '—'
}

async function loadApps() {
  const { data } = await fetchAppIdRules()
  apps.value = data
  if (data.length && !selectedAppId.value) {
    selectedAppId.value = data[0].id
  }
}

async function loadReport() {
  if (!selectedAppId.value) {
    report.value = null
    return
  }
  loading.value = true
  try {
    const { data } = await fetchTestReport(selectedAppId.value)
    report.value = data
    page.value = 1
  } catch (e: unknown) {
    const msg = (e as { message?: string })?.message
    ElMessage.error(msg || '加载用例数据失败')
  } finally {
    loading.value = false
  }
}

async function openCaseDetail(caseId: string) {
  activeCaseId.value = caseId
  detailVisible.value = true
  detailLoading.value = true
  caseDetail.value = null
  activeScenarioId.value = ''
  try {
    const { data } = await fetchTestCaseDetail(caseId)
    caseDetail.value = data
    if (data.scenarios.length) {
      activeScenarioId.value = data.scenarios[0].id
    }
  } catch (e: unknown) {
    const msg = (e as { message?: string })?.message
    ElMessage.error(msg || '加载用例详情失败')
  } finally {
    detailLoading.value = false
  }
}

function goTestHall() {
  if (!selectedAppId.value) return
  router.push({ path: '/test-hall', query: { appId: selectedAppId.value } })
}

function extractScenarioSteps(scenarioJson: Record<string, unknown> | undefined): string[] {
  if (!scenarioJson) return []
  const seq = scenarioJson.play_sequence
  if (!Array.isArray(seq)) return []
  return seq.slice(0, 12).map((step, idx) => {
    if (!step || typeof step !== 'object') return `步骤 ${idx + 1}`
    const s = step as Record<string, unknown>
    const actor = s.actor ?? '?'
    const action = s.action ?? s.command ?? '—'
    const cards = Array.isArray(s.cards) && s.cards.length ? ` (${(s.cards as string[]).join(', ')})` : ''
    return `[${actor}] ${action}${cards}`
  })
}

watch(selectedAppId, () => loadReport())
watch(keyword, () => { page.value = 1 })
watch(totalPages, (tp) => {
  if (page.value > tp) page.value = tp
})

onMounted(async () => {
  await loadApps()
  await loadReport()
})
</script>

<template>
  <div v-loading="loading" class="wb-page">
    <div class="wb-stack">
      <div class="wb-page-head">
        <div>
          <h1>用例管理</h1>
          <div class="wb-page-desc">查看测试应用下的用例与场景全貌，从用例到场景逐级浏览。</div>
        </div>
        <button class="wb-primary-btn" type="button" @click="goTestHall">前往测试大厅</button>
      </div>

      <section class="wb-panel">
        <div class="wb-case-searchbar">
          <div class="wb-case-search-controls">
            <label class="wb-field">
              <span class="wb-field-label">用例搜索</span>
              <input
                v-model="keyword"
                class="wb-search"
                type="search"
                placeholder="搜索用例 ID / 标题 / 标签"
                autocomplete="off"
              >
            </label>
            <label class="wb-field">
              <span class="wb-field-label">应用筛选</span>
              <select v-model="selectedAppId" class="wb-select" aria-label="应用筛选">
                <option v-for="app in apps" :key="app.id" :value="app.id">{{ app.name }}</option>
              </select>
            </label>
          </div>
          <div class="wb-case-meta">{{ caseMetaText }}</div>
        </div>

        <div class="wb-table-wrap">
          <table class="wb-table">
            <colgroup>
              <col style="width: 18%">
              <col style="width: 12%">
              <col style="width: 28%">
              <col style="width: 10%">
              <col style="width: 10%">
              <col style="width: 12%">
              <col style="width: 10%">
            </colgroup>
            <thead>
              <tr>
                <th>测试用例</th>
                <th>应用</th>
                <th>说明</th>
                <th>场景数量</th>
                <th>状态</th>
                <th>创建时间</th>
                <th style="text-align: right">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in pagedRows" :key="row.case_id">
                <td>
                  <div class="wb-task-name" :title="row.title">{{ row.title }}</div>
                  <div class="wb-task-id">{{ row.case_id }}</div>
                </td>
                <td>{{ appMap[selectedAppId] || '—' }}</td>
                <td>
                  <div class="wb-case-preview wb-truncate" :title="row.prompt">{{ row.prompt || '—' }}</div>
                </td>
                <td>{{ row.scenario_count }}</td>
                <td>{{ row.status }}</td>
                <td>{{ row.created_at?.slice(0, 10) || '—' }}</td>
                <td>
                  <div class="wb-task-actions">
                    <button class="wb-action-link" type="button" @click="openCaseDetail(row.case_id)">
                      查看场景
                    </button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
          <div v-if="!pagedRows.length && !loading" class="wb-empty">暂无测试用例</div>
        </div>

        <div class="wb-pagination">
          <span>第 {{ page }} / {{ totalPages }} 页</span>
          <div class="pager-actions">
            <button class="wb-ghost-btn" type="button" :disabled="page <= 1" @click="page -= 1">上一页</button>
            <button class="wb-ghost-btn" type="button" :disabled="page >= totalPages" @click="page += 1">下一页</button>
          </div>
        </div>
      </section>
    </div>

    <el-dialog
      v-model="detailVisible"
      :title="activeCaseRow?.title || '用例详情'"
      width="min(1100px, 96vw)"
      destroy-on-close
      class="case-detail-dialog"
    >
      <div v-loading="detailLoading">
        <p v-if="activeCaseRow" class="case-detail-sub">
          {{ appMap[selectedAppId] }} · {{ activeCaseRow.scenario_count }} 个场景
        </p>
        <div v-if="caseDetail" class="wb-script-layout">
          <aside class="wb-script-col">
            <button
              v-for="tag in (caseDetail.tags || [])"
              :key="tag"
              type="button"
              class="wb-script-item"
              :class="{ active: false }"
            >
              {{ tag }}
              <div class="wb-script-item-sub">标签</div>
            </button>
            <div v-if="!(caseDetail.tags || []).length" class="wb-empty">暂无标签</div>
          </aside>

          <aside class="wb-script-col surface">
            <button
              v-for="sc in caseDetail.scenarios"
              :key="sc.id"
              type="button"
              class="wb-script-item"
              :class="{ active: sc.id === activeScenarioId }"
              @click="activeScenarioId = sc.id"
            >
              <div>{{ sc.title || '测试场景' }}</div>
              <div class="wb-script-item-sub">{{ scenarioStatusLabel(sc.status) }} · {{ sc.created_at?.slice(0, 10) }}</div>
            </button>
            <div v-if="!caseDetail.scenarios.length" class="wb-empty">暂无测试场景</div>
          </aside>

          <section class="wb-script-col">
            <template v-if="activeScenario">
              <div class="wb-detail-title">{{ activeScenario.title }}</div>
              <div class="wb-tag-row">
                <span class="wb-tag">{{ scenarioStatusLabel(activeScenario.status) }}</span>
                <span class="wb-tag">ID: {{ activeScenario.id }}</span>
              </div>
              <div class="wb-detail-block">
                <h3>场景摘要</h3>
                <p>{{ activeScenario.summary || '—' }}</p>
              </div>
              <div class="wb-detail-block">
                <h3>用例预期</h3>
                <p>{{ caseDetail.expected || '—' }}</p>
              </div>
              <div class="wb-detail-block">
                <h3>出牌序列预览</h3>
                <ol v-if="extractScenarioSteps(activeScenario.scenario_json).length">
                  <li v-for="(step, idx) in extractScenarioSteps(activeScenario.scenario_json)" :key="idx">
                    {{ step }}
                  </li>
                </ol>
                <p v-else>暂无出牌序列</p>
              </div>
              <div class="wb-detail-block">
                <h3>机器人步骤</h3>
                <p>{{ activeScenario.execution_steps?.length || 0 }} 条执行记录</p>
              </div>
            </template>
            <div v-else class="wb-empty">请选择具体测试场景</div>
          </section>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<style scoped>
@import '@/styles/workbench.css';

.wb-truncate {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.wb-field {
  display: block;
}

.case-detail-sub {
  margin: 0 0 12px;
  color: var(--wb-muted);
  font-weight: 700;
}

.pager-actions {
  display: flex;
  gap: 8px;
}

:deep(.case-detail-dialog .el-dialog__body) {
  padding-top: 8px;
}
</style>
