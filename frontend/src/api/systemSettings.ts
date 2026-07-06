import http from './http'

export interface TestDataStats {
  test_cases: number
  test_scenarios: number
  test_groups: number
  card_type_played: number
  running_test_groups: number
}

export interface PurgeTestDataResult {
  deleted_test_cases: number
  deleted_test_scenarios: number
  deleted_test_groups: number
  deleted_card_type_played: number
  cleared_robot_sessions: number
  message: string
}

export function fetchTestDataStats() {
  return http.get<TestDataStats>('/system-settings/test-data-stats')
}

export function purgeTestData() {
  return http.post<PurgeTestDataResult>('/system-settings/purge-test-data')
}
