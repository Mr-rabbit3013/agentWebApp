import http from './http'
import type { TestGroupPlayScriptEnd } from './testGroups'

export interface MakeDealConfig {
  make_deal_api_url: string
  room_id: number
  razz_value: number
  banker: number
}

export interface MakeDealPreviewResult {
  payload: Record<string, unknown>
  scenario_title: string
  test_case_title: string
  init_hands_summary: Record<string, string[]>
  fill_meta?: MakeDealFillMeta
}

export interface MakeDealFillMeta {
  roles?: Record<string, {
    required_cards: string[]
    card_type: string
    minor_size: number
    library_item_id: number | null
    hand_count: number
  }>
  picked_items?: Array<{
    role: string
    card_type: string
    minor_size: number
    item_id: number
    cards: string
    combo_deal_ids?: number[]
    combo_enums?: string[]
  }>
}

export type MakeDealPickedItem = NonNullable<MakeDealFillMeta['picked_items']>[number]

export interface PlayScriptStep {
  step: number
  actor: string
  action: string
  cards: string[]
  card_type?: string | null
  minor_size?: number | null
  purpose?: string
  expected_result?: string
  source?: string
}

export interface MakeDealPlayScriptResult {
  scenario_title: string
  test_case_title: string
  lead_actor: string
  role_count: number
  scenario_steps: PlayScriptStep[]
  extension_steps: PlayScriptStep[]
  full_play_sequence: PlayScriptStep[]
  play_script_end?: TestGroupPlayScriptEnd
  lead_library_item?: MakeDealPickedItem | null
  lead_library_source?: string
  extension_note?: string
  drain_rounds?: number
  payload: Record<string, unknown>
  fill_meta?: MakeDealFillMeta
  init_hands_summary: Record<string, string[]>
}

export interface MakeDealStartResult {
  success: boolean
  message: string
  payload: Record<string, unknown>
  remote_response: Record<string, unknown>
  fill_meta?: MakeDealFillMeta
  init_hands_summary?: Record<string, string[]>
}

export function fetchMakeDealConfig() {
  return http.get<MakeDealConfig>('/makedeal/config')
}

export function previewMakeDeal(testScenarioId: string) {
  return http.post<MakeDealPreviewResult>('/makedeal/preview', {
    test_scenario_id: testScenarioId,
  })
}

export function previewPlayScript(testScenarioId: string) {
  return http.post<MakeDealPlayScriptResult>('/makedeal/play-script-preview', {
    test_scenario_id: testScenarioId,
  })
}

export function startMakeDeal(testScenarioId: string, opts?: { banker?: number; razz_value?: number }) {
  return http.post<MakeDealStartResult>('/makedeal/start', {
    test_scenario_id: testScenarioId,
    banker: opts?.banker,
    razz_value: opts?.razz_value,
  })
}
