import http from './http'

/** LLM 生成类接口耗时较长（双次调用），与后端 llm_request_timeout 对齐 */
const LLM_HTTP_TIMEOUT_MS = 900_000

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

export interface AppDeckConfig {
  deck_count: 1 | 2
  hand_size: number
  bottom_size: number
}

export interface AppIdRule {
  id: string
  app_id: string
  name: string
  description?: string
  role_count: number
  deck_config?: AppDeckConfig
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
  return http.post<AppIdRule>('/app-ids', data, { timeout: LLM_HTTP_TIMEOUT_MS })
}

export function updateAppIdRule(id: string, data: AppIdRuleUpdatePayload) {
  return http.put<AppIdRule>(`/app-ids/${id}`, data, { timeout: LLM_HTTP_TIMEOUT_MS })
}

export function deleteAppIdRule(id: string) {
  return http.delete(`/app-ids/${id}`)
}

export function regenerateAppMatchSetup(id: string, hint = '') {
  return http.post<AppIdRule>(`/app-ids/${id}/generate-match-setup`, null, {
    params: hint ? { hint } : undefined,
    timeout: LLM_HTTP_TIMEOUT_MS,
  })
}

export function fetchAvailableRules() {
  return http.get<string[]>('/rule-pool')
}
