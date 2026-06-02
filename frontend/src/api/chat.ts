import http from './http'

export interface ChatRecord {
  id: string
  session_id: string
  role: string
  content: string
  tokens: number
  latency_ms: number
  created_at: string
}

export interface ChatSession {
  id: string
  app_id: string
  title: string
  created_at: string
}

export interface StreamEvent {
  type: 'meta' | 'thinking' | 'answer' | 'done' | 'error'
  content?: string
  session_id?: string
  record_id?: string
  full_content?: string
  latency_ms?: number
}

export function streamChat(
  payload: { app_id: string; content: string; session_id?: string | null },
  onThinking: (token: string) => void,
  onAnswer: (token: string) => void,
  onDone: (fullContent: string, sessionId: string) => void,
  onError: (err: string) => void,
): AbortController {
  const controller = new AbortController()
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'

  fetch(`${base}/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      app_id: payload.app_id,
      content: payload.content,
      session_id: payload.session_id || null,
    }),
    signal: controller.signal,
  }).then(async (response) => {
    if (!response.ok) {
      onError(`HTTP ${response.status}`)
      return
    }
    const reader = response.body?.getReader()
    if (!reader) {
      onError('浏览器不支持流式读取')
      return
    }
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          try {
            const evt: StreamEvent = JSON.parse(line.slice(6))
            if (evt.type === 'thinking' && evt.content) {
              onThinking(evt.content)
            } else if (evt.type === 'answer' && evt.content) {
              onAnswer(evt.content)
            } else if (evt.type === 'done') {
              onDone(evt.full_content || '', evt.session_id || '')
            } else if (evt.type === 'error') {
              onError(evt.content || '未知错误')
            }
          } catch { /* skip */ }
        }
      }
    }
  }).catch((err) => {
    if (err.name !== 'AbortError') {
      onError(err.message)
    }
  })

  return controller
}

export function sendMessage(data: { app_id: string; content: string; session_id?: string | null }) {
  return http.post<ChatRecord>('/chat/send', data)
}

export function uploadChat(data: {
  app_id: string
  content: string
  session_id?: string | null
  file_content: string
  file_name: string
}) {
  return http.post<ChatRecord>('/chat/upload', data)
}

export function fetchSessions(appId: string) {
  return http.get<ChatSession[]>('/chat/sessions', { params: { app_id: appId } })
}

export function fetchRecords(sessionId: string) {
  return http.get<ChatRecord[]>(`/chat/sessions/${sessionId}/records`)
}

export function streamGenerateCases(
  payload: { app_id: string; content: string },
  onThinking: (token: string) => void,
  onAnswer: (token: string) => void,
  onDone: () => void,
  onError: (err: string) => void,
): AbortController {
  const controller = new AbortController()
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'

  fetch(`${base}/chat/generate-cases`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal: controller.signal,
  }).then(async (response) => {
    if (!response.ok) {
      onError(`HTTP ${response.status}`)
      return
    }
    const reader = response.body?.getReader()
    if (!reader) {
      onError('浏览器不支持流式读取')
      return
    }
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          try {
            const evt: StreamEvent = JSON.parse(line.slice(6))
            if (evt.type === 'thinking' && evt.content) {
              onThinking(evt.content)
            } else if (evt.type === 'answer' && evt.content) {
              onAnswer(evt.content)
            } else if (evt.type === 'done') {
              onDone()
            } else if (evt.type === 'error') {
              onError(evt.content || '未知错误')
            }
          } catch { /* skip */ }
        }
      }
    }
  }).catch((err) => {
    if (err.name !== 'AbortError') {
      onError(err.message)
    }
  })

  return controller
}