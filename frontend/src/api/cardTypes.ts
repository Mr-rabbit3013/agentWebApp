import http from './http'

export interface CardTypeSummary {
  type: string
  name: string
  count: number
}

export interface CardTypeItem {
  id: number
  cards: string
  type: string
  minor_size: number
  major_shape: string
  type_value: string
  /** 前端扩展：是否已出过该牌型组合 */
  played?: boolean
}

export interface CardTypeListResponse {
  type: string
  name: string
  total: number
  page: number
  page_size: number
  minor_size: number | null
  minor_sizes: number[]
  items: CardTypeItem[]
}

export function fetchCardTypeSummary() {
  return http.get<CardTypeSummary[]>('/card-types/summary')
}

export function fetchCardTypeItems(
  cardType: string,
  params?: { page?: number; page_size?: number; minor_size?: number },
) {
  return http.get<CardTypeListResponse>(`/card-types/${cardType}`, { params })
}
