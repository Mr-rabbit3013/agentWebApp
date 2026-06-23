const CARD_ENUM_LABEL: Record<string, string> = {
  Card_R3: '3',
  Card_R4: '4',
  Card_R5: '5',
  Card_R6: '6',
  Card_R7: '7',
  Card_R8: '8',
  Card_R9: '9',
  Card_RX: '10',
  Card_RJ: 'J',
  Card_RQ: 'Q',
  Card_RK: 'K',
  Card_RA: 'A',
  Card_R2: '2',
  Card_BL: '小王',
  Card_RB: '大王',
}

const CARD_RANK_ORDER = ['3', '4', '5', '6', '7', '8', '9', 'X', 'J', 'Q', 'K', 'A', '2', 'BL', 'RB']

function cardEnumRank(card: string): string {
  if (card === 'Card_BL') return 'BL'
  if (card === 'Card_RB') return 'RB'
  return card.replace('Card_R', '').replace('Card_B', '')
}

export function sortCardEnums(cards: string[]): string[] {
  const rankIndex = (card: string) => {
    const idx = CARD_RANK_ORDER.indexOf(cardEnumRank(card))
    return idx >= 0 ? idx : CARD_RANK_ORDER.length
  }
  return [...cards].sort((a, b) => {
    const diff = rankIndex(a) - rankIndex(b)
    return diff !== 0 ? diff : a.localeCompare(b)
  })
}

export function formatCardEnum(card: string): string {
  return CARD_ENUM_LABEL[card] || card.replace('Card_', '')
}

export function isRedCardEnum(card: string): boolean {
  return card.startsWith('Card_R') || card === 'Card_RB'
}
