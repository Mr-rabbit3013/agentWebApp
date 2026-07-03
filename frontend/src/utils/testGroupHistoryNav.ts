import type {
  TestGroupPlan,
  TestGroupRunRecord,
  TestGroupScenarioPlanItem,
  TestGroupScenarioRoundPage,
} from '@/api/testGroups'
import {
  buildHistoryRecordsForView,
  hasHistoryData,
} from '@/utils/testGroupHistoryRecords'

export interface TestGroupHistoryNavEntry {
  key: string
  scenarioId: string
  scenarioIndex: number
  scenarioTitle: string
  testCaseTitle: string
  dealRoundNo: number
  dealRoundIndex: number
  status: string
  scenario: TestGroupScenarioPlanItem
  page: TestGroupScenarioRoundPage
}

export function historyNavEntryKey(
  scenarioId: string,
  dealRoundIndex: number,
): string {
  return `${scenarioId}:${dealRoundIndex}`
}

function roundPagesForScenario(sc: TestGroupScenarioPlanItem): TestGroupScenarioRoundPage[] {
  if (sc.round_pages?.length) return sc.round_pages
  return [{
    page_no: 1,
    deal_round_index: 0,
    deal_round_no: 1,
    is_current: !!sc.is_current,
    is_completed: !!sc.is_completed,
    status: sc.is_current ? 'running' : (sc.is_completed ? 'completed' : 'pending'),
    banker: sc.banker,
    init_hands: sc.init_hands || {},
    bottom_cards: sc.bottom_cards || [],
    full_play_sequence: sc.full_play_sequence || [],
    current_step: sc.current_step || 0,
    step_results: sc.step_results || [],
    setup_events: sc.setup_events || [],
  }]
}

function isRoundCompletedForHistory(
  plan: TestGroupPlan,
  sc: TestGroupScenarioPlanItem,
  page: TestGroupScenarioRoundPage,
): boolean {
  if (page.is_completed) return true
  const st = String(page.status || '')
  if (st === 'completed' || st === 'failed') return true
  if (sc.is_completed) return true

  const scenarioIdx = sc.order_index ?? 0
  const roundIdx = page.deal_round_index ?? 0
  const curScenarioIdx = plan.scenario_round_index ?? 0
  const curDealIdx = plan.deal_round_index ?? 0

  if (plan.group_status === 'running') {
    if (scenarioIdx < curScenarioIdx) return true
    if (scenarioIdx === curScenarioIdx && roundIdx < curDealIdx) return true
  }
  if (plan.group_status === 'completed' || plan.group_status === 'cancelled') {
    return true
  }
  return false
}

export function buildDisplayScenarioFromPage(
  sc: TestGroupScenarioPlanItem,
  page: TestGroupScenarioRoundPage,
) {
  return {
    ...sc,
    full_play_sequence: page.full_play_sequence || [],
    init_hands: page.init_hands || {},
    bottom_cards: page.bottom_cards || [],
    banker: page.banker ?? sc.banker,
    current_step: page.current_step || 0,
    step_results: page.step_results || [],
    setup_events: page.setup_events || [],
    is_current: page.is_current,
    round_page_status: page.status,
    deal_round_no: page.deal_round_no,
  }
}

/** 汇总所有已完成场景/轮次，供测试历史 Tab 左侧导航。 */
export function buildCompletedHistoryNavEntries(
  plan: TestGroupPlan | null,
): TestGroupHistoryNavEntry[] {
  if (!plan?.scenarios?.length) return []

  const entries: TestGroupHistoryNavEntry[] = []

  for (const sc of plan.scenarios) {
    for (const page of roundPagesForScenario(sc)) {
      if (!isRoundCompletedForHistory(plan, sc, page)) continue

      const roundNo = page.deal_round_no || (page.deal_round_index ?? 0) + 1
      const display = buildDisplayScenarioFromPage(sc, page)
      const records = buildHistoryRecordsForView(plan, sc, roundNo, display)
      const pageHasData = hasHistoryData(page.step_results, page.setup_events)
      const recordHasData = records.some((r) =>
        hasHistoryData(r.step_results, r.setup_events),
      )
      if (!pageHasData && !recordHasData) continue

      const dealRoundIndex = page.deal_round_index ?? 0
      entries.push({
        key: historyNavEntryKey(sc.test_scenario_id, dealRoundIndex),
        scenarioId: sc.test_scenario_id,
        scenarioIndex: sc.order_index,
        scenarioTitle: sc.title || '测试场景',
        testCaseTitle: sc.test_case_title || '',
        dealRoundNo: roundNo,
        dealRoundIndex,
        status: String(page.status || (sc.is_completed ? 'completed' : 'completed')),
        scenario: sc,
        page,
      })
    }
  }

  return entries.sort((a, b) => {
    if (a.scenarioIndex !== b.scenarioIndex) return a.scenarioIndex - b.scenarioIndex
    return a.dealRoundIndex - b.dealRoundIndex
  })
}

export function buildHistoryRecordsForEntry(
  plan: TestGroupPlan | null,
  entry: TestGroupHistoryNavEntry | null,
): TestGroupRunRecord[] {
  if (!plan || !entry) return []
  const display = buildDisplayScenarioFromPage(entry.scenario, entry.page)
  return buildHistoryRecordsForView(
    plan,
    entry.scenario,
    entry.dealRoundNo,
    display,
  )
}
