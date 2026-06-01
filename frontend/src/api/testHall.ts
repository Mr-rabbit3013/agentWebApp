import http from './http'

export interface TestCase {
  id: string
  title: string
  prompt: string
  expected: string
  pass: boolean | null
}

export interface TestSession {
  id: string
  app_id: string
  app_name: string
  test_cases: TestCase[]
}

export function fetchTestSession(appId: string) {
  return http.get<TestSession>(`/test-hall/session`, { params: { app_id: appId } })
}