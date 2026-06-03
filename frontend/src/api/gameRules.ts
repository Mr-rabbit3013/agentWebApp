import http from './http'

export interface GameRule {
  id: string
  app_id: string
  rule_name: string
  rule_type: string
  description: string
  content: string
  version: string
  is_active: boolean
  created_at: string
  updated_at: string
}

export function fetchGameRules(keyword?: string) {
  return http.get<GameRule[]>('/game-rules', { params: keyword ? { keyword } : {} })
}

export function fetchRulesByApp(appId: string) {
  return http.get<GameRule[]>(`/game-rules/by-app/${appId}`)
}

export function createGameRule(data: Omit<GameRule, 'id' | 'app_id' | 'created_at' | 'updated_at'>) {
  return http.post<GameRule>('/game-rules', data)
}

export function updateGameRule(id: string, data: Partial<Omit<GameRule, 'id' | 'created_at' | 'updated_at'>>) {
  return http.put<GameRule>(`/game-rules/${id}`, data)
}

export function deleteGameRule(id: string) {
  return http.delete(`/game-rules/${id}`)
}