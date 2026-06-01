import http from './http'

export interface Document {
  id: string
  name: string
  description: string
  rules: string[]
  size: number
  uploaded_at: string
}

export interface DocumentsResponse {
  documents: Document[]
  total: number
}

export interface UploadPayload {
  app_id: string
  filename: string
  content: string
  description?: string
}

export function fetchDocuments(appId?: string) {
  return http.get<DocumentsResponse>('/documents', {
    params: appId ? { app_id: appId } : {},
  })
}

export function fetchDocumentContent(docId: string) {
  return http.get<{ id: string; content: string }>(`/documents/${docId}/content`)
}

export function uploadDocument(payload: UploadPayload) {
  return http.post<{ id: string; filename: string; file_size: number }>('/documents/upload', payload)
}