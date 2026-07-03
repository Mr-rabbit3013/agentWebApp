import http from './http'

export interface TestGroupMember {
  id: string
  device_id: string
  device_name: string
  role_id: number
  join_order: number
  status: string
  joined_at: string
}

export interface BoundScenario {
  test_scenario_id: string
  test_case_id: string
  title: string
  test_case_title: string
  summary: string
  status: string
}

export interface TestGroupRoomSettings {
  room_id?: number | null
  game_device_id?: string
  razz_value?: number | null
  banker?: number | null
  room_name?: string
  mock_session_id?: string
  members_locked?: boolean
  stop_reason?: string
  stopped_by_device_id?: string
  rounds_per_scenario?: number
  deal_round_index?: number
  scenario_round_index?: number
}

export interface TestGroup {
  id: string
  app_id: string
  name: string
  status: 'forming' | 'ready' | 'running' | 'completed' | 'cancelled'
  role_count: number
  member_count: number
  test_case_id?: string | null
  test_scenario_id?: string | null
  test_scenario_title: string
  test_case_title: string
  bound_scenarios: BoundScenario[]
  settings?: TestGroupRoomSettings
  ready_at: string
  started_at: string
  created_at: string
  members: TestGroupMember[]
}

export interface AppScenarioLibraryItem {
  id: string
  test_case_id: string
  test_case_title: string
  title: string
  summary: string
  status: string
  created_at: string
  scenario_json?: Record<string, unknown>
}

export function fetchTestGroups(appId: string, includeCompleted = false) {
  return http.get<TestGroup[]>('/test-groups', {
    params: { app_id: appId, include_completed: includeCompleted },
  })
}

export function fetchAppScenarioLibrary(appId: string) {
  return http.get<AppScenarioLibraryItem[]>('/test-groups/scenario-library', {
    params: { app_id: appId },
  })
}

export function createTestGroupManually(data: {
  app_id: string
  device_ids?: string[]
  members?: { role_id: number; device_id: string }[]
  name?: string
}) {
  return http.post<TestGroup>('/test-groups/manual-create', data)
}

export function bindTestGroupScenarios(
  groupId: string,
  scenarios: { test_scenario_id: string; test_case_id?: string }[],
) {
  return http.post<TestGroup>(`/test-groups/${groupId}/bind-scenario`, { scenarios })
}

/** @deprecated 使用 bindTestGroupScenarios */
export function bindTestGroupScenario(
  groupId: string,
  data: { test_scenario_id: string; test_case_id?: string },
) {
  return bindTestGroupScenarios(groupId, [data])
}

export interface TestGroupStartSessionBrief {
  device_id: string
  role_id: number
  session_id: string
  worker_started: boolean
}

export interface TestGroupStartResult {
  group: TestGroup
  message: string
  sessions?: TestGroupStartSessionBrief[]
  workers_started?: number
  make_deal_success?: boolean
  make_deal_message?: string
}

/** 启动测试含造牌、多机器人会话与 worker 拉起，耗时可能远超默认 30s */
const TEST_GROUP_START_TIMEOUT_MS = 300_000

export function startTestGroup(groupId: string) {
  return http.post<TestGroupStartResult>(`/test-groups/${groupId}/start`, undefined, {
    timeout: TEST_GROUP_START_TIMEOUT_MS,
  })
}

export interface TestGroupRuntimeMember {
  role_id: number
  device_id: string
  device_name: string
  session_id: string
  worker_status: string
  worker_pid: number | null
  session_phase: string
  current_step: number
  total_steps: number
  last_error: string
  scenario_id: string
  scenario_title: string
}

export interface TestGroupRuntime {
  group: TestGroup
  started_at: string
  scenario_round_index: number
  deal_round_index: number
  rounds_per_scenario: number
  current_scenario_id: string
  current_scenario_title: string
  bound_scenario_count: number
  members: TestGroupRuntimeMember[]
}

export interface TestGroupScenarioCardTypePlan {
  type: string
  minor_size: number
  type_value_hint: string
}

export interface TestGroupPlayScriptEnd {
  extension_lead_actor: string
  scenario_last_throw_actor: string
  last_throw_actor: string
  last_throw_step?: number
  last_throw_card_type?: string
  has_extension?: boolean
  note?: string
}

export interface TestGroupScenarioRoundPage {
  page_no: number
  deal_round_index: number
  deal_round_no: number
  is_current: boolean
  is_completed: boolean
  status: 'pending' | 'preview' | 'running' | 'completed' | 'failed' | string
  banker: number | null
  init_hands: Record<string, string[]>
  bottom_cards: string[]
  full_play_sequence: Record<string, unknown>[]
  current_step: number
  step_results: TestGroupStepResult[]
  setup_events?: TestGroupSetupEvent[]
  play_script_end?: TestGroupPlayScriptEnd
}

