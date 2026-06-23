<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { fetchAppIdRules, type AppIdRule } from '@/api/appIds'
import {
  fetchTestGroups,
  fetchTestGroupPlan,
  type TestGroup,
  type TestGroupPlan,
  type TestGroupRunRecord,
  type TestGroupRoleDevice,
  type TestGroupStepResult,
} from '@/api/testGroups'
import { formatAutomationBtn, formatAutomationCards } from '@/constants/automationEnums'

const router = useRouter()

const ROBOT_COLORS: Record<string, string> = {
  '0': '#6366f1',
  '1': '#0ea5e9',
  '2': '#10b981',
  robot: '#f59e0b',
}

interface RobotProfile {
  key: string
  label: string
  deviceId: string
  deviceName: string
  color: string
}

interface HistoryEvent {
  id: string
  step: number
  actorKey: string
  robot: RobotProfile
  actionLabel: string
  cards: string[]
  cardType: string
  source: string
  purpose: string
  status: string
  compareResult: string
  beforeUrl: string
  afterUrl: string
}

const apps = ref<AppIdRule[]>([])
const selectedAppId = ref('')
const loading = ref(false)
const historyGroups = ref<TestGroup[]>([])
const selectedGroupId = ref('')
const selectedPlan = ref<TestGroupPlan | null>(null)
const expandedRecordKeys = ref<Set<string>>(new Set())
const recordViewMode = ref<'events' | 'robots'>('robots')
const selectedEventId = ref('')

const selectedGroup = computed(() =>
  historyGroups.value.find((g) => g.id === selectedGroupId.value) || null,
)

const runRecords = computed(() => {
  const records = selectedPlan.value?.run_records
  if (!Array.isArray(records)) return []
  return records as TestGroupRunRecord[]
})

const robotProfiles = computed(() => buildRobotProfiles(selectedPlan.value, selectedGroup.value))

function testGroupStatusLabel(status: string) {
  const map: Record<string, string> = {
    forming: '凑组中',
    ready: '已满桌',
    running: '测试中',
    completed: '已完成',
    cancelled: '已取消',
  }
  return map[status] || status
}

function recordStatusLabel(status?: string): string {
  if (status === 'completed') return '已完成'
  if (status === 'failed') return '失败'
  if (status === 'cancelled') return '已取消'
  return status || '—'
}

function runRecordKey(record: TestGroupRunRecord, index: number): string {
  return `${record.scenario_index ?? index}-${record.deal_round_index ?? index}`
}

function syncExpandedRecords(expandAll = true) {
  if (!expandAll) {
    expandedRecordKeys.value = new Set()
    return
  }
  expandedRecordKeys.value = new Set(
    runRecords.value.map((record, idx) => runRecordKey(record, idx)),
  )
}

function isRecordExpanded(record: TestGroupRunRecord, index: number): boolean {
  return expandedRecordKeys.value.has(runRecordKey(record, index))
}

function recordTitle(record: TestGroupRunRecord, index: number): string {
  return `场景 #${(record.scenario_index ?? 0) + 1} · 第 ${record.deal_round_no || (record.deal_round_index ?? 0) + 1} 轮`
}

function sourceLabel(source: string): string {
  if (source === 'robot_script') return '机器人脚本'
  if (source === 'play_sequence') return '出牌序列'
  return source || '—'
}

function statusTagLabel(status: string): string {
  if (status === 'done') return '已执行'
  if (status === 'failed') return '失败'
  if (status === 'current') return '执行中'
  return status || '—'
}

