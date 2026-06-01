import http from './http'

export interface ModelConfig {
  id: string
  name: string
  provider: string
  model: string
  api_key_masked: string
  base_url: string
  organization: string
  temperature: number
  max_tokens: number
  top_p: number
  frequency_penalty: number
  presence_penalty: number
  timeout_seconds: number
  description: string
  is_default: boolean
  is_active: boolean
  created_at: string
  updated_at: string
}

export type ModelConfigPayload = {
  name: string
  provider: string
  model: string
  api_key?: string
  base_url?: string
  organization?: string
  temperature: number
  max_tokens: number
  top_p: number
  frequency_penalty: number
  presence_penalty: number
  timeout_seconds: number
  description?: string
  is_default?: boolean
  is_active?: boolean
}

export function fetchModelConfigs(keyword?: string) {
  return http.get<ModelConfig[]>('/model-configs', {
    params: keyword ? { keyword } : {},
  })
}

export function createModelConfig(data: ModelConfigPayload) {
  return http.post<ModelConfig>('/model-configs', data)
}

export function updateModelConfig(id: string, data: Partial<ModelConfigPayload>) {
  return http.put<ModelConfig>(`/model-configs/${id}`, data)
}

export function deleteModelConfig(id: string) {
  return http.delete(`/model-configs/${id}`)
}
