import http from './http'

export interface AppIdRule {
  id: string
  app_id: string
  name: string
  description?: string
  test_rules: string[]
  created_at: string
}

export function fetchAppIdRules() {
  return http.get<AppIdRule[]>('/app-ids')
}

export function createAppIdRule(data: Omit<AppIdRule, 'id' | 'created_at'>) {
  return http.post<AppIdRule>('/app-ids', data)
}

export function updateAppIdRule(id: string, data: Partial<Omit<AppIdRule, 'id' | 'created_at'>>) {
  return http.put<AppIdRule>(`/app-ids/${id}`, data)
}

export function deleteAppIdRule(id: string) {
  return http.delete(`/app-ids/${id}`)
}

export function fetchAvailableRules() {
  return http.get<string[]>('/rule-pool')
}