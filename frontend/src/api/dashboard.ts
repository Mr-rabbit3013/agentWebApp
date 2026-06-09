import http from './http'

export interface Device {
  id: string
  device_id: string
  device_name: string
  ip: string
  port: number
  ws_url: string
  target_id: string
  status: string
  connection_status: string
  last_error: string
  registered_at: string
  last_seen_at: string
  subprocess_pid: number | null
  engine_core_available: boolean
}

export interface DashboardStats {
  total_devices: number
  online_devices: number
  offline_devices: number
  devices: Device[]
  total_pages: number
}

export function fetchDashboardStats(page: number = 1, pageSize: number = 10) {
  return http.get<DashboardStats>('/dashboard/stats', { params: { page, page_size: pageSize } })
}