function resolveSnapshotImageUrl(url: string): string {
  const raw = (url || '').trim()
  if (!raw) return ''
  if (/^https?:\/\//i.test(raw) || raw.startsWith('data:')) return raw
  if (raw.startsWith('/')) return `${window.location.origin}${raw}`
  return raw
}

function buildRobotProfiles(
  plan: TestGroupPlan | null,
  group: TestGroup | null,
): RobotProfile[] {
  const roleDevices = plan?.role_devices || {}
  const keys = new Set<string>()
  Object.keys(roleDevices).forEach((k) => keys.add(k))
  for (const m of group?.members || []) keys.add(String(m.role_id))

  return Array.from(keys)
    .sort((a, b) => Number(a) - Number(b))
    .map((key) => {
      const rd = roleDevices[key] as TestGroupRoleDevice | undefined
      const member = group?.members?.find((m) => String(m.role_id) === key)
      return {
        key,
        label: `机器人 ${key}`,
        deviceId: rd?.device_id || member?.device_id || '',
        deviceName: rd?.device_name || member?.device_name || '',
        color: ROBOT_COLORS[key] || '#64748b',
      }
    })
}

function fallbackRobot(actorKey: string, robots: RobotProfile[]): RobotProfile {
  const found = robots.find((r) => r.key === actorKey)
  if (found) return found
  return {
    key: actorKey,
    label: actorKey === 'robot' ? '被测机器人' : `机器人 ${actorKey}`,
    deviceId: '',
    deviceName: '',
    color: ROBOT_COLORS[actorKey] || '#64748b',
  }
}

function resolveActorKey(step: TestGroupStepResult, robots: RobotProfile[]): string {
  const deviceId = String(step.device_id || '').trim()
  if (deviceId) {
    const byDevice = robots.find((r) => r.deviceId === deviceId)
    if (byDevice) return byDevice.key
  }
  const actor = String(step.actor || '').trim()
  if (/^\d+$/.test(actor)) return actor
  if (actor === 'robot' && robots.length) {
    const scripted = robots.find((r) => String(step.source) === 'robot_script' && r.key === '0')
    return scripted?.key || robots[0].key
  }
  return actor || 'unknown'
}

function shouldShowStep(step: TestGroupStepResult): boolean {
  return step.status === 'done'
    || step.status === 'failed'
    || !!(step.before_screenshot_url || step.after_screenshot_url)
}

function buildRecordEvents(
  record: TestGroupRunRecord,
  recordIndex: number,
  robots: RobotProfile[],
): HistoryEvent[] {
  const steps = (record.step_results || [])
    .filter(shouldShowStep)
    .sort((a, b) => a.step - b.step)

  return steps.map((step) => {
    const actorKey = resolveActorKey(step, robots)
    const robot = fallbackRobot(actorKey, robots)
    return {
      id: `${recordIndex}-${step.step}-${actorKey}`,
      step: step.step,
      actorKey,
      robot: step.device_id && !robot.deviceId
        ? { ...robot, deviceId: step.device_id }
        : robot,
      actionLabel: formatAutomationBtn(step.action || step.command),
      cards: Array.isArray(step.cards) ? step.cards.map(String) : [],
      cardType: step.card_type || '',
      source: step.source || '',
      purpose: step.purpose || '',
      status: step.status,
      compareResult: step.compare_result || '',
      beforeUrl: step.before_screenshot_url || '',
      afterUrl: step.after_screenshot_url || '',
    }
  })
}

function eventsForRecord(record: TestGroupRunRecord, recordIndex: number): HistoryEvent[] {
  return buildRecordEvents(record, recordIndex, robotProfiles.value)
}

function eventsForRobot(record: TestGroupRunRecord, recordIndex: number, robotKey: string): HistoryEvent[] {
  return eventsForRecord(record, recordIndex).filter((ev) => ev.actorKey === robotKey)
}

function robotsForRecord(record: TestGroupRunRecord, recordIndex: number): RobotProfile[] {
  if (robotProfiles.value.length) return robotProfiles.value
  const keys = new Set(eventsForRecord(record, recordIndex).map((ev) => ev.actorKey))
  return Array.from(keys)
    .sort((a, b) => Number(a) - Number(b))
    .map((key) => fallbackRobot(key, robotProfiles.value))
}

async function loadApps() {
  try {
    const { data } = await fetchAppIdRules()
    apps.value = data
    if (data.length > 0 && !selectedAppId.value) {
      selectedAppId.value = data[0].id
    }
  } catch {
    ElMessage.warning('加载应用列表失败')
  }
}

async function loadHistory(silent = false) {
  if (!selectedAppId.value) {
    historyGroups.value = []
    selectedGroupId.value = ''
    selectedPlan.value = null
    return
  }
  if (!silent) loading.value = true
  try {
    const { data } = await fetchTestGroups(selectedAppId.value, true)
    historyGroups.value = (data || [])
      .filter((g) => ['completed', 'cancelled'].includes(g.status))
      .sort((a, b) => String(b.started_at || b.created_at).localeCompare(String(a.started_at || a.created_at)))
    if (selectedGroupId.value && !historyGroups.value.some((g) => g.id === selectedGroupId.value)) {
      selectedGroupId.value = ''
      selectedPlan.value = null
    }
  } catch {
    if (!silent) {
      historyGroups.value = []
      ElMessage.warning('加载测试历史失败')
    }
  } finally {
    if (!silent) loading.value = false
  }
}

async function selectGroup(group: TestGroup) {
  selectedGroupId.value = group.id
  selectedEventId.value = ''
  loading.value = true
  try {
    const { data } = await fetchTestGroupPlan(group.id)
    selectedPlan.value = data
    syncExpandedRecords(true)
  } catch (e: any) {
    selectedPlan.value = null
    expandedRecordKeys.value = new Set()
    ElMessage.error(e?.response?.data?.detail || '加载测试记录失败')
  } finally {
    loading.value = false
  }
}

function toggleRecord(record: TestGroupRunRecord, index: number) {
  const key = runRecordKey(record, index)
  const next = new Set(expandedRecordKeys.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expandedRecordKeys.value = next
  selectedEventId.value = ''
}

function selectEvent(eventId: string) {
  selectedEventId.value = selectedEventId.value === eventId ? '' : eventId
}

function openInTestHall() {
  const group = selectedGroup.value
  if (!group) return
  router.push({
    path: '/test-hall',
    query: { testGroupId: group.id, appId: selectedAppId.value },
  })
}

onMounted(async () => {
  await loadApps()
  await loadHistory()
})

watch(selectedAppId, async () => {
  selectedGroupId.value = ''
  selectedPlan.value = null
  expandedRecordKeys.value = new Set()
  selectedEventId.value = ''
  await loadHistory()
})

watch(recordViewMode, (mode) => {
  if (mode === 'robots') syncExpandedRecords(true)
})
</script>

<template>
  <div class="test-history-page">
    <header class="test-history-header">
      <div class="test-history-header-main">
        <h2 class="test-history-title">测试历史</h2>
        <p class="test-history-subtitle">按事件线与机器人维度查看已结束测试组的出牌记录</p>
      </div>
      <div class="test-history-header-actions">
        <label class="test-history-app-label">测试应用</label>
        <el-select
          v-model="selectedAppId"
          placeholder="选择应用"
          class="test-history-app-select"
          filterable
        >
          <el-option
            v-for="app in apps"
            :key="app.id"
            :label="app.app_id"
            :value="app.id"
          />
        </el-select>
        <el-button
          :icon="Refresh"
          :disabled="!selectedAppId || loading"
          @click="loadHistory()"
        >
          刷新
        </el-button>
      </div>
    </header>

    <div v-loading="loading" class="test-history-body">
      <p v-if="!selectedAppId" class="test-history-empty">请先选择测试应用</p>
      <template v-else>
        <aside class="test-history-list-panel">
          <div class="test-history-list-head">已结束测试组</div>
          <ul v-if="historyGroups.length" class="test-history-groups">
            <li
              v-for="group in historyGroups"
              :key="group.id"
              :class="['test-history-group-item', { active: selectedGroupId === group.id }]"
              @click="selectGroup(group)"
            >
              <span class="test-history-group-name">{{ group.name }}</span>
              <span class="test-history-group-meta">
                <span :class="['test-history-status', group.status]">{{ testGroupStatusLabel(group.status) }}</span>
                <span v-if="group.started_at" class="test-history-time">{{ group.started_at.slice(0, 16) }}</span>
              </span>
              <span v-if="group.bound_scenarios?.length" class="test-history-scenes">
                {{ group.bound_scenarios.length }} 场景
              </span>
            </li>
          </ul>
          <p v-else class="test-history-empty">暂无已结束的测试组</p>
        </aside>

        <section class="test-history-detail-panel">
          <template v-if="selectedGroup && selectedPlan">
            <div class="test-history-detail-head">
              <div>
                <h3 class="test-history-detail-title">{{ selectedGroup.name }}</h3>
                <p class="test-history-detail-meta">
                  {{ testGroupStatusLabel(selectedGroup.status) }}
                  <span v-if="selectedGroup.started_at"> · {{ selectedGroup.started_at.slice(0, 16) }}</span>
                </p>
                <div v-if="robotProfiles.length" class="test-history-robot-legend">
                  <span
                    v-for="robot in robotProfiles"
                    :key="robot.key"
                    class="test-history-robot-chip"
                    :style="{ borderColor: robot.color, color: robot.color }"
                  >
                    {{ robot.label }}
                    <template v-if="robot.deviceName || robot.deviceId">
                      · {{ robot.deviceName || robot.deviceId }}
                    </template>
                  </span>
                </div>
              </div>
              <el-button type="primary" plain size="small" @click="openInTestHall">
                在测试大厅查看详情
              </el-button>
            </div>

            <p v-if="runRecords.length" class="test-history-detail-hint">
              共 {{ runRecords.length }} 条轮次记录 · 默认「机器人维度」全展开，可切换「事件线」按全局顺序查看
            </p>

            <ul v-if="runRecords.length" class="test-history-records">
              <li
                v-for="(record, idx) in runRecords"
                :key="runRecordKey(record, idx)"
                class="test-history-record"
              >
                <button
                  type="button"
                  class="test-history-record-head"
                  @click="toggleRecord(record, idx)"
                >
                  <span>{{ recordTitle(record, idx) }}</span>
                  <span class="test-history-record-status">{{ recordStatusLabel(record.status) }}</span>
                </button>

                <div
                  v-if="isRecordExpanded(record, idx)"
                  class="test-history-record-body"
                >
                  <div class="test-history-view-tabs">
                    <button
                      type="button"
                      :class="['test-history-view-tab', { active: recordViewMode === 'events' }]"
                      @click="recordViewMode = 'events'"
                    >
                      事件线
                    </button>
                    <button
                      type="button"
                      :class="['test-history-view-tab', { active: recordViewMode === 'robots' }]"
                      @click="recordViewMode = 'robots'"
                    >
                      机器人维度
                    </button>
                  </div>

                  <template v-if="eventsForRecord(record, idx).length">
                    <!-- 事件线：全局时间序，突出机器人身份 -->
                    <div v-if="recordViewMode === 'events'" class="history-event-layout">
                      <ol class="history-event-timeline">
                        <li
                          v-for="ev in eventsForRecord(record, idx)"
                          :key="ev.id"
                          :class="['history-event-item', { active: selectedEventId === ev.id }]"
                          @click="selectEvent(ev.id)"
                        >
                          <div
                            class="history-event-dot"
                            :style="{ borderColor: ev.robot.color, background: selectedEventId === ev.id ? ev.robot.color : '#fff' }"
                          />
                          <div class="history-event-body">
                            <div class="history-event-head">
                              <span
                                class="history-robot-badge"
                                :style="{ background: `${ev.robot.color}18`, color: ev.robot.color, borderColor: `${ev.robot.color}55` }"
                              >
                                {{ ev.robot.label }}
                              </span>
                              <span v-if="ev.robot.deviceId" class="history-event-device">
                                <code>{{ ev.robot.deviceId }}</code>
                                <span v-if="ev.robot.deviceName"> · {{ ev.robot.deviceName }}</span>
                              </span>
                              <span class="history-event-seq">全局第 {{ ev.step }} 步</span>
                              <span class="history-event-status" :class="ev.status">{{ statusTagLabel(ev.status) }}</span>
                            </div>
                            <div class="history-event-action">
                              <span class="history-event-source">{{ sourceLabel(ev.source) }}</span>
                              <strong>{{ ev.actionLabel }}</strong>
                            </div>
                            <p v-if="ev.cards.length" class="history-event-cards">
                              {{ formatAutomationCards(ev.cards) }}
                            </p>
                            <p v-if="ev.cardType" class="history-event-meta">
                              牌型 {{ ev.cardType }}
                            </p>
                            <p v-if="ev.purpose" class="history-event-meta">
                              {{ ev.purpose }}
                            </p>
                            <p v-if="ev.compareResult" class="history-event-compare">
                              比对：{{ ev.compareResult }}
                            </p>
                            <div
                              v-if="selectedEventId === ev.id && (ev.beforeUrl || ev.afterUrl)"
                              class="history-event-shots"
                            >
                              <div class="history-event-shot">
                                <span class="history-event-shot-label">执行前</span>
                                <img
                                  v-if="ev.beforeUrl"
                                  :src="resolveSnapshotImageUrl(ev.beforeUrl)"
                                  alt="执行前"
                                  class="history-event-shot-img"
                                >
                                <span v-else class="history-event-shot-empty">无</span>
                              </div>
                              <div class="history-event-shot">
                                <span class="history-event-shot-label">执行后</span>
                                <img
                                  v-if="ev.afterUrl"
                                  :src="resolveSnapshotImageUrl(ev.afterUrl)"
                                  alt="执行后"
                                  class="history-event-shot-img"
                                >
                                <span v-else class="history-event-shot-empty">无</span>
                              </div>
                            </div>
                          </div>
                        </li>
                      </ol>
                      <p class="history-event-hint">点击事件可展开该次出牌的前后截图</p>
                    </div>

                    <!-- 机器人维度：每个机器人独立时间线 -->
                    <div v-else class="history-robot-lanes">
                      <div
                        v-for="robot in robotsForRecord(record, idx)"
                        :key="robot.key"
                        class="history-robot-lane"
                      >
                        <header
                          class="history-robot-lane-head"
                          :style="{ borderTopColor: robot.color }"
                        >
                          <span
                            class="history-robot-badge history-robot-badge--lg"
                            :style="{ background: `${robot.color}18`, color: robot.color, borderColor: `${robot.color}55` }"
                          >
                            {{ robot.label }}
                          </span>
                          <span v-if="robot.deviceId" class="history-robot-device">
                            <code>{{ robot.deviceId }}</code>
                          </span>
                          <span v-if="robot.deviceName" class="history-robot-device-name">{{ robot.deviceName }}</span>
                        </header>

                        <ol v-if="eventsForRobot(record, idx, robot.key).length" class="history-robot-events">
                          <li
                            v-for="(ev, evIdx) in eventsForRobot(record, idx, robot.key)"
                            :key="ev.id"
                            class="history-robot-event"
                          >
                            <div class="history-robot-event-index">#{{ evIdx + 1 }}</div>
                            <div class="history-robot-event-main">
                              <div class="history-robot-event-head">
                                <span class="history-robot-event-step">全局第 {{ ev.step }} 步</span>
                                <span class="history-event-status" :class="ev.status">{{ statusTagLabel(ev.status) }}</span>
                              </div>
                              <div class="history-event-action">
                                <span class="history-event-source">{{ sourceLabel(ev.source) }}</span>
                                <strong>{{ ev.actionLabel }}</strong>
                              </div>
                              <p v-if="ev.cards.length" class="history-event-cards">
                                {{ formatAutomationCards(ev.cards) }}
                              </p>
                              <p v-if="ev.cardType" class="history-event-meta">
                                牌型 {{ ev.cardType }}
                              </p>
                              <p v-if="ev.purpose" class="history-event-meta">
                                {{ ev.purpose }}
                              </p>
                              <p v-if="ev.compareResult" class="history-event-compare">
                                比对：{{ ev.compareResult }}
                              </p>
                              <div
                                v-if="ev.beforeUrl || ev.afterUrl"
                                class="history-event-shots history-event-shots--compact"
                              >
                                <div class="history-event-shot">
                                  <span class="history-event-shot-label">执行前</span>
                                  <img
                                    v-if="ev.beforeUrl"
                                    :src="resolveSnapshotImageUrl(ev.beforeUrl)"
                                    alt="执行前"
                                    class="history-event-shot-img"
                                  >
                                  <span v-else class="history-event-shot-empty">无</span>
                                </div>
                                <div class="history-event-shot">
                                  <span class="history-event-shot-label">执行后</span>
                                  <img
                                    v-if="ev.afterUrl"
                                    :src="resolveSnapshotImageUrl(ev.afterUrl)"
                                    alt="执行后"
                                    class="history-event-shot-img"
                                  >
                                  <span v-else class="history-event-shot-empty">无</span>
                                </div>
                              </div>
                            </div>
                          </li>
                        </ol>
                        <p v-else class="history-robot-lane-empty">该机器人在本轮无出牌记录</p>
                      </div>
                    </div>
                  </template>
                  <p v-else class="test-history-empty">该轮暂无已执行的出牌事件</p>
                </div>
              </li>
            </ul>
            <p v-else class="test-history-empty">该测试组暂无归档轮次</p>
          </template>
          <p v-else class="test-history-empty test-history-empty--center">
            请从左侧选择一条测试组记录
          </p>
        </section>
      </template>
    </div>
  </div>
</template>

<style scoped>
.test-history-page {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 56px);
  padding: 20px 24px;
  box-sizing: border-box;
}

.test-history-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
  flex-shrink: 0;
}

