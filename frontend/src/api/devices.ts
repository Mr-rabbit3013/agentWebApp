import http from './http'

export interface ClientDevice {
  id: string
  device_id: string
  device_name: string
  ip: string
  port: number
  ws_url: string
  target_id: string
  status: string
  last_error: string
  extra: Record<string, unknown>
  registered_at: string
  last_seen_at: string
  connection_status: string
  engine_core_available: boolean
}

export interface UnregisterDeviceResponse {
  message: string
  device: ClientDevice
  subprocess_stopped: boolean
}

export function fetchDevices() {
  return http.get<ClientDevice[]>('/devices')
}

export function unregisterDevice(deviceId: string) {
  return http.post<UnregisterDeviceResponse>('/devices/unregister', { device_id: deviceId })
}

export interface SimulateRobotsResult {
  message: string
  devices: ClientDevice[]
  assigned_count: number
}

export interface ClearSimulatedResult {
  message: string
  removed_count: number
}

/** 模拟机器人加入（不建立真实 WS 连接） */
export function simulateRobots(data: {
  count?: number
  name_prefix?: string
  app_id?: string
}) {
  return http.post<SimulateRobotsResult>('/devices/simulate', {
    count: data.count ?? 1,
    name_prefix: data.name_prefix ?? 'mock-robot',
    app_id: data.app_id ?? '',
  })
}

/** 清除全部模拟机器人 */
export function clearSimulatedRobots() {
  return http.post<ClearSimulatedResult>('/devices/simulate/clear')
}

