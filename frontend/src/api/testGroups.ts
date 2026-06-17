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

export interface TestGroupAutoAssignResult {
  assigned_count: number
  virtual_created?: number
  groups: TestGroup[]
  message: string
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

export function autoAssignTestGroups(appId: string) {
  return http.post<TestGroupAutoAssignResult>('/test-groups/auto-assign', { app_id: appId })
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

export function startTestGroup(groupId: string) {
  return http.post<{ group: TestGroup; message: string }>(`/test-groups/${groupId}/start`)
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
