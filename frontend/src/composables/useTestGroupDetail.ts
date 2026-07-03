import { computed, nextTick, ref, watch, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  fetchTestGroupHistory,
  fetchTestGroupPlan,
  fetchTestGroupRuntime,
  type TestGroup,
  type TestGroupHistory,
  type TestGroupPlan,
  type TestGroupRuntime,
  type TestGroupStepResult,
} from '@/api/testGroups'
import { sortCardEnums } from '@/utils/cardDisplay'
import {
  buildCaseGroupResults,
  buildFullPlayTimeline,
  extractStepPlayedCards,
  isPlannedScriptSource,
  timelineStepLabel,
  type ScenarioTimelineStep,
} from '@/utils/testGroupPlan'
import { resolveScenarioProtagonistId } from '@/utils/testGroupHistoryRecords'
import { formatAutomationBtn } from '@/constants/automationEnums'

export function useTestGroupDetail(group: Ref<TestGroup | null>, visible: Ref<boolean>) {
  const tab = ref<'plan' | 'runtime' | 'history'>('plan')
  const plan = ref<TestGroupPlan | null>(null)
  const planLoading = ref(false)
  const history = ref<TestGroupHistory | null>(null)
  const historyLoading = ref(false)
  const selectedScenarioId = ref('')
  const selectedStepNo = ref(0)
  const selectedRoundPageNo = ref(1)
  const activeCaseId = ref('')
  const scriptListRef = ref<HTMLElement | null>(null)
  const scriptScrollStep = ref(0)
  const planViewGroupId = ref('')

  const runtimeLoading = ref(false)
  const runtimeData = ref<TestGroupRuntime | null>(null)
  const pollTimer = ref<ReturnType<typeof setInterval> | null>(null)
  const pollInFlight = ref(false)

  const planCases = computed(() => {
    const p = plan.value
    if (!p) return []
    const map = new Map<string, { id: string; title: string; count: number }>()
    for (const sc of p.scenarios) {
      const cid = sc.test_case_id || ''
      const cur = map.get(cid)
      if (cur) cur.count += 1
      else map.set(cid, { id: cid, title: sc.test_case_title || '用例', count: 1 })
    }
    return Array.from(map.values())
  })

  const planCaseScenarios = computed(() => {
    const p = plan.value
    if (!p || !activeCaseId.value) return []
    return p.scenarios.filter((s) => s.test_case_id === activeCaseId.value)
  })

  const caseGroupResults = computed(() => buildCaseGroupResults(plan.value))

  const activeScenario = computed(() => {
    const p = plan.value
    if (!p?.scenarios?.length) return null
    const picked = selectedScenarioId.value
    if (picked) {
      const found = p.scenarios.find((s) => s.test_scenario_id === picked)
      if (found) return found
    }
    return p.scenarios.find((s) => s.is_current) || p.scenarios[0]
  })

  const scenarioRoundPageCount = computed(() => {
    const sc = activeScenario.value
    return sc?.round_page_count || plan.value?.rounds_per_scenario || 1
  })

  const activeRoundPage = computed(() => {
    const sc = activeScenario.value
    if (!sc?.round_pages?.length) return null
    const roundNo = selectedRoundPageNo.value
    return (
      sc.round_pages.find((p) => p.deal_round_no === roundNo) ||
      sc.round_pages.find((p) => p.is_current) ||
      sc.round_pages[0]
    )
  })

  const displayScenario = computed(() => {
    const sc = activeScenario.value
    const page = activeRoundPage.value
    if (!sc) return null
    if (!page) return sc
    return {
      ...sc,
      full_play_sequence: page.full_play_sequence || [],
      init_hands: page.init_hands || {},
      bottom_cards: page.bottom_cards || [],
      banker: page.banker ?? sc.banker,
      current_step: page.current_step || 0,
      step_results: page.step_results || [],
      setup_events: page.setup_events || [],
      play_script_end: page.play_script_end || sc.play_script_end,
      is_current: page.is_current,
      round_page_status: page.status,
      deal_round_no: page.deal_round_no,
    }
  })

  const fullTimeline = computed(() =>
    buildFullPlayTimeline(displayScenario.value?.full_play_sequence || []),
  )

  const bankerRole = computed(() => {
    const banker = displayScenario.value?.banker
    return banker != null && banker !== '' ? String(banker) : ''
  })

  const protagonistRole = computed(() => resolveScenarioProtagonistId(activeScenario.value))

  const bottomCards = computed(() => sortCardEnums(displayScenario.value?.bottom_cards || []))

  const resultSteps = computed(() => displayScenario.value?.step_results || [])

  const roleKeys = computed(() => {
    const hands = displayScenario.value?.init_hands || {}
    const devices = plan.value?.role_devices || {}
    return Array.from(new Set([...Object.keys(hands), ...Object.keys(devices)])).sort(
      (a, b) => Number(a) - Number(b),
    )
  })

  const roleDevices = computed(() => plan.value?.role_devices || {})

  const isPlannedDealView = computed(() => {
    const st = displayScenario.value?.round_page_status
    return st === 'planned' || st === 'pending'
  })

  const selectedStepResult = computed(() => {
    if (!selectedStepNo.value) return null
    return resultSteps.value.find((s) => s.step === selectedStepNo.value) || null
  })

  const selectedTimelineStep = computed(() => {
    if (!selectedStepNo.value) return null
    return fullTimeline.value.find((s) => s.step === selectedStepNo.value) || null
  })

  const selectedPlayAction = computed(() => {
    const result = selectedStepResult.value
    const timeline = selectedTimelineStep.value
    return String(result?.action || result?.command || timeline?.action || timeline?.command || '')
  })

  const selectedPlayCards = computed(() =>
    sortCardEnums(extractStepPlayedCards(selectedStepResult.value, selectedTimelineStep.value)),
  )

  const selectedPlayIsThrow = computed(() => selectedPlayAction.value === 'Btn_Throw')

  function roleBaseHand(role: string): string[] {
    const sc = displayScenario.value
    if (!sc?.init_hands) return []
    return sortCardEnums(sc.init_hands[role] || [])
  }

  function roleDeviceId(role: string): string {
    return roleDevices.value[role]?.device_id || '—'
  }

  function getStepResult(stepNo: number): TestGroupStepResult | null {
    return resultSteps.value.find((s) => s.step === stepNo) || null
  }

  function isStepExecuting(stepNo: number): boolean {
    const sc = displayScenario.value
    if (!sc || !stepNo) return false
    const result = getStepResult(stepNo)
    if (result?.status === 'current') return true
    return !!(sc.is_current && sc.current_step === stepNo)
  }

  function stepItemClass(step: ScenarioTimelineStep): Record<string, boolean> {
    const result = getStepResult(step.step)
    const status = result?.status || 'pending'
    const executing = isStepExecuting(step.step)
    return {
      'test-group-script-item--planned': isPlannedScriptSource(step.source),
      'test-group-script-item--extension': !isPlannedScriptSource(step.source),
      current: executing,
      executing,
      'status-done': status === 'done',
      'status-pending': status === 'pending' && !executing,
      'status-failed': status === 'failed',
      active: selectedStepNo.value === step.step && !executing,
    }
  }

  function syncActiveCase() {
    const p = plan.value
    if (!p?.scenarios.length) {
      activeCaseId.value = ''
      return
    }
    const selected = p.scenarios.find((s) => s.test_scenario_id === selectedScenarioId.value)
    if (selected?.test_case_id) {
      activeCaseId.value = selected.test_case_id
      return
    }
    activeCaseId.value = p.scenarios[0].test_case_id || planCases.value[0]?.id || ''
  }

  function syncRoundPageForScenario(scenarioId: string) {
    const sc = plan.value?.scenarios.find((s) => s.test_scenario_id === scenarioId)
    if (!sc) {
      selectedRoundPageNo.value = 1
      return
    }
    if (sc.is_current && sc.current_round_page > 0) {
      selectedRoundPageNo.value = sc.current_round_page
      return
    }
    selectedRoundPageNo.value = 1
  }

  function selectScenario(scenarioId: string) {
    selectedScenarioId.value = scenarioId
    selectedStepNo.value = 0
    scriptScrollStep.value = 0
    syncRoundPageForScenario(scenarioId)
    const sc = plan.value?.scenarios.find((s) => s.test_scenario_id === scenarioId)
    if (sc?.test_case_id) activeCaseId.value = sc.test_case_id
  }

  function selectPlanCase(caseId: string) {
    activeCaseId.value = caseId
    const list = plan.value?.scenarios.filter((s) => s.test_case_id === caseId) || []
    if (list.length && !list.some((s) => s.test_scenario_id === selectedScenarioId.value)) {
      selectScenario(list[0].test_scenario_id)
    }
  }

  function onRoundPageChange(roundPageNo: number) {
    selectedRoundPageNo.value = roundPageNo
    selectedStepNo.value = 0
    scriptScrollStep.value = 0
  }

  function selectPlayStep(stepNo: number) {
    selectedStepNo.value = selectedStepNo.value === stepNo ? 0 : stepNo
  }

  function scrollScriptToStep(stepNo: number) {
    if (!stepNo) return
    nextTick(() => {
      const root = scriptListRef.value
      if (!root) return
      const el = root.querySelector(`[data-script-step="${stepNo}"]`) as HTMLElement | null
      el?.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' })
    })
  }

  function followExecutingStep(stepNo: number, opts?: { forceSelect?: boolean }) {
    if (!stepNo) return
    const running = group.value?.status === 'running' && displayScenario.value?.is_current
    if (!running && !opts?.forceSelect) return
    if (stepNo !== scriptScrollStep.value || opts?.forceSelect) {
      scriptScrollStep.value = stepNo
      scrollScriptToStep(stepNo)
    }
    selectedStepNo.value = stepNo
  }

  async function loadPlan(silent = false) {
    const groupId = planViewGroupId.value || group.value?.id
    if (!groupId) return
    if (!silent) planLoading.value = true
    try {
      const { data } = await fetchTestGroupPlan(groupId)
      const prevId = selectedScenarioId.value
      const prevRound = selectedRoundPageNo.value
      plan.value = { ...data, role_devices: data.role_devices || {} }
      if (prevId && data.scenarios.some((s) => s.test_scenario_id === prevId)) {
        selectedScenarioId.value = prevId
      } else {
        const current = data.scenarios.find((s) => s.is_current) || data.scenarios[0]
        if (current) selectedScenarioId.value = current.test_scenario_id
      }
      syncActiveCase()
      const sc = data.scenarios.find((s) => s.test_scenario_id === selectedScenarioId.value)
      const maxRound = sc?.round_page_count || data.rounds_per_scenario || 1
      if (sc?.is_current && data.group_status === 'running' && sc.current_round_page > 0) {
        selectedRoundPageNo.value = sc.current_round_page
      } else if (prevRound >= 1 && prevRound <= maxRound) {
        selectedRoundPageNo.value = prevRound
      } else {
        selectedRoundPageNo.value = 1
      }
    } catch (e: unknown) {
      if (!silent) {
        const msg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
        ElMessage.error(typeof msg === 'string' ? msg : '加载测试计划失败')
      }
    } finally {
      if (!silent) planLoading.value = false
    }
  }

  async function loadHistory(silent = false) {
    const groupId = planViewGroupId.value || group.value?.id
    if (!groupId) return
    if (!silent) historyLoading.value = true
    try {
      const { data } = await fetchTestGroupHistory(groupId)
      history.value = { ...data, role_devices: data.role_devices || {} }
    } catch (e: unknown) {
      if (!silent) {
        const msg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
        ElMessage.error(typeof msg === 'string' ? msg : '加载测试历史失败')
      }
    } finally {
      if (!silent) historyLoading.value = false
    }
  }

  async function loadRuntime(silent = false) {
    const g = group.value
    if (!g) return
    if (!silent) runtimeLoading.value = true
    try {
      const { data } = await fetchTestGroupRuntime(g.id)
      runtimeData.value = data
      if (data.group) group.value = data.group
      if (data.group.status !== 'running') stopPolling()
    } catch (e: unknown) {
      if (!silent) {
        const msg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
        ElMessage.error(typeof msg === 'string' ? msg : '加载运行状态失败')
      }
    } finally {
      if (!silent) runtimeLoading.value = false
    }
  }

  function stopPolling() {
    if (pollTimer.value) {
      clearInterval(pollTimer.value)
      pollTimer.value = null
    }
  }

  function startPolling() {
    stopPolling()
    pollTimer.value = setInterval(async () => {
      if (pollInFlight.value) return
      pollInFlight.value = true
      try {
        if (tab.value === 'runtime') await loadRuntime(true)
        else if (tab.value === 'plan') await loadPlan(true)
      } finally {
        pollInFlight.value = false
      }
    }, 5000)
  }

  function openDetail(g: TestGroup, initialTab: 'plan' | 'runtime' | 'history' = 'plan') {
    group.value = g
    tab.value = initialTab
    plan.value = null
    history.value = null
    planViewGroupId.value = g.id
    selectedScenarioId.value = ''
    selectedStepNo.value = 0
    selectedRoundPageNo.value = 1
    scriptScrollStep.value = 0
    runtimeData.value = null
    stopPolling()
    loadPlan().then(() => {
      const step = displayScenario.value?.current_step || 0
      if (g.status === 'running' && step > 0) followExecutingStep(step, { forceSelect: true })
    })
    if (initialTab === 'history') loadHistory()
    if (g.status === 'running') {
      if (initialTab === 'runtime') loadRuntime()
      startPolling()
    }
  }

  function closeDetail() {
    stopPolling()
    plan.value = null
    history.value = null
    runtimeData.value = null
    planViewGroupId.value = ''
    selectedScenarioId.value = ''
    selectedStepNo.value = 0
    activeCaseId.value = ''
  }

  function onTabChange(name: string | number) {
    const n = String(name)
    if (n === 'history') {
      loadHistory()
      stopPolling()
      return
    }
    if (group.value?.status === 'running') {
      if (n === 'runtime') loadRuntime()
      startPolling()
      if (n === 'plan') {
        nextTick(() => {
          const step = displayScenario.value?.current_step || 0
          if (step > 0) followExecutingStep(step, { forceSelect: true })
        })
      }
    } else {
      stopPolling()
    }
  }

  watch(
    () => ({
      step: displayScenario.value?.current_step || 0,
      running:
        visible.value &&
        tab.value === 'plan' &&
        group.value?.status === 'running' &&
        !!displayScenario.value?.is_current,
    }),
    ({ step, running }) => {
      if (!running || !step) return
      followExecutingStep(step)
    },
  )

  return {
    tab,
    plan,
    planLoading,
    history,
    historyLoading,
    selectedStepNo,
    selectedRoundPageNo,
    scriptListRef,
    runtimeLoading,
    runtimeData,
    planCases,
    planCaseScenarios,
    caseGroupResults,
    activeCaseId,
    activeScenario,
    displayScenario,
    scenarioRoundPageCount,
    fullTimeline,
    bankerRole,
    protagonistRole,
    bottomCards,
    isPlannedDealView,
    roleKeys,
    selectedStepResult,
    selectedTimelineStep,
    selectedPlayAction,
    selectedPlayCards,
    selectedPlayIsThrow,
    roleBaseHand,
    roleDeviceId,
    getStepResult,
    isStepExecuting,
    stepItemClass,
    selectScenario,
    selectPlanCase,
    onRoundPageChange,
    selectPlayStep,
    loadPlan,
    loadHistory,
    loadRuntime,
    openDetail,
    closeDetail,
    onTabChange,
    stopPolling,
    formatAutomationBtn,
  }
}
