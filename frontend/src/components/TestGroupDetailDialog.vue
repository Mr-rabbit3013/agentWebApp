<script setup lang="ts">
import { computed, ref, toRef, watch } from 'vue'
import type { TestGroup, TestGroupRunRecord } from '@/api/testGroups'
import { useTestGroupDetail } from '@/composables/useTestGroupDetail'
import TestGroupHistoryPanel from '@/components/TestGroupHistoryPanel.vue'
import {
  formatCardTypePlanLabel,
  SESSION_PHASE_LABELS,
  WORKER_STATUS_LABELS,
} from '@/utils/testGroupPlan'
import { formatCardEnum, isRedCardEnum } from '@/utils/cardDisplay'

const props = defineProps<{
  modelValue: boolean
  group: TestGroup | null
  appName?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const innerGroup = ref<TestGroup | null>(null)
const visible = toRef(props, 'modelValue')

const {
  tab,
  plan,
  planLoading,
  selectedRoundPageNo,
  runtimeLoading,
  runtimeData,
  planCases,
  planCaseScenarios,
  caseGroupResults,
  activeCaseId,
  activeScenario,
  displayScenario,
  scenarioRoundPageCount,
  bankerRole,
  bottomCards,
  isPlannedDealView,
  roleKeys,
  roleBaseHand,
  roleDeviceId,
  selectScenario,
  selectPlanCase,
  onRoundPageChange,
  loadPlan,
  openDetail,
  closeDetail,
  onTabChange,
} = useTestGroupDetail(innerGroup, visible)

const historyRecords = computed((): TestGroupRunRecord[] => {
  const p = plan.value
  const sc = activeScenario.value
  const page = selectedRoundPageNo.value
  if (!p) return []

  const archived = (p.run_records || []).filter(Boolean) as TestGroupRunRecord[]
  if (sc != null) {
    const scenarioIdx = sc.order_index
    const roundIdx = page - 1
    const matched = archived.filter((r) => {
      const si = r.scenario_index ?? -1
      const ri = r.deal_round_index ?? 0
      return si === scenarioIdx && ri === roundIdx
    })
    if (matched.length) return matched
  }

  const ds = displayScenario.value
  if (ds?.step_results?.length || ds?.setup_events?.length) {
    return [{
      scenario_index: sc?.order_index,
      deal_round_index: page - 1,
      deal_round_no: page,
      status: ds.is_current ? 'running' : (sc?.is_completed ? 'completed' : 'running'),
      step_results: ds.step_results,
      setup_events: ds.setup_events,
    }]
  }

  if (archived.length) return archived
  return []
})

const dialogTitle = computed(() => innerGroup.value?.name || '测试组详情')

const statusLabel = computed(() => {
  const map: Record<string, string> = {
    forming: '凑组中',
    ready: '等待中',
    running: '进行中',
    completed: '完成',
    cancelled: '已停止',
  }
  return map[innerGroup.value?.status || ''] || innerGroup.value?.status || '—'
})

const metaGrid = computed(() => {
  const g = innerGroup.value
  const p = plan.value
  const caseTitles = [...new Set((g?.bound_scenarios || []).map((s) => s.test_case_title).filter(Boolean))]
  return {
    id: g?.id || '—',
    status: statusLabel.value,
    appName: props.appName || '—',
    env: g?.settings?.room_name || g?.settings?.game_device_id || '—',
    caseGroupCount: planCases.value.length || caseTitles.length,
    caseGroupName: caseTitles[0] || g?.test_case_title || '—',
    scenarioTotal: g?.bound_scenarios?.length || p?.scenarios?.length || 0,
    scriptTotal: p?.scenarios?.reduce((n, sc) => n + (sc.full_play_sequence?.length || 0), 0) || 0,
    createdAt: (g?.created_at || '—').slice(0, 16).replace('T', ' '),
    updatedAt: (g?.started_at || g?.ready_at || g?.created_at || '—').slice(0, 16).replace('T', ' '),
  }
})

function sessionPhaseLabel(phase: string) {
  return SESSION_PHASE_LABELS[phase] || phase || '—'
}

function workerStatusLabel(status: string) {
  return WORKER_STATUS_LABELS[status] || status || '—'
}

function closeDialog() {
  emit('update:modelValue', false)
  closeDetail()
}

watch(
  () => props.modelValue,
  (open) => {
    if (open && props.group) {
      innerGroup.value = { ...props.group }
      openDetail(props.group)
    }
    if (!open) closeDetail()
  },
)

watch(
  () => props.group,
  (g) => {
    if (g && props.modelValue) innerGroup.value = { ...g }
  },
)
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    width="min(1280px, 96vw)"
    :close-on-click-modal="false"
    destroy-on-close
    class="task-detail-dialog"
    @update:model-value="emit('update:modelValue', $event)"
    @close="closeDialog"
  >
    <template #header>
      <h2 class="task-detail-title">{{ dialogTitle }}</h2>
    </template>

    <div v-if="innerGroup" class="task-detail-body">
      <div class="task-detail-meta-grid">
        <div class="task-detail-meta-item"><span>任务编号</span><strong>{{ metaGrid.id }}</strong></div>
        <div class="task-detail-meta-item"><span>任务状态</span><strong>{{ metaGrid.status }}</strong></div>
        <div class="task-detail-meta-item"><span>游戏名称</span><strong>{{ metaGrid.appName }}</strong></div>
        <div class="task-detail-meta-item"><span>环境</span><strong>{{ metaGrid.env }}</strong></div>
        <div class="task-detail-meta-item"><span>用例组数量</span><strong>{{ metaGrid.caseGroupCount }}</strong></div>
        <div class="task-detail-meta-item"><span>用例组名称</span><strong>{{ metaGrid.caseGroupName }}</strong></div>
        <div class="task-detail-meta-item"><span>测试场景总数</span><strong>{{ metaGrid.scenarioTotal }}</strong></div>
        <div class="task-detail-meta-item"><span>出牌步骤总数</span><strong>{{ metaGrid.scriptTotal }}</strong></div>
        <div class="task-detail-meta-item"><span>创建时间</span><strong>{{ metaGrid.createdAt }}</strong></div>
        <div class="task-detail-meta-item"><span>更新时间</span><strong>{{ metaGrid.updatedAt }}</strong></div>
      </div>

      <section class="task-detail-section">
        <h3 class="task-detail-section-title">用例组结果</h3>
        <div class="task-detail-table-wrap">
          <table class="task-detail-table">
            <thead>
              <tr>
                <th>用例组</th>
                <th>测试场景数</th>
                <th>通过</th>
                <th>失败</th>
                <th>通过率</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in caseGroupResults" :key="row.caseId">
                <td>{{ row.title }}</td>
                <td>{{ row.scenarioCount }}</td>
                <td class="pass-cell">{{ row.passed }}</td>
                <td class="fail-cell">{{ row.failed }}</td>
                <td>{{ row.passRate != null ? `${row.passRate}%` : '—' }}</td>
              </tr>
              <tr v-if="!caseGroupResults.length">
                <td colspan="5" class="empty-cell">暂无绑定场景</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <el-tabs v-model="tab" class="task-detail-tabs" @tab-change="onTabChange">
        <el-tab-pane label="测试计划" name="plan">
          <div v-loading="planLoading && !plan" class="test-group-plan-body">
            <template v-if="plan?.scenarios.length">
              <div class="test-group-plan-layout">
                <aside class="test-group-plan-cases">
                  <h4 class="test-group-plan-aside-title">测试用例</h4>
                  <ul class="test-group-plan-case-list">
                    <li
                      v-for="tc in planCases"
                      :key="tc.id"
                      class="test-group-plan-case-item"
                      :class="{ active: activeCaseId === tc.id }"
                      @click="selectPlanCase(tc.id)"
                    >
                      <span class="test-group-plan-case-name">{{ tc.title }}</span>
                      <span class="test-group-plan-case-meta">{{ tc.count }} 场景</span>
                    </li>
                  </ul>
                </aside>

                <aside class="test-group-plan-scenarios">
                  <h4 class="test-group-plan-aside-title">测试场景</h4>
                  <ul class="test-group-plan-scenario-list">
                    <li
                      v-for="sc in planCaseScenarios"
                      :key="sc.test_scenario_id"
                      class="test-group-plan-scenario-item"
                      :class="{
                        active: activeScenario?.test_scenario_id === sc.test_scenario_id,
                        current: sc.is_current,
                        completed: sc.is_completed,
                      }"
                      @click="selectScenario(sc.test_scenario_id)"
                    >
                      <div class="test-group-plan-scenario-head">
                        <span class="test-group-plan-scenario-idx">{{ sc.order_index + 1 }}</span>
                        <strong>{{ sc.title }}</strong>
                        <span v-if="sc.is_current" class="test-group-plan-tag current">进行中</span>
                        <span v-else-if="sc.is_completed" class="test-group-plan-tag done">已完成</span>
                      </div>
                      <p v-if="sc.summary" class="test-group-plan-scenario-summary">{{ sc.summary }}</p>
                    </li>
                  </ul>
                </aside>

                <div v-if="displayScenario" class="test-group-plan-main">
                  <div v-if="scenarioRoundPageCount > 1" class="test-group-scenario-round-bar">
                    <span class="test-group-plan-page-label">本场景组牌轮次</span>
                    <el-pagination
                      :current-page="selectedRoundPageNo"
                      :page-size="1"
                      :total="scenarioRoundPageCount"
                      layout="prev, pager, next"
                      small
                      @current-change="onRoundPageChange"
                    />
                  </div>

                  <section class="test-group-plan-card-type test-group-plan-card-type--compact">
                    <h4 class="test-group-plan-section-title">测试牌型</h4>
                    <dl class="test-group-plan-card-dl">
                      <dt>牌型</dt>
                      <dd>{{ formatCardTypePlanLabel(activeScenario?.card_type_plan?.type || '') }}</dd>
                    </dl>
                  </section>

                  <section v-if="roleKeys.length" class="test-group-deal-bar">
                    <div class="test-group-deal-bar-head">
                      <h4 class="test-group-plan-section-title">
                        {{ isPlannedDealView ? '场景规划牌' : '本局发牌' }}
                      </h4>
                      <span v-if="bankerRole" class="test-group-deal-banker">
                        地主：<strong>机器人 {{ bankerRole }}</strong>
                      </span>
                    </div>
                    <div v-if="bottomCards.length && !isPlannedDealView" class="test-group-bottom-row">
                      <span class="test-group-bottom-label">底牌</span>
                      <div class="mock-robot-hand-chips">
                        <span
                          v-for="(card, idx) in bottomCards"
                          :key="`bottom-${card}-${idx}`"
                          class="mock-robot-hand-chip card-chip card-chip--bottom"
                          :class="isRedCardEnum(card) ? 'card-chip--red' : 'card-chip--black'"
                        >
                          {{ formatCardEnum(card) }}
                        </span>
                      </div>
                    </div>
                    <div class="test-group-deal-hands-row">
                      <div
                        v-for="role in roleKeys"
                        :key="role"
                        class="mock-robot-hand-panel test-group-role-panel"
                        :class="{ 'is-landlord': role === bankerRole }"
                      >
                        <div class="test-group-deal-role">
                          机器人 {{ role }}
                          <code class="test-group-device-id">{{ roleDeviceId(role) }}</code>
                        </div>
                        <div class="mock-robot-hand-chips">
                          <span
                            v-for="(card, idx) in roleBaseHand(role)"
                            :key="`${role}-${card}-${idx}`"
                            class="mock-robot-hand-chip card-chip"
                            :class="[
                              isRedCardEnum(card) ? 'card-chip--red' : 'card-chip--black',
                              { 'card-chip--planned': isPlannedDealView },
                            ]"
                          >
                            {{ formatCardEnum(card) }}
                          </span>
                        </div>
                      </div>
                    </div>
                  </section>

                  <TestGroupHistoryPanel
                    :plan="plan"
                    :group="innerGroup"
                    :records="historyRecords"
                  />
                </div>
              </div>
            </template>
            <p v-else-if="!planLoading" class="resource-empty">尚未绑定测试场景</p>
          </div>
        </el-tab-pane>

        <el-tab-pane v-if="innerGroup.status === 'running'" label="运行状态" name="runtime">
          <div v-loading="runtimeLoading && !runtimeData" class="test-group-runtime-body">
            <table v-if="runtimeData" class="test-group-runtime-table">
              <thead>
                <tr>
                  <th>角色</th>
                  <th>机器人</th>
                  <th>Worker</th>
                  <th>会话阶段</th>
                  <th>进度</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="m in runtimeData.members" :key="m.role_id">
                  <td><code>{{ m.role_id }}</code></td>
                  <td>{{ m.device_name || m.device_id }}</td>
                  <td>{{ workerStatusLabel(m.worker_status) }}</td>
                  <td>{{ sessionPhaseLabel(m.session_phase) }}</td>
                  <td>{{ m.total_steps > 0 ? `${m.current_step}/${m.total_steps}` : '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <template #footer>
      <button class="wb-ghost-btn" type="button" @click="closeDialog">关闭</button>
      <button v-if="tab === 'plan'" class="wb-action-link" type="button" @click="loadPlan()">刷新计划</button>
    </template>
  </el-dialog>
</template>

<style scoped>
@import '@/styles/workbench.css';
@import '@/styles/test-group-detail.css';

.task-detail-title {
  margin: 0;
  font-size: 22px;
  font-weight: 900;
  color: #071d49;
}

.task-detail-body { display: grid; gap: 16px; }

.task-detail-meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  border: 1px solid #cbd3e1;
  border-radius: 4px;
  overflow: hidden;
}

.task-detail-meta-item {
  display: grid;
  grid-template-columns: 120px 1fr;
  gap: 12px;
  padding: 12px 14px;
  border-bottom: 1px solid #e7ecf4;
  background: #fff;
}

.task-detail-meta-item:nth-child(odd) { border-right: 1px solid #e7ecf4; }
.task-detail-meta-item span { color: #4b5568; font-weight: 700; }
.task-detail-meta-item strong { color: #071d49; font-weight: 900; word-break: break-all; }

.task-detail-section-title {
  margin: 0 0 10px;
  font-size: 16px;
  font-weight: 900;
  color: #071d49;
}

.task-detail-table { width: 100%; border-collapse: collapse; }
.task-detail-table th,
.task-detail-table td { padding: 12px; border-bottom: 1px solid #e7ecf4; text-align: left; }
.task-detail-table th { background: #f3f6fb; color: #4b5568; font-weight: 900; }
.pass-cell { color: #137333; font-weight: 900; }
.fail-cell { color: #d92d20; font-weight: 900; }
.empty-cell { text-align: center; color: #7a8494; }

:deep(.task-detail-dialog .el-dialog__body) {
  padding-top: 8px;
  max-height: calc(100vh - 160px);
  overflow: auto;
}
</style>