.test-history-title {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  color: #0f172a;
}

.test-history-subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  color: #64748b;
}

.test-history-header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.test-history-app-label {
  font-size: 13px;
  color: #64748b;
}

.test-history-app-select {
  width: 200px;
}

.test-history-body {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 300px 1fr;
  gap: 16px;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  overflow: hidden;
}

.test-history-list-panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-right: 1px solid #e2e8f0;
  background: #f8fafc;
}

.test-history-list-head {
  flex-shrink: 0;
  padding: 12px 14px;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  border-bottom: 1px solid #e2e8f0;
}

.test-history-groups {
  list-style: none;
  margin: 0;
  padding: 8px;
  overflow-y: auto;
  flex: 1;
}

.test-history-group-item {
  padding: 10px 12px;
  margin-bottom: 6px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.test-history-group-item:hover {
  border-color: #c7d2fe;
}

.test-history-group-item.active {
  border-color: #6366f1;
  box-shadow: inset 3px 0 0 #6366f1;
  background: #f8faff;
}

.test-history-group-name {
  display: block;
  font-size: 13px;
  font-weight: 600;
  color: #1e293b;
  line-height: 1.35;
}

.test-history-group-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
  font-size: 11px;
  color: #64748b;
}

.test-history-status.completed {
  color: #059669;
}

