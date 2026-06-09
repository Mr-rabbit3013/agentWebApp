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
