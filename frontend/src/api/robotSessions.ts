import http from './http'

/** Robot RPC 统一 envelope */
export interface RobotRpcResponse<T = unknown> {
  code: number
  message: string
  data: T | null
}

export interface RobotSessionStartData {
  session_id: string
  game_id: string
  device_id: string
  scenario_id: string
  robot_role_id: string
  game_device_id: string
  phase: string
  connection_status: string
}

export interface RobotSessionStatusData {
  session_id: string
  game_id: string
  phase: string
  robot_role_id: string
  scene_role_id: string
  device_id: string
  scenario_id: string
  current_step: number
  total_steps: number
  last_error: string
  mock_mode: boolean
  updated_at: string
  current_hand?: string[]
  initial_hand_count?: number
}

export interface RobotInitCommandData {
  session_id: string
  scenario_id: string
  scene_role_id: string
  robot_role_id: string
  init_command: {
    command_type: string
    setup_mode: string
    robot_role_id: string
    scene_role_id: string
    role_type: 'protagonist' | 'supporting'
    init_actions: Array<Record<string, unknown>>
    supporting_actions: Array<Record<string, unknown>>
    verify_points: string[]
  }
}

export interface RobotNextActionData {
  action_id: string
  step: number
  command: string
  cards: string[]
  card_type?: string | null
  minor_size?: number | null
  purpose: string
  game_device_id: string
  current_hand?: string[]
  action_cards_in_hand?: boolean
  missing_cards?: string[]
}

export interface MatchedLibraryItem {
  type: string
  item_id: number
  cards?: string
}

export interface RobotActionResultData {
  action_id: string
  recorded: boolean
  session_phase: string
  execution_step?: {
    step: number
    before: string
    after: string
    compare_result: string
  } | null
  current_hand?: string[]
  played_cards?: string[]
  matched_library_items?: MatchedLibraryItem[]
}

export interface RobotPerceptionData {
  session_id: string
  accepted: boolean
  need_action: boolean
  is_current_turn_role: boolean
  current_turn: string
  next_phase: string
}

export interface RobotExchangeEntry {
  id: number
  at: string
  label: string
  method: 'GET' | 'POST'
  request?: unknown
  response: unknown
  ok: boolean
}

export interface RobotMockTickData {
  session_id: string
  phase: string
  action: string
  detail: Record<string, unknown>
  completed: boolean
}

export interface RobotMockRunData {
  session_id: string
  ticks: RobotMockTickData[]
  final_phase: string
  actions_executed: number
}

export function startRobotSession(body: {
  device_id: string
  scenario_id: string
  robot_role_id: string
  game_device_id?: string
}) {
  return http.post<RobotRpcResponse<RobotSessionStartData>>('/robot-sessions/start', body)
}

export function fetchRobotSession(sessionId: string) {
  return http.get<RobotRpcResponse<RobotSessionStatusData>>(`/robot-sessions/${sessionId}`)
}

export function fetchRobotInitCommand(sessionId: string, robotRoleId: string) {
  return http.get<RobotRpcResponse<RobotInitCommandData>>(
    `/robot-sessions/${sessionId}/init-command`,
    { params: { robot_role_id: robotRoleId } },
  )
}

export function fetchNextAction(sessionId: string, robotRoleId: string) {
  return http.get<RobotRpcResponse<RobotNextActionData | null>>(
    `/robot-sessions/${sessionId}/next-action`,
    { params: { robot_role_id: robotRoleId } },
  )
}

export function reportActionResult(
  sessionId: string,
  actionId: string,
  body: {
    robot_role_id: string
    status?: 'success' | 'failed'
    before_snapshot?: Record<string, unknown>
    after_snapshot?: Record<string, unknown>
    robot_raw?: Record<string, unknown>
    compare_result?: string
    error?: string
  },
) {
  return http.post<RobotRpcResponse<RobotActionResultData>>(
    `/robot-sessions/${sessionId}/actions/${encodeURIComponent(actionId)}/result`,
    body,
  )
}

export function mockStartRobotSession(body: {
  scenario_id: string
  robot_role_id?: string
  device_id?: string
  game_device_id?: string
}) {
  return http.post<RobotRpcResponse<RobotSessionStartData>>('/robot-sessions/mock/start', body)
}

export interface RobotMockEnterTestMatchData {
  session_id: string
  game_id: string
  device_id: string
  scenario_id: string
  robot_role_id: string
  game_device_id: string
  phase: string
  make_deal: { success: boolean; message: string }
  worker_reconnected: boolean
}

export function mockEnterTestMatch(body: {
  device_id: string
  scenario_id?: string
  robot_role_id?: string
  game_device_id?: string
  trigger_make_deal?: boolean
  reconnect_worker?: boolean
}) {
  return http.post<RobotRpcResponse<RobotMockEnterTestMatchData>>(
    '/robot-sessions/mock/enter-test-match',
    body,
  )
}

export interface RobotEnterGameData extends RobotSessionStatusData {
  game_device_id: string
}

export function fetchEnterGameByDevice(deviceId: string) {
  return http.get<RobotRpcResponse<RobotEnterGameData>>('/robot-sessions/enter-game', {
    params: { device_id: deviceId },
  })
}

export interface RobotReadyGameData {
  session_id: string
  command_type: string
  setup_mode: string
  robot_role_id: string
  scene_role_id: string
  role_type: 'protagonist' | 'supporting'
  init_actions: Array<Record<string, unknown>>
  supporting_actions: Array<Record<string, unknown>>
  verify_points: string[]
}

export function fetchReadyGameByDevice(deviceId: string) {
  return http.get<RobotRpcResponse<RobotReadyGameData>>('/robot-sessions/ready-game', {
    params: { device_id: deviceId },
  })
}

export function mockRobotEnterGame(sessionId: string) {
  return http.post<RobotRpcResponse<RobotEnterGameData>>(`/robot-sessions/mock/${sessionId}/enter-game`)
}

export function mockRobotApplyInit(sessionId: string) {
  return http.post<RobotRpcResponse<RobotInitCommandData>>(`/robot-sessions/mock/${sessionId}/apply-init`)
}

export function mockRobotPerception(sessionId: string) {
  return http.post<RobotRpcResponse<RobotPerceptionData>>(`/robot-sessions/mock/${sessionId}/perception`)
}

export function mockRobotTick(sessionId: string) {
  return http.post<RobotRpcResponse<RobotMockTickData>>(`/robot-sessions/mock/${sessionId}/tick`)
}

export function mockRobotRun(sessionId: string, maxTicks = 200) {
  return http.post<RobotRpcResponse<RobotMockRunData>>(`/robot-sessions/mock/${sessionId}/run`, null, {
    params: { max_ticks: maxTicks },
  })
}

export function deleteRobotSession(sessionId: string) {
  return http.delete<RobotRpcResponse<{ session_id: string; cleared: boolean }>>(`/robot-sessions/${sessionId}`)
}