.test-history-status.cancelled {
  color: #dc2626;
}

.test-history-scenes {
  display: block;
  margin-top: 4px;
  font-size: 10px;
  color: #94a3b8;
}

.test-history-detail-panel {
  min-height: 0;
  overflow-y: auto;
  padding: 16px 20px;
}

.test-history-detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.test-history-detail-title {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: #0f172a;
}

.test-history-detail-meta {
  margin: 4px 0 0;
  font-size: 12px;
  color: #64748b;
}

.test-history-robot-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.test-history-robot-chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid;
  border-radius: 999px;
  font-size: 11px;
  background: #fff;
}

.test-history-detail-hint {
  margin: 0 0 12px;
  font-size: 12px;
  color: #64748b;
}

.test-history-records {
  list-style: none;
  margin: 0;
  padding: 0;
}

.test-history-record {
  margin-bottom: 8px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  overflow: hidden;
  background: #fff;
}

.test-history-record-head {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px;
  border: none;
  background: #f8fafc;
  font-size: 12px;
  color: #334155;
  cursor: pointer;
  text-align: left;
}

.test-history-record-status {
  font-size: 11px;
  color: #64748b;
}

.test-history-record-body {
  padding: 12px;
  border-top: 1px solid #f1f5f9;
}

.test-history-view-tabs {
  display: inline-flex;
  gap: 4px;
  margin-bottom: 12px;
  padding: 3px;
  border-radius: 8px;
  background: #f1f5f9;
}

