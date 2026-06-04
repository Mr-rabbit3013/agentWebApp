/** 与后端 app.core.automation_enums 保持一致 */

export const BTN_ENUM_LABELS: Record<string, string> = {
  Btn_CallLord: '叫地主',
  Btn_NoCall: '不叫',
  Btn_Pass: '不出',
  Btn_Double: '加倍',
  Btn_SuperDouble: '超级加倍',
  Btn_ShowCards: '明牌',
  Btn_RobeLord: '抢地主',
  Btn_NoAfford: '要不起',
  Btn_Throw: '出牌',
  Btn_Tips: '提示',
  Btn_Ready: '准备',
  Btn_Start: '开始',
  Btn_Quit: '退出',
  Btn_Hosting: '托管',
  Btn_Cancel: '取消',
  Btn_Confirm: '确定',
}

export const CARD_ENUM_LABELS: Record<string, string> = {
  Card_RA: '红A',
  Card_BA: '黑A',
  Card_R2: '红2',
  Card_B2: '黑2',
  Card_R3: '红3',
  Card_B3: '黑3',
  Card_R4: '红4',
  Card_B4: '黑4',
  Card_R5: '红5',
  Card_B5: '黑5',
  Card_R6: '红6',
  Card_B6: '黑6',
  Card_R7: '红7',
  Card_B7: '黑7',
  Card_R8: '红8',
  Card_B8: '黑8',
  Card_R9: '红9',
  Card_B9: '黑9',
  Card_RX: '红10',
  Card_BX: '黑10',
  Card_RJ: '红J',
  Card_BJ: '黑J',
  Card_RQ: '红Q',
  Card_BQ: '黑Q',
  Card_RK: '红K',
  Card_BK: '黑K',
  Card_BL: '小王',
  Card_RB: '大王',
}

export function formatAutomationCards(cards: unknown): string {
  if (cards == null) return '—'
  if (Array.isArray(cards)) {
    if (!cards.length) return '（空）'
    return cards.map((c) => CARD_ENUM_LABELS[String(c)] || String(c)).join('、')
  }
  const s = String(cards).trim()
  if (!s) return '（空）'
  return s.split(/[,，\s]+/).filter(Boolean).map((c) => CARD_ENUM_LABELS[c] || c).join('、')
}

export function formatAutomationBtn(code: unknown): string {
  if (code == null || code === '') return '—'
  const s = String(code)
  return BTN_ENUM_LABELS[s] || s
}
