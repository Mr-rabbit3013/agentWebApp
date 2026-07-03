import type {
  TestGroupPlan,
  TestGroupRunRecord,
  TestGroupScenarioPlanItem,
} from '@/api/testGroups'

/** 当前视图对应的出牌过程记录（按场景+轮次隔离，避免跨局串数据）。 */
export function buildHistoryRecordsForView(
  plan: TestGroupPlan | null,
  activeScenario: TestGroupScenarioPlanItem | null | undefined,
  selectedRoundPageNo: number,
  displayScenario: {
    step_results?: TestGroupRunRecord['step_results']
    setup_events?: TestGroupRunRecord['setup_events']
    is_current?: boolean
    round_page_status?: string
    banker?: number | null
    init_hands?: Record<string, string[]>
  } | null,
): TestGroupRunRecord[] {
  if (!plan) return []

  const archived = (plan.run_records || []).filter(Boolean) as TestGroupRunRecord[]
  const scenarioIdx = activeScenario?.order_index ?? -1
  const roundIdx = Math.max(0, selectedRoundPageNo - 1)

  const matched = archived.filter((r) => {
    const si = r.scenario_index ?? -1
    const ri = r.deal_round_index ?? 0
    return si === scenarioIdx && ri === roundIdx
  })
  if (matched.length) return matched

  const ds = displayScenario
  if (ds && activeScenario && (ds.step_results?.length || ds.setup_events?.length)) {
    const pageIsLive =
      !!ds.is_current
      || ds.round_page_status === 'running'
      || (selectedRoundPageNo === (activeScenario.current_round_page || 1) && activeScenario.is_current)

    if (pageIsLive) {
      return [{
        scenario_index: activeScenario.order_index,
        scenario_id: activeScenario.test_scenario_id,
        deal_round_index: roundIdx,
        deal_round_no: selectedRoundPageNo,
        status: ds.is_current ? 'running' : (activeScenario.is_completed ? 'completed' : String(ds.round_page_status || 'running')),
        step_results: ds.step_results || [],
        setup_events: ds.setup_events || [],
        banker: ds.banker ?? undefined,
        init_hands: ds.init_hands,
        protagonist_robot_id: resolveScenarioProtagonistId(activeScenario),
      }]
    }
  }

  return []
}

export function resolveScenarioProtagonistId(
  scenario: TestGroupScenarioPlanItem | null | undefined,
): string {
  if (!scenario) return '0'
  const pid = scenario.protagonist_robot_id
  if (pid != null && String(pid).trim() !== '') return String(pid)
  const banker = scenario.banker
  if (banker != null) return String(banker)
  return '0'
}

export function protagonistForRunRecord(
  record: TestGroupRunRecord,
  plan: TestGroupPlan | null,
): string {
  const fromRecord = record.protagonist_robot_id
  if (fromRecord != null && String(fromRecord).trim() !== '') return String(fromRecord)
  if (record.banker != null) return String(record.banker)
  const idx = record.scenario_index
  if (idx != null && plan?.scenarios?.length) {
    const sc = plan.scenarios.find((s) => s.order_index === idx)
    return resolveScenarioProtagonistId(sc)
  }
  return '0'
}

export function hasHistoryData(
  stepResults: TestGroupRunRecord['step_results'] | undefined,
  setupEvents: TestGroupRunRecord['setup_events'] | undefined,
): boolean {
  if (setupEvents?.length) return true
  for (const sr of stepResults || []) {
    if (sr.status && sr.status !== 'pending') return true
    if (sr.before_screenshot_url || sr.after_screenshot_url) return true
    if (String(sr.compare_result || '').trim()) return true
  }
  return false
}
