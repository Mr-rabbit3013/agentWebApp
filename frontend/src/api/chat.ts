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

export interface ScenarioBoundaryTag {
  tag_id: string
  label: string
  category?: string
  focus?: string
  suppress_pattern?: string
}

export interface StreamEvent {
  type: 'thinking' | 'answer' | 'active' | 'follow' | 'special' | 'scenario' | 'progress' | 'meta' | 'planner' | 'done' | 'error' | 'tag_error'
  content?: string
  variant?: string
  test_case_id?: string
  tags?: ScenarioBoundaryTag[]
  completed?: number
  total?: number
  case_count?: number
  phase?: string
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
    body: JSON.stringify({ app_id: payload.app_id, content: payload.content, session_id: payload.session_id || null }),
    signal: controller.signal,
  }).then(async (response) => {
    if (!response.ok) { onError(`HTTP ${response.status}`); return }
    const reader = response.body?.getReader()
    if (!reader) { onError('浏览器不支持流式读取'); return }
    const decoder = new TextDecoder(); let buffer = ''
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n'); buffer = lines.pop() || ''
      for (const line of lines) {
            if (line.startsWith('data: ')) {
          try {
            const evt: StreamEvent = JSON.parse(line.slice(6))
            if (evt.type === 'thinking' && evt.content) onThinking(evt.content)
            else if (evt.type === 'answer' && evt.content) onAnswer(evt.content)
            else if (evt.type === 'done') onDone(evt.full_content || '', evt.session_id || '')
            else if (evt.type === 'error') onError(evt.content || '')
          } catch { /* skip */ }
        }
      }
    }
  }).catch((err) => { if (err.name !== 'AbortError') onError(err.message) })
  return controller
}

export function sendMessage(data: { app_id: string; content: string; session_id?: string | null }) {
  return http.post<ChatRecord>('/chat/send', data)
}

export function uploadChat(data: { app_id: string; content: string; session_id?: string | null; file_content: string; file_name: string }) {
  return http.post<ChatRecord>('/chat/upload', data)
}

export function fetchSessions(appId: string) {
  return http.get<ChatSession[]>('/chat/sessions', { params: { app_id: appId } })
}

export function fetchRecords(sessionId: string) {
  return http.get<ChatRecord[]>(`/chat/sessions/${sessionId}/records`)
}

export function streamGenerateCases(
  payload: { app_id: string; content: string; hint?: string },
  onActive: (token: string) => void,
  onFollow: (token: string) => void,
  onSpecial: (token: string) => void,
  onDone: () => void,
  onError: (err: string) => void,
  onMeta?: (phase: string) => void,
): AbortController {
  const controller = new AbortController()
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'
  fetch(`${base}/chat/generate-cases`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ app_id: payload.app_id, content: payload.content, hint: payload.hint || '' }), signal: controller.signal,
  }).then(async (response) => {
    if (!response.ok) {
      const text = await response.text()
      try {
        const j = JSON.parse(text)
        onError(j.detail || `HTTP ${response.status}`)
      } catch {
        onError(`HTTP ${response.status}`)
      }
      return
    }
    const reader = response.body?.getReader()
    if (!reader) { onError('浏览器不支持流式读取'); return }
    const decoder = new TextDecoder(); let buffer = ''
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n'); buffer = lines.pop() || ''
      for (const line of lines) {
        if (!line || line.startsWith(':')) continue
        if (line.startsWith('data: ')) {
          try {
            const evt: StreamEvent = JSON.parse(line.slice(6))
            if (evt.type === 'meta' && evt.phase) onMeta?.(evt.phase)
            else if (evt.type === 'active' && evt.content) onActive(evt.content)
            else if (evt.type === 'follow' && evt.content) onFollow(evt.content)
            else if (evt.type === 'special' && evt.content) onSpecial(evt.content)
            else if (evt.type === 'done') onDone()
            else if (evt.type === 'error') onError(evt.content || '生成失败')
          } catch { /* skip */ }
        }
      }
    }
  }).catch((err) => { if (err.name !== 'AbortError') onError(err.message) })
  return controller
}

export function importTestCases(appId: string, items: Record<string, any>[]) {
  return http.post<{ imported: number; ids: string[] }>('/chat/import-test-cases', { app_id: appId, items })
}

export function streamGenerateScenario(
  payload: { app_id: string; test_case_ids: string[]; hint?: string },
  handlers: {
    onMeta?: (total: number, caseCount: number, phase?: string) => void
    onPlanner?: (testCaseId: string, tags: ScenarioBoundaryTag[]) => void
    onProgress?: (completed: number, total: number) => void
    onScenario: (testCaseId: string, variant: string, content: string) => void
    onTagError?: (message: string) => void
    onDone: () => void
    onError: (err: string) => void
  },
): AbortController {
  const controller = new AbortController()
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'
  fetch(`${base}/chat/generate-scenario`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      app_id: payload.app_id,
      test_case_ids: payload.test_case_ids,
      hint: payload.hint || '',
    }),
    signal: controller.signal,
  }).then(async (response) => {
    if (!response.ok) {
      const text = await response.text()
      try {
        const j = JSON.parse(text)
        onError(j.detail || `HTTP ${response.status}`)
      } catch {
        onError(`HTTP ${response.status}`)
      }
      return
    }
    const reader = response.body?.getReader()
    if (!reader) { onError('浏览器不支持流式读取'); return }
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
            if (evt.type === 'meta' && evt.total != null) {
              handlers.onMeta?.(evt.total, evt.case_count ?? 0, evt.phase)
            } else if (evt.type === 'planner' && evt.test_case_id && evt.tags) {
              handlers.onPlanner?.(evt.test_case_id, evt.tags)
            } else if (evt.type === 'progress' && evt.completed != null && evt.total != null) {
              handlers.onProgress?.(evt.completed, evt.total)
            } else if (evt.type === 'scenario' && evt.content && evt.test_case_id) {
              handlers.onScenario(evt.test_case_id, evt.variant || 'tag_1', evt.content)
            } else if (evt.type === 'tag_error' && evt.content) {
              handlers.onTagError?.(evt.content)
            } else if (evt.type === 'done') handlers.onDone()
            else if (evt.type === 'error') handlers.onError(evt.content || '')
          } catch { /* skip */ }
        }
      }
    }
  }).catch((err) => { if (err.name !== 'AbortError') handlers.onError(err.message) })
  return controller
}