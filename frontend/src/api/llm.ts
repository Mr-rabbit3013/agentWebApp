import http from './http'

export interface HealthStatus {
  status: string
  service: string
  timestamp: string
}

export interface LLMTestRequest {
  prompt: string
  model?: string
  temperature?: number
  max_tokens?: number
}

export interface LLMTestResponse {
  model: string
  prompt: string
  response: string
  latency_ms: number
}

export function fetchHealth() {
  return http.get<HealthStatus>('/health')
}

export function runLLMTest(payload: LLMTestRequest) {
  return http.post<LLMTestResponse>('/llm/test', payload)
}
