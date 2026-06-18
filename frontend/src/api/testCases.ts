import http from './http'

export interface AppTestCase {
  id: string
  app_id: string
  title: string
  prompt: string
  expected: string
  status: string
  priority: number
  tags: string[]
  created_at: string
  scenario_count: number
}

export interface ScenarioExecutionStep {
  step: number
  before: string
  after: string
  compare_result: string
}

export interface TestScenario {
  id: string
  test_case_id: string
  app_id: string
  title: string
  summary: string
  scenario_json: Record<string, unknown>
  status: string
  created_at: string
  execution_steps: ScenarioExecutionStep[]
}

export interface TestCaseDetail extends AppTestCase {
  scenarios: TestScenario[]
}

export function fetchTestCasesByApp(appId: string) {
  return http.get<AppTestCase[]>('/test-cases', { params: { app_id: appId } })
}

export function fetchTestCaseDetail(caseId: string) {
  return http.get<TestCaseDetail>(`/test-cases/${caseId}`)
}

export function createTestScenario(
  caseId: string,
  data: {
    app_id: string
    test_case_id: string
    scenario_json: Record<string, unknown>
    scenario_raw?: string
    title?: string
    summary?: string
  },
) {
  return http.post<TestScenario>(`/test-cases/${caseId}/scenarios`, data)
}

export function deleteTestScenario(caseId: string, scenarioId: string) {
  return http.delete<{ message: string; id: string; case_id: string }>(
    `/test-cases/${caseId}/scenarios/${scenarioId}`,
  )
}

export function deleteTestCase(caseId: string) {
  return http.delete(`/test-cases/${caseId}`)
}

export interface TestReportSummary {
  total_cases: number
  cases_with_scenario: number
  cases_without_scenario: number
  total_scenarios: number
  case_status: Record<string, number>
}

export interface TestReport {
  app_id: string
  app_name: string
  generated_at: string
  summary: TestReportSummary
  rows: Array<{
    case_id: string
    title: string
    status: string
    prompt: string
    expected: string
    tags: string[]
    created_at: string
    scenario_count: number
    scenarios: Array<{
      id: string
      title: string
      summary: string
      status: string
      created_at: string
      robot_step_count: number
      has_backend_payload: boolean
    }>
  }>
  csv_content: string
}

export function fetchTestReport(appId: string) {
  return http.get<TestReport>('/test-cases/report', { params: { app_id: appId } })
}

export function getTestReportCsvDownloadUrl(appId: string) {
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'
  return `${base}/test-cases/report/download?app_id=${encodeURIComponent(appId)}`
}

export function getTestReportJsonDownloadUrl(appId: string) {
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'
  return `${base}/test-cases/report/download-json?app_id=${encodeURIComponent(appId)}`
}

export function batchResetScenariosForRerun(appId: string) {
  return http.post<{ deleted_scenarios: number; reset_cases: number; message: string }>(
    '/test-cases/batch-reset',
    {},
    { params: { app_id: appId, clear_scenarios: true, reset_case_status: true } },
  )
}
