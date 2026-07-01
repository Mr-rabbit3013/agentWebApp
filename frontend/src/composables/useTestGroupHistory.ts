import { computed, ref, type Ref } from 'vue'
import type { TestGroup, TestGroupPlan, TestGroupRunRecord, TestGroupRoleDevice, TestGroupSetupEvent, TestGroupStepResult } from '@/api/testGroups'
import { formatAutomationBtn } from '@/constants/automationEnums'
import { SETUP_METHOD_LABELS } from '@/utils/testGroupPlan'
import { protagonistForRunRecord, resolveScenarioProtagonistId } from '@/utils/testGroupHistoryRecords'

export const ROBOT_COLORS: Record<string, string> = {
  '0': '#6366f1',
  '1': '#0ea5e9',
  '2': '#10b981',
  robot: '#f59e0b',
}

export interface RobotProfile {
  key: string
  label: string
  deviceId: string
  deviceName: string
  color: string
}

export interface HistoryEvent {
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
  autoSkipped: boolean
  skipReason: string
  isSetup: boolean
  setupOrder: number
  setupMessage: string
}

export type SnapshotLoadState = 'loading' | 'loaded' | 'error'

export function buildRobotProfiles(
  plan: TestGroupPlan | null,
  group: TestGroup | null,
  protagonistKey?: string,
): RobotProfile[] {
  const roleDevices = plan?.role_devices || {}
  const keys = new Set<string>()
  Object.keys(roleDevices).forEach((k) => keys.add(k))
  for (const m of group?.members || []) keys.add(String(m.role_id))

  const activeScenario = plan?.scenarios?.find((s) => s.is_current)
    || plan?.scenarios?.[plan?.scenario_round_index ?? 0]
  const pid = protagonistKey ?? resolveScenarioProtagonistId(activeScenario)

  return Array.from(keys)
    .sort((a, b) => Number(a) - Number(b))
    .map((key) => {
      const rd = roleDevices[key] as TestGroupRoleDevice | undefined
      const member = group?.members?.find((m) => String(m.role_id) === key)
      return {
        key,
        label: key === pid ? `机器人 ${key}（主角）` : `机器人 ${key}`,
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

function resolveActorKey(
  step: TestGroupStepResult,
  robots: RobotProfile[],
  protagonistKey: string,
): string {
  const deviceId = String(step.device_id || '').trim()
  if (deviceId) {
    const byDevice = robots.find((r) => r.deviceId === deviceId)
    if (byDevice) return byDevice.key
  }
  const actor = String(step.actor || '').trim()
  if (/^\d+$/.test(actor)) return actor
  if (actor === 'robot') {
    const found = robots.find((r) => r.key === protagonistKey)
    return found?.key || protagonistKey || robots[0]?.key || '0'
  }
  return actor || 'unknown'
}

function shouldShowStep(step: TestGroupStepResult): boolean {
  const st = step.status as string
  return st === 'done'
    || st === 'failed'
    || st === 'skipped'
    || !!(step.before_screenshot_url || step.after_screenshot_url)
}

function buildSetupHistoryEvents(
  record: TestGroupRunRecord,
  recordIndex: number,
  robots: RobotProfile[],
): HistoryEvent[] {
  const events = (record.setup_events || []).filter(
    (ev) => ev && (ev.status === 'done' || ev.status === 'failed'),
  )
  return events.map((ev: TestGroupSetupEvent, idx) => {
    const actorKey = String(ev.actor || '').trim() || 'unknown'
    const robot = fallbackRobot(actorKey, robots)
    const method = String(ev.method || '')
    return {
      id: `setup-${recordIndex}-${idx}-${method}-${actorKey}`,
      step: 0,
      actorKey,
      robot: ev.device_id && !robot.deviceId
        ? { ...robot, deviceId: ev.device_id }
        : robot,
      actionLabel: SETUP_METHOD_LABELS[method] || method || '进房',
      cards: [],
      cardType: '',
      source: 'setup',
      purpose: ev.message || '',
      status: ev.status,
      compareResult: '',
      beforeUrl: '',
      afterUrl: ev.screenshot_url || '',
      autoSkipped: false,
      skipReason: '',
      isSetup: true,
      setupOrder: Number(ev.order) || idx + 1,
      setupMessage: ev.message || '',
    }
  })
}

export function buildRecordEvents(
  record: TestGroupRunRecord,
  recordIndex: number,
  robots: RobotProfile[],
  plan: TestGroupPlan | null = null,
): HistoryEvent[] {
  const protagonistKey = protagonistForRunRecord(record, plan)
  const setupEvents = buildSetupHistoryEvents(record, recordIndex, robots)
  const steps = (record.step_results || [])
    .filter(shouldShowStep)
    .sort((a, b) => a.step - b.step)

  const playEvents = steps.map((step) => {
    const actorKey = resolveActorKey(step, robots, protagonistKey)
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
      status: step.status as string,
      compareResult: step.compare_result || '',
      beforeUrl: step.before_screenshot_url || '',
      afterUrl: step.after_screenshot_url || '',
      autoSkipped: step.status === 'skipped' || !!step.auto_skipped,
      skipReason: step.auto_reason || '',
      isSetup: false,
      setupOrder: 0,
      setupMessage: '',
    }
  })

  return [...setupEvents, ...playEvents].sort((a, b) => {
    if (a.isSetup !== b.isSetup) return a.isSetup ? -1 : 1
    if (a.isSetup && b.isSetup) {
      const orderDiff = a.setupOrder - b.setupOrder
      if (orderDiff !== 0) return orderDiff
      return Number(a.actorKey) - Number(b.actorKey)
    }
    return a.step - b.step
  })
}

export function runRecordKey(record: TestGroupRunRecord, index: number): string {
  return `${record.scenario_index ?? index}-${record.deal_round_index ?? index}`
}

export function recordTitle(record: TestGroupRunRecord, _index: number): string {
  return `场景 #${(record.scenario_index ?? 0) + 1} · 第 ${record.deal_round_no || (record.deal_round_index ?? 0) + 1} 轮`
}

export function recordStatusLabel(status?: string): string {
  if (status === 'completed') return '已完成'
  if (status === 'failed') return '失败'
  if (status === 'cancelled') return '已取消'
  if (status === 'running') return '进行中'
  return status || '—'
}

export function sourceLabel(source: string): string {
  if (source === 'setup') return '进房流程'
  if (source === 'robot_script') return '机器人脚本'
  if (source === 'play_sequence') return '出牌序列'
  return source || '—'
}

export function eventSeqLabel(ev: Pick<HistoryEvent, 'isSetup' | 'step' | 'setupOrder' | 'actionLabel'>): string {
  if (ev.isSetup) return `进房 · ${ev.actionLabel}`
  return `全局第 ${ev.step} 步`
}

export function statusTagLabel(status: string): string {
  if (status === 'done') return '已执行'
  if (status === 'failed') return '失败'
  if (status === 'current') return '执行中'
  if (status === 'skipped') return '已跳过'
  return status || '—'
}

export function skipReasonLabel(reason: string): string {
  const map: Record<string, string> = {
    timeline_skipped: '其他机器人未上抛，时间轴自动跳过',
    auto_no_afford_skip: '本机未执行，自动跳过',
    global_timeline: '全局出牌序列跳步跳过',
  }
  if (map[reason]) return map[reason]
  if (reason) return reason
  return '未实际上报，系统自动标记跳过'
}

export function isSkippedEvent(ev: Pick<HistoryEvent, 'status' | 'autoSkipped'>): boolean {
  return ev.status === 'skipped' || ev.autoSkipped
}

export function resolveSnapshotImageUrl(url: string): string {
  const raw = (url || '').trim()
  if (!raw) return ''
  if (/^https?:\/\//i.test(raw) || raw.startsWith('data:')) return raw
  if (raw.startsWith('/')) return `${window.location.origin}${raw}`
  return raw
}

export function useTestGroupHistory(
  plan: Ref<TestGroupPlan | null>,
  group: Ref<TestGroup | null>,
  records: Ref<TestGroupRunRecord[]>,
) {
  const viewMode = ref<'events' | 'robots'>('robots')
  const expandedRecordKeys = ref<Set<string>>(new Set())
  const selectedEventId = ref('')
  const snapshotLoadStates = ref<Record<string, SnapshotLoadState>>({})

  const robotProfiles = computed(() => buildRobotProfiles(plan.value, group.value))

  function snapshotShotKey(eventId: string, kind: 'before' | 'after'): string {
    return `${eventId}:${kind}`
  }

  function snapshotLoadState(eventId: string, kind: 'before' | 'after'): SnapshotLoadState {
    return snapshotLoadStates.value[snapshotShotKey(eventId, kind)] || 'loading'
  }

  function onSnapshotLoad(eventId: string, kind: 'before' | 'after') {
    snapshotLoadStates.value[snapshotShotKey(eventId, kind)] = 'loaded'
  }

  function onSnapshotError(eventId: string, kind: 'before' | 'after') {
    snapshotLoadStates.value[snapshotShotKey(eventId, kind)] = 'error'
  }

  function bindSnapshotImg(el: Element | null, eventId: string, kind: 'before' | 'after') {
    const img = el as HTMLImageElement | null
    if (!img) return
    if (img.complete && img.naturalWidth > 0) onSnapshotLoad(eventId, kind)
    else if (img.complete) onSnapshotError(eventId, kind)
  }

  function resetSnapshotLoadStates() {
    snapshotLoadStates.value = {}
  }

  function syncExpandedRecords(expandAll = true) {
    if (!expandAll) {
      expandedRecordKeys.value = new Set()
      return
    }
    expandedRecordKeys.value = new Set(
      records.value.map((record, idx) => runRecordKey(record, idx)),
    )
  }

  function isRecordExpanded(record: TestGroupRunRecord, index: number): boolean {
    return expandedRecordKeys.value.has(runRecordKey(record, index))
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

  function eventsForRecord(record: TestGroupRunRecord, recordIndex: number): HistoryEvent[] {
    return buildRecordEvents(record, recordIndex, robotProfiles.value, plan.value)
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

  function maxRobotEventsInRecord(record: TestGroupRunRecord, recordIndex: number): number {
    const robots = robotsForRecord(record, recordIndex)
    if (!robots.length) return 0
    return Math.max(...robots.map((r) => eventsForRobot(record, recordIndex, r.key).length))
  }

  function robotEventAtRow(
    record: TestGroupRunRecord,
    recordIndex: number,
    robotKey: string,
    rowIndex: number,
  ): HistoryEvent | null {
    return eventsForRobot(record, recordIndex, robotKey)[rowIndex] ?? null
  }

  return {
    viewMode,
    expandedRecordKeys,
    selectedEventId,
    robotProfiles,
    snapshotLoadState,
    bindSnapshotImg,
    onSnapshotLoad,
    onSnapshotError,
    resetSnapshotLoadStates,
    syncExpandedRecords,
    isRecordExpanded,
    toggleRecord,
    selectEvent,
    eventsForRecord,
    robotsForRecord,
    maxRobotEventsInRecord,
    robotEventAtRow,
  }
}
