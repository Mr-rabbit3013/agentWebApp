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
  device_ids: string[]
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

export function startTestGroup(groupId: string) {
  return http.post<TestGroupStartResult>(`/test-groups/${groupId}/start`)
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
  current_scenario_id: string
  current_scenario_title: string
  bound_scenario_count: number
  members: TestGroupRuntimeMember[]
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
