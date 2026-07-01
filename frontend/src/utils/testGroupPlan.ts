import { formatAutomationBtn, formatAutomationCards } from '@/constants/automationEnums'
import type { TestGroupPlan, TestGroupStepResult } from '@/api/testGroups'

export interface ScenarioTimelineStep {
  id: string
  step: number
  source: string
  actor?: string
  action?: string
  command?: string
  cards?: unknown
  card_type?: string
  minor_size?: number
  purpose?: string
  note?: string
  raw: Record<string, unknown>
}

export function formatCardTypePlanLabel(type: string): string {
  const labels: Record<string, string> = {
    single: '单牌',
    couple: '对子',
    triple: '三张',
    bomb: '炸弹',
    rocket: '火箭',
    single_series: '单顺',
    couple_series: '连对',
    triple_series: '飞机',
    four: '四带二',
  }
  const key = (type || '').trim()
  return labels[key] || key || '—'
}

export function buildFullPlayTimeline(steps: Record<string, unknown>[]): ScenarioTimelineStep[] {
  const items: ScenarioTimelineStep[] = []
  if (!Array.isArray(steps)) return items
  for (const row of steps) {
    if (!row || typeof row !== 'object') continue
    const r = row as Record<string, unknown>
    items.push({
      id: `fp-${r.step ?? items.length}`,
      step: Number(r.step) || 0,
      source: String(r.source || 'full_play'),
      actor: r.actor != null ? String(r.actor) : undefined,
      action: r.action != null ? String(r.action) : undefined,
      command: r.command != null ? String(r.command) : undefined,
      cards: r.cards,
      card_type: r.card_type != null ? String(r.card_type) : undefined,
      minor_size: typeof r.minor_size === 'number' ? r.minor_size : undefined,
      purpose: r.purpose != null ? String(r.purpose) : undefined,
      note: r.note != null ? String(r.note) : undefined,
      raw: r,
    })
  }
  return items.sort((a, b) => a.step - b.step)
}

export function fullPlaySourceLabel(source: string): string {
  if (source === 'scenario') return '规划'
  if (source === 'extension' || source === 'library_followup') return '续出'
  return source || '出牌'
}

export function isPlannedScriptSource(source: string): boolean {
  return source === 'scenario' || source === 'play_sequence' || source === 'robot_script'
}

export function savedScenarioPlaySteps(scenarioJson: Record<string, unknown>): ScenarioTimelineStep[] {
  const items: ScenarioTimelineStep[] = []
  const ps = scenarioJson.play_sequence
  if (Array.isArray(ps)) {
    for (const row of ps) {
      if (!row || typeof row !== 'object') continue
      const r = row as Record<string, unknown>
      items.push({
        id: `ps-${r.step ?? items.length}`,
        step: Number(r.step) || 0,
        source: 'play_sequence',
        actor: r.actor != null ? String(r.actor) : undefined,
        action: r.action != null ? String(r.action) : undefined,
        command: r.command != null ? String(r.command) : undefined,
        cards: r.cards,
        card_type: r.card_type != null ? String(r.card_type) : undefined,
        minor_size: typeof r.minor_size === 'number' ? r.minor_size : undefined,
        purpose: r.purpose != null ? String(r.purpose) : undefined,
        note: r.note != null ? String(r.note) : undefined,
        raw: r,
      })
    }
  }
  if (!items.length) {
    const rs = scenarioJson.robot_script
    if (Array.isArray(rs)) {
      for (const row of rs) {
        if (!row || typeof row !== 'object') continue
        const r = row as Record<string, unknown>
        items.push({
          id: `rs-${r.step ?? items.length}`,
          step: Number(r.step) || 0,
          source: 'robot_script',
          command: r.command != null ? String(r.command) : undefined,
          cards: r.cards,
          card_type: r.card_type != null ? String(r.card_type) : undefined,
          minor_size: typeof r.minor_size === 'number' ? r.minor_size : undefined,
          note: r.note != null ? String(r.note) : undefined,
          raw: r,
        })
      }
    }
  }
  return items.sort((a, b) => a.step - b.step)
}

export function formatStepCards(cards: unknown): string {
  return formatAutomationCards(cards)
}

