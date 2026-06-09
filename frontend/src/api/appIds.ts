import http from './http'

export interface MatchSetupActionItem {
  step: number
  command: string
  cards: string[]
  purpose: string
}

export interface AppMatchSetup {
  config?: Record<string, unknown>
  setup_title?: string
  setup_summary?: string
  protagonist_actions: MatchSetupActionItem[]
  supporting_actions: MatchSetupActionItem[]
  verify_points?: string[]
  generated_at?: string
}

export interface AppIdRule {
  id: string
  app_id: string
  name: string
  description?: string
  test_rules: string[]
  match_setup?: AppMatchSetup | null
  created_at: string
}

export type AppIdRuleCreatePayload = Omit<AppIdRule, 'id' | 'created_at'> & {
  generate_match_setup?: boolean
}

export type AppIdRuleUpdatePayload = Partial<Omit<AppIdRule, 'id' | 'created_at'>> & {
  regenerate_match_setup?: boolean
}

export function fetchAppIdRules() {
  return http.get<AppIdRule[]>('/app-ids')
}

export function createAppIdRule(data: AppIdRuleCreatePayload) {
  return http.post<AppIdRule>('/app-ids', data)
}

export function updateAppIdRule(id: string, data: AppIdRuleUpdatePayload) {
  return http.put<AppIdRule>(`/app-ids/${id}`, data)
}

export function deleteAppIdRule(id: string) {
  return http.delete(`/app-ids/${id}`)
}

export function regenerateAppMatchSetup(id: string, hint = '') {
  return http.post<AppIdRule>(`/app-ids/${id}/generate-match-setup`, null, {
    params: hint ? { hint } : undefined,
  })
}

export function fetchAvailableRules() {
  return http.get<string[]>('/rule-pool')
}