.test-history-view-tab {
  padding: 6px 12px;
  border: none;
  border-radius: 6px;
  background: transparent;
  font-size: 12px;
  color: #64748b;
  cursor: pointer;
}

.test-history-view-tab.active {
  background: #fff;
  color: #4f46e5;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

/* ===== 事件线 ===== */
.history-event-layout {
  min-width: 0;
}

.history-event-timeline {
  list-style: none;
  margin: 0;
  padding: 0 0 0 8px;
}

.history-event-item {
  display: flex;
  gap: 12px;
  margin-bottom: 0;
  padding-bottom: 16px;
  cursor: pointer;
}

.history-event-item:last-child {
  padding-bottom: 0;
}

.history-event-dot {
  flex-shrink: 0;
  width: 12px;
  height: 12px;
  margin-top: 6px;
  border: 3px solid #6366f1;
  border-radius: 50%;
  background: #fff;
  box-sizing: border-box;
}

.history-event-body {
  flex: 1;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.history-event-item:hover .history-event-body,
.history-event-item.active .history-event-body {
  border-color: #c7d2fe;
  box-shadow: 0 2px 8px rgba(99, 102, 241, 0.08);
}

.history-event-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.history-robot-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
}

.history-robot-badge--lg {
  font-size: 12px;
  padding: 3px 10px;
}

.history-event-device {
  font-size: 11px;
  color: #64748b;
}

.history-event-device code {
  font-size: 10px;
  color: #475569;
}

.history-event-seq {
  font-size: 11px;
  color: #94a3b8;
}

.history-event-status {
  margin-left: auto;
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #64748b;
}

.history-event-status.done {
  background: #ecfdf5;
  color: #059669;
}

.history-event-status.failed {
  background: #fef2f2;
  color: #dc2626;
}

.history-event-action {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #1e293b;
}

.history-event-source {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
  background: #eef2ff;
  color: #4f46e5;
}

.history-event-cards {
  margin: 6px 0 0;
  font-size: 12px;
  color: #334155;
  line-height: 1.5;
}

.history-event-meta {
  margin: 4px 0 0;
  font-size: 11px;
  color: #64748b;
}

.history-event-compare {
  margin: 6px 0 0;
  font-size: 11px;
  color: #0f766e;
}

.history-event-shots {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-top: 10px;
  max-width: 720px;
}

.history-event-shots--compact {
  max-width: 100%;
}

.history-event-shot-label {
  display: block;
  margin-bottom: 4px;
  font-size: 10px;
  color: #94a3b8;
}

.history-event-shot-img {
  width: 100%;
  max-height: 180px;
  object-fit: contain;
  border-radius: 6px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
}

.history-event-shot-empty {
  display: block;
  font-size: 11px;
  color: #cbd5e1;
}

.history-event-hint {
  margin: 8px 0 0;
  font-size: 11px;
  color: #94a3b8;
}

/* ===== 机器人维度 ===== */
.history-robot-lanes {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
  align-items: start;
}

.history-robot-lane {
  min-width: 0;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fafbfd;
  overflow: hidden;
}

.history-robot-lane-head {
  padding: 10px 12px;
  border-top: 3px solid #6366f1;
  background: #fff;
  border-bottom: 1px solid #e2e8f0;
}

.history-robot-device {
  display: block;
  margin-top: 4px;
  font-size: 10px;
  color: #64748b;
}

.history-robot-device-name {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: #475569;
}

.history-robot-events {
  list-style: none;
  margin: 0;
  padding: 8px;
}

.history-robot-event {
  display: flex;
  gap: 8px;
  margin-bottom: 8px;
  padding: 8px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fff;
  cursor: pointer;
}

.history-robot-event:last-child {
  margin-bottom: 0;
}

.history-robot-event.active {
  border-color: #a5b4fc;
  box-shadow: inset 2px 0 0 #6366f1;
}

.history-robot-event-index {
  flex-shrink: 0;
  width: 22px;
  height: 22px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 10px;
  font-weight: 700;
}

.history-robot-event-main {
  flex: 1;
  min-width: 0;
}

.history-robot-event-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 4px;
}

.history-robot-event-step {
  font-size: 10px;
  color: #94a3b8;
}

.history-robot-lane-empty {
  margin: 0;
  padding: 16px 12px;
  font-size: 11px;
  color: #94a3b8;
  text-align: center;
}

.test-history-empty {
  margin: 0;
  padding: 16px;
  font-size: 13px;
  color: #94a3b8;
  text-align: center;
  line-height: 1.5;
}

.test-history-empty--center {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  min-height: 200px;
}
</style>