export function hasStepCards(cards: unknown): boolean {
  if (cards == null) return false
  if (Array.isArray(cards)) return cards.length > 0
  return String(cards).trim().length > 0
}

export function timelineStepLabel(step: ScenarioTimelineStep, protagonistId?: string): string {
  if (step.source === 'robot_script') {
    const rid = step.raw.robot_id != null ? String(step.raw.robot_id) : ''
    const who = rid ? `机器人${rid}` : '被测机器人'
    return `${who} · ${formatAutomationBtn(step.command)}`
  }
  const pid = protagonistId != null && String(protagonistId).trim() !== '' ? String(protagonistId) : ''
  let actorKey = step.actor ?? ''
  if (actorKey === 'robot' && pid) actorKey = pid
  const actorLabels: Record<string, string> = {
    '0': '机器人0',
    '1': '机器人1',
    '2': '机器人2',
    robot: pid ? `主角(机器人${pid})` : '被测机器人',
  }
  const who = actorLabels[actorKey] || (actorKey ? (actorKey === pid ? `主角(机器人${pid})` : `机器人${actorKey}`) : '出牌')
  return `${who} · ${formatAutomationBtn(step.action)}`
}

export interface CaseGroupResultRow {
  caseId: string
  title: string
  scenarioCount: number
  passed: number
  failed: number
  passRate: number | null
}

export function buildCaseGroupResults(plan: TestGroupPlan | null): CaseGroupResultRow[] {
  if (!plan?.scenarios?.length) return []
  const map = new Map<string, CaseGroupResultRow>()
  for (const sc of plan.scenarios) {
    const cid = sc.test_case_id || 'unknown'
    let row = map.get(cid)
    if (!row) {
      row = {
        caseId: cid,
        title: sc.test_case_title || '用例',
        scenarioCount: 0,
        passed: 0,
        failed: 0,
        passRate: null,
      }
      map.set(cid, row)
    }
    row.scenarioCount += 1
    let stepFail = 0
    let stepDone = 0
    for (const sr of sc.step_results || []) {
      if (sr.status !== 'done' && sr.status !== 'failed') continue
      stepDone += 1
      if (sr.status === 'failed' || sr.compare_result === 'fail') stepFail += 1
    }
    if (stepFail > 0) row.failed += 1
    else if (stepDone > 0 || sc.is_completed) row.passed += 1
  }
  for (const row of map.values()) {
    const finished = row.passed + row.failed
    row.passRate = finished ? Math.round((row.passed / finished) * 100) : null
  }
  return Array.from(map.values())
}

export function extractStepPlayedCards(
  result: TestGroupStepResult | null,
  timeline: ScenarioTimelineStep | null,
): string[] {
  const fromList = (cards: unknown): string[] => {
    if (!Array.isArray(cards)) return []
    return cards.map((c) => String(c)).filter(Boolean)
  }
  if (result?.cards?.length) return fromList(result.cards)
  const raw = result?.result
  if (raw && typeof raw === 'object') {
    const top = raw as Record<string, unknown>
    const data = top.data
    if (data && typeof data === 'object') {
      const played = fromList((data as Record<string, unknown>).actual_cards)
      if (played.length) return played
    }
  }
  return fromList(timeline?.cards)
}

export function resolveSnapshotImageUrl(url: string): string {
  const raw = (url || '').trim()
  if (!raw) return ''
  if (/^https?:\/\//i.test(raw) || raw.startsWith('data:')) return raw
  if (raw.startsWith('/')) return `${window.location.origin}${raw}`
  return raw
}

export const SESSION_PHASE_LABELS: Record<string, string> = {
  enter_game: '进房',
  init: '初始化',
  init_command: '初始化',
  perception_wait: '感知等待',
  action_execute: '出牌执行',
  completed: '已完成',
  failed: '失败',
}

export const SETUP_METHOD_LABELS: Record<string, string> = {
  enter_game_hall: '进入游戏',
  into_room: '进入房间',
  ready_game: '准备',
}

export const WORKER_STATUS_LABELS: Record<string, string> = {
  running: '运行中',
  starting: '启动中',
  stopped: '已停止',
  connecting: '连接中',
  disconnected: '未连接',
  error: '异常',
}