export interface TestGroupScenarioPlanItem {
  test_scenario_id: string
  test_case_id: string
  test_case_title: string
  title: string
  summary: string
  status: string
  order_index: number
  is_current: boolean
  is_completed: boolean
  rounds_per_scenario: number
  round_page_count: number
  current_round_page: number
  round_pages: TestGroupScenarioRoundPage[]
  card_type_plan: TestGroupScenarioCardTypePlan
  play_sequence: Record<string, unknown>[]
  robot_script: Record<string, unknown>[]
  verify_points: string[]
  full_play_sequence: Record<string, unknown>[]
  banker: number | null
  protagonist_robot_id?: string
  init_hands: Record<string, string[]>
  bottom_cards: string[]
  current_step: number
  step_results: TestGroupStepResult[]
  setup_events?: TestGroupSetupEvent[]
  play_script_end?: TestGroupPlayScriptEnd
}

export interface TestGroupStepResult {
  step: number
  actor: string
  action: string
  command: string
  cards: string[]
  card_type: string
  minor_size?: number | null
  source: string
  purpose: string
  status: 'pending' | 'current' | 'done' | 'failed' | 'skipped'
  compare_result: string
  auto_skipped?: boolean
  auto_reason?: string
  device_id?: string
  before_snapshot?: Record<string, unknown>
  after_snapshot?: Record<string, unknown>
  before_screenshot_url?: string
  after_screenshot_url?: string
  result?: Record<string, unknown>
}

export interface TestGroupSetupEvent {
  order: number
  method: string
  actor: string
  device_id?: string
  session_id?: string
  status: 'done' | 'failed' | string
  message?: string
  screenshot_url?: string
  source?: string
  recorded_at?: string
}

export interface TestGroupRoleDevice {
  device_id: string
  device_name: string
}

export interface TestGroupPlan {
  group_id: string
  group_name: string
  group_status: string
  scenario_round_index: number
  deal_round_index: number
  rounds_per_scenario: number
  current_deal_round_no: number
  make_deal_rules: string
  role_devices: Record<string, TestGroupRoleDevice>
  run_records?: TestGroupRunRecord[]
  scenarios: TestGroupScenarioPlanItem[]
}

export interface TestGroupRunRecord {
  page_no?: number
  scenario_index?: number
  scenario_id?: string
  deal_round_index?: number
  deal_round_no?: number
  status?: string
  archived_at?: string
  banker?: number | null
  protagonist_robot_id?: string
  init_hands?: Record<string, string[]>
  bottom_cards?: string[]
  full_play_sequence?: Record<string, unknown>[]
  step_results?: TestGroupStepResult[]
  setup_events?: TestGroupSetupEvent[]
  current_step?: number
}

export function fetchTestGroupPlan(groupId: string) {
  return http.get<TestGroupPlan>(`/test-groups/${groupId}/plan`)
}

export interface TestGroupHistoryCardTypePlan {
  type: string
  minor_size?: number
}

export interface TestGroupHistoryEntry {
  key: string
  scenario_id: string
  scenario_index: number
  scenario_title: string
  test_case_title: string
  test_case_id: string
  deal_round_index: number
  deal_round_no: number
  status: string
  archived_at: string
  data_lost: boolean
  card_type_plan: TestGroupHistoryCardTypePlan
  full_play_sequence: Record<string, unknown>[]
  step_results: TestGroupStepResult[]
  setup_events: TestGroupSetupEvent[]
  run_records: TestGroupRunRecord[]
  play_script_end?: TestGroupPlayScriptEnd
}

export interface TestGroupHistory {
  group_id: string
  group_name: string
  group_status: string
  role_devices: Record<string, TestGroupRoleDevice>
  entries: TestGroupHistoryEntry[]
}

export function fetchTestGroupHistory(groupId: string) {
  return http.get<TestGroupHistory>(`/test-groups/${groupId}/history`)
}

export function fetchTestGroupRuntime(groupId: string) {
  return http.get<TestGroupRuntime>(`/test-groups/${groupId}/runtime`)
}

export function stopTestGroup(groupId: string, reason = '') {
  return http.post<{ group: TestGroup; message: string; workers_disconnected: number }>(
    `/test-groups/${groupId}/stop`,
    { reason: reason || '手动中断' },
  )
}

export function cancelTestGroup(groupId: string) {
  return http.post<TestGroup>(`/test-groups/${groupId}/cancel`)
}

export function deleteTestGroup(groupId: string) {
  return http.delete<{ id: string; deleted: boolean }>(`/test-groups/${groupId}`)
}

export function updateTestGroupSettings(
  groupId: string,
  data: {
    name?: string
    room?: TestGroupRoomSettings
    members?: { role_id: number; device_id: string }[]
  },
) {
  return http.patch<TestGroup>(`/test-groups/${groupId}/settings`, data)
}
