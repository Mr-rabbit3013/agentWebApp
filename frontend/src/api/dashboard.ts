import http from './http'

export interface Device {
  id: string
  name: string
  hostname: string
  ip: string
  status: 'online' | 'offline'
  os: string
  cpu_usage: number
  memory_usage: number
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