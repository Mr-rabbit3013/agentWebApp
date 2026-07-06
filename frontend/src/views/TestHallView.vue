<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Upload, Document, Refresh, Promotion, Close,
  Collection, ArrowDown, ArrowUp, InfoFilled,
  DataAnalysis, RefreshRight, Download, Plus, Delete, Setting,
} from '@element-plus/icons-vue'
import { marked } from 'marked'
import { fetchAppIdRules, type AppIdRule } from '@/api/appIds'
import { fetchDocuments, uploadDocumentFile, deleteDocument, type Document as AppDocument } from '@/api/documents'
import { fetchRulesByApp, type GameRule } from '@/api/gameRules'
import {
  fetchSessions, fetchRecords, streamChat, streamGenerateCases, streamGenerateScenario,
  importTestCases, type ChatRecord,
} from '@/api/chat'
import {
  fetchTestCasesByApp,
  fetchTestCaseDetail,
  createTestScenario,
  deleteTestScenario,
  deleteTestCase,
  fetchTestReport,
  batchResetScenariosForRerun,
  getTestReportCsvDownloadUrl,
  getTestReportJsonDownloadUrl,
  type AppTestCase,
  type TestCaseDetail,
  type TestReport,
} from '@/api/testCases'
import {
  fetchCardTypeSummary,
  fetchCardTypeItems,
  type CardTypeSummary,
  type CardTypeItem,
} from '@/api/cardTypes'
import { formatAutomationBtn, formatAutomationCards } from '@/constants/automationEnums'
import {
  bindTestGroupScenarios,
  cancelTestGroup,
  createTestGroupManually,
  deleteTestGroup,
  fetchAppScenarioLibrary,
  fetchTestGroupHistory,
  fetchTestGroupPlan,
  fetchTestGroupRuntime,
  fetchTestGroups,
  startTestGroup,
  stopTestGroup,
  updateTestGroupSettings,
  type AppScenarioLibraryItem,
  type TestGroup,
  type TestGroupHistory,
  type TestGroupPlan,
  type TestGroupStepResult,
  type TestGroupRuntime,
  type TestGroupRoomSettings,
} from '@/api/testGroups'
import TestGroupHistoryPanel from '@/components/TestGroupHistoryPanel.vue'
import TestGroupHistoryTab from '@/components/TestGroupHistoryTab.vue'
import { buildHistoryRecordsForView, resolveScenarioProtagonistId } from '@/utils/testGroupHistoryRecords'
import {
  timelineStepLabel as playTimelineStepLabel,
} from '@/utils/testGroupPlan'
import {
  fetchMakeDealConfig,
  previewMakeDeal,
  previewPlayScript,
  startMakeDeal,
  type MakeDealConfig,
  type MakeDealPlayScriptResult,
  type MakeDealPreviewResult,
} from '@/api/makedeal'
import {
  fetchNextAction,
  fetchRobotInitCommand,
  fetchRobotSession,
  mockRobotApplyInit,
  mockRobotEnterGame,
  mockRobotPerception,
  mockRobotRun,
  mockRobotTick,
  mockStartRobotSession,
  reportActionResult,
  startRobotSession,
  type RobotExchangeEntry,
  type RobotMockRunData,
  type RobotNextActionData,
  type RobotSessionStartData,
  type RobotSessionStatusData,
} from '@/api/robotSessions'
import { clearSimulatedRobots, fetchDevices, simulateRobots, type ClientDevice } from '@/api/devices'
import {
  manualGroupMembersPayload,
  manualGroupRoleIds,
  useManualGroupRoleBinding,
} from '@/composables/useManualGroupRoleBinding'

const route = useRoute()
const router = useRouter()

const apps = ref<AppIdRule[]>([])
const selectedAppId = ref('')
const selectedApp = ref<AppIdRule | null>(null)
const appDocuments = ref<AppDocument[]>([])
const appTestCases = ref<AppTestCase[]>([])
const docsLoading = ref(false)
const casesLoading = ref(false)
const appGameRules = ref<GameRule[]>([])
const rulesLoading = ref(false)
const resourceRulesDocsTab = ref<'rules' | 'docs'>('rules')

const cardTypeList = ref<CardTypeSummary[]>([])
const cardTypesLoading = ref(false)

// ---- 牌型详情弹框 ----
const cardTypeDetailVisible = ref(false)
const cardTypeDetailMeta = ref<CardTypeSummary | null>(null)
const cardTypeDetailItems = ref<CardTypeItem[]>([])
const cardTypeDetailLoading = ref(false)
const cardTypeDetailTotal = ref(0)
const cardTypeDetailPage = ref(1)
const cardTypeDetailPageSize = ref(50)
const cardTypeDetailMinorSize = ref<number | undefined>(undefined)
const cardTypeDetailMinorSizes = ref<number[]>([])
const cardTypePlayedFilter = ref<'all' | 'played' | 'unplayed'>('all')

/** 牌型组合出牌次数：appId -> cardType -> itemId -> count */
const CARD_PLAYED_STORAGE = 'agent_card_type_played'

type PlayedCountStore = Record<string, Record<string, Record<string, number>>>

function normalizePlayedValue(value: unknown): number {
  if (typeof value === 'number' && Number.isFinite(value)) return Math.max(0, Math.floor(value))
  if (value === true) return 1
  return 0
}

function readPlayedStore(): PlayedCountStore {
  try {
    const raw = localStorage.getItem(CARD_PLAYED_STORAGE)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as Record<string, Record<string, Record<string, unknown>>>
    const store: PlayedCountStore = {}
    for (const appId of Object.keys(parsed)) {
      store[appId] = {}
      for (const cardType of Object.keys(parsed[appId] || {})) {
        store[appId][cardType] = {}
        for (const itemId of Object.keys(parsed[appId][cardType] || {})) {
          const count = normalizePlayedValue(parsed[appId][cardType][itemId])
          if (count > 0) store[appId][cardType][itemId] = count
        }
      }
    }
    return store
  } catch {
    return {}
  }
}

function writePlayedStore(store: PlayedCountStore) {
  localStorage.setItem(CARD_PLAYED_STORAGE, JSON.stringify(store))
}

function getItemPlayedCount(cardType: string, itemId: number): number {
  const appId = selectedAppId.value
  if (!appId) return 0
  const store = readPlayedStore()
  return store[appId]?.[cardType]?.[String(itemId)] || 0
}

function isItemPlayed(cardType: string, itemId: number): boolean {
  return getItemPlayedCount(cardType, itemId) > 0
}

function incrementItemPlayedCount(cardType: string, itemId: number, delta = 1) {
  const appId = selectedAppId.value
  if (!appId || delta <= 0) return
  const store = readPlayedStore()
  if (!store[appId]) store[appId] = {}
  if (!store[appId][cardType]) store[appId][cardType] = {}
  const key = String(itemId)
  store[appId][cardType][key] = (store[appId][cardType][key] || 0) + delta
  writePlayedStore(store)
  playedRevision.value += 1
  refreshCardTypePlayedCounts()
}

function markMatchedLibraryItems(items: Array<{ type: string; item_id: number }>) {
  if (!items.length) return
  for (const item of items) {
    incrementItemPlayedCount(item.type, item.item_id, 1)
  }
}

function setItemPlayed(cardType: string, itemId: number, played: boolean) {
  const appId = selectedAppId.value
  if (!appId) return
  const store = readPlayedStore()
  if (!store[appId]) store[appId] = {}
  if (!store[appId][cardType]) store[appId][cardType] = {}
  const key = String(itemId)
  if (played) {
    if (!(store[appId][cardType][key] > 0)) {
      store[appId][cardType][key] = 1
    }
  } else {
    delete store[appId][cardType][key]
  }
  writePlayedStore(store)
  playedRevision.value += 1
  refreshCardTypePlayedCounts()
}

function countPlayedInType(cardType: string): number {
  const appId = selectedAppId.value
  if (!appId) return 0
  const bucket = readPlayedStore()[appId]?.[cardType]
  if (!bucket) return 0
  return Object.values(bucket).reduce((sum, n) => sum + (n || 0), 0)
}

const cardTypePlayedCounts = ref<Record<string, number>>({})
const playedRevision = ref(0)

function refreshCardTypePlayedCounts() {
  const next: Record<string, number> = {}
  for (const ct of cardTypeList.value) {
    next[ct.type] = countPlayedInType(ct.type)
  }
  cardTypePlayedCounts.value = next
}

const cardTypeDetailItemsDisplay = computed(() => {
  void playedRevision.value
  let rows = cardTypeDetailItems.value.map((row) => ({
    ...row,
    played: isItemPlayed(row.type, row.id),
    playCount: getItemPlayedCount(row.type, row.id),
  }))
  if (cardTypePlayedFilter.value === 'played') {
    rows = rows.filter((r) => r.played)
  } else if (cardTypePlayedFilter.value === 'unplayed') {
    rows = rows.filter((r) => !r.played)
  }
  return rows
})

function toggleItemPlayed(row: CardTypeItem & { played?: boolean }, played: boolean) {
  setItemPlayed(row.type, row.id, played)
}

const MINOR_SIZE_LABELS: Record<number, string> = {
  0: '不带牌',
  1: '带单张',
  2: '带对子',
  3: '带三张',
  4: '带四张',
  5: '带五张',
  6: '带六张',
  8: '带八张',
}

function minorSizeLabel(size: number): string {
  return MINOR_SIZE_LABELS[size] ?? `minor_size=${size}`
}

async function loadCardTypeSummary() {
  cardTypesLoading.value = true
  try {
    const { data } = await fetchCardTypeSummary()
    cardTypeList.value = Array.isArray(data) ? data : []
    refreshCardTypePlayedCounts()
  } catch {
    cardTypeList.value = []
  } finally {
    cardTypesLoading.value = false
  }
}

async function loadCardTypeDetail() {
  if (!cardTypeDetailMeta.value) return
  cardTypeDetailLoading.value = true
  try {
    const params: { page: number; page_size: number; minor_size?: number } = {
      page: cardTypeDetailPage.value,
      page_size: cardTypeDetailPageSize.value,
    }
    if (cardTypeDetailMinorSize.value !== undefined) {
      params.minor_size = cardTypeDetailMinorSize.value
    }
    const { data } = await fetchCardTypeItems(cardTypeDetailMeta.value.type, params)
    cardTypeDetailItems.value = data.items || []
    cardTypeDetailTotal.value = data.total
    cardTypeDetailMinorSizes.value = data.minor_sizes || []
  } catch {
    cardTypeDetailItems.value = []
    cardTypeDetailTotal.value = 0
    ElMessage.warning('加载牌型列表失败')
  } finally {
    cardTypeDetailLoading.value = false
  }
}

function openCardTypeDetail(ct: CardTypeSummary) {
  cardTypeDetailMeta.value = ct
  cardTypeDetailPage.value = 1
  cardTypeDetailMinorSize.value = undefined
  cardTypePlayedFilter.value = 'all'
  cardTypeDetailVisible.value = true
  loadCardTypeDetail()
}

function onCardTypePageChange(page: number) {
  cardTypeDetailPage.value = page
  loadCardTypeDetail()
}

function onCardTypePageSizeChange(size: number) {
  cardTypeDetailPageSize.value = size
  cardTypeDetailPage.value = 1
  loadCardTypeDetail()
}

function onCardTypeMinorSizeChange(size: number | null | undefined) {
  cardTypeDetailMinorSize.value = size ?? undefined
  cardTypeDetailPage.value = 1
  loadCardTypeDetail()
}

// ---- 规则详情弹框 ----
const ruleDetailVisible = ref(false)
const ruleDetailRule = ref<GameRule | null>(null)
const ruleDetailHtml = computed(() => {
  if (!ruleDetailRule.value) return ''
  return marked(ruleDetailRule.value.content || '（无内容）')
})

function openRuleDetail(rule: GameRule) {
  ruleDetailRule.value = rule
  ruleDetailVisible.value = true
}

async function loadTestCases() {
  if (!selectedAppId.value) {
    appTestCases.value = []
    return
  }
  casesLoading.value = true
  try {
    const { data } = await fetchTestCasesByApp(selectedAppId.value)
    appTestCases.value = Array.isArray(data) ? data.map(normalizeTestCase) : []
  } catch {
    appTestCases.value = []
  } finally {
    casesLoading.value = false
  }
}

async function loadAppResources() {
  if (!selectedAppId.value) {
    appDocuments.value = []
    appGameRules.value = []
    appTestCases.value = []
    return
  }
  docsLoading.value = true
  rulesLoading.value = true
  casesLoading.value = true
  try {
    const [docsRes, rulesRes, casesRes] = await Promise.all([
      fetchDocuments(selectedAppId.value),
      fetchRulesByApp(selectedAppId.value),
      fetchTestCasesByApp(selectedAppId.value),
    ])
    appDocuments.value = docsRes.data.documents || []
    appGameRules.value = Array.isArray(rulesRes.data) ? rulesRes.data : []
    appTestCases.value = Array.isArray(casesRes.data) ? casesRes.data.map(normalizeTestCase) : []
  } catch {
    appDocuments.value = []
    appGameRules.value = []
    appTestCases.value = []
  } finally {
    docsLoading.value = false
    rulesLoading.value = false
    casesLoading.value = false
  }
}

async function removeTestCase(caseId: string) {
  try {
    await deleteTestCase(caseId)
    appTestCases.value = appTestCases.value.filter((c) => c.id !== caseId)
    ElMessage.success('已删除测试用例')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  }
}

const CASE_STATUS_LABEL: Record<string, string> = {
  pending: '待执行',
  ready: '已编排',
  running: '执行中',
  pass: '通过',
  fail: '失败',
}

function caseStatusLabel(status: string) {
  return CASE_STATUS_LABEL[status] || status
}

function normalizeTestCase(c: AppTestCase): AppTestCase {
  return { ...c, scenario_count: c.scenario_count ?? 0 }
}

function testCaseRowClasses(tc: AppTestCase) {
  const tested = tc.status === 'pass' || tc.status === 'fail' || tc.status === 'running'
  const hasScenarios = (tc.scenario_count ?? 0) > 0
  return {
    'test-case-row--selected': selectedScenarioCaseId.value === tc.id || testCaseDetail.value?.id === tc.id,
    'test-case-row--tested': tested,
    'test-case-row--pass': tc.status === 'pass',
    'test-case-row--fail': tc.status === 'fail',
    'test-case-row--running': tc.status === 'running',
    'test-case-row--has-scenarios': hasScenarios,
    'test-case-row--ready': tc.status === 'ready' || (hasScenarios && !tested),
  }
}

// ---- 批量：报表 / 清空重跑 ----
const reportDialogVisible = ref(false)
const reportLoading = ref(false)
const testReport = ref<TestReport | null>(null)
const batchResetLoading = ref(false)

async function openTestReport() {
  if (!selectedAppId.value) {
    ElMessage.warning('请先选择测试应用')
    return
  }
  reportLoading.value = true
  reportDialogVisible.value = true
  testReport.value = null
  try {
    const { data } = await fetchTestReport(selectedAppId.value)
    testReport.value = data
  } catch (e: any) {
    reportDialogVisible.value = false
    ElMessage.error(e?.response?.data?.detail || '生成报表失败')
  } finally {
    reportLoading.value = false
  }
}

function downloadReportCsv() {
  if (!selectedAppId.value) return
  window.open(getTestReportCsvDownloadUrl(selectedAppId.value), '_blank')
}

function downloadReportJson() {
  if (!selectedAppId.value) return
  window.open(getTestReportJsonDownloadUrl(selectedAppId.value), '_blank')
}

async function confirmBatchResetForRerun() {
  if (!selectedAppId.value) {
    ElMessage.warning('请先选择测试应用')
    return
  }
  try {
    await ElMessageBox.confirm(
      '将清空当前应用下全部用例场景，并把用例状态重置为「待执行」。测试用例本身不会删除，便于重新生成场景后整批重跑。确定继续？',
      '清空场景并重跑',
      { type: 'warning', confirmButtonText: '确定清空', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  batchResetLoading.value = true
  try {
    const { data } = await batchResetScenariosForRerun(selectedAppId.value)
    ElMessage.success(data.message || `已清空 ${data.deleted_scenarios} 个场景，重置 ${data.reset_cases} 条用例`)
    testCaseDetailVisible.value = false
    testCaseDetail.value = null
    await loadAppResources()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '清空失败')
  } finally {
    batchResetLoading.value = false
  }
}

async function loadApps() {
  try {
    const { data } = await fetchAppIdRules()
    apps.value = data
    if (data.length > 0 && !selectedAppId.value) selectedAppId.value = data[0].id
    selectedApp.value = apps.value.find((a) => a.id === selectedAppId.value) || null
    if (selectedApp.value) {
      await loadAppResources()
      await loadChatSession()
      startTestGroupPolling()
      await tryOpenTestGroupFromQuery()
    }
  } catch { ElMessage.warning('加载应用列表失败') }
}

async function tryOpenTestGroupFromQuery() {
  const groupId = String(route.query.testGroupId || '')
  if (!groupId) return

  const queryAppId = String(route.query.appId || '')
  if (queryAppId && queryAppId !== selectedAppId.value) {
    selectedAppId.value = queryAppId
    selectedApp.value = apps.value.find((a) => a.id === queryAppId) || null
    await loadAppResources()
    await loadChatSession()
    startTestGroupPolling()
  }
  if (!selectedAppId.value) return

  try {
    const { data } = await fetchTestGroups(selectedAppId.value, true)
    const group = (data || []).find((g) => g.id === groupId)
    if (group) {
      openTestGroupDetail(group, 'plan')
      router.replace({ path: '/test-hall' })
    }
  } catch {
    /* ignore deep-link open failure */
  }
}

onMounted(() => {
  loadApps()
  loadCardTypeSummary()
})

onUnmounted(() => {
  stopTestGroupPolling()
  stopTestGroupRuntimePolling()
})

watch(selectedAppId, async (id) => {
  refreshCardTypePlayedCounts()
  stopTestGroupPolling()
  shownReadyGroupIds.value = new Set()
  if (!id) return
  try { const { data } = await fetchAppIdRules(); apps.value = data } catch {}
  selectedApp.value = apps.value.find((a) => a.id === id) || null
  await loadAppResources()
  await loadChatSession()
  startTestGroupPolling()
})

type StreamPhase = 'idle' | 'thinking' | 'answer' | 'done'

interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  time: string
  phase?: StreamPhase
  thinking?: string
  thinkCollapsed?: boolean
  hasFile?: boolean
  fileName?: string
  fileContent?: string
  fileCollapsed?: boolean
  /** 测试组满桌卡片 */
  cardType?: 'test_group_ready'
  testGroup?: TestGroup
  testGroupSource?: 'manual' | 'mock'
}

const messages = ref<ChatMessage[]>([])
const inputText = ref('')
const sending = ref(false)
const chatContainer = ref<HTMLElement>()
const sessionId = ref<string | null>(null)
const streamAbort = ref<AbortController | null>(null)

let _msgId = 0
function nextMsgId() { return `msg_${++_msgId}` }

const WELCOME_MESSAGE = '你好，我是畅唐棋牌游戏测试助手。你可以上传规则文档、描述测试需求，我会帮你规划测试路径并生成测试方案。'

function scrollToBottom() {
  nextTick(() => {
    if (chatContainer.value) {
      chatContainer.value.scrollTop = chatContainer.value.scrollHeight
    }
  })
}

const fileInputRef = ref<HTMLInputElement>()
const attachedFile = ref<{ name: string; content: string } | null>(null)

function triggerFileUpload() { fileInputRef.value?.click() }

function handleFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const reader = new FileReader()
  reader.onload = () => {
    attachedFile.value = { name: file.name, content: reader.result as string }
    ElMessage.success(`已选择: ${file.name}`)
  }
  reader.readAsText(file)
  input.value = ''
}

function removeAttachedFile() { attachedFile.value = null }

async function loadChatSession() {
  if (!selectedAppId.value) { messages.value = []; sessionId.value = null; return }
  try {
    const { data: sessions } = await fetchSessions(selectedAppId.value)
    if (sessions.length > 0) {
      sessionId.value = sessions[0].id
      const { data: records } = await fetchRecords(sessionId.value!)
      messages.value = records.map((r: ChatRecord) => ({
        id: nextMsgId(),
        role: r.role as 'user' | 'assistant',
        content: r.content,
        time: r.created_at ? r.created_at.slice(11, 16) : '',
        phase: 'done' as StreamPhase,
      }))
    } else { sessionId.value = null; messages.value = [] }
    if (messages.value.length === 0) {
      messages.value.push({
        id: nextMsgId(), role: 'assistant', content: WELCOME_MESSAGE, time: _now(), phase: 'done',
      })
    }
  } catch {
    messages.value = [{
      id: nextMsgId(), role: 'assistant', content: WELCOME_MESSAGE, time: _now(), phase: 'done',
    }]
  }
  scrollToBottom()
}

function _now() {
  return new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

async function sendMessage() {
  const text = inputText.value.trim()
  if (!text || sending.value) return
  if (!selectedAppId.value) { ElMessage.warning('请先选择一个应用'); return }

  const now = _now()
  const hasAttachment = !!attachedFile.value

  messages.value.push({
    id: nextMsgId(), role: 'user', content: text, time: now,
    hasFile: hasAttachment,
    fileName: attachedFile.value?.name,
    fileContent: attachedFile.value?.content,
    fileCollapsed: true,
  })
  inputText.value = ''
  scrollToBottom()

  let fullContent = text
  if (attachedFile.value) {
    fullContent += `\n\n[附件: ${attachedFile.value.name}]\n${attachedFile.value.content}`
  }
  attachedFile.value = null

  const aiMsg: ChatMessage = {
    id: nextMsgId(),
    role: 'assistant',
    content: '',
    thinking: '',
    time: _now(),
    phase: 'thinking',
    thinkCollapsed: false,
  }
  messages.value.push(aiMsg)
  sending.value = true
  scrollToBottom()

  const abortCtrl = streamChat(
    { app_id: selectedAppId.value, content: fullContent, session_id: sessionId.value },
    (token) => {
      aiMsg.phase = 'thinking'
      aiMsg.thinking = (aiMsg.thinking || '') + token
      scrollToBottom()
    },
    (token) => {
      if (aiMsg.phase === 'thinking') {
        aiMsg.phase = 'answer'
        aiMsg.thinkCollapsed = true
      }
      aiMsg.content += token
      scrollToBottom()
    },
    (full, sid) => {
      aiMsg.phase = 'done'
      aiMsg.thinkCollapsed = true
      if (!sessionId.value) sessionId.value = sid
      sending.value = false
      streamAbort.value = null
      scrollToBottom()
    },
    (err) => {
      aiMsg.content = aiMsg.content || '请求失败，请稍后重试'
      aiMsg.phase = 'done'
      aiMsg.thinkCollapsed = true
      sending.value = false
      streamAbort.value = null
      ElMessage.error(err)
    },
  )
  streamAbort.value = abortCtrl
}

function stopStreaming() {
  streamAbort.value?.abort()
  sending.value = false
  streamAbort.value = null
  const last = messages.value[messages.value.length - 1]
  if (last?.role === 'assistant' && last.phase !== 'done') {
    last.phase = 'done'
    last.thinkCollapsed = true
  }
}

function resetChat() {
  messages.value = [{
    id: nextMsgId(), role: 'assistant', content: WELCOME_MESSAGE, time: _now(), phase: 'done',
  }]
  sessionId.value = null
  attachedFile.value = null
}

function isThinking(msg: ChatMessage) {
  return msg.role === 'assistant' && msg.phase === 'thinking'
}

function isAnswering(msg: ChatMessage) {
  return msg.role === 'assistant' && msg.phase === 'answer'
}

function showThinkCard(msg: ChatMessage) {
  return msg.role === 'assistant' && (msg.thinking !== undefined && msg.thinking !== null)
}

// ---- 文档上传 ----
const uploadDialogVisible = ref(false)
const uploadFile = ref<File | null>(null)
const uploadDescription = ref('')
const uploading = ref(false)
const uploadInputRef = ref<HTMLInputElement>()

function openUploadDialog() {
  uploadFile.value = null
  uploadDescription.value = ''
  uploadDialogVisible.value = true
}

function handleUploadFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const f = input.files?.[0]
  if (f) {
    uploadFile.value = f
    if (!uploadDescription.value) {
      uploadDescription.value = f.name.replace(/\.[^.]+$/, '')
    }
  }
  input.value = ''
}

async function submitUpload() {
  if (!uploadFile.value || !selectedAppId.value) return
  uploading.value = true
  try {
    await uploadDocumentFile(selectedAppId.value, uploadFile.value, uploadDescription.value)
    ElMessage.success('文档上传成功，向量库已重建')
    uploadDialogVisible.value = false
    await loadAppResources()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || e?.message || '上传失败')
  } finally {
    uploading.value = false
  }
}

async function removeDocument(docId: string) {
  try {
    await deleteDocument(docId)
    ElMessage.success('文档已删除，向量库已重建')
    await loadAppResources()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || e?.message || '删除失败')
  }
}

// ---- 测试用例生成 ----
const caseDialogVisible = ref(false)
const caseGenerating = ref(false)
const caseActive = ref('')
const caseFollow = ref('')
const caseSpecial = ref('')
const caseAbort = ref<AbortController | null>(null)
const caseHint = ref('')
const caseSelectedKeys = ref<Set<string>>(new Set())
const caseImporting = ref(false)

function openCaseDialog() {
  caseGenerating.value = false
  caseActive.value = ''
  caseFollow.value = ''
  caseSpecial.value = ''
  caseHint.value = ''
  caseSelectedKeys.value = new Set()
  caseDialogVisible.value = true
}

function startGenerateCases() {
  if (!selectedAppId.value) {
    ElMessage.warning('请先选择测试应用')
    return
  }
  caseGenerating.value = true
  caseActive.value = ''
  caseFollow.value = ''
  caseSpecial.value = ''
  caseSelectedKeys.value = new Set()

  const abortCtrl = streamGenerateCases(
    { app_id: selectedAppId.value, content: '生成斗地主出牌测试用例', hint: caseHint.value },
    (token) => caseActive.value += token,
    (token) => caseFollow.value += token,
    (token) => caseSpecial.value += token,
    () => {
      caseGenerating.value = false
      caseAbort.value = null
      // 默认全选
      autoSelectAll()
    },
    (err) => {
      caseGenerating.value = false
      caseAbort.value = null
      ElMessage.error(err)
    },
  )
  caseAbort.value = abortCtrl
}

function autoSelectAll() {
  const keys = new Set<string>()
  for (const tab of ['active', 'follow', 'special'] as const) {
    const data = tab === 'active' ? computedActiveData.value : tab === 'follow' ? computedFollowData.value : computedSpecialData.value
    data.rows.forEach((row, i) => keys.add(`${tab}_${i}`))
  }
  caseSelectedKeys.value = keys
}

function toggleSelectAll() {
  const allKeys = new Set<string>()
  for (const tab of ['active', 'follow', 'special'] as const) {
    const data = tab === 'active' ? computedActiveData.value : tab === 'follow' ? computedFollowData.value : computedSpecialData.value
    data.rows.forEach((row, i) => allKeys.add(`${tab}_${i}`))
  }
  if (caseSelectedKeys.value.size === allKeys.size) {
    caseSelectedKeys.value = new Set()
  } else {
    caseSelectedKeys.value = allKeys
  }
}

function toggleRow(tab: string, idx: number) {
  const key = `${tab}_${idx}`
  const next = new Set(caseSelectedKeys.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  caseSelectedKeys.value = next
}

function isRowSelected(tab: string, idx: number) {
  return caseSelectedKeys.value.has(`${tab}_${idx}`)
}

function allSelected() {
  let total = 0
  for (const tab of ['active', 'follow', 'special'] as const) {
    const d = tab === 'active' ? computedActiveData.value : tab === 'follow' ? computedFollowData.value : computedSpecialData.value
    total += d.rows.length
  }
  return total > 0 && caseSelectedKeys.value.size === total
}

async function importSelected() {
  if (!selectedAppId.value || caseSelectedKeys.value.size === 0) return
  caseImporting.value = true
  try {
    const items: Record<string, any>[] = []
    for (const tab of ['active', 'follow', 'special'] as const) {
      const d = tab === 'active' ? computedActiveData.value : tab === 'follow' ? computedFollowData.value : computedSpecialData.value
      d.rows.forEach((row, i) => {
        if (caseSelectedKeys.value.has(`${tab}_${i}`)) {
          const tabLabel = tab === 'active' ? '主打出牌' : tab === 'follow' ? '跟牌对抗' : '特殊牌型'
          items.push({
            title: row.scenario ? `[${tabLabel}] ${row.scenario}` : `[${tabLabel}] 测试用例 #${row.index}`,
            scenario: row.scenario,
            tab: tabLabel,
            prompt: [row.example, row.inputData].filter(Boolean).join(' | '),
            expected: row.expectedOutput,
            tags: [tabLabel, row.cardType].filter(Boolean),
          })
        }
      })
    }
    const res = await importTestCases(selectedAppId.value, items)
    ElMessage.success(`成功导入 ${res.data.imported} 条测试用例`)
    caseSelectedKeys.value = new Set()
    await loadTestCases()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || e?.message || '导入失败')
  } finally {
    caseImporting.value = false
  }
}

function stopCaseGenerate() {
  caseAbort.value?.abort()
  caseGenerating.value = false
  caseAbort.value = null
}

// ---- 测试场景生成（Planner 串联拆解 → Builder 按边界标签并发）----
interface ScenarioTagMeta {
  id: string
  label: string
}

const scenarioTagsByCase = ref<Record<string, ScenarioTagMeta[]>>({})

const MAX_SCENARIO_CASES = 3

const scenarioDialogVisible = ref(false)
const scenarioGenerating = ref(false)
const scenarioResultsReady = ref(false)
const scenarioOutputsByCase = ref<Record<string, Record<string, string>>>({})
const scenarioHint = ref('')
const scenarioAbort = ref<AbortController | null>(null)
const selectedScenarioCaseId = ref('')
const scenarioSelectedCaseIds = ref<string[]>([])
const scenarioActiveCaseId = ref('')
const scenarioActiveVariant = ref('')
const scenarioPlanningPhase = ref(false)
const scenarioResultTab = ref<'timeline' | 'json'>('timeline')
const scenarioSelectedStepId = ref('')
const scenarioSavingAll = ref(false)
const scenarioProgress = ref({ completed: 0, total: 0 })

const scenarioAvailableChecked = ref<Set<string>>(new Set())
const scenarioChosenChecked = ref<Set<string>>(new Set())

const scenarioAvailableCases = computed(() =>
  appTestCases.value.filter((c) => !scenarioSelectedCaseIds.value.includes(c.id)),
)

const scenarioChosenCases = computed(() =>
  scenarioSelectedCaseIds.value
    .map((id) => appTestCases.value.find((c) => c.id === id))
    .filter((c): c is AppTestCase => !!c),
)

function scenarioCaseDisplayLabel(tc: AppTestCase) {
  return `${tc.id} - ${tc.title}`
}

function updateScenarioCheckSet(target: 'available' | 'chosen', next: Set<string>) {
  if (target === 'available') scenarioAvailableChecked.value = next
  else scenarioChosenChecked.value = next
}

function toggleScenarioListCheck(target: 'available' | 'chosen', caseId: string) {
  const current = target === 'available' ? scenarioAvailableChecked.value : scenarioChosenChecked.value
  const next = new Set(current)
  if (next.has(caseId)) next.delete(caseId)
  else next.add(caseId)
  updateScenarioCheckSet(target, next)
}

function selectAllScenarioList(target: 'available' | 'chosen') {
  const list = target === 'available' ? scenarioAvailableCases.value : scenarioChosenCases.value
  updateScenarioCheckSet(target, new Set(list.map((c) => c.id)))
}

function invertScenarioListCheck(target: 'available' | 'chosen') {
  const list = target === 'available' ? scenarioAvailableCases.value : scenarioChosenCases.value
  const current = target === 'available' ? scenarioAvailableChecked.value : scenarioChosenChecked.value
  const next = new Set<string>()
  for (const c of list) {
    if (!current.has(c.id)) next.add(c.id)
  }
  updateScenarioCheckSet(target, next)
}

function clearScenarioListCheck(target: 'available' | 'chosen') {
  updateScenarioCheckSet(target, new Set())
}

function isScenarioListChecked(target: 'available' | 'chosen', caseId: string) {
  const current = target === 'available' ? scenarioAvailableChecked.value : scenarioChosenChecked.value
  return current.has(caseId)
}

const activeScenarioCase = computed(() =>
  scenarioChosenCases.value.find((c) => c.id === scenarioActiveCaseId.value) || null,
)

function parseScenarioFromRaw(raw: string): Record<string, unknown> | null {
  const t = raw.trim()
  const start = t.indexOf('{')
  const end = t.lastIndexOf('}')
  if (start < 0 || end <= start) return null
  try {
    return JSON.parse(t.slice(start, end + 1)) as Record<string, unknown>
  } catch {
    return null
  }
}

function formatScenarioRawJson(raw: string): string {
  const parsed = parseScenarioFromRaw(raw)
  if (parsed) return JSON.stringify(parsed, null, 2)
  return raw
}

function cloneScenarioPayloadForSave(raw: string): Record<string, unknown> | null {
  const parsed = parseScenarioFromRaw(raw)
  if (!parsed) return null
  return JSON.parse(JSON.stringify(parsed)) as Record<string, unknown>
}

function savedScenarioPlaySteps(scenarioJson: Record<string, unknown>): ScenarioTimelineStep[] {
  return buildScenarioTimeline(scenarioJson).filter((s) => s.source === 'play_sequence')
}

function playSequenceSummary(scenarioJson: Record<string, unknown>): string {
  const steps = savedScenarioPlaySteps(scenarioJson)
  const actors = [...new Set(steps.map((s) => s.actor).filter(Boolean))].sort()
  return `${steps.length} 步 · 角色 ${actors.join(' / ') || '—'}`
}

function hasPlaySequence(scenarioJson: Record<string, unknown> | null): boolean {
  if (!scenarioJson) return false
  const ps = scenarioJson.play_sequence
  return Array.isArray(ps) && ps.length > 0
}

interface ScenarioTimelineStep {
  id: string
  step: number
  source: 'play_sequence' | 'robot_script'
  actor?: string
  action?: string
  command?: string
  cards: unknown
  card_type?: string
  minor_size?: number
  purpose?: string
  note?: string
  expected_result?: string
  raw: Record<string, unknown>
}

function buildScenarioTimeline(scenario: Record<string, unknown>): ScenarioTimelineStep[] {
  const items: ScenarioTimelineStep[] = []
  const ps = scenario.play_sequence
  if (Array.isArray(ps)) {
    for (const row of ps) {
      if (!row || typeof row !== 'object') continue
      const r = row as Record<string, unknown>
      items.push({
        id: `ps-${r.step ?? items.length}`,
        step: Number(r.step) || 0,
        source: 'play_sequence',
        actor: r.actor != null ? String(r.actor) : undefined,
        action: r.action != null ? String(r.action) : undefined,
        cards: r.cards,
        card_type: r.card_type != null ? String(r.card_type) : undefined,
        minor_size: typeof r.minor_size === 'number' ? r.minor_size : undefined,
        purpose: r.purpose != null ? String(r.purpose) : undefined,
        expected_result: r.expected_result != null ? String(r.expected_result) : undefined,
        raw: r,
      })
    }
  }
  if (!items.length) {
    const rs = scenario.robot_script
    if (Array.isArray(rs)) {
      for (const row of rs) {
        if (!row || typeof row !== 'object') continue
        const r = row as Record<string, unknown>
        items.push({
          id: `rs-${r.step ?? items.length}`,
          step: Number(r.step) || 0,
          source: 'robot_script',
          command: r.command != null ? String(r.command) : undefined,
          cards: r.cards,
          card_type: r.card_type != null ? String(r.card_type) : undefined,
          minor_size: typeof r.minor_size === 'number' ? r.minor_size : undefined,
          note: r.note != null ? String(r.note) : undefined,
          raw: r,
        })
      }
    }
  }
  return items.sort((a, b) => a.step - b.step)
}

function scenarioVariantOrderForCase(caseId: string): ScenarioTagMeta[] {
  return scenarioTagsByCase.value[caseId] || []
}

const scenarioParsedList = computed(() => {
  const byVariant = scenarioOutputsByCase.value[scenarioActiveCaseId.value] || {}
  const variants = scenarioVariantOrderForCase(scenarioActiveCaseId.value)
  return variants.map((v) => {
    const raw = byVariant[v.id] || ''
    const parsed = parseScenarioFromRaw(raw)
    return {
      id: v.id,
      label: v.label,
      raw,
      parsed,
      title: parsed ? String(parsed.scenario_title || v.label) : v.label,
      ok: !!parsed,
    }
  })
})

const scenarioParsedCount = computed(() => scenarioParsedList.value.filter((x) => x.ok).length)

const scenarioTotalParsedCount = computed(() => {
  let n = 0
  for (const cid of scenarioSelectedCaseIds.value) {
    const byVariant = scenarioOutputsByCase.value[cid] || {}
    for (const v of scenarioVariantOrderForCase(cid)) {
      if (parseScenarioFromRaw(byVariant[v.id] || '')) n += 1
    }
  }
  return n
})

const scenarioTotalExpected = computed(() => {
  let n = 0
  for (const cid of scenarioSelectedCaseIds.value) {
    n += scenarioVariantOrderForCase(cid).length
  }
  return n
})

const activeScenarioEntry = computed(() =>
  scenarioParsedList.value.find((x) => x.id === scenarioActiveVariant.value) || null,
)

const activeScenarioParsed = computed(() => activeScenarioEntry.value?.parsed || null)

const activeScenarioTimeline = computed(() => {
  if (!activeScenarioParsed.value) return []
  return buildScenarioTimeline(activeScenarioParsed.value)
})

const activeScenarioStepDetail = computed(() =>
  activeScenarioTimeline.value.find((s) => s.id === scenarioSelectedStepId.value) || null,
)

const activeScenarioJsonFormatted = computed(() => {
  const byVariant = scenarioOutputsByCase.value[scenarioActiveCaseId.value] || {}
  const raw = byVariant[scenarioActiveVariant.value] || ''
  return formatScenarioRawJson(raw)
})

/** @deprecated 单场景兼容 */
const scenarioParsed = computed(() => activeScenarioParsed.value)

function openScenarioDialog() {
  scenarioGenerating.value = false
  scenarioResultsReady.value = false
  scenarioOutputsByCase.value = {}
  scenarioTagsByCase.value = {}
  scenarioHint.value = ''
  scenarioActiveVariant.value = ''
  scenarioResultTab.value = 'timeline'
  scenarioSelectedStepId.value = ''
  scenarioProgress.value = { completed: 0, total: 0 }
  scenarioAvailableChecked.value = new Set()
  scenarioChosenChecked.value = new Set()
  if (selectedScenarioCaseId.value && !scenarioSelectedCaseIds.value.includes(selectedScenarioCaseId.value)) {
    scenarioSelectedCaseIds.value = [selectedScenarioCaseId.value]
  }
  scenarioActiveCaseId.value = scenarioSelectedCaseIds.value[0] || ''
  scenarioDialogVisible.value = true
}

function addSelectedCasesToChosen() {
  const ids = [...scenarioAvailableChecked.value]
  if (!ids.length) {
    ElMessage.warning('请先在左侧勾选要添加的用例')
    return
  }
  const next = [...scenarioSelectedCaseIds.value]
  let added = 0
  for (const id of ids) {
    if (next.length >= MAX_SCENARIO_CASES) break
    if (!next.includes(id)) {
      next.push(id)
      added += 1
    }
  }
  if (added === 0 && next.length >= MAX_SCENARIO_CASES) {
    ElMessage.warning(`最多选择 ${MAX_SCENARIO_CASES} 条测试用例`)
    return
  }
  scenarioSelectedCaseIds.value = next
  scenarioAvailableChecked.value = new Set()
  if (!scenarioActiveCaseId.value && next[0]) scenarioActiveCaseId.value = next[0]
  if (ids.length > added && next.length >= MAX_SCENARIO_CASES) {
    ElMessage.warning(`最多 ${MAX_SCENARIO_CASES} 条，本次添加 ${added} 条`)
  }
}

function removeSelectedCasesFromChosen() {
  const ids = [...scenarioChosenChecked.value]
  if (!ids.length) {
    ElMessage.warning('请先在右侧勾选要移除的用例')
    return
  }
  scenarioSelectedCaseIds.value = scenarioSelectedCaseIds.value.filter((id) => !ids.includes(id))
  scenarioChosenChecked.value = new Set()
  if (scenarioActiveCaseId.value && ids.includes(scenarioActiveCaseId.value)) {
    scenarioActiveCaseId.value = scenarioSelectedCaseIds.value[0] || ''
  }
}

function selectScenarioActiveCase(caseId: string) {
  scenarioActiveCaseId.value = caseId
  const tags = scenarioVariantOrderForCase(caseId)
  scenarioActiveVariant.value = tags[0]?.id || ''
  scenarioSelectedStepId.value = ''
}

function selectScenarioVariant(variantId: string) {
  scenarioActiveVariant.value = variantId
  scenarioSelectedStepId.value = ''
}

function selectTimelineStep(stepId: string) {
  scenarioSelectedStepId.value = scenarioSelectedStepId.value === stepId ? '' : stepId
}

function timelineStepLabel(step: ScenarioTimelineStep): string {
  if (step.source === 'robot_script') {
    const rid = step.raw.robot_id != null ? String(step.raw.robot_id) : ''
    const who = rid ? `机器人${rid}` : '被测机器人'
    return `${who} · ${formatAutomationBtn(step.command)}`
  }
  const actorLabels: Record<string, string> = {
    '0': '机器人0',
    '1': '机器人1',
    '2': '机器人2',
    robot: '被测机器人',
    opponent: '对手',
    landlord: '地主',
    farmer_up: '上家',
    farmer_down: '下家',
  }
  const who = actorLabels[step.actor ?? ''] || (step.actor ? `机器人${step.actor}` : '出牌')
  return `${who} · ${formatAutomationBtn(step.action)}`
}

function formatStepCards(cards: unknown): string {
  return formatAutomationCards(cards)
}

function hasStepCards(cards: unknown): boolean {
  if (cards == null) return false
  if (Array.isArray(cards)) return cards.length > 0
  return String(cards).trim().length > 0
}

// ---- 测试用例详情 ----
const testCaseDetailVisible = ref(false)
const testCaseDetailLoading = ref(false)
const testCaseDetail = ref<TestCaseDetail | null>(null)
const testCaseDetailActiveTab = ref('info')
const expandedScenarioIds = ref<string[]>([])

async function loadTestCaseDetail(caseId: string) {
  testCaseDetailLoading.value = true
  try {
    const { data } = await fetchTestCaseDetail(caseId)
    testCaseDetail.value = data
    selectedScenarioCaseId.value = caseId
    if (data.scenarios?.length) {
      expandedScenarioIds.value = [data.scenarios[0].id]
    } else {
      expandedScenarioIds.value = []
    }
  } catch (e: any) {
    testCaseDetail.value = null
    ElMessage.error(e?.response?.data?.detail || '加载用例详情失败')
  } finally {
    testCaseDetailLoading.value = false
  }
}

async function openTestCaseDetail(caseId: string) {
  testCaseDetailActiveTab.value = 'info'
  testCaseDetailVisible.value = true
  await loadTestCaseDetail(caseId)
}

function openScenarioFromDetail() {
  if (!testCaseDetail.value) return
  selectedScenarioCaseId.value = testCaseDetail.value.id
  scenarioSelectedCaseIds.value = [testCaseDetail.value.id]
  scenarioActiveCaseId.value = testCaseDetail.value.id
  scenarioDialogVisible.value = true
}

const scenarioDeletingId = ref('')

async function removeTestScenario(scenarioId: string, scenarioTitle: string) {
  const caseId = testCaseDetail.value?.id
  if (!caseId) return
  try {
    await ElMessageBox.confirm(
      `确定删除用例场景「${scenarioTitle || scenarioId}」？删除后不可恢复。`,
      '删除场景',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  scenarioDeletingId.value = scenarioId
  try {
    await deleteTestScenario(caseId, scenarioId)
    ElMessage.success('已删除场景')
    expandedScenarioIds.value = expandedScenarioIds.value.filter((id) => id !== scenarioId)
    await loadTestCaseDetail(caseId)
    await loadTestCases()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '删除场景失败')
  } finally {
    scenarioDeletingId.value = ''
  }
}

async function saveOneScenario(
  caseId: string,
  raw: string,
  titleSuffix = '',
) {
  if (!selectedAppId.value || !caseId) return
  const parsed = cloneScenarioPayloadForSave(raw)
  if (!parsed) {
    throw new Error('场景 JSON 无效，无法保存')
  }
  const baseTitle = String(parsed.scenario_title || '测试场景')
  await createTestScenario(caseId, {
    app_id: selectedAppId.value,
    test_case_id: caseId,
    scenario_json: parsed,
    scenario_raw: raw.trim(),
    title: titleSuffix ? `${baseTitle} (${titleSuffix})` : baseTitle,
    summary: String(parsed.scenario_summary || ''),
  })
}

async function saveScenarioToHistory() {
  const raw =
    scenarioOutputsByCase.value[scenarioActiveCaseId.value]?.[scenarioActiveVariant.value] || ''
  if (!raw.trim() || !scenarioActiveCaseId.value) return
  try {
    await saveOneScenario(scenarioActiveCaseId.value, raw, scenarioActiveVariant.value)
    ElMessage.success('当前场景已保存')
    await loadTestCases()
    if (testCaseDetailVisible.value && testCaseDetail.value?.id === scenarioActiveCaseId.value) {
      await loadTestCaseDetail(scenarioActiveCaseId.value)
      testCaseDetailActiveTab.value = 'scenarios'
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存场景失败')
  }
}

async function saveAllScenariosToHistory() {
  const tasks: Array<{ caseId: string; raw: string; label: string }> = []
  for (const cid of scenarioSelectedCaseIds.value) {
    const byVariant = scenarioOutputsByCase.value[cid] || {}
    for (const v of scenarioVariantOrderForCase(cid)) {
      const raw = byVariant[v.id] || ''
      if (parseScenarioFromRaw(raw)) tasks.push({ caseId: cid, raw, label: v.label })
    }
  }
  if (!tasks.length) {
    ElMessage.warning('没有可保存的有效场景')
    return
  }
  scenarioSavingAll.value = true
  let saved = 0
  try {
    for (const item of tasks) {
      await saveOneScenario(item.caseId, item.raw, item.label)
      saved += 1
    }
    ElMessage.success(`已保存 ${saved} 个场景到对应用例`)
    await loadTestCases()
    const detailId = testCaseDetail.value?.id
    if (testCaseDetailVisible.value && detailId && scenarioSelectedCaseIds.value.includes(detailId)) {
      await loadTestCaseDetail(detailId)
      testCaseDetailActiveTab.value = 'scenarios'
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '批量保存失败')
  } finally {
    scenarioSavingAll.value = false
  }
}

function formatScenarioJson(obj: Record<string, unknown>) {
  try {
    return JSON.stringify(obj, null, 2)
  } catch {
    return '{}'
  }
}

function startGenerateScenario() {
  if (!selectedAppId.value || !scenarioSelectedCaseIds.value.length) {
    ElMessage.warning('请先在右侧选择至少 1 条测试用例（最多 3 条）')
    return
  }
  scenarioGenerating.value = true
  scenarioResultsReady.value = false
  scenarioOutputsByCase.value = {}
  scenarioTagsByCase.value = {}
  scenarioSelectedStepId.value = ''
  scenarioActiveVariant.value = ''
  scenarioPlanningPhase.value = true
  scenarioActiveCaseId.value = scenarioSelectedCaseIds.value[0]
  scenarioProgress.value = { completed: 0, total: 0 }
  scenarioAbort.value = streamGenerateScenario(
    {
      app_id: selectedAppId.value,
      test_case_ids: scenarioSelectedCaseIds.value,
      hint: scenarioHint.value,
    },
    {
      onMeta: (total, _caseCount, phase) => {
        scenarioPlanningPhase.value = phase === 'planning'
        scenarioProgress.value = { completed: 0, total }
      },
      onPlanner: (testCaseId, tags) => {
        scenarioTagsByCase.value = {
          ...scenarioTagsByCase.value,
          [testCaseId]: tags.map((t) => ({
            id: t.tag_id,
            label: t.label || t.tag_id,
          })),
        }
        if (!scenarioActiveVariant.value && testCaseId === scenarioActiveCaseId.value && tags.length) {
          scenarioActiveVariant.value = tags[0].tag_id
        }
      },
      onProgress: (completed, total) => {
        scenarioPlanningPhase.value = false
        scenarioProgress.value = { completed, total }
      },
      onScenario: (testCaseId, variant, content) => {
        const prevCase = scenarioOutputsByCase.value[testCaseId] || {}
        scenarioOutputsByCase.value = {
          ...scenarioOutputsByCase.value,
          [testCaseId]: { ...prevCase, [variant]: content },
        }
      },
      onTagError: (message) => {
        ElMessage.warning(message || '部分边界场景生成失败，可稍后重试该标签')
      },
      onDone: async () => {
        scenarioGenerating.value = false
        scenarioAbort.value = null
        scenarioResultsReady.value = true
        await nextTick()
        for (const cid of scenarioSelectedCaseIds.value) {
          scenarioActiveCaseId.value = cid
          const firstOk = scenarioParsedList.value.find((x) => x.ok)
          if (firstOk) {
            scenarioActiveVariant.value = firstOk.id
            break
          }
        }
        const n = scenarioTotalParsedCount.value
        const total = scenarioTotalExpected.value
        if (n > 0) {
          ElMessage.success(`并行生成完成：${n} / ${total} 个场景已汇总，请预览后保存`)
        } else {
          ElMessage.warning('未能解析有效场景 JSON，请重试或补充说明')
        }
      },
      onError: (err) => {
        scenarioGenerating.value = false
        scenarioAbort.value = null
        ElMessage.error(err)
      },
    },
  )
}

function stopScenarioGenerate() {
  scenarioAbort.value?.abort()
  scenarioGenerating.value = false
  scenarioAbort.value = null
}

async function copyScenarioJson() {
  const text = activeScenarioJsonFormatted.value
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制场景 JSON')
  } catch {
    ElMessage.error('复制失败')
  }
}

function renderMarkdown(text: string): string {
  // Simple markdown table rendering — just wrap in pre for now
  // In production you'd use marked or markdown-it
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\n/g, '<br>')
    .replace(/\|(.+)\|/g, (match) => {
      const cells = match.split('|').filter(c => c.trim())
      return '<span class="md-row">' + cells.map(c => `<span class="md-cell">${c.trim()}</span>`).join('') + '</span>'
    })
}

// CSV 解析 — 将 caseContent 解析为行列表
interface CsvRow {
  index: string
  category: string
  direction: string
  cardType: string
  typeValue: string
  minorSize: string
  scenario: string
  example: string
  inputData: string
  expectedOutput: string
  verifyPoint: string
  boundary: string
}

function parseCsv(text: string): { headers: string[]; rows: CsvRow[] } {
  const lines = text.split(/\r?\n/).filter(l => l.trim())
  if (lines.length === 0) return { headers: [], rows: [] }
  const headers = lines[0].split(',').map(h => h.trim())
  const rows: CsvRow[] = []
  const headerCount = headers.length
  for (let i = 1; i < lines.length; i++) {
    const parts = parseCsvLine(lines[i])
    if (parts.length < 2) continue
    while (parts.length < headerCount) parts.push('')
    rows.push({
      index: parts[0] || '',
      category: parts[1] || '',
      direction: parts[2] || '',
      cardType: parts[3] || '',
      typeValue: parts[4] || '',
      minorSize: parts[5] || '',
      scenario: parts[6] || '',
      example: parts[7] || '',
      inputData: parts[8] || '',
      expectedOutput: parts[9] || '',
      verifyPoint: parts[10] || '',
      boundary: parts[11] || '',
    })
  }
  return { headers, rows }
}

function parseCsvLine(line: string): string[] {
  const result: string[] = []
  let current = ''
  let inQuote = false
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]
    if (inQuote) {
      if (ch === '"') {
        if (i + 1 < line.length && line[i + 1] === '"') {
          current += '"'
          i++
        } else {
          inQuote = false
        }
      } else {
        current += ch
      }
    } else {
      if (ch === '"') {
        inQuote = true
      } else if (ch === ',') {
        result.push(current.trim())
        current = ''
      } else {
        current += ch
      }
    }
  }
  result.push(current.trim())
  return result
}

// 三路 CSV 解析
const computedActiveData = computed(() => parseCsv(caseActive.value))
const computedActiveHeaders = computed(() => computedActiveData.value.headers)
const computedActiveRows = computed(() => computedActiveData.value.rows)

const computedFollowData = computed(() => parseCsv(caseFollow.value))
const computedFollowHeaders = computed(() => computedFollowData.value.headers)
const computedFollowRows = computed(() => computedFollowData.value.rows)

const computedSpecialData = computed(() => parseCsv(caseSpecial.value))
const computedSpecialHeaders = computed(() => computedSpecialData.value.headers)
const computedSpecialRows = computed(() => computedSpecialData.value.rows)

const caseActiveTab = ref('active')

// ---- 测试组 ----
const testGroups = ref<TestGroup[]>([])
const testGroupsLoading = ref(false)
const testGroupPollTimer = ref<ReturnType<typeof setInterval> | null>(null)
const shownReadyGroupIds = ref<Set<string>>(new Set())
const testGroupActionLoading = ref<string | null>(null)
const testGroupDeletingId = ref<string | null>(null)
const testGroupStoppingId = ref<string | null>(null)
const testGroupDetailVisible = ref(false)
const testGroupDetailTab = ref<'plan' | 'runtime' | 'history'>('plan')
const testGroupDetailGroup = ref<TestGroup | null>(null)
const testGroupDetailPlan = ref<TestGroupPlan | null>(null)
const testGroupDetailPlanLoading = ref(false)
const testGroupDetailHistory = ref<TestGroupHistory | null>(null)
const testGroupDetailHistoryLoading = ref(false)
const testGroupDetailSelectedScenarioId = ref('')
const testGroupDetailSelectedStepNo = ref(0)
const testGroupDetailSelectedRoundPageNo = ref(1)
const testGroupDetailActiveCaseId = ref('')
const testGroupScriptListRef = ref<HTMLElement | null>(null)
const testGroupScriptScrollStep = ref(0)
const testGroupPlanViewGroupId = ref('')

const testGroupPlanCases = computed(() => {
  const plan = testGroupDetailPlan.value
  if (!plan) return []
  const map = new Map<string, { id: string; title: string; count: number }>()
  for (const sc of plan.scenarios) {
    const cid = sc.test_case_id || ''
    const cur = map.get(cid)
    if (cur) {
      cur.count += 1
    } else {
      map.set(cid, { id: cid, title: sc.test_case_title || '用例', count: 1 })
    }
  }
  return Array.from(map.values())
})

const testGroupPlanCaseScenarios = computed(() => {
  const plan = testGroupDetailPlan.value
  if (!plan || !testGroupDetailActiveCaseId.value) return []
  return plan.scenarios.filter((s) => s.test_case_id === testGroupDetailActiveCaseId.value)
})

function syncTestGroupPlanActiveCase() {
  const plan = testGroupDetailPlan.value
  if (!plan?.scenarios.length) {
    testGroupDetailActiveCaseId.value = ''
    return
  }
  const selected = plan.scenarios.find((s) => s.test_scenario_id === testGroupDetailSelectedScenarioId.value)
  if (selected?.test_case_id) {
    testGroupDetailActiveCaseId.value = selected.test_case_id
    return
  }
  testGroupDetailActiveCaseId.value =
    plan.scenarios[0].test_case_id || testGroupPlanCases.value[0]?.id || ''
}

function selectTestGroupPlanCase(caseId: string) {
  testGroupDetailActiveCaseId.value = caseId
  const list =
    testGroupDetailPlan.value?.scenarios.filter((s) => s.test_case_id === caseId) || []
  if (
    list.length &&
    !list.some((s) => s.test_scenario_id === testGroupDetailSelectedScenarioId.value)
  ) {
    selectTestGroupDetailScenario(list[0].test_scenario_id)
  }
}

const TEST_GROUP_MAKE_DEAL_RULES =
  '组牌规则：\n' +
  '1. 按场景 card_type_plan 从牌库选取目标牌型，嵌入各角色 Chair 手牌；\n' +
  '2. 非必要牌位随机补满至 17 张，底牌 Bottom 单独生成 3 张；\n' +
  '3. 主角（protagonist_robot_id）为地主（Banker）并拿底牌，手牌 = Chair + 底牌；\n' +
  '4. 出牌剧本 = 场景规划步 + 主角按牌库策略续出至手牌打完（片段末尾牌权不影响续出）；\n' +
  '5. 每轮依次跑完所有绑定场景后再进入下一轮并重新造牌；同一场景各轮组牌结果按轮次页分别记录。'

const testGroupRuntimeLoading = ref(false)
const testGroupRuntimeData = ref<TestGroupRuntime | null>(null)
const testGroupRuntimePollTimer = ref<ReturnType<typeof setInterval> | null>(null)
const testGroupRuntimePollInFlight = ref(false)
const testGroupSettingsVisible = ref(false)
const testGroupSettingsFocusMembers = ref(false)
const testGroupSettingsLoading = ref(false)
const testGroupSettingsSaving = ref(false)
const testGroupSettingsGroup = ref<TestGroup | null>(null)
const testGroupSettingsName = ref('')
const testGroupSettingsRoom = ref<TestGroupRoomSettings>({
  room_id: undefined,
  game_device_id: '',
  razz_value: undefined,
  banker: undefined,
  room_name: '',
  rounds_per_scenario: 1,
})
const testGroupSettingsMembers = ref<Record<number, string>>({})
const testGroupSettingsDevices = ref<ClientDevice[]>([])
const testGroupSettingsDevicesLoading = ref(false)
const makeDealDefaults = ref<{ room_id: number; razz_value: number; banker: number } | null>(null)
const simulateRobotLoading = ref(false)
const simulatedRobotCount = ref(0)

function groupNeedsScenarioBind(g: TestGroup) {
  return g.status === 'ready' && !(g.bound_scenarios?.length || g.test_scenario_id)
}

const readyTestGroups = computed(() => testGroups.value.filter(groupNeedsScenarioBind))

const formingTestGroups = computed(() =>
  testGroups.value.filter((g) => g.status === 'forming'),
)

// ---- 手动编组（选择机器人） ----
const manualGroupPickerVisible = ref(false)
const manualGroupDevicesLoading = ref(false)
const manualGroupCreating = ref(false)
const manualGroupDevices = ref<ClientDevice[]>([])
const manualGroupKeyword = ref('')
const manualGroupStatusFilter = ref('')
const manualGroupSimFilter = ref<'all' | 'simulated' | 'real'>('all')

const manualGroupRoleCount = computed(() => selectedApp.value?.role_count ?? 3)

const manualGroupAssignedDeviceIds = computed(() => {
  const ids = new Set<string>()
  for (const g of testGroups.value) {
    if (['forming', 'ready', 'running'].includes(g.status)) {
      for (const m of g.members) ids.add(m.device_id)
    }
  }
  return ids
})

const manualGroupStatusOptions = computed(() => {
  const set = new Set(manualGroupDevices.value.map((d) => deviceEffectiveConnectionStatus(d)))
  return Array.from(set)
})

const filteredManualGroupDevices = computed(() => {
  const kw = manualGroupKeyword.value.trim().toLowerCase()
  return manualGroupDevices.value.filter((d) => {
    if (manualGroupStatusFilter.value) {
      const st = deviceEffectiveConnectionStatus(d)
      if (st !== manualGroupStatusFilter.value) return false
    }
    if (manualGroupSimFilter.value === 'simulated' && !d.extra?.simulated) return false
    if (manualGroupSimFilter.value === 'real' && d.extra?.simulated) return false
    if (!kw) return true
    const hay = `${d.device_name} ${d.device_id} ${d.ip}`.toLowerCase()
    return hay.includes(kw)
  })
})

const {
  manualGroupRoleMembers,
  resetManualGroupRoleMembers,
  manualGroupDeviceOptionsForRole,
  manualGroupRoleBindingComplete,
  roleIdForDevice,
} = useManualGroupRoleBinding(
  manualGroupRoleCount,
  manualGroupDevices,
  manualGroupAssignedDeviceIds,
  deviceEffectiveConnectionStatus,
)

function isSimulatedDevice(device: ClientDevice) {
  if (device.extra?.simulated) return true
  const id = (device.device_id || '').toLowerCase()
  return id.startsWith('mock-robot') || id.startsWith('virtual-robot')
}

function deviceEffectiveConnectionStatus(device: ClientDevice) {
  if (isSimulatedDevice(device)) return 'connected'
  return device.connection_status || device.status || 'offline'
}

function isManualGroupDeviceUnavailable(device: ClientDevice) {
  if (manualGroupAssignedDeviceIds.value.has(device.device_id)) return true
  const st = deviceEffectiveConnectionStatus(device)
  return !['connected', 'connecting'].includes(st)
}

async function loadManualGroupDevices() {
  manualGroupDevicesLoading.value = true
  try {
    const { data } = await fetchDevices()
    manualGroupDevices.value = data || []
  } catch {
    manualGroupDevices.value = []
    ElMessage.warning('加载机器人列表失败')
  } finally {
    manualGroupDevicesLoading.value = false
  }
}

async function openManualGroupPicker() {
  if (!selectedAppId.value) {
    ElMessage.warning('请先选择测试应用')
    return
  }
  manualGroupKeyword.value = ''
  manualGroupStatusFilter.value = ''
  manualGroupSimFilter.value = 'all'
  resetManualGroupRoleMembers()
  manualGroupPickerVisible.value = true
  await loadManualGroupDevices()
}

async function confirmManualGroupCreate() {
  if (!selectedAppId.value) return
  if (!manualGroupRoleBindingComplete.value) {
    ElMessage.warning(`请为角色位 0~${manualGroupRoleCount.value - 1} 各指定一台机器人`)
    return
  }
  manualGroupCreating.value = true
  try {
    const { data: group } = await createTestGroupManually({
      app_id: selectedAppId.value,
      members: manualGroupMembersPayload(manualGroupRoleCount.value, manualGroupRoleMembers.value),
    })
    manualGroupPickerVisible.value = false
    ElMessage.success(`测试组「${group.name}」已创建`)
    await loadTestGroups(true)
    pushTestGroupReadyCard(group)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '创建测试组失败')
    await loadTestGroups(true)
  } finally {
    manualGroupCreating.value = false
  }
}

function testGroupSettingsRoleIds(group: TestGroup) {
  return Array.from({ length: group.role_count }, (_, i) => i)
}

function testGroupSettingsAssignedElsewhere(group: TestGroup) {
  const ids = new Set<string>()
  const current = new Set((group.members || []).map((m) => m.device_id))
  for (const g of testGroups.value) {
    if (g.id === group.id || !['forming', 'ready', 'running'].includes(g.status)) continue
    for (const m of g.members) {
      if (!current.has(m.device_id)) ids.add(m.device_id)
    }
  }
  return ids
}

function testGroupSettingsDeviceOptions(group: TestGroup, roleId: number) {
  const busy = testGroupSettingsAssignedElsewhere(group)
  const selectedElsewhere = new Set(
    Object.entries(testGroupSettingsMembers.value)
      .filter(([rid, did]) => Number(rid) !== roleId && did)
      .map(([, did]) => did),
  )
  const currentId = testGroupSettingsMembers.value[roleId] || ''
  const options = testGroupSettingsDevices.value.filter((d) => {
    if (d.device_id === currentId) return true
    const st = deviceEffectiveConnectionStatus(d)
    if (!['connected', 'connecting'].includes(st)) return false
    if (busy.has(d.device_id)) return false
    if (selectedElsewhere.has(d.device_id)) return false
    return true
  })
  if (currentId && !options.some((d) => d.device_id === currentId)) {
    options.unshift({
      id: currentId,
      device_id: currentId,
      device_name: currentId,
      ip: '',
      port: 0,
      ws_url: '',
      target_id: '',
      status: 'offline',
      last_error: '',
      extra: {},
      registered_at: '',
      last_seen_at: '',
      connection_status: 'offline',
      engine_core_available: false,
    })
  }
  return options
}

async function loadTestGroupSettingsDevices() {
  testGroupSettingsDevicesLoading.value = true
  try {
    const { data } = await fetchDevices()
    testGroupSettingsDevices.value = data || []
  } catch {
    testGroupSettingsDevices.value = []
  } finally {
    testGroupSettingsDevicesLoading.value = false
  }
}

async function ensureMakeDealDefaults() {
  if (makeDealDefaults.value) return
  try {
    const { data } = await fetchMakeDealConfig()
    makeDealDefaults.value = {
      room_id: data.room_id,
      razz_value: data.razz_value,
      banker: data.banker,
    }
  } catch {
    makeDealDefaults.value = { room_id: 14492, razz_value: 12, banker: 1 }
  }
}

async function openTestGroupSettings(group: TestGroup, focusMembers = false) {
  if (group.status === 'running') {
    ElMessage.warning('测试组正在测试中，无法修改设置')
    return
  }
  testGroupSettingsFocusMembers.value = focusMembers
  testGroupSettingsGroup.value = group
  testGroupSettingsName.value = group.name
  await ensureMakeDealDefaults()
  const defaults = makeDealDefaults.value!
  const room = group.settings || {}
  testGroupSettingsRoom.value = {
    room_name: room.room_name || '',
    room_id: room.room_id ?? defaults.room_id,
    game_device_id: room.game_device_id || 'MOCK-DEVICE-001',
    razz_value: room.razz_value ?? defaults.razz_value,
    banker: room.banker ?? defaults.banker,
    rounds_per_scenario: Math.max(1, Number(room.rounds_per_scenario) || 1),
  }
  const memberMap: Record<number, string> = {}
  for (const m of group.members || []) {
    memberMap[m.role_id] = m.device_id
  }
  testGroupSettingsMembers.value = memberMap
  testGroupSettingsVisible.value = true
  testGroupSettingsLoading.value = true
  await loadTestGroupSettingsDevices()
  testGroupSettingsLoading.value = false
}

function syncTestGroupInMessages(updated: TestGroup) {
  for (const msg of messages.value) {
    if (msg.cardType === 'test_group_ready' && msg.testGroup?.id === updated.id) {
      msg.testGroup = updated
    }
  }
}

/** 用当前活跃测试组列表刷新聊天卡片，移除已结束/已删除的过期卡片。 */
function syncAllTestGroupCardsFromList() {
  const activeMap = new Map(testGroups.value.map((g) => [g.id, g]))
  messages.value = messages.value.filter((msg) => {
    if (msg.cardType !== 'test_group_ready' || !msg.testGroup?.id) return true
    const fresh = activeMap.get(msg.testGroup.id)
    if (!fresh) {
      shownReadyGroupIds.value.delete(msg.testGroup.id)
      return false
    }
    msg.testGroup = fresh
    return true
  })
}

function resolveActiveTestGroup(group: TestGroup): TestGroup | null {
  return testGroups.value.find((g) => g.id === group.id) || null
}

async function confirmTestGroupSettings() {
  const group = testGroupSettingsGroup.value
  if (!group) return
  const roleCount = group.role_count
  const members = testGroupSettingsRoleIds(group).map((roleId) => ({
    role_id: roleId,
    device_id: (testGroupSettingsMembers.value[roleId] || '').trim(),
  }))
  if (members.some((m) => !m.device_id)) {
    ElMessage.warning(`请为全部 ${roleCount} 个机器人角色选择设备`)
    return
  }
  testGroupSettingsSaving.value = true
  try {
    const { data: updated } = await updateTestGroupSettings(group.id, {
      name: testGroupSettingsName.value.trim() || group.name,
      room: {
        room_name: testGroupSettingsRoom.value.room_name?.trim() || '',
        room_id: testGroupSettingsRoom.value.room_id ?? undefined,
        game_device_id: testGroupSettingsRoom.value.game_device_id?.trim() || 'MOCK-DEVICE-001',
        razz_value: testGroupSettingsRoom.value.razz_value ?? undefined,
        banker: testGroupSettingsRoom.value.banker ?? undefined,
        rounds_per_scenario: Math.max(1, Number(testGroupSettingsRoom.value.rounds_per_scenario) || 1),
      },
      members,
    })
    ElMessage.success('测试组设置已保存')
    testGroupSettingsVisible.value = false
    const idx = testGroups.value.findIndex((g) => g.id === group.id)
    if (idx >= 0) testGroups.value[idx] = updated
    syncTestGroupInMessages(updated)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存设置失败')
  } finally {
    testGroupSettingsSaving.value = false
  }
}

function testGroupAssignmentLabel(group: TestGroup) {
  const s = group.settings
  if (s?.mock_session_id) return 'Mock'
  if (s?.members_locked) return '手动编组'
  return ''
}

const testGroupSettingsDialogTitle = computed(() => {
  const g = testGroupSettingsGroup.value
  if (!g) return '测试组设置'
  const prefix = testGroupSettingsFocusMembers.value ? '调整编组' : '测试组设置'
  return `${prefix} · ${g.name}`
})

function testGroupRoomLabel(group: TestGroup) {
  const s = group.settings
  if (!s) return ''
  const parts: string[] = []
  if (s.room_name) parts.push(s.room_name)
  if (s.room_id != null) parts.push(`房间 ${s.room_id}`)
  if (s.game_device_id) parts.push(s.game_device_id)
  return parts.join(' · ')
}

// ---- 场景库选择器（绑定测试组） ----
const scenarioPickerVisible = ref(false)
const scenarioPickerGroup = ref<TestGroup | null>(null)
const scenarioLibrary = ref<AppScenarioLibraryItem[]>([])
const scenarioLibraryLoading = ref(false)
const scenarioKeyword = ref('')
const scenarioFilterStatus = ref('')
const scenarioPickerActiveCaseId = ref('')
const scenarioSelectedIds = ref<string[]>([])
const scenarioPickerPreviewId = ref('')

const scenarioPickerCases = computed(() => {
  const map = new Map<string, { id: string; title: string; count: number }>()
  for (const item of scenarioLibrary.value) {
    const cur = map.get(item.test_case_id)
    if (cur) {
      cur.count += 1
    } else {
      map.set(item.test_case_id, {
        id: item.test_case_id,
        title: item.test_case_title || '用例',
        count: 1,
      })
    }
  }
  return Array.from(map.values()).sort((a, b) => a.title.localeCompare(b.title, 'zh-CN'))
})

const activeCaseScenarios = computed(() => {
  if (!scenarioPickerActiveCaseId.value) return []
  const kw = scenarioKeyword.value.trim().toLowerCase()
  return scenarioLibrary.value.filter((item) => {
    if (item.test_case_id !== scenarioPickerActiveCaseId.value) return false
    if (scenarioFilterStatus.value && item.status !== scenarioFilterStatus.value) return false
    if (!kw) return true
    const hay = `${item.title} ${item.summary}`.toLowerCase()
    return hay.includes(kw)
  })
})

const scenarioStatusFilterOptions = computed(() => {
  const set = new Set(
    scenarioLibrary.value
      .filter((s) => s.test_case_id === scenarioPickerActiveCaseId.value)
      .map((s) => s.status || 'ready'),
  )
  return Array.from(set)
})

const isAllActiveCaseSelected = computed(() => {
  const ids = activeCaseScenarios.value.map((s) => s.id)
  return ids.length > 0 && ids.every((id) => scenarioSelectedIds.value.includes(id))
})

const isActiveCaseIndeterminate = computed(() => {
  const ids = activeCaseScenarios.value.map((s) => s.id)
  const hit = ids.filter((id) => scenarioSelectedIds.value.includes(id)).length
  return hit > 0 && hit < ids.length
})

const scenarioPickerPreviewItem = computed(() => {
  if (!scenarioPickerPreviewId.value) return null
  return scenarioLibrary.value.find((s) => s.id === scenarioPickerPreviewId.value) || null
})

const scenarioPickerPreviewJson = computed(() => {
  const json = scenarioPickerPreviewItem.value?.scenario_json
  return json && typeof json === 'object' ? (json as Record<string, unknown>) : null
})

const scenarioPickerPreviewTimeline = computed(() => {
  if (!scenarioPickerPreviewJson.value) return []
  return savedScenarioPlaySteps(scenarioPickerPreviewJson.value)
})

const scenarioPickerPreviewCardType = computed(() => {
  const plan = scenarioPickerPreviewJson.value?.card_type_plan
  if (!plan || typeof plan !== 'object') return ''
  const type = String((plan as Record<string, unknown>).type || '')
  const minor = (plan as Record<string, unknown>).minor_size
  const label = formatCardTypePlanLabel(type)
  if (minor != null && minor !== '') return `${label} · 连牌 ${minor}`
  return label
})

const scenarioPickerPreviewInitHands = computed(() => {
  const hands = scenarioPickerPreviewJson.value?.init_hands
  if (!hands || typeof hands !== 'object') return [] as [string, string[]][]
  return Object.entries(hands as Record<string, unknown>)
    .map(([role, cards]) => [role, Array.isArray(cards) ? cards.map(String) : []] as [string, string[]])
    .sort((a, b) => a[0].localeCompare(b[0], undefined, { numeric: true }))
})

function pickerCaseSelectedCount(caseId: string): number {
  return scenarioLibrary.value.filter(
    (s) => s.test_case_id === caseId && scenarioSelectedIds.value.includes(s.id),
  ).length
}

function initScenarioPickerAfterLoad() {
  const cases = scenarioPickerCases.value
  if (!cases.length) {
    scenarioPickerActiveCaseId.value = ''
    scenarioPickerPreviewId.value = ''
    return
  }
  if (scenarioSelectedIds.value.length) {
    const firstBound = scenarioLibrary.value.find((s) => s.id === scenarioSelectedIds.value[0])
    scenarioPickerActiveCaseId.value = firstBound?.test_case_id || cases[0].id
    scenarioPickerPreviewId.value = firstBound?.id || ''
    return
  }
  selectPickerCase(cases[0].id, { autoSelectAll: true })
}

function selectPickerCase(caseId: string, opts?: { autoSelectAll?: boolean }) {
  if (scenarioPickerActiveCaseId.value !== caseId) {
    scenarioKeyword.value = ''
    scenarioFilterStatus.value = ''
  }
  scenarioPickerActiveCaseId.value = caseId
  if (opts?.autoSelectAll !== false) {
    const ids = scenarioLibrary.value.filter((s) => s.test_case_id === caseId).map((s) => s.id)
    const merged = new Set([...scenarioSelectedIds.value, ...ids])
    scenarioSelectedIds.value = Array.from(merged)
  }
  const firstInCase = scenarioLibrary.value.find((s) => s.test_case_id === caseId)
  if (firstInCase) scenarioPickerPreviewId.value = firstInCase.id
}

function toggleSelectAllActiveCase(val: boolean) {
  const ids = activeCaseScenarios.value.map((s) => s.id)
  if (val) {
    const merged = new Set([...scenarioSelectedIds.value, ...ids])
    scenarioSelectedIds.value = Array.from(merged)
  } else {
    scenarioSelectedIds.value = scenarioSelectedIds.value.filter((id) => !ids.includes(id))
  }
}

function toggleScenarioSelect(id: string, checked: boolean) {
  if (checked) {
    if (!scenarioSelectedIds.value.includes(id)) {
      scenarioSelectedIds.value = [...scenarioSelectedIds.value, id]
    }
  } else {
    scenarioSelectedIds.value = scenarioSelectedIds.value.filter((x) => x !== id)
  }
}

function onScenarioRowClick(id: string) {
  scenarioPickerPreviewId.value = id
}

async function loadScenarioLibrary() {
  if (!selectedAppId.value) return
  scenarioLibraryLoading.value = true
  try {
    const { data } = await fetchAppScenarioLibrary(selectedAppId.value)
    scenarioLibrary.value = Array.isArray(data) ? data : []
  } catch {
    scenarioLibrary.value = []
    ElMessage.warning('加载场景库失败')
  } finally {
    scenarioLibraryLoading.value = false
  }
}

async function openScenarioPicker(group: TestGroup) {
  await refreshTestGroups(true)
  syncAllTestGroupCardsFromList()
  const fresh = resolveActiveTestGroup(group)
  if (!fresh) {
    removeTestGroupFromChat(group.id)
    ElMessage.warning('该测试组已结束或不存在，请使用最新测试组')
    return
  }
  scenarioPickerGroup.value = fresh
  scenarioKeyword.value = ''
  scenarioFilterStatus.value = ''
  scenarioPickerActiveCaseId.value = ''
  scenarioSelectedIds.value = (fresh.bound_scenarios || []).map((s) => s.test_scenario_id)
  scenarioPickerVisible.value = true
  await loadScenarioLibrary()
  initScenarioPickerAfterLoad()
}

async function confirmScenarioPickerBind() {
  const group = scenarioPickerGroup.value
  if (!group) return
  if (!scenarioSelectedIds.value.length) {
    ElMessage.warning('请至少选择一个测试场景')
    return
  }
  const payload = scenarioSelectedIds.value.map((id) => {
    const item = scenarioLibrary.value.find((s) => s.id === id)
    return { test_scenario_id: id, test_case_id: item?.test_case_id || '' }
  })
  testGroupActionLoading.value = group.id
  try {
    const { data: updated } = await bindTestGroupScenarios(group.id, payload)
    ElMessage.success(`已绑定 ${payload.length} 个测试场景`)
    scenarioPickerVisible.value = false
    await refreshTestGroups(true)
    syncTestGroupInMessages(updated)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '绑定失败')
  } finally {
    testGroupActionLoading.value = null
  }
}

async function handleStartGroupTest(group: TestGroup) {
  await refreshTestGroups(true)
  syncAllTestGroupCardsFromList()
  const fresh = resolveActiveTestGroup(group)
  if (!fresh) {
    removeTestGroupFromChat(group.id)
    ElMessage.warning('该测试组已结束或不存在，请使用最新测试组卡片')
    return
  }
  syncTestGroupInMessages(fresh)

  if (!(fresh.bound_scenarios?.length || fresh.test_scenario_id)) {
    ElMessage.warning('请先绑定测试场景')
    return
  }
  if (fresh.status === 'running') {
    ElMessage.warning('测试组已在运行中')
    return
  }
  if (fresh.status === 'cancelled' || fresh.status === 'completed') {
    removeTestGroupFromChat(fresh.id)
    ElMessage.warning('测试组已结束，请新建测试组后再试')
    return
  }
  if (fresh.status !== 'ready') {
    ElMessage.warning(
      `测试组未满桌或未就绪（${fresh.member_count}/${fresh.role_count} 台，状态 ${testGroupStatusLabel(fresh.status)}）`,
    )
    return
  }

  testGroupActionLoading.value = fresh.id
  try {
    const { data } = await startTestGroup(fresh.id)
    ElMessage.success(data.message || '测试已开始')
    await refreshTestGroups(true)
    if (data.group) syncTestGroupInMessages(data.group)
    const titles = (fresh.bound_scenarios || []).map((s) => s.title).filter(Boolean).join('、')
    messages.value.push({
      id: nextMsgId(),
      role: 'assistant',
      content: `测试组「${fresh.name}」已开始测试。\n\n绑定场景：${titles || fresh.test_scenario_title || '—'}\n\n机器人绑定：\n${fresh.members.map((m) => `- 机器人 ${m.role_id} ← ${m.device_name || m.device_id}`).join('\n')}`,
      time: _now(),
      phase: 'done',
    })
    scrollToBottom()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '启动失败')
  } finally {
    testGroupActionLoading.value = null
  }
}

function boundScenarioLabel(group: TestGroup) {
  const list = group.bound_scenarios || []
  if (!list.length) return group.test_scenario_title || ''
  if (list.length === 1) return list[0].title || list[0].test_scenario_id
  return `${list.length} 个场景`
}

function pushTestGroupReadyCard(group: TestGroup) {
  if (shownReadyGroupIds.value.has(group.id)) return
  shownReadyGroupIds.value.add(group.id)
  const source = group.settings?.mock_session_id ? 'mock' : 'manual'
  messages.value.push({
    id: nextMsgId(),
    role: 'system',
    content: '',
    time: _now(),
    phase: 'done',
    cardType: 'test_group_ready',
    testGroup: group,
    testGroupSource: source,
  })
  scrollToBottom()
}

async function loadTestGroups(silent = false) {
  if (!selectedAppId.value) {
    testGroups.value = []
    return
  }
  if (!silent) testGroupsLoading.value = true
  try {
    const { data } = await fetchTestGroups(selectedAppId.value)
    testGroups.value = data || []
    syncAllTestGroupCardsFromList()
    for (const g of testGroups.value) {
      if (groupNeedsScenarioBind(g)) {
        pushTestGroupReadyCard(g)
      }
    }
  } catch {
    if (!silent) ElMessage.warning('加载测试组失败')
  } finally {
    testGroupsLoading.value = false
  }
}

async function refreshTestGroups(silent = false) {
  await loadTestGroups(silent)
}

function startTestGroupPolling() {
  stopTestGroupPolling()
  if (!selectedAppId.value) return
  loadTestGroups(true)
  testGroupPollTimer.value = setInterval(() => loadTestGroups(true), 8000)
}

function stopTestGroupPolling() {
  if (testGroupPollTimer.value) {
    clearInterval(testGroupPollTimer.value)
    testGroupPollTimer.value = null
  }
}

async function handleCancelTestGroup(group: TestGroup) {
  try {
    await ElMessageBox.confirm(`确定取消测试组「${group.name}」？`, '取消凑组', { type: 'warning' })
    await cancelTestGroup(group.id)
    removeTestGroupFromChat(group.id)
    await refreshTestGroups(true)
    ElMessage.success('已取消测试组')
  } catch {
    /* cancelled */
  }
}

function removeTestGroupFromChat(groupId: string) {
  shownReadyGroupIds.value.delete(groupId)
  messages.value = messages.value.filter(
    (m) => !(m.cardType === 'test_group_ready' && m.testGroup?.id === groupId),
  )
}

async function handleDeleteTestGroup(group: TestGroup) {
  if (group.status === 'running') {
    ElMessage.warning('测试组正在测试中，无法删除')
    return
  }
  try {
    await ElMessageBox.confirm(
      `确定删除测试组「${group.name}」？删除后机器人将释放，可重新编组。`,
      '删除测试组',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
    testGroupDeletingId.value = group.id
    await deleteTestGroup(group.id)
    removeTestGroupFromChat(group.id)
    await loadTestGroups(true)
    if (manualGroupPickerVisible.value) {
      await loadManualGroupDevices()
    }
    ElMessage.success('已删除测试组，机器人已释放')
  } catch (e: any) {
    if (e === 'cancel') return
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  } finally {
    testGroupDeletingId.value = null
  }
}

function testGroupStatusLabel(status: string) {
  const map: Record<string, string> = {
    forming: '凑组中',
    ready: '已满桌',
    running: '测试中',
    completed: '已完成',
    cancelled: '已取消',
  }
  return map[status] || status
}

function testGroupStopHint(group: TestGroup) {
  const reason = group.settings?.stop_reason?.trim()
  if (!reason) return ''
  const dev = group.settings?.stopped_by_device_id?.trim()
  return dev ? `${reason}（${dev}）` : reason
}

const SESSION_PHASE_LABELS: Record<string, string> = {
  enter_game: '进入游戏',
  init_command: '准备就绪',
  perception_wait: '等待感知',
  action_execute: '执行出牌',
  completed: '已完成',
  failed: '失败',
}

const WORKER_STATUS_LABELS: Record<string, string> = {
  connected: '已连接',
  connecting: '连接中',
  disconnected: '未连接',
  error: '异常',
}

function sessionPhaseLabel(phase: string) {
  return SESSION_PHASE_LABELS[phase] || phase || '—'
}

function workerStatusLabel(status: string) {
  return WORKER_STATUS_LABELS[status] || status || '—'
}

function formatCardTypePlanLabel(type: string): string {
  const labels: Record<string, string> = {
    single: '单牌',
    couple: '对子',
    triple: '三张',
    bomb: '炸弹',
    rocket: '火箭',
    single_series: '单顺',
    couple_series: '连对',
    triple_series: '飞机',
    four: '四带二',
  }
  const key = (type || '').trim()
  return labels[key] || key || '—'
}

function buildFullPlayTimeline(steps: Record<string, unknown>[]): ScenarioTimelineStep[] {
  const items: ScenarioTimelineStep[] = []
  if (!Array.isArray(steps)) return items
  for (const row of steps) {
    if (!row || typeof row !== 'object') continue
    const r = row
    items.push({
      id: `fp-${r.step ?? items.length}`,
      step: Number(r.step) || 0,
      source: String(r.source || 'full_play'),
      actor: r.actor != null ? String(r.actor) : undefined,
      action: r.action != null ? String(r.action) : undefined,
      command: r.command != null ? String(r.command) : undefined,
      cards: r.cards,
      card_type: r.card_type != null ? String(r.card_type) : undefined,
      minor_size: typeof r.minor_size === 'number' ? r.minor_size : undefined,
      purpose: r.purpose != null ? String(r.purpose) : undefined,
      note: r.note != null ? String(r.note) : undefined,
      raw: r,
    })
  }
  return items.sort((a, b) => a.step - b.step)
}

function fullPlaySourceLabel(source: string): string {
  if (source === 'scenario') return '规划'
  if (source === 'extension' || source === 'library_followup') return '续出'
  return source || '出牌'
}

function stepResultStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    pending: '待执行',
    current: '进行中',
    done: '已完成',
    failed: '失败',
  }
  return labels[status] || status || '—'
}

function isPlannedScriptSource(source: string): boolean {
  return source === 'scenario' || source === 'play_sequence' || source === 'robot_script'
}

const testGroupDetailActiveScenario = computed(() => {
  const plan = testGroupDetailPlan.value
  if (!plan?.scenarios?.length) return null
  const picked = testGroupDetailSelectedScenarioId.value
  if (picked) {
    const found = plan.scenarios.find((s) => s.test_scenario_id === picked)
    if (found) return found
  }
  return plan.scenarios.find((s) => s.is_current) || plan.scenarios[0]
})

const testGroupDetailScenarioRoundPageCount = computed(() => {
  const sc = testGroupDetailActiveScenario.value
  return sc?.round_page_count || testGroupDetailPlan.value?.rounds_per_scenario || 1
})

const testGroupDetailActiveRoundPage = computed(() => {
  const sc = testGroupDetailActiveScenario.value
  if (!sc?.round_pages?.length) return null
  const roundNo = testGroupDetailSelectedRoundPageNo.value
  return (
    sc.round_pages.find((p) => p.deal_round_no === roundNo) ||
    sc.round_pages.find((p) => p.is_current) ||
    sc.round_pages[0]
  )
})

/** 当前场景 + 当前轮次页的发牌/剧本/结果 */
const testGroupDetailDisplayScenario = computed(() => {
  const sc = testGroupDetailActiveScenario.value
  const page = testGroupDetailActiveRoundPage.value
  if (!sc) return null
  if (!page) return sc
  return {
    ...sc,
    full_play_sequence: page.full_play_sequence || [],
    init_hands: page.init_hands || {},
    bottom_cards: page.bottom_cards || [],
    banker: page.banker ?? sc.banker,
    current_step: page.current_step || 0,
    step_results: page.step_results || [],
    setup_events: page.setup_events || [],
    is_current: page.is_current,
    round_page_status: page.status,
    deal_round_no: page.deal_round_no,
  }
})

const testGroupDetailProtagonistRole = computed(() =>
  resolveScenarioProtagonistId(testGroupDetailActiveScenario.value),
)

const testGroupDetailHistoryRecords = computed(() =>
  buildHistoryRecordsForView(
    testGroupDetailPlan.value,
    testGroupDetailActiveScenario.value,
    testGroupDetailSelectedRoundPageNo.value,
    testGroupDetailDisplayScenario.value,
  ),
)

const testGroupDetailFullTimeline = computed(() => {
  const scenario = testGroupDetailDisplayScenario.value
  if (!scenario) return []
  return buildFullPlayTimeline(scenario.full_play_sequence || [])
})

const testGroupDetailBankerRole = computed(() => {
  const banker = testGroupDetailDisplayScenario.value?.banker
  return banker != null && banker !== '' ? String(banker) : ''
})

const testGroupDetailBottomCards = computed(() =>
  sortCardEnums(testGroupDetailDisplayScenario.value?.bottom_cards || []),
)

function testGroupDetailRoleBaseHand(role: string): string[] {
  const sc = testGroupDetailDisplayScenario.value
  if (!sc?.init_hands) return []
  return sortCardEnums(sc.init_hands[role] || [])
}

const testGroupDetailResultSteps = computed(() => {
  const scenario = testGroupDetailDisplayScenario.value
  if (!scenario?.step_results?.length) return []
  return scenario.step_results
})

function getTestGroupStepResult(stepNo: number): TestGroupStepResult | null {
  return testGroupDetailResultSteps.value.find((s) => s.step === stepNo) || null
}

function isTestGroupStepExecuting(stepNo: number): boolean {
  const sc = testGroupDetailDisplayScenario.value
  if (!sc || !stepNo) return false
  const result = getTestGroupStepResult(stepNo)
  if (result?.status === 'current') return true
  if (sc.is_current && sc.current_step === stepNo) return true
  return false
}

function testGroupStepItemClass(step: ScenarioTimelineStep): Record<string, boolean> {
  const result = getTestGroupStepResult(step.step)
  const status = result?.status || 'pending'
  const executing = isTestGroupStepExecuting(step.step)
  return {
    'test-group-script-item--planned': isPlannedScriptSource(step.source),
    'test-group-script-item--extension': !isPlannedScriptSource(step.source),
    current: executing,
    executing,
    'status-done': status === 'done',
    'status-pending': status === 'pending' && !executing,
    'status-failed': status === 'failed',
    active: testGroupDetailSelectedStepNo.value === step.step && !executing,
  }
}

function scrollTestGroupScriptToStep(stepNo: number) {
  if (!stepNo) return
  nextTick(() => {
    const root = testGroupScriptListRef.value
    if (!root) return
    const el = root.querySelector(`[data-script-step="${stepNo}"]`) as HTMLElement | null
    el?.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' })
  })
}

function followTestGroupExecutingStep(stepNo: number, opts?: { forceSelect?: boolean }) {
  if (!stepNo) return
  const running =
    testGroupDetailGroup.value?.status === 'running' &&
    testGroupDetailDisplayScenario.value?.is_current
  if (!running && !opts?.forceSelect) return
  if (stepNo !== testGroupScriptScrollStep.value || opts?.forceSelect) {
    testGroupScriptScrollStep.value = stepNo
    scrollTestGroupScriptToStep(stepNo)
  }
  testGroupDetailSelectedStepNo.value = stepNo
}

watch(
  () => ({
    step: testGroupDetailDisplayScenario.value?.current_step || 0,
    running:
      testGroupDetailVisible.value &&
      testGroupDetailTab.value === 'plan' &&
      testGroupDetailGroup.value?.status === 'running' &&
      !!testGroupDetailDisplayScenario.value?.is_current,
  }),
  ({ step, running }) => {
    if (!running || !step) return
    followTestGroupExecutingStep(step)
  },
)

const testGroupDetailRoleKeys = computed(() => {
  const hands = testGroupDetailDisplayScenario.value?.init_hands || {}
  const devices = testGroupDetailPlan.value?.role_devices || {}
  const keys = new Set([...Object.keys(hands), ...Object.keys(devices)])
  return Array.from(keys).sort((a, b) => Number(a) - Number(b))
})

const testGroupDetailRoleDevices = computed(() => testGroupDetailPlan.value?.role_devices || {})

const testGroupDetailIsPlannedDealView = computed(() => {
  const st = testGroupDetailDisplayScenario.value?.round_page_status
  return st === 'planned' || st === 'pending'
})

const testGroupDetailSelectedStepResult = computed(() => {
  const stepNo = testGroupDetailSelectedStepNo.value
  if (!stepNo) return null
  return testGroupDetailResultSteps.value.find((s) => s.step === stepNo) || null
})

const testGroupDetailSelectedTimelineStep = computed(() => {
  const stepNo = testGroupDetailSelectedStepNo.value
  if (!stepNo) return null
  return testGroupDetailFullTimeline.value.find((s) => s.step === stepNo) || null
})

function extractStepPlayedCards(
  result: TestGroupStepResult | null,
  timeline: ScenarioTimelineStep | null,
): string[] {
  const fromList = (cards: unknown): string[] => {
    if (!Array.isArray(cards)) return []
    return sortCardEnums(cards.map((c) => String(c)).filter(Boolean))
  }

  if (result?.cards?.length) return fromList(result.cards)

  const raw = result?.result
  if (raw && typeof raw === 'object') {
    const top = raw as Record<string, unknown>
    const data = top.data
    if (data && typeof data === 'object') {
      const played = fromList((data as Record<string, unknown>).actual_cards)
      if (played.length) return played
    }
    const robotRaw = top.robot_raw
    if (robotRaw && typeof robotRaw === 'object') {
      const rd = (robotRaw as Record<string, unknown>).data
      if (rd && typeof rd === 'object') {
        const played = fromList((rd as Record<string, unknown>).actual_cards)
        if (played.length) return played
      }
    }
    const after = result.after_snapshot
    if (after && typeof after === 'object') {
      const played = fromList((after as Record<string, unknown>).cards_played)
      if (played.length) return played
    }
  }

  return fromList(timeline?.cards)
}

const testGroupDetailSelectedPlayAction = computed(() => {
  const result = testGroupDetailSelectedStepResult.value
  const timeline = testGroupDetailSelectedTimelineStep.value
  return String(
    result?.action || result?.command || timeline?.action || timeline?.command || '',
  )
})

const testGroupDetailSelectedPlayCards = computed(() =>
  extractStepPlayedCards(
    testGroupDetailSelectedStepResult.value,
    testGroupDetailSelectedTimelineStep.value,
  ),
)

const testGroupDetailSelectedPlayIsThrow = computed(() =>
  testGroupDetailSelectedPlayAction.value === 'Btn_Throw',
)

function roleDeviceId(role: string): string {
  return testGroupDetailRoleDevices.value[role]?.device_id || '—'
}

function resolveSnapshotImageUrl(url: string): string {
  const raw = (url || '').trim()
  if (!raw) return ''
  if (/^https?:\/\//i.test(raw) || raw.startsWith('data:')) return raw
  if (raw.startsWith('/')) return `${window.location.origin}${raw}`
  return raw
}

function syncTestGroupDetailRoundPageForScenario(scenarioId: string) {
  const sc = testGroupDetailPlan.value?.scenarios.find((s) => s.test_scenario_id === scenarioId)
  if (!sc) {
    testGroupDetailSelectedRoundPageNo.value = 1
    return
  }
  if (sc.is_current && sc.current_round_page > 0) {
    testGroupDetailSelectedRoundPageNo.value = sc.current_round_page
    return
  }
  const completed = sc.round_pages?.filter((p) => p.is_completed).length || 0
  if (completed > 0 && completed < (sc.round_page_count || 1)) {
    testGroupDetailSelectedRoundPageNo.value = completed + 1
    return
  }
  testGroupDetailSelectedRoundPageNo.value = 1
}

function selectTestGroupDetailScenario(scenarioId: string) {
  testGroupDetailSelectedScenarioId.value = scenarioId
  testGroupDetailSelectedStepNo.value = 0
  testGroupScriptScrollStep.value = 0
  syncTestGroupDetailRoundPageForScenario(scenarioId)
  const sc = testGroupDetailPlan.value?.scenarios.find((s) => s.test_scenario_id === scenarioId)
  if (sc?.test_case_id) testGroupDetailActiveCaseId.value = sc.test_case_id
}

function onTestGroupScenarioRoundPageChange(roundPageNo: number) {
  testGroupDetailSelectedRoundPageNo.value = roundPageNo
  testGroupDetailSelectedStepNo.value = 0
  testGroupScriptScrollStep.value = 0
}

function selectTestGroupPlayStep(stepNo: number) {
  testGroupDetailSelectedStepNo.value =
    testGroupDetailSelectedStepNo.value === stepNo ? 0 : stepNo
}

async function loadTestGroupDetailHistory(silent = false) {
  const groupId = testGroupPlanViewGroupId.value || testGroupDetailGroup.value?.id
  if (!groupId) return
  if (!silent) testGroupDetailHistoryLoading.value = true
  try {
    const { data } = await fetchTestGroupHistory(groupId)
    testGroupDetailHistory.value = { ...data, role_devices: data.role_devices || {} }
  } catch (e: any) {
    if (!silent) ElMessage.error(e?.response?.data?.detail || '加载测试历史失败')
  } finally {
    if (!silent) testGroupDetailHistoryLoading.value = false
  }
}

async function loadTestGroupDetailPlan(silent = false) {
  const groupId = testGroupPlanViewGroupId.value || testGroupDetailGroup.value?.id
  if (!groupId) return
  if (!silent) testGroupDetailPlanLoading.value = true
  try {
    const { data } = await fetchTestGroupPlan(groupId)
    const prevId = testGroupDetailSelectedScenarioId.value
    const prevRound = testGroupDetailSelectedRoundPageNo.value
    testGroupDetailPlan.value = {
      ...data,
      role_devices: data.role_devices || {},
    }
    if (prevId && data.scenarios.some((s) => s.test_scenario_id === prevId)) {
      testGroupDetailSelectedScenarioId.value = prevId
    } else {
      const current = data.scenarios.find((s) => s.is_current) || data.scenarios[0]
      if (current) testGroupDetailSelectedScenarioId.value = current.test_scenario_id
    }
    syncTestGroupPlanActiveCase()
    const sc = data.scenarios.find((s) => s.test_scenario_id === testGroupDetailSelectedScenarioId.value)
    const maxRound = sc?.round_page_count || data.rounds_per_scenario || 1
    if (sc?.is_current && data.group_status === 'running' && sc.current_round_page > 0) {
      testGroupDetailSelectedRoundPageNo.value = sc.current_round_page
    } else if (prevRound >= 1 && prevRound <= maxRound) {
      testGroupDetailSelectedRoundPageNo.value = prevRound
    } else {
      testGroupDetailSelectedRoundPageNo.value = 1
    }
  } catch (e: any) {
    if (!silent) ElMessage.error(e?.response?.data?.detail || '加载测试计划失败')
  } finally {
    if (!silent) testGroupDetailPlanLoading.value = false
  }
}

function startTestGroupRuntimePolling() {
  stopTestGroupRuntimePolling()
  testGroupRuntimePollTimer.value = setInterval(async () => {
    if (testGroupRuntimePollInFlight.value) return
    testGroupRuntimePollInFlight.value = true
    try {
      if (testGroupDetailTab.value === 'runtime') {
        await loadTestGroupRuntime(true)
      } else if (testGroupDetailTab.value === 'plan') {
        await loadTestGroupDetailPlan(true)
      }
    } finally {
      testGroupRuntimePollInFlight.value = false
    }
  }, 5000)
}

function stopTestGroupRuntimePolling() {
  if (testGroupRuntimePollTimer.value) {
    clearInterval(testGroupRuntimePollTimer.value)
    testGroupRuntimePollTimer.value = null
  }
}

async function loadTestGroupRuntime(silent = false) {
  const group = testGroupDetailGroup.value
  if (!group) return
  if (!silent) testGroupRuntimeLoading.value = true
  try {
    const { data } = await fetchTestGroupRuntime(group.id)
    testGroupRuntimeData.value = data
    testGroupDetailGroup.value = data.group
    const idx = testGroups.value.findIndex((g) => g.id === data.group.id)
    if (idx >= 0) testGroups.value[idx] = data.group
    if (data.group.status !== 'running') {
      stopTestGroupRuntimePolling()
    }
  } catch (e: any) {
    if (!silent) ElMessage.error(e?.response?.data?.detail || '加载运行状态失败')
  } finally {
    if (!silent) testGroupRuntimeLoading.value = false
  }
}

function openTestGroupDetail(group: TestGroup, tab: 'plan' | 'runtime' | 'history' = 'plan') {
  testGroupDetailGroup.value = group
  testGroupDetailTab.value = tab
  testGroupDetailVisible.value = true
  testGroupDetailPlan.value = null
  testGroupDetailHistory.value = null
  testGroupPlanViewGroupId.value = group.id
  testGroupDetailSelectedScenarioId.value = ''
  testGroupDetailSelectedStepNo.value = 0
  testGroupDetailSelectedRoundPageNo.value = 1
  testGroupScriptScrollStep.value = 0
  testGroupRuntimeData.value = null
  stopTestGroupRuntimePolling()
  loadTestGroupDetailPlan().then(() => {
    const step = testGroupDetailDisplayScenario.value?.current_step || 0
    if (group.status === 'running' && step > 0) {
      followTestGroupExecutingStep(step, { forceSelect: true })
    }
  })
  if (tab === 'history') loadTestGroupDetailHistory()
  if (group.status === 'running') {
    if (tab === 'runtime') loadTestGroupRuntime()
    startTestGroupRuntimePolling()
  }
}

function openTestGroupRuntime(group: TestGroup) {
  openTestGroupDetail(group, 'runtime')
}

function onTestGroupDetailTabChange(tab: string | number) {
  const name = String(tab)
  if (name === 'history') {
    loadTestGroupDetailHistory()
    stopTestGroupRuntimePolling()
    return
  }
  if (testGroupDetailGroup.value?.status === 'running') {
    if (name === 'runtime') loadTestGroupRuntime()
    startTestGroupRuntimePolling()
    if (name === 'plan') {
      nextTick(() => {
        const step = testGroupDetailDisplayScenario.value?.current_step || 0
        if (step > 0) followTestGroupExecutingStep(step, { forceSelect: true })
      })
    }
  } else {
    stopTestGroupRuntimePolling()
  }
}

function closeTestGroupDetail() {
  testGroupDetailVisible.value = false
  stopTestGroupRuntimePolling()
  testGroupDetailGroup.value = null
  testGroupDetailPlan.value = null
  testGroupDetailHistory.value = null
  testGroupRuntimeData.value = null
  testGroupScriptScrollStep.value = 0
  testGroupPlanViewGroupId.value = ''
  testGroupDetailSelectedScenarioId.value = ''
  testGroupDetailSelectedStepNo.value = 0
  testGroupDetailActiveCaseId.value = ''
}

function closeTestGroupRuntime() {
  closeTestGroupDetail()
}

async function handleStopTestGroup(group: TestGroup) {
  try {
    await ElMessageBox.confirm(
      `确定中断测试组「${group.name}」？将断开 worker 并停止当前测试。`,
      '中断测试',
      { type: 'warning', confirmButtonText: '中断', cancelButtonText: '取消' },
    )
    testGroupStoppingId.value = group.id
    const { data } = await stopTestGroup(group.id)
    removeTestGroupFromChat(group.id)
    if (testGroupDetailGroup.value?.id === group.id) {
      testGroupRuntimeData.value = testGroupRuntimeData.value
        ? { ...testGroupRuntimeData.value, group: data.group }
        : null
      testGroupDetailGroup.value = data.group
      stopTestGroupRuntimePolling()
    }
    ElMessage.success(data.message || '测试已中断')
    await refreshTestGroups(true)
  } catch (e: any) {
    if (e === 'cancel') return
    ElMessage.error(e?.response?.data?.detail || '中断失败')
  } finally {
    testGroupStoppingId.value = null
  }
}

async function handleSimulateRobots(count = 1) {
  if (!selectedAppId.value) {
    ElMessage.warning('请先选择测试应用')
    return
  }
  simulateRobotLoading.value = true
  try {
    const { data } = await simulateRobots({ count })
    simulatedRobotCount.value += data.devices?.length ?? count
    ElMessage.success(data.message || `已模拟加入 ${count} 台机器人`)
    await refreshTestGroups(true)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '模拟加入失败')
  } finally {
    simulateRobotLoading.value = false
  }
}

async function handleSimulateFillTable() {
  const n = selectedApp.value?.role_count ?? 3
  await handleSimulateRobots(n)
}

async function handleClearSimulatedRobots() {
  try {
    await ElMessageBox.confirm('确定清除全部模拟机器人？活跃测试组中的模拟成员也会移除。', '清除模拟', {
      type: 'warning',
    })
    simulateRobotLoading.value = true
    const { data } = await clearSimulatedRobots()
    simulatedRobotCount.value = 0
    shownReadyGroupIds.value = new Set()
    ElMessage.success(data.message || '已清除模拟机器人')
    await refreshTestGroups(true)
  } catch {
    /* cancelled */
  } finally {
    simulateRobotLoading.value = false
  }
}

// ---- Mock 隐藏菜单 ----
const mockMenuVisible = ref(false)

function toggleMockMenu() {
  mockMenuVisible.value = !mockMenuVisible.value
}

function closeMockMenu() {
  mockMenuVisible.value = false
}

// ---- Mock 模拟发牌 ----
const mockDealVisible = ref(false)
const mockDealLoading = ref(false)
const mockDealScenarioId = ref('')
const mockDealPreview = ref<MakeDealPreviewResult | null>(null)
const mockDealConfig = ref<MakeDealConfig | null>(null)

async function openMockDealDialog() {
  closeMockMenu()
  if (!selectedAppId.value) {
    ElMessage.warning('请先选择测试应用')
    return
  }
  mockDealScenarioId.value = ''
  mockDealPreview.value = null
  mockDealVisible.value = true
  await loadScenarioLibrary()
  try {
    const { data } = await fetchMakeDealConfig()
    mockDealConfig.value = data
  } catch {
    mockDealConfig.value = null
  }
}

async function handleMockDealPreview() {
  if (!mockDealScenarioId.value) {
    ElMessage.warning('请选择测试场景')
    return
  }
  mockDealLoading.value = true
  try {
    const { data } = await previewMakeDeal(mockDealScenarioId.value)
    mockDealPreview.value = data
    ElMessage.success('牌组已生成，请确认后发送')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '生成牌组失败')
  } finally {
    mockDealLoading.value = false
  }
}

async function handleMockDealSubmit() {
  if (!mockDealScenarioId.value) {
    ElMessage.warning('请选择测试场景')
    return
  }
  mockDealLoading.value = true
  try {
    const { data } = await startMakeDeal(mockDealScenarioId.value)
    mockDealPreview.value = {
      payload: data.payload,
      scenario_title: mockDealScenarioLabel(mockDealScenarioId.value),
      test_case_title: '',
      init_hands_summary: data.init_hands_summary || {},
      fill_meta: data.fill_meta,
    }
    if (data.success) {
      ElMessage.success(data.message || '发牌配置写入成功')
      mockDealVisible.value = false
    } else {
      ElMessage.error(data.message || '发牌失败')
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '发牌请求失败')
  } finally {
    mockDealLoading.value = false
  }
}

function mockDealScenarioLabel(id: string) {
  const item = scenarioLibrary.value.find((s) => s.id === id)
  if (!item) return id
  return `${item.test_case_title} · ${item.title}`
}

// ---- Mock 完整场景剧本 ----
const mockScriptVisible = ref(false)
const mockScriptLoading = ref(false)
const mockScriptScenarioId = ref('')
const mockScriptResult = ref<MakeDealPlayScriptResult | null>(null)

async function openMockScriptDialog() {
  closeMockMenu()
  if (!selectedAppId.value) {
    ElMessage.warning('请先选择测试应用')
    return
  }
  mockScriptScenarioId.value = ''
  mockScriptResult.value = null
  mockScriptVisible.value = true
  await loadScenarioLibrary()
}

async function handleMockScriptPreview() {
  if (!mockScriptScenarioId.value) {
    ElMessage.warning('请选择测试场景')
    return
  }
  mockScriptLoading.value = true
  try {
    const { data } = await previewPlayScript(mockScriptScenarioId.value)
    mockScriptResult.value = data
    ElMessage.success(`剧本已生成（${data.full_play_sequence.length} 步）`)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '生成剧本失败')
  } finally {
    mockScriptLoading.value = false
  }
}

function buildMockScriptCopyPayload(result: MakeDealPlayScriptResult) {
  return {
    scenario_title: result.scenario_title,
    test_case_title: result.test_case_title,
    lead_actor: result.lead_actor,
    role_count: result.role_count,
    lead_library_source: result.lead_library_source ?? '',
    extension_note: result.extension_note ?? '',
    drain_rounds: result.drain_rounds ?? 0,
    scenario_steps: result.scenario_steps,
    extension_steps: result.extension_steps,
    full_play_sequence: result.full_play_sequence,
    lead_library_item: result.lead_library_item ?? null,
  }
}

async function copyMockScriptJson() {
  const result = mockScriptResult.value
  if (!result?.full_play_sequence?.length) return
  const text = JSON.stringify(buildMockScriptCopyPayload(result), null, 2)
  try {
    await navigator.clipboard.writeText(text)
    const rounds = result.drain_rounds ?? 0
    ElMessage.success(
      rounds > 0
        ? `已复制完整剧本（场景 ${result.scenario_steps.length} 步 + 续出 ${rounds} 轮）`
        : `已复制剧本（仅场景 ${result.scenario_steps.length} 步，无牌库续出）`,
    )
  } catch {
    ElMessage.error('复制失败')
  }
}

// ---- Mock Robot 会话编排 ----
const mockRobotVisible = ref(false)
const mockRobotLoading = ref(false)
const mockRobotScenarioId = ref('')
const mockRobotRoleId = ref('0')
const mockRobotDeviceId = ref('')
const mockRobotDevices = ref<ClientDevice[]>([])
const mockRobotSession = ref<RobotSessionStartData | null>(null)
const mockRobotStatus = ref<RobotSessionStatusData | null>(null)
const mockRobotRunResult = ref<RobotMockRunData | null>(null)
const mockRobotPendingAction = ref<RobotNextActionData | null>(null)
const mockRobotExchangeLog = ref<RobotExchangeEntry[]>([])
let mockRobotExchangeSeq = 0

const CARD_ENUM_LABEL: Record<string, string> = {
  Card_BL: '小王',
  Card_RB: '大王',
  Card_R3: '红3', Card_B3: '黑3',
  Card_R4: '红4', Card_B4: '黑4',
  Card_R5: '红5', Card_B5: '黑5',
  Card_R6: '红6', Card_B6: '黑6',
  Card_R7: '红7', Card_B7: '黑7',
  Card_R8: '红8', Card_B8: '黑8',
  Card_R9: '红9', Card_B9: '黑9',
  Card_RX: '红10', Card_BX: '黑10',
  Card_RJ: '红J', Card_BJ: '黑J',
  Card_RQ: '红Q', Card_BQ: '黑Q',
  Card_RK: '红K', Card_BK: '黑K',
  Card_RA: '红A', Card_BA: '黑A',
  Card_R2: '红2', Card_B2: '黑2',
}

const CARD_RANK_ORDER = ['3', '4', '5', '6', '7', '8', '9', 'X', 'J', 'Q', 'K', 'A', '2', 'BL', 'RB']

function cardEnumRank(card: string): string {
  if (card === 'Card_BL') return 'BL'
  if (card === 'Card_RB') return 'RB'
  if (card.startsWith('Card_R') || card.startsWith('Card_B')) return card.slice(6)
  return card.replace('Card_', '')
}

function sortCardEnums(cards: string[]): string[] {
  const rankIndex = (card: string) => {
    const idx = CARD_RANK_ORDER.indexOf(cardEnumRank(card))
    return idx >= 0 ? idx : CARD_RANK_ORDER.length
  }
  return [...cards].sort((a, b) => {
    const diff = rankIndex(a) - rankIndex(b)
    return diff !== 0 ? diff : a.localeCompare(b)
  })
}

function formatCardEnum(card: string) {
  return CARD_ENUM_LABEL[card] || card.replace('Card_', '')
}

function isRedCardEnum(card: string): boolean {
  return card.startsWith('Card_R') || card === 'Card_RB'
}

function mockRobotHandCards() {
  const raw = mockRobotStatus.value?.current_hand || mockRobotPendingAction.value?.current_hand || []
  return sortCardEnums(raw)
}

function isCardInPendingAction(card: string) {
  return mockRobotPendingAction.value?.cards?.includes(card) ?? false
}

function appendRobotExchange(
  label: string,
  method: 'GET' | 'POST',
  response: unknown,
  ok: boolean,
  request?: unknown,
) {
  mockRobotExchangeLog.value.unshift({
    id: ++mockRobotExchangeSeq,
    at: new Date().toLocaleTimeString(),
    label,
    method,
    request,
    response,
    ok,
  })
}

async function openMockRobotDialog() {
  closeMockMenu()
  if (!selectedAppId.value) {
    ElMessage.warning('请先选择测试应用')
    return
  }
  mockRobotScenarioId.value = ''
  mockRobotRoleId.value = '0'
  mockRobotDeviceId.value = ''
  mockRobotSession.value = null
  mockRobotStatus.value = null
  mockRobotRunResult.value = null
  mockRobotPendingAction.value = null
  mockRobotExchangeLog.value = []
  mockRobotExchangeSeq = 0
  mockRobotVisible.value = true
  await Promise.all([loadScenarioLibrary(), loadMockRobotDevices()])
}

async function loadMockRobotDevices() {
  try {
    const { data } = await fetchDevices()
    mockRobotDevices.value = data || []
    const simulated = mockRobotDevices.value.filter((d) => d.extra?.simulated)
    if (simulated.length && !mockRobotDeviceId.value) {
      mockRobotDeviceId.value = simulated[0].device_id
    }
  } catch {
    mockRobotDevices.value = []
  }
}

async function handleMockRobotStart() {
  if (!mockRobotScenarioId.value) {
    ElMessage.warning('请选择测试场景')
    return
  }
  if (!mockRobotDeviceId.value) {
    ElMessage.warning('请选择模拟机器人设备')
    return
  }
  mockRobotLoading.value = true
  mockRobotRunResult.value = null
  mockRobotPendingAction.value = null
  mockRobotExchangeLog.value = []
  mockRobotExchangeSeq = 0
  const startBody = {
    device_id: mockRobotDeviceId.value,
    scenario_id: mockRobotScenarioId.value,
    robot_role_id: mockRobotRoleId.value,
  }
  try {
    const { data: resp } = await startRobotSession(startBody)
    appendRobotExchange('POST /robot-sessions/start', 'POST', resp, resp.code === 0, startBody)
    if (resp.code !== 0 || !resp.data) {
      ElMessage.error(resp.message || '启动会话失败')
      return
    }
    mockRobotSession.value = resp.data
    mockRobotStatus.value = null
    ElMessage.success(`会话已启动 ${resp.data.session_id}`)
    await refreshMockRobotStatus(true)
    await handleRobotPrepEnterGame()
    await handleRobotPrepApplyInit()
    await handleRobotPrepPerception()
  } catch (e: any) {
    const err = e?.response?.data || { message: e?.message }
    appendRobotExchange('POST /robot-sessions/start', 'POST', err, false, startBody)
    ElMessage.error(e?.response?.data?.detail || e?.response?.data?.message || '启动失败')
  } finally {
    mockRobotLoading.value = false
  }
}

async function refreshMockRobotStatus(silent = false) {
  if (!mockRobotSession.value?.session_id) return
  const sid = mockRobotSession.value.session_id
  const { data: resp } = await fetchRobotSession(sid)
  if (!silent) {
    appendRobotExchange(`GET /robot-sessions/${sid}`, 'GET', resp, resp.code === 0)
  }
  if (resp.code === 0 && resp.data) {
    mockRobotStatus.value = resp.data
  }
}

async function handleRobotPrepEnterGame() {
  if (!mockRobotSession.value?.session_id) return
  const sid = mockRobotSession.value.session_id
  const { data: resp } = await mockRobotEnterGame(sid)
  appendRobotExchange(`POST /robot-sessions/mock/${sid}/enter-game`, 'POST', resp, resp.code === 0)
  if (resp.code === 0 && resp.data) {
    appendRobotExchange(
      `enter_game_hall payload (session=${resp.data.session_id})`,
      'GET',
      resp.data,
      true,
    )
  }
  await refreshMockRobotStatus(true)
}

async function handleRobotPrepApplyInit() {
  if (!mockRobotSession.value?.session_id) return
  const sid = mockRobotSession.value.session_id
  const initReq = { robot_role_id: mockRobotRoleId.value }
  const { data: resp } = await mockRobotApplyInit(sid)
  appendRobotExchange(
    `POST /robot-sessions/mock/${sid}/apply-init`,
    'POST',
    resp,
    resp.code === 0,
    initReq,
  )
  if (resp.code === 0 && resp.data?.init_command) {
    appendRobotExchange(
      `init_command (role=${resp.data.robot_role_id}, scene=${resp.data.scene_role_id})`,
      'GET',
      resp.data.init_command,
      true,
    )
  }
  await refreshMockRobotStatus(true)
}

async function handleRobotPrepPerception() {
  if (!mockRobotSession.value?.session_id) return
  const sid = mockRobotSession.value.session_id
  const { data: resp } = await mockRobotPerception(sid)
  appendRobotExchange(`POST /robot-sessions/mock/${sid}/perception`, 'POST', resp, resp.code === 0)
  await refreshMockRobotStatus(true)
}

async function handleRobotFetchNextAction() {
  if (!mockRobotSession.value?.session_id) return
  mockRobotLoading.value = true
  const sid = mockRobotSession.value.session_id
  const req = { robot_role_id: mockRobotRoleId.value }
  try {
    const { data: resp } = await fetchNextAction(sid, mockRobotRoleId.value)
    appendRobotExchange(
      `GET /robot-sessions/${sid}/next-action`,
      'GET',
      resp,
      resp.code === 0,
      req,
    )
    if (resp.code !== 0) {
      ElMessage.warning(resp.message || '暂无待执行动作')
      mockRobotPendingAction.value = null
      return
    }
    if (!resp.data) {
      ElMessage.info(resp.message || 'no_pending_action')
      mockRobotPendingAction.value = null
      return
    }
    mockRobotPendingAction.value = resp.data
    ElMessage.success(`已获取 Action：step ${resp.data.step} · ${resp.data.command}`)
    await refreshMockRobotStatus(true)
  } catch (e: any) {
    appendRobotExchange(
      `GET /robot-sessions/${sid}/next-action`,
      'GET',
      e?.response?.data || e?.message,
      false,
      req,
    )
    ElMessage.error(e?.response?.data?.detail || '获取 Action 失败')
  } finally {
    mockRobotLoading.value = false
  }
}

async function handleRobotReportResult() {
  const action = mockRobotPendingAction.value
  if (!mockRobotSession.value?.session_id || !action) {
    ElMessage.warning('请先获取当前 Action')
    return
  }
  mockRobotLoading.value = true
  const sid = mockRobotSession.value.session_id
  const resultBody = {
    robot_role_id: mockRobotRoleId.value,
    status: 'success' as const,
    before_snapshot: {
      table_state: { current_turn: mockRobotRoleId.value },
      hands: {},
    },
    after_snapshot: {
      table_state: { current_turn: mockRobotRoleId.value },
      hands: {},
    },
    robot_raw: {
      code: 0,
      message: 'ok',
      data: {
        executed_command: action.command,
        actual_cards: action.cards,
      },
    },
    compare_result: 'pass',
  }
  try {
    const { data: resp } = await reportActionResult(sid, action.action_id, resultBody)
    appendRobotExchange(
      `POST /robot-sessions/${sid}/actions/${action.action_id}/result`,
      'POST',
      resp,
      resp.code === 0,
      resultBody,
    )
    if (resp.code !== 0) {
      ElMessage.error(resp.message || '汇报结果失败')
      return
    }
    const matched = resp.data?.matched_library_items || []
    if (matched.length) {
      markMatchedLibraryItems(matched)
    }
    mockRobotPendingAction.value = null
    const matchHint = matched.length
      ? `，已标记 ${matched.length} 个牌型组合（出牌 +1）`
      : action.command === 'Btn_Throw' && (resp.data?.played_cards?.length || action.cards?.length)
        ? '，未匹配到牌库组合'
        : ''
    ElMessage.success(`已存储 step ${action.step} 执行结果${matchHint}`)
    await refreshMockRobotStatus(true)
    await handleRobotPrepPerception()
  } catch (e: any) {
    appendRobotExchange(
      `POST /robot-sessions/${sid}/actions/${action.action_id}/result`,
      'POST',
      e?.response?.data || e?.message,
      false,
      resultBody,
    )
    ElMessage.error(e?.response?.data?.detail || '汇报结果失败')
  } finally {
    mockRobotLoading.value = false
  }
}

async function handleMockRobotTick() {
  if (!mockRobotSession.value?.session_id) return
  mockRobotLoading.value = true
  try {
    const { data: resp } = await mockRobotTick(mockRobotSession.value.session_id)
    appendRobotExchange('POST mock/tick', 'POST', resp, resp.code === 0)
    if (resp.code !== 0) {
      ElMessage.error(resp.message || '单步推进失败')
      return
    }
    const matched = resp.data?.detail?.result?.matched_library_items
    if (Array.isArray(matched) && matched.length) {
      markMatchedLibraryItems(matched)
    }
    await refreshMockRobotStatus(true)
    ElMessage.success(resp.data?.completed ? '会话已完成' : `tick: ${resp.data?.action}`)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || 'tick 失败')
  } finally {
    mockRobotLoading.value = false
  }
}

async function handleMockRobotRun() {
  if (!mockRobotSession.value?.session_id) return
  mockRobotLoading.value = true
  try {
    const { data: resp } = await mockRobotRun(mockRobotSession.value.session_id)
    appendRobotExchange('POST mock/run', 'POST', resp, resp.code === 0)
    if (resp.code !== 0 || !resp.data) {
      ElMessage.error(resp.message || '自动跑通失败')
      return
    }
    mockRobotRunResult.value = resp.data
    for (const tick of resp.data.ticks || []) {
      const matched = tick.detail?.result?.matched_library_items
      if (Array.isArray(matched) && matched.length) {
        markMatchedLibraryItems(matched)
      }
    }
    await refreshMockRobotStatus(true)
    ElMessage.success(`跑通完成：执行 ${resp.data.actions_executed} 个动作，phase=${resp.data.final_phase}`)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '跑通失败')
  } finally {
    mockRobotLoading.value = false
  }
}
</script>

<template>
  <div class="test-hall" @click="closeMockMenu">
    <!-- 主聊天区 -->
    <div class="chat-main">
      <header class="chat-topbar">
        <div class="topbar-start">
          <div class="topbar-brand">
            <div class="brand-badge">CT</div>
            <div class="topbar-info">
              <h1 class="topbar-title">测试聊天室</h1>
              <p v-if="selectedApp" class="topbar-sub">{{ selectedApp.app_id }}</p>
              <p v-else class="topbar-sub">请先选择测试应用</p>
            </div>
          </div>
          <div class="topbar-mock-wrap" @click.stop>
            <button
              type="button"
              class="mock-entry-btn"
              :class="{ active: mockMenuVisible }"
              title="Mock 调试菜单"
              @click="toggleMockMenu"
            >
              Mock
            </button>
            <div v-if="mockMenuVisible" class="mock-menu">
              <div class="mock-menu-title">Mock 调试</div>
              <button type="button" class="mock-menu-item" :disabled="!selectedAppId || simulateRobotLoading" @click="handleSimulateRobots(1); closeMockMenu()">
                测试组 · 模拟 +1 机器人
              </button>
              <button type="button" class="mock-menu-item" :disabled="!selectedAppId || simulateRobotLoading" @click="handleSimulateFillTable(); closeMockMenu()">
                测试组 · 凑满一桌
              </button>
              <button type="button" class="mock-menu-item mock-menu-item--danger" :disabled="simulateRobotLoading" @click="handleClearSimulatedRobots(); closeMockMenu()">
                测试组 · 清除模拟机器人
              </button>
              <button type="button" class="mock-menu-item mock-menu-item--primary" @click="openMockDealDialog">
                模拟场景发牌
              </button>
              <button type="button" class="mock-menu-item mock-menu-item--primary" @click="openMockScriptDialog">
                完整场景剧本
              </button>
              <button type="button" class="mock-menu-item mock-menu-item--primary" @click="openMockRobotDialog">
                Robot 会话 Mock
              </button>
            </div>
          </div>
        </div>
        <div class="topbar-end">
          <div class="topbar-app-wrap">
            <label class="topbar-app-label">测试应用</label>
            <el-select
              v-model="selectedAppId"
              placeholder="选择应用"
              class="topbar-app-select"
              size="default"
              filterable
            >
              <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
            </el-select>
          </div>
          <div class="topbar-assistants">
            <button
              type="button"
              class="gen-case-btn gen-case-btn--compact"
              title="测试用例生成小助手"
              :disabled="!selectedAppId || caseGenerating"
              @click="openCaseDialog"
            >
              <el-icon><Promotion /></el-icon>
              <span>用例生成</span>
            </button>
            <button
              type="button"
              class="gen-case-btn gen-case-btn--compact gen-case-btn--scenario"
              title="测试场景生成小助手"
              :disabled="!selectedAppId || !appTestCases.length || scenarioGenerating"
              @click="openScenarioDialog"
            >
              <el-icon><Collection /></el-icon>
              <span>场景生成</span>
            </button>
          </div>
          <div class="topbar-actions">
            <el-button :icon="Refresh" circle @click="resetChat" title="重置会话" />
          </div>
        </div>
      </header>

      <!-- 消息区 -->
      <div ref="chatContainer" class="chat-scroll">
        <div class="chat-inner">
          <div v-for="msg in messages" :key="msg.id" :class="['msg-row', msg.role]">
            <!-- 测试组满桌卡片 -->
            <template v-if="msg.cardType === 'test_group_ready' && msg.testGroup">
              <div class="ai-avatar test-group-avatar">
                <el-icon><Collection /></el-icon>
              </div>
              <div class="msg-col">
                <div class="test-group-card">
                  <div class="test-group-card-head">
                    <span v-if="msg.testGroup && testGroupAssignmentLabel(msg.testGroup)" class="test-group-card-badge">
                      {{ testGroupAssignmentLabel(msg.testGroup) }}
                    </span>
                    <strong>{{ msg.testGroup.name }}</strong>
                    <span class="test-group-card-status">已满 {{ msg.testGroup.role_count }} 台机器人</span>
                    <span
                      v-if="msg.testGroup.status !== 'ready'"
                      class="test-group-card-status-warn"
                    >
                      {{ testGroupStatusLabel(msg.testGroup.status) }}
                    </span>
                  </div>
                  <p class="test-group-card-desc">
                    请从当前 App 场景库中选择要测试的场景。
                  </p>
                  <details class="test-group-deal-rules-fold">
                    <summary>组牌规则</summary>
                    <pre class="test-group-make-deal-rules-text">{{ TEST_GROUP_MAKE_DEAL_RULES }}</pre>
                  </details>
                  <ul class="test-group-bind-list">
                    <li v-for="m in msg.testGroup.members" :key="m.id">
                      <span class="bind-role">机器人 {{ m.role_id }}</span>
                      <span class="bind-device">{{ m.device_name || m.device_id }}</span>
                    </li>
                  </ul>
                  <div v-if="msg.testGroup.bound_scenarios?.length" class="test-group-bound-preview">
                    已绑定：{{ boundScenarioLabel(msg.testGroup) }}
                  </div>
                  <div class="test-group-card-actions">
                    <el-button
                      plain
                      :disabled="msg.testGroup.status === 'running'"
                      @click="openTestGroupSettings(msg.testGroup)"
                    >
                      设置
                    </el-button>
                    <el-button
                      type="primary"
                      plain
                      @click="openScenarioPicker(msg.testGroup)"
                    >
                      选择测试场景
                    </el-button>
                    <el-button
                      type="primary"
                      :loading="testGroupActionLoading === msg.testGroup.id"
                      :disabled="msg.testGroup.status !== 'ready' || !(msg.testGroup.bound_scenarios?.length || msg.testGroup.test_scenario_id)"
                      @click="handleStartGroupTest(msg.testGroup)"
                    >
                      开始测试
                    </el-button>
                    <el-button @click="handleCancelTestGroup(msg.testGroup)">取消</el-button>
                  </div>
                </div>
                <time class="msg-time">{{ msg.time }}</time>
              </div>
            </template>

            <!-- AI -->
            <template v-else-if="msg.role === 'assistant'">
              <div class="ai-avatar">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor">
                  <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-1 14H9V8h2v8zm4 0h-2V8h2v8z"/>
                </svg>
              </div>
              <div class="msg-col">
                <!-- 深度思考卡片 -->
                <div v-if="showThinkCard(msg)" :class="['think-block', { active: isThinking(msg), done: msg.phase === 'answer' || msg.phase === 'done' }]">
                  <button type="button" class="think-toggle" @click="msg.thinkCollapsed = !msg.thinkCollapsed">
                    <span class="think-dot" :class="{ pulse: isThinking(msg) }" />
                    <span class="think-title">
                      {{ isThinking(msg) ? '深度思考中' : '深度思考' }}
                    </span>
                    <span v-if="isThinking(msg)" class="think-dots"><i /><i /><i /></span>
                    <el-icon class="think-chevron">
                      <ArrowUp v-if="!msg.thinkCollapsed" />
                      <ArrowDown v-else />
                    </el-icon>
                  </button>
                  <div v-show="!msg.thinkCollapsed" class="think-content">
                    <span class="typewriter">{{ msg.thinking }}</span>
                    <span v-if="isThinking(msg)" class="caret" />
                  </div>
                </div>

                <!-- 回答气泡 -->
                <div
                  v-if="msg.content || isAnswering(msg) || (msg.phase === 'thinking' && !msg.thinking)"
                  :class="['answer-block', { streaming: isAnswering(msg) }]"
                >
                  <span v-if="msg.content" class="typewriter">{{ msg.content }}</span>
                  <span v-else-if="isAnswering(msg)" class="caret-only"><span class="caret" /></span>
                  <span v-if="isAnswering(msg)" class="caret" />
                </div>

                <!-- 仅思考中、尚无回答 -->
                <div v-else-if="isThinking(msg) && !msg.content" class="answer-placeholder">
                  <span class="think-dots lg"><i /><i /><i /></span>
                </div>

                <time class="msg-time">{{ msg.time }}</time>
              </div>
            </template>

            <!-- User -->
            <template v-else-if="msg.role === 'user'">
              <div class="msg-col user-col">
                <div v-if="msg.hasFile && msg.fileName" class="file-chip" @click="msg.fileCollapsed = !msg.fileCollapsed">
                  <el-icon><Document /></el-icon>
                  <span>{{ msg.fileName }}</span>
                  <el-icon><ArrowDown v-if="msg.fileCollapsed" /><ArrowUp v-else /></el-icon>
                </div>
                <div v-if="msg.hasFile && msg.fileContent && !msg.fileCollapsed" class="file-snippet">
                  {{ msg.fileContent.slice(0, 1500) }}{{ msg.fileContent.length > 1500 ? '…' : '' }}
                </div>
                <div class="user-bubble">{{ msg.content }}</div>
                <time class="msg-time">{{ msg.time }}</time>
              </div>
              <div class="user-avatar">我</div>
            </template>
          </div>
        </div>
      </div>

      <!-- 输入区 -->
      <footer class="chat-composer">
        <div class="composer-box">
          <div v-if="attachedFile" class="composer-attach">
            <el-icon><Document /></el-icon>
            <span>{{ attachedFile.name }}</span>
            <button type="button" class="attach-remove" @click="removeAttachedFile">
              <el-icon><Close /></el-icon>
            </button>
          </div>
          <textarea
            v-model="inputText"
            class="composer-input"
            placeholder="在这里输入测试需求，探索模型的无限可能…"
            rows="1"
            :disabled="sending"
            @keydown.enter.exact.prevent="sendMessage"
          />
          <div class="composer-bar">
            <div class="composer-tools">
              <input ref="fileInputRef" type="file" accept=".txt,.csv,.json,.md,.log" hidden @change="handleFileChange" />
              <button type="button" class="tool-btn" :disabled="sending" title="上传附件" @click="triggerFileUpload">
                <el-icon><Upload /></el-icon>
              </button>
              <span v-if="selectedApp" class="composer-hint">当前应用：{{ selectedApp.name }}</span>
            </div>
            <div class="composer-send">
              <span class="char-count">{{ inputText.length }}/32000</span>
              <button
                v-if="sending"
                type="button"
                class="send-btn stop"
                @click="stopStreaming"
              >
                <span class="stop-icon" />
              </button>
              <button
                v-else
                type="button"
                class="send-btn"
                :disabled="!inputText.trim()"
                @click="sendMessage"
              >
                <el-icon><Promotion /></el-icon>
              </button>
            </div>
          </div>
        </div>
        <p class="composer-disclaimer">内容由 AI 生成，仅供参考。测试报告请以实际 RPA 执行结果为准。</p>
      </footer>
    </div>

    <!-- 右侧资源面板 -->
    <aside class="resource-panel">
      <!-- 测试组状态 -->
      <section class="resource-card resource-card--test-groups">
        <header class="resource-head">
          <el-icon><Promotion /></el-icon>
          <span>测试组</span>
          <div class="resource-head-actions">
            <button
              type="button"
              class="resource-action-btn"
              title="手动编组"
              :disabled="!selectedAppId || manualGroupCreating"
              @click="openManualGroupPicker()"
            >
              <el-icon><Plus /></el-icon>
            </button>
            <button
              type="button"
              class="resource-action-btn"
              title="刷新测试组列表"
              :disabled="!selectedAppId || testGroupsLoading"
              @click="loadTestGroups()"
            >
              <el-icon><Refresh /></el-icon>
            </button>
          </div>
        </header>
        <div v-loading="testGroupsLoading" class="resource-body">
          <p v-if="selectedApp && selectedApp.role_count" class="test-group-hint">
            需要 {{ selectedApp.role_count }} 台机器人 · 点「+」手动编组；已创建的组可点「调整编组」修改机器人
          </p>
          <template v-if="testGroups.length">
            <div
              v-for="grp in testGroups"
              :key="grp.id"
              :class="['test-group-row', { 'test-group-row--running': grp.status === 'running' }]"
            >
              <div
                class="test-group-row-head is-clickable"
                @click="openTestGroupDetail(grp)"
              >
                <strong>{{ grp.name }}</strong>
                <div class="test-group-row-head-end" @click.stop>
                  <span :class="['test-group-status', grp.status]">{{ testGroupStatusLabel(grp.status) }}</span>
                  <span v-if="testGroupAssignmentLabel(grp)" class="test-group-assign-tag">{{ testGroupAssignmentLabel(grp) }}</span>
                  <button
                    type="button"
                    class="test-group-view-btn"
                    title="查看测试计划"
                    @click="openTestGroupDetail(grp)"
                  >
                    详情
                  </button>
                  <button
                    v-if="grp.status === 'running'"
                    type="button"
                    class="test-group-view-btn"
                    title="查看运行情况"
                    @click="openTestGroupRuntime(grp)"
                  >
                    运行
                  </button>
                  <button
                    v-if="grp.status === 'running'"
                    type="button"
                    class="test-group-stop-btn"
                    title="中断测试"
                    :disabled="testGroupStoppingId === grp.id"
                    @click="handleStopTestGroup(grp)"
                  >
                    中断
                  </button>
                  <button
                    v-if="grp.status !== 'running'"
                    type="button"
                    class="test-group-adjust-btn"
                    title="调整编组"
                    @click="openTestGroupSettings(grp, true)"
                  >
                    调整编组
                  </button>
                  <button
                    type="button"
                    class="test-group-settings-btn"
                    title="测试组设置"
                    :disabled="grp.status === 'running'"
                    @click="openTestGroupSettings(grp, false)"
                  >
                    <el-icon><Setting /></el-icon>
                  </button>
                  <button
                    type="button"
                    class="test-group-delete-btn"
                    title="删除测试组"
                    :disabled="testGroupDeletingId === grp.id || grp.status === 'running'"
                    @click="handleDeleteTestGroup(grp)"
                  >
                    <el-icon><Delete /></el-icon>
                  </button>
                </div>
              </div>
              <div class="test-group-row-meta">
                {{ grp.member_count }}/{{ grp.role_count }} 台
                <span v-if="testGroupRoomLabel(grp)"> · {{ testGroupRoomLabel(grp) }}</span>
                <span v-if="grp.bound_scenarios?.length">
                  · 已绑 {{ grp.bound_scenarios.length }} 场景
                </span>
                <span v-else-if="grp.test_scenario_title"> · {{ grp.test_scenario_title }}</span>
              </div>
              <p v-if="testGroupStopHint(grp)" class="test-group-stop-hint">{{ testGroupStopHint(grp) }}</p>
              <ul v-if="grp.members.length" class="test-group-mini-members">
                <li
                  v-for="m in grp.members"
                  :key="m.id"
                  :class="{ 'is-editable': grp.status !== 'running' }"
                  :title="grp.status !== 'running' ? '点击调整编组' : ''"
                  @click="grp.status !== 'running' && openTestGroupSettings(grp, true)"
                >
                  <code>{{ m.role_id }}</code> {{ m.device_name || m.device_id }}
                </li>
              </ul>
            </div>
          </template>
          <p v-else-if="!testGroupsLoading && selectedAppId" class="resource-empty">
            暂无测试组，请点击「+」手动编组
          </p>
          <p v-else-if="!selectedAppId" class="resource-empty">请先选择测试应用</p>
        </div>
      </section>

      <!-- 测试规则 + 参考文档（Tab 切换） -->
      <section class="resource-card resource-card--rules-docs">
        <header class="resource-head">
          <el-icon><Collection /></el-icon>
          <span>规则与文档</span>
          <button
            v-if="resourceRulesDocsTab === 'docs'"
            type="button"
            class="resource-action-btn resource-head-upload"
            title="上传文档"
            :disabled="!selectedAppId"
            @click="openUploadDialog"
          >
            <el-icon><Upload /></el-icon>
          </button>
        </header>
        <el-tabs v-model="resourceRulesDocsTab" class="resource-rules-docs-tabs">
          <el-tab-pane name="rules">
            <template #label>
              <span class="resource-tab-label">测试规则</span>
              <span v-if="appGameRules.length" class="resource-tab-count">{{ appGameRules.length }}</span>
            </template>
            <div v-loading="rulesLoading" class="resource-tab-body">
              <template v-if="!rulesLoading && appGameRules.length">
                <div
                  v-for="rule in appGameRules"
                  :key="rule.id"
                  class="rule-chip clickable"
                  @click="openRuleDetail(rule)"
                >
                  <span class="rule-chip-name">{{ rule.rule_name }}</span>
                  <span class="rule-chip-arrow">→</span>
                </div>
              </template>
              <p v-else-if="!rulesLoading" class="resource-empty">暂未绑定测试规则</p>
            </div>
          </el-tab-pane>
          <el-tab-pane name="docs">
            <template #label>
              <span class="resource-tab-label">参考文档</span>
              <span v-if="appDocuments.length" class="resource-tab-count">{{ appDocuments.length }}</span>
            </template>
            <div v-loading="docsLoading" class="resource-tab-body">
              <template v-if="!docsLoading && appDocuments.length">
                <div v-for="doc in appDocuments" :key="doc.id" class="doc-row">
                  <div class="doc-icon-wrap"><el-icon><Document /></el-icon></div>
                  <div class="doc-text">
                    <span class="doc-title">{{ doc.name }}</span>
                    <span class="doc-meta">{{ doc.uploaded_at }} · {{ (doc.size / 1024).toFixed(1) }} KB</span>
                  </div>
                  <button type="button" class="doc-delete-btn" title="删除文档" @click="removeDocument(doc.id)">
                    <el-icon><Close /></el-icon>
                  </button>
                </div>
              </template>
              <p v-else-if="!docsLoading" class="resource-empty">暂无参考文档，可点右上角上传</p>
            </div>
          </el-tab-pane>
        </el-tabs>
      </section>

      <!-- 测试用例 -->
      <section class="resource-card resource-card--cases">
        <header class="resource-head">
          <el-icon><Document /></el-icon>
          <span>测试用例</span>
          <span v-if="appTestCases.length" class="resource-count-badge">{{ appTestCases.length }}</span>
        </header>
        <div class="tc-batch-toolbar">
          <button
            type="button"
            class="tc-batch-btn"
            :disabled="!selectedAppId || reportLoading"
            title="汇总全部用例与对局场景"
            @click="openTestReport"
          >
            <el-icon><DataAnalysis /></el-icon>
            <span>生成报表</span>
          </button>
          <button
            type="button"
            class="tc-batch-btn tc-batch-btn--danger"
            :disabled="!selectedAppId || batchResetLoading"
            title="清空全部场景并重置为待执行"
            @click="confirmBatchResetForRerun"
          >
            <el-icon><RefreshRight /></el-icon>
            <span>{{ batchResetLoading ? '清空中…' : '清空重跑' }}</span>
          </button>
        </div>
        <div v-loading="casesLoading" class="resource-body resource-body--cases">
          <template v-if="!casesLoading && appTestCases.length">
            <div
              v-for="tc in appTestCases"
              :key="tc.id"
              :class="['test-case-row', testCaseRowClasses(tc)]"
              :title="tc.prompt"
              @click="openTestCaseDetail(tc.id)"
            >
              <div class="test-case-icon" :class="{ 'test-case-icon--saved': (tc.scenario_count ?? 0) > 0 }">
                <el-icon><Promotion /></el-icon>
              </div>
              <div class="test-case-text">
                <span class="test-case-title">{{ tc.title }}</span>
                <span class="test-case-meta">
                  <span :class="['test-case-status', tc.status]">{{ caseStatusLabel(tc.status) }}</span>
                  <span
                    v-if="(tc.scenario_count ?? 0) > 0"
                    class="test-case-scenario-badge"
                    :title="`已保存 ${tc.scenario_count} 个测试场景`"
                  >{{ tc.scenario_count }} 场景</span>
                  <span v-if="tc.created_at"> · {{ tc.created_at }}</span>
                </span>
              </div>
              <button type="button" class="doc-delete-btn" title="删除用例" @click.stop="removeTestCase(tc.id); $event.stopPropagation()">
                <el-icon><Close /></el-icon>
              </button>
            </div>
          </template>
          <p v-else-if="!casesLoading" class="resource-empty">暂无测试用例，可用顶部小助手生成并导入</p>
        </div>
      </section>

      <!-- 所有牌型 -->
      <section class="resource-card resource-card--card-types">
        <header class="resource-head">
          <el-icon><Collection /></el-icon>
          <span>所有牌型</span>
        </header>
        <div class="resource-body resource-body--card-types">
          <p v-if="cardTypesLoading" class="resource-empty">加载牌型中…</p>
          <ul v-else-if="cardTypeList.length" class="card-type-list">
            <li
              v-for="ct in cardTypeList"
              :key="ct.type"
              class="card-type-list-item"
            >
              <button type="button" class="card-type-list-main" @click="openCardTypeDetail(ct)">
                <div class="card-type-left">
                  <span class="card-type-name">{{ ct.name }}</span>
                  <code class="card-type-code">{{ ct.type }}</code>
                </div>
                <div class="card-type-list-meta">
                  <span class="card-type-count">{{ ct.count.toLocaleString() }} 种</span>
                  <span
                    v-if="cardTypePlayedCounts[ct.type]"
                    class="card-type-played-badge"
                  >已出 {{ cardTypePlayedCounts[ct.type] }}</span>
                </div>
              </button>
            </li>
          </ul>
          <p v-else class="resource-empty">暂无牌型数据</p>
        </div>
      </section>
    </aside>

    <!-- 牌型完整列表弹框 -->
    <el-dialog
      v-model="cardTypeDetailVisible"
      :title="cardTypeDetailMeta ? `${cardTypeDetailMeta.name}（${cardTypeDetailMeta.type}）` : '牌型列表'"
      width="920px"
      :close-on-click-modal="false"
      destroy-on-close
      class="card-type-detail-dialog"
    >
      <div v-if="cardTypeDetailMeta" class="card-type-detail-body">
        <div class="card-type-detail-toolbar">
          <span class="card-type-detail-total">共 {{ cardTypeDetailTotal.toLocaleString() }} 种组合</span>
          <div class="card-type-detail-filters">
            <el-radio-group v-model="cardTypePlayedFilter" size="small" title="筛选当前页">
              <el-radio-button value="all">全部</el-radio-button>
              <el-radio-button value="unplayed">未出过</el-radio-button>
              <el-radio-button value="played">已出过</el-radio-button>
            </el-radio-group>
            <el-select
              v-if="cardTypeDetailMinorSizes.length > 1"
              v-model="cardTypeDetailMinorSize"
              placeholder="全部子类型"
              clearable
              size="small"
              style="width: 160px"
              @change="onCardTypeMinorSizeChange"
            >
              <el-option
                v-for="ms in cardTypeDetailMinorSizes"
                :key="ms"
                :label="minorSizeLabel(ms)"
                :value="ms"
              />
            </el-select>
          </div>
        </div>
        <div class="card-type-detail-table-wrap">
          <el-table
            v-loading="cardTypeDetailLoading"
            :data="cardTypeDetailItemsDisplay"
            stripe
            size="small"
            height="100%"
            empty-text="暂无数据"
          >
            <el-table-column label="出牌" width="120" align="center" fixed="left">
              <template #default="{ row }">
                <div class="card-type-played-cell">
                  <el-checkbox
                    :model-value="!!row.played"
                    @update:model-value="(val: boolean) => toggleItemPlayed(row, val)"
                    @click.stop
                  >
                    已出
                  </el-checkbox>
                  <span v-if="row.playCount > 0" class="card-type-play-count">×{{ row.playCount }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="id" label="ID" width="72" />
            <el-table-column prop="cards" label="牌面组合" min-width="200" show-overflow-tooltip />
            <el-table-column prop="minor_size" label="minor_size" width="92" align="center" />
            <el-table-column prop="type_value" label="type值" width="88" align="center">
              <template #default="{ row }"><code>{{ row.type_value }}</code></template>
            </el-table-column>
            <el-table-column prop="major_shape" label="major_shape" min-width="180" show-overflow-tooltip />
          </el-table>
        </div>
        <div class="card-type-detail-pagination">
          <el-pagination
            :current-page="cardTypeDetailPage"
            :page-size="cardTypeDetailPageSize"
            :total="cardTypeDetailTotal"
            :page-sizes="[20, 50, 100, 200]"
            layout="total, sizes, prev, pager, next"
            background
            small
            @current-change="onCardTypePageChange"
            @size-change="onCardTypePageSizeChange"
          />
        </div>
      </div>
    </el-dialog>

    <!-- 游戏规则详情弹框 -->
    <el-dialog v-model="ruleDetailVisible" :title="ruleDetailRule?.rule_name || '游戏规则'" width="800px" :close-on-click-modal="false" destroy-on-close>
      <div v-if="ruleDetailRule" class="rule-detail-body">
        <div class="rule-meta-bar">
          <span v-if="ruleDetailRule.version" class="rule-version">版本 {{ ruleDetailRule.version }}</span>
          <span v-if="ruleDetailRule.created_at" class="rule-date">{{ ruleDetailRule.created_at }}</span>
        </div>
        <div class="rule-markdown" v-html="ruleDetailHtml" />
      </div>
    </el-dialog>

    <!-- 文档上传对话框 -->
    <el-dialog v-model="uploadDialogVisible" title="上传测试文档" width="460px" :close-on-click-modal="false" destroy-on-close>
      <div class="upload-dialog-body">
        <div class="upload-dropzone" @click="uploadInputRef?.click()">
          <input ref="uploadInputRef" type="file" accept=".txt,.csv,.json,.md,.log,.yaml,.yml,.xml" hidden @change="handleUploadFileChange" />
          <template v-if="uploadFile">
            <div class="dropzone-file">
              <el-icon class="dropzone-file-icon"><Document /></el-icon>
              <span class="dropzone-file-name">{{ uploadFile.name }}</span>
              <span class="dropzone-file-size">{{ (uploadFile.size / 1024).toFixed(1) }} KB</span>
            </div>
            <button type="button" class="dropzone-reselect">点击重新选择</button>
          </template>
          <template v-else>
            <el-icon class="dropzone-icon"><Upload /></el-icon>
            <p class="dropzone-hint">点击选择文件或拖拽到此处</p>
            <p class="dropzone-tip">支持 txt / csv / json / md / log / yaml / xml</p>
          </template>
        </div>

        <div class="upload-field">
          <label class="upload-label">描述（可选）</label>
          <el-input v-model="uploadDescription" placeholder="简要描述文档内容" maxlength="100" show-word-limit />
        </div>

        <div class="upload-tip-row">
          <el-icon><InfoFilled /></el-icon>
          <span>上传后系统将自动对文档进行分块、向量化，并可用于智能问答</span>
        </div>
      </div>
      <template #footer>
        <el-button @click="uploadDialogVisible = false">取消</el-button>
        <el-button type="primary" :disabled="!uploadFile" :loading="uploading" @click="submitUpload">
          {{ uploading ? '上传并向量化中…' : '确认上传' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 测试用例生成对话框 -->
    <el-dialog
      v-model="caseDialogVisible"
      class="case-gen-dialog"
      width="960px"
      :show-close="true"
      :close-on-click-modal="false"
      align-center
      destroy-on-close
      @closed="stopCaseGenerate"
    >
      <template #header>
        <div class="case-dialog-header">
          <div class="case-dialog-header-left">
            <div class="brand-badge case-dialog-badge">助</div>
            <div>
              <h2 class="case-dialog-title">测试用例生成小助手</h2>
              <p class="case-dialog-sub">
                <template v-if="selectedApp">当前游戏：{{ selectedApp.name }}</template>
                <template v-else>请先在右侧选择要测试的游戏</template>
              </p>
            </div>
          </div>
        </div>
      </template>

      <div class="case-dialog-shell">
        <!-- 说明（面向非技术用户） -->
        <div class="case-intro">
          <p class="case-intro-text">
            我会根据<strong>游戏规则</strong>和您写的<strong>测试要求</strong>，帮您生成通俗好懂的测试用例。
            用例可在平台转成<strong>测试场景</strong>，再配合自动化，就能<strong>一条一条</strong>跑完测试。
          </p>
        </div>

        <!-- 测试要求输入 -->
        <div class="case-composer">
          <label class="case-input-label">您的测试要求（选填）</label>
          <div class="case-composer-inner">
            <el-input
              v-model="caseHint"
              type="textarea"
              :autosize="{ minRows: 2, maxRows: 4 }"
              placeholder="例如：多测「单张、对子」；重点看「三带二」能不能打…"
              :disabled="caseGenerating"
              resize="none"
              class="case-composer-input"
            />
          </div>
        </div>

        <!-- 三路生成进度 -->
        <div class="case-stream-cards">
          <div :class="['case-stream-card', { active: caseGenerating && !caseActive, done: !!caseActive }]">
            <span class="case-stream-dot" />
            <span class="case-stream-label">主打出牌</span>
            <span v-if="caseGenerating && !caseActive" class="case-stream-status">生成中</span>
            <span v-else-if="caseActive" class="case-stream-status done">{{ computedActiveRows.length || '—' }} 条</span>
            <span v-else class="case-stream-status">待生成</span>
          </div>
          <div :class="['case-stream-card', { active: caseGenerating && !caseFollow, done: !!caseFollow }]">
            <span class="case-stream-dot" />
            <span class="case-stream-label">跟牌对抗</span>
            <span v-if="caseGenerating && !caseFollow" class="case-stream-status">生成中</span>
            <span v-else-if="caseFollow" class="case-stream-status done">{{ computedFollowRows.length || '—' }} 条</span>
            <span v-else class="case-stream-status">待生成</span>
          </div>
          <div :class="['case-stream-card', { active: caseGenerating && !caseSpecial, done: !!caseSpecial }]">
            <span class="case-stream-dot" />
            <span class="case-stream-label">特殊牌型</span>
            <span v-if="caseGenerating && !caseSpecial" class="case-stream-status">生成中</span>
            <span v-else-if="caseSpecial" class="case-stream-status done">{{ computedSpecialRows.length || '—' }} 条</span>
            <span v-else class="case-stream-status">待生成</span>
          </div>
        </div>

        <!-- 导入工具条 -->
        <div v-if="(caseActive || caseFollow || caseSpecial) && !caseGenerating" class="case-import-bar">
          <el-checkbox :model-value="allSelected()" @change="toggleSelectAll()">全选当前结果</el-checkbox>
          <span class="case-import-count">已选 <strong>{{ caseSelectedKeys.size }}</strong> 条</span>
          <button
            type="button"
            class="case-import-btn"
            :disabled="caseSelectedKeys.size === 0 || caseImporting"
            @click="importSelected"
          >
            {{ caseImporting ? '导入中…' : '导入到测试用例' }}
          </button>
        </div>

        <!-- 三路输出 Tabs -->
        <el-tabs v-if="caseActive || caseFollow || caseSpecial" v-model="caseActiveTab" class="case-tabs">
          <el-tab-pane name="active">
            <template #label>
              <span class="case-tab-label">主打出牌</span>
            </template>
            <div class="case-tab-content">
              <div class="case-result-card">
              <div class="case-toolbar">
                <span class="case-stat"><span class="case-stat-num">{{ computedActiveRows.length }}</span> 条用例</span>
                <button type="button" class="case-toolbar-btn" @click="navigator.clipboard?.writeText(caseActive)">复制 CSV</button>
              </div>
              <div v-if="computedActiveRows.length" class="case-table-wrap">
                <table class="csv-table">
                  <thead><tr><th style="width:30px"></th><th v-for="h in computedActiveHeaders" :key="h">{{ h }}</th></tr></thead>
                  <tbody>
                    <tr v-for="(row, i) in computedActiveRows" :key="row.index" :class="{ selected: isRowSelected('active', i) }">
                      <td><el-checkbox :model-value="isRowSelected('active', i)" @change="toggleRow('active', i)" /></td>
                      <td>{{ row.index }}</td><td>{{ row.category }}</td>
                      <td><span :class="['direction-tag', row.direction]">{{ row.direction }}</span></td>
                      <td>{{ row.cardType }}</td><td><code>{{ row.typeValue }}</code></td>
                      <td>{{ row.minorSize }}</td><td class="cell-scenario">{{ row.scenario }}</td>
                      <td><code>{{ row.example }}</code></td><td><code>{{ row.inputData }}</code></td>
                      <td>{{ row.expectedOutput }}</td><td>{{ row.verifyPoint }}</td><td>{{ row.boundary }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div v-else class="case-stream-panel">
                <p class="case-stream-hint">
                  <span class="think-dot pulse" />
                  正在生成主打出牌用例…
                </p>
                <pre class="case-markdown typewriter">{{ caseActive }}<span v-if="caseGenerating && !caseActive" class="caret" /></pre>
              </div>
              </div>
            </div>
          </el-tab-pane>
          <el-tab-pane name="follow">
            <template #label>
              <span class="case-tab-label">跟牌对抗</span>
            </template>
            <div class="case-tab-content">
              <div class="case-result-card">
              <div class="case-toolbar">
                <span class="case-stat"><span class="case-stat-num">{{ computedFollowRows.length }}</span> 条用例</span>
                <button type="button" class="case-toolbar-btn" @click="navigator.clipboard?.writeText(caseFollow)">复制 CSV</button>
              </div>
              <div v-if="computedFollowRows.length" class="case-table-wrap">
                <table class="csv-table">
                  <thead><tr><th style="width:30px"></th><th v-for="h in computedFollowHeaders" :key="h">{{ h }}</th></tr></thead>
                  <tbody>
                    <tr v-for="(row, i) in computedFollowRows" :key="row.index" :class="{ selected: isRowSelected('follow', i) }">
                      <td><el-checkbox :model-value="isRowSelected('follow', i)" @change="toggleRow('follow', i)" /></td>
                      <td>{{ row.index }}</td><td>{{ row.category }}</td>
                      <td><span :class="['direction-tag', row.direction]">{{ row.direction }}</span></td>
                      <td>{{ row.cardType }}</td><td><code>{{ row.typeValue }}</code></td>
                      <td>{{ row.minorSize }}</td><td class="cell-scenario">{{ row.scenario }}</td>
                      <td><code>{{ row.example }}</code></td><td><code>{{ row.inputData }}</code></td>
                      <td>{{ row.expectedOutput }}</td><td>{{ row.verifyPoint }}</td><td>{{ row.boundary }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div v-else class="case-stream-panel">
                <p class="case-stream-hint">
                  <span class="think-dot pulse" />
                  正在生成跟牌对抗用例…
                </p>
                <pre class="case-markdown typewriter">{{ caseFollow }}<span v-if="caseGenerating && !caseFollow" class="caret" /></pre>
              </div>
              </div>
            </div>
          </el-tab-pane>
          <el-tab-pane name="special">
            <template #label>
              <span class="case-tab-label">特殊牌型</span>
            </template>
            <div class="case-tab-content">
              <div class="case-result-card">
              <div class="case-toolbar">
                <span class="case-stat"><span class="case-stat-num">{{ computedSpecialRows.length }}</span> 条用例</span>
                <button type="button" class="case-toolbar-btn" @click="navigator.clipboard?.writeText(caseSpecial)">复制 CSV</button>
              </div>
              <div v-if="computedSpecialRows.length" class="case-table-wrap">
                <table class="csv-table">
                  <thead><tr><th style="width:30px"></th><th v-for="h in computedSpecialHeaders" :key="h">{{ h }}</th></tr></thead>
                  <tbody>
                    <tr v-for="(row, i) in computedSpecialRows" :key="row.index" :class="{ selected: isRowSelected('special', i) }">
                      <td><el-checkbox :model-value="isRowSelected('special', i)" @change="toggleRow('special', i)" /></td>
                      <td>{{ row.index }}</td><td>{{ row.category }}</td>
                      <td><span :class="['direction-tag', row.direction]">{{ row.direction }}</span></td>
                      <td>{{ row.cardType }}</td><td><code>{{ row.typeValue }}</code></td>
                      <td>{{ row.minorSize }}</td><td class="cell-scenario">{{ row.scenario }}</td>
                      <td><code>{{ row.example }}</code></td><td><code>{{ row.inputData }}</code></td>
                      <td>{{ row.expectedOutput }}</td><td>{{ row.verifyPoint }}</td><td>{{ row.boundary }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div v-else class="case-stream-panel">
                <p class="case-stream-hint">
                  <span class="think-dot pulse" />
                  正在生成特殊牌型用例…
                </p>
                <pre class="case-markdown typewriter">{{ caseSpecial }}<span v-if="caseGenerating && !caseSpecial" class="caret" /></pre>
              </div>
              </div>
            </div>
          </el-tab-pane>
        </el-tabs>

        <!-- 空状态 -->
        <div v-if="!caseGenerating && !caseActive && !caseFollow && !caseSpecial" class="case-welcome">
          <div class="case-welcome-icon">
            <el-icon><Promotion /></el-icon>
          </div>
          <p class="case-welcome-title">准备好就可以开始了</p>
          <p class="case-welcome-desc">有需要可在上方填写测试要求，然后点窗口下方「开始生成」</p>
        </div>
      </div>

      <template #footer>
        <div class="case-dialog-footer">
          <button type="button" class="case-footer-ghost" @click="caseDialogVisible = false">关闭</button>
          <div class="case-dialog-footer-actions">
            <button
              v-if="caseGenerating"
              type="button"
              class="case-footer-stop"
              @click="stopCaseGenerate"
            >
              停止生成
            </button>
            <button
              v-else
              type="button"
              class="case-footer-primary"
              :disabled="!selectedAppId"
              @click="startGenerateCases"
            >
              <el-icon><Promotion /></el-icon>
              开始生成
            </button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- 测试报表 -->
    <el-dialog
      v-model="reportDialogVisible"
      class="case-gen-dialog report-dialog"
      width="880px"
      title="对局测试报表"
      align-center
      destroy-on-close
    >
      <div v-loading="reportLoading" class="report-dialog-body">
        <template v-if="testReport">
          <div class="report-summary-cards">
            <div class="report-stat-card">
              <span class="report-stat-num">{{ testReport.summary.total_cases }}</span>
              <span class="report-stat-label">测试用例</span>
            </div>
            <div class="report-stat-card">
              <span class="report-stat-num">{{ testReport.summary.total_scenarios }}</span>
              <span class="report-stat-label">对局场景</span>
            </div>
            <div class="report-stat-card">
              <span class="report-stat-num">{{ testReport.summary.cases_with_scenario }}</span>
              <span class="report-stat-label">已有场景</span>
            </div>
            <div class="report-stat-card">
              <span class="report-stat-num">{{ testReport.summary.cases_without_scenario }}</span>
              <span class="report-stat-label">待生成场景</span>
            </div>
          </div>
          <p class="report-meta">
            {{ testReport.app_name }} · 生成于 {{ testReport.generated_at }}
          </p>
          <div class="report-table-wrap">
            <table class="report-table">
              <thead>
                <tr>
                  <th>用例</th>
                  <th>状态</th>
                  <th>场景数</th>
                  <th>最近场景</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in testReport.rows" :key="row.case_id">
                  <td class="report-cell-title">{{ row.title }}</td>
                  <td><span :class="['test-case-status', row.status]">{{ caseStatusLabel(row.status) }}</span></td>
                  <td>{{ row.scenario_count }}</td>
                  <td class="report-cell-sub">{{ row.scenarios[0]?.title || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </div>
      <template #footer>
        <div class="case-dialog-footer">
          <button type="button" class="case-footer-ghost" @click="reportDialogVisible = false">关闭</button>
          <div class="case-dialog-footer-actions">
            <button type="button" class="case-footer-ghost" :disabled="!testReport" @click="downloadReportJson">
              <el-icon><Download /></el-icon> JSON
            </button>
            <button type="button" class="case-footer-primary" :disabled="!testReport" @click="downloadReportCsv">
              <el-icon><Download /></el-icon> 下载 CSV
            </button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- 测试用例详情 -->
    <el-dialog
      v-model="testCaseDetailVisible"
      class="case-gen-dialog test-case-detail-dialog"
      width="900px"
      :show-close="true"
      :close-on-click-modal="false"
      align-center
      destroy-on-close
    >
      <template #header>
        <div class="case-dialog-header" v-if="testCaseDetail">
          <div class="case-dialog-header-left">
            <div class="brand-badge case-dialog-badge">例</div>
            <div>
              <h2 class="case-dialog-title">{{ testCaseDetail.title }}</h2>
              <p class="case-dialog-sub">
                <span :class="['test-case-status', testCaseDetail.status]">{{ caseStatusLabel(testCaseDetail.status) }}</span>
                <span v-if="testCaseDetail.created_at"> · {{ testCaseDetail.created_at }}</span>
                <span> · {{ testCaseDetail.scenarios?.length || 0 }} 个用例场景</span>
              </p>
            </div>
          </div>
        </div>
      </template>

      <div v-loading="testCaseDetailLoading" class="case-dialog-shell test-case-detail-shell">
        <template v-if="testCaseDetail">
          <el-tabs v-model="testCaseDetailActiveTab" class="case-tabs test-case-detail-tabs">
            <el-tab-pane label="用例内容" name="info">
              <div class="tc-detail-block">
                <h4 class="tc-detail-label">测试说明</h4>
                <p class="tc-detail-text">{{ testCaseDetail.prompt || '（无）' }}</p>
              </div>
              <div class="tc-detail-block">
                <h4 class="tc-detail-label">期望结果</h4>
                <p class="tc-detail-text">{{ testCaseDetail.expected || '（无）' }}</p>
              </div>
              <div v-if="testCaseDetail.tags?.length" class="tc-detail-block">
                <h4 class="tc-detail-label">标签</h4>
                <div class="tc-detail-tags">
                  <span v-for="tag in testCaseDetail.tags" :key="tag" class="tc-tag">{{ tag }}</span>
                </div>
              </div>
            </el-tab-pane>

            <el-tab-pane name="scenarios">
              <template #label>
                用例场景
                <span v-if="testCaseDetail.scenarios?.length" class="tab-count">{{ testCaseDetail.scenarios.length }}</span>
              </template>
              <div v-if="testCaseDetail.scenarios?.length" class="tc-scenario-list">
                <el-collapse v-model="expandedScenarioIds">
                  <el-collapse-item
                    v-for="sc in testCaseDetail.scenarios"
                    :key="sc.id"
                    :name="sc.id"
                  >
                    <template #title>
                      <div class="tc-scenario-head">
                        <span class="tc-scenario-title">{{ sc.title }}</span>
                        <span class="tc-scenario-head-actions">
                          <span class="tc-scenario-time">{{ sc.created_at }}</span>
                          <button
                            type="button"
                            class="tc-scenario-delete-btn"
                            title="删除场景"
                            :disabled="scenarioDeletingId === sc.id"
                            @click.stop="removeTestScenario(sc.id, sc.title)"
                          >
                            <el-icon><Delete /></el-icon>
                          </button>
                        </span>
                      </div>
                    </template>
                    <p v-if="sc.summary" class="tc-scenario-summary">{{ sc.summary }}</p>

                    <div
                      v-if="sc.scenario_json?.snippet_end"
                      class="tc-scenario-section tc-snippet-end"
                    >
                      <h5 class="tc-section-title">片段结束牌权</h5>
                      <p class="tc-detail-text">
                        主角 {{ sc.scenario_json.protagonist_robot_id ?? '—' }}号
                        · 牌权在 {{ (sc.scenario_json.snippet_end as Record<string, unknown>).lead_actor }}号
                        · {{ (sc.scenario_json.snippet_end as Record<string, unknown>).closure_type }}
                        <template v-if="(sc.scenario_json.snippet_end as Record<string, unknown>).protagonist_blocked_at_end">
                          · 主角末步被挡
                        </template>
                      </p>
                      <p
                        v-if="(sc.scenario_json.snippet_end as Record<string, unknown>).note"
                        class="tc-detail-text tc-snippet-end-note"
                      >
                        {{ (sc.scenario_json.snippet_end as Record<string, unknown>).note }}
                      </p>
                    </div>

                    <div class="tc-scenario-section">
                      <h5 class="tc-section-title">完整出牌序列 (play_sequence)</h5>
                      <p
                        v-if="sc.scenario_json && savedScenarioPlaySteps(sc.scenario_json as Record<string, unknown>).length"
                        class="tc-detail-text tc-play-seq-summary"
                      >
                        {{ playSequenceSummary(sc.scenario_json as Record<string, unknown>) }}
                      </p>
                      <ol
                        v-if="sc.scenario_json && savedScenarioPlaySteps(sc.scenario_json as Record<string, unknown>).length"
                        class="tc-play-seq-timeline"
                      >
                        <li
                          v-for="step in savedScenarioPlaySteps(sc.scenario_json as Record<string, unknown>)"
                          :key="`${sc.id}-${step.id}`"
                          class="tc-play-seq-item"
                        >
                          <span class="tc-play-seq-step">第 {{ step.step }} 步</span>
                          <span class="tc-play-seq-who">{{ timelineStepLabel(step) }}</span>
                          <span v-if="hasStepCards(step.cards)" class="tc-play-seq-cards">
                            {{ formatStepCards(step.cards) }}
                          </span>
                          <span v-if="step.purpose" class="tc-play-seq-purpose">{{ step.purpose }}</span>
                        </li>
                      </ol>
                      <p v-else class="tc-detail-text tc-play-seq-empty">暂无 play_sequence 步骤</p>
                    </div>

                    <div class="tc-scenario-section">
                      <h5 class="tc-section-title">场景数据（后端 / 主角机器人）</h5>
                      <div class="scenario-split-panels">
                        <div v-if="sc.scenario_json?.backend_payload" class="scenario-panel">
                          <h4 class="scenario-panel-title">发给后端</h4>
                          <pre class="scenario-panel-pre">{{ formatScenarioJson(sc.scenario_json.backend_payload as Record<string, unknown>) }}</pre>
                        </div>
                        <div v-if="sc.scenario_json?.robot_script" class="scenario-panel">
                          <h4 class="scenario-panel-title">主角 robot_script（仅主角关键步骤）</h4>
                          <pre class="scenario-panel-pre">{{ formatScenarioJson(sc.scenario_json.robot_script as Record<string, unknown>) }}</pre>
                        </div>
                      </div>
                      <details class="tc-json-details">
                        <summary>查看完整 JSON</summary>
                        <pre class="scenario-json-pre">{{ formatScenarioJson(sc.scenario_json) }}</pre>
                      </details>
                    </div>

                    <div class="tc-scenario-section">
                      <h5 class="tc-section-title">执行过程对比（执行前 / 执行后）</h5>
                      <div class="tc-exec-placeholder">
                        <table class="tc-exec-table">
                          <thead>
                            <tr>
                              <th>步骤</th>
                              <th>执行前</th>
                              <th>执行后</th>
                              <th>对比结果</th>
                            </tr>
                          </thead>
                          <tbody>
                            <template v-if="sc.execution_steps?.length">
                              <tr v-for="step in sc.execution_steps" :key="step.step">
                                <td>{{ step.step }}</td>
                                <td>{{ step.before }}</td>
                                <td>{{ step.after }}</td>
                                <td>{{ step.compare_result }}</td>
                              </tr>
                            </template>
                            <tr v-else>
                              <td colspan="4" class="tc-exec-empty">暂无执行记录，待接入自动化后展示前后对比</td>
                            </tr>
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </el-collapse-item>
                </el-collapse>
              </div>
              <p v-else class="resource-empty">暂无用例场景，可点击下方「生成场景」创建</p>
            </el-tab-pane>
          </el-tabs>
        </template>
      </div>

      <template #footer>
        <div class="case-dialog-footer">
          <button type="button" class="case-footer-ghost" @click="testCaseDetailVisible = false">关闭</button>
          <div class="case-dialog-footer-actions">
            <button type="button" class="case-footer-primary" @click="openScenarioFromDetail">
              <el-icon><Collection /></el-icon>
              生成新场景
            </button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- 测试场景生成对话框 -->
    <el-dialog
      v-model="scenarioDialogVisible"
      class="case-gen-dialog scenario-gen-dialog"
      width="1040px"
      :show-close="true"
      :close-on-click-modal="false"
      align-center
      destroy-on-close
      @closed="stopScenarioGenerate"
    >
      <template #header>
        <div class="case-dialog-header">
          <div class="case-dialog-header-left">
            <div class="brand-badge case-dialog-badge scenario-badge">景</div>
            <div>
              <h2 class="case-dialog-title">测试场景生成小助手</h2>
              <p class="case-dialog-sub">左侧勾选加入右侧（最多 3 条），全并行生成后汇总展示</p>
            </div>
          </div>
        </div>
      </template>

      <div class="case-dialog-shell scenario-dialog-shell">
        <div class="scenario-dialog-top">
        <div v-if="!scenarioResultsReady" class="case-intro">
          <p class="case-intro-text">
            根据<strong>游戏规则</strong>、<strong>牌型数据</strong>与所选<strong>测试用例</strong>，
            先由 <strong>Planner Agent</strong> 拆解边界标签（如单牌小王压/炸弹压/逐级递增），再<strong>并发</strong>为每条标签生成多手牌对战场景。
          </p>
        </div>

        <div v-if="!scenarioResultsReady" class="scenario-picker-block">
          <div class="scenario-picker-head">
            <label class="case-input-label">选择测试用例</label>
            <span class="scenario-picker-limit">已选 {{ scenarioSelectedCaseIds.length }} / {{ MAX_SCENARIO_CASES }}</span>
          </div>
          <div v-if="appTestCases.length" class="scenario-transfer">
            <div class="scenario-transfer-panel">
              <h4 class="scenario-transfer-panel-title">【全部可用测试用例】</h4>
              <div class="scenario-transfer-list">
                <label
                  v-for="tc in scenarioAvailableCases"
                  :key="tc.id"
                  class="scenario-transfer-row"
                >
                  <input
                    type="checkbox"
                    class="scenario-transfer-checkbox"
                    :checked="isScenarioListChecked('available', tc.id)"
                    :disabled="scenarioGenerating"
                    @change="toggleScenarioListCheck('available', tc.id)"
                  />
                  <span class="scenario-transfer-label">{{ scenarioCaseDisplayLabel(tc) }}</span>
                </label>
                <p v-if="!scenarioAvailableCases.length" class="scenario-transfer-empty">暂无可添加用例（已满或已全部在右侧）</p>
              </div>
              <div class="scenario-transfer-actions">
                <button type="button" class="scenario-transfer-action-btn" :disabled="scenarioGenerating || !scenarioAvailableCases.length" @click="selectAllScenarioList('available')">全选</button>
                <button type="button" class="scenario-transfer-action-btn" :disabled="scenarioGenerating || !scenarioAvailableCases.length" @click="invertScenarioListCheck('available')">反选</button>
                <button type="button" class="scenario-transfer-action-btn" :disabled="scenarioGenerating" @click="clearScenarioListCheck('available')">清空</button>
              </div>
            </div>

            <div class="scenario-transfer-mid">
              <span class="scenario-transfer-arrow" aria-hidden="true">→→→</span>
              <span class="scenario-transfer-arrow scenario-transfer-arrow--back" aria-hidden="true">←←←</span>
              <button
                type="button"
                class="scenario-transfer-main-btn"
                :disabled="scenarioGenerating || scenarioSelectedCaseIds.length >= MAX_SCENARIO_CASES"
                @click="addSelectedCasesToChosen"
              >
                添加选中
              </button>
              <button
                type="button"
                class="scenario-transfer-main-btn scenario-transfer-main-btn--remove"
                :disabled="scenarioGenerating || !scenarioChosenCases.length"
                @click="removeSelectedCasesFromChosen"
              >
                移除选中
              </button>
            </div>

            <div class="scenario-transfer-panel scenario-transfer-panel--chosen">
              <h4 class="scenario-transfer-panel-title">【已选择的测试用例】</h4>
              <div class="scenario-transfer-list">
                <label
                  v-for="tc in scenarioChosenCases"
                  :key="tc.id"
                  class="scenario-transfer-row"
                >
                  <input
                    type="checkbox"
                    class="scenario-transfer-checkbox"
                    :checked="isScenarioListChecked('chosen', tc.id)"
                    :disabled="scenarioGenerating"
                    @change="toggleScenarioListCheck('chosen', tc.id)"
                  />
                  <span class="scenario-transfer-label">{{ scenarioCaseDisplayLabel(tc) }}</span>
                </label>
                <p v-if="!scenarioChosenCases.length" class="scenario-transfer-empty">请从左侧添加用例（最多 3 条）</p>
              </div>
              <div class="scenario-transfer-actions">
                <button type="button" class="scenario-transfer-action-btn" :disabled="scenarioGenerating || !scenarioChosenCases.length" @click="selectAllScenarioList('chosen')">全选</button>
                <button type="button" class="scenario-transfer-action-btn" :disabled="scenarioGenerating || !scenarioChosenCases.length" @click="invertScenarioListCheck('chosen')">反选</button>
                <button type="button" class="scenario-transfer-action-btn" :disabled="scenarioGenerating" @click="clearScenarioListCheck('chosen')">清空</button>
              </div>
            </div>
          </div>
          <p v-else class="resource-empty scenario-no-case">当前应用暂无测试用例，请先生成或导入</p>
        </div>

        <div v-if="!scenarioResultsReady" class="case-composer">
          <label class="case-input-label">补充说明（选填）</label>
          <div class="case-composer-inner">
            <el-input
              v-model="scenarioHint"
              type="textarea"
              :autosize="{ minRows: 1, maxRows: 2 }"
              placeholder="例如：地主先出、农民要压不住、重点验证三带二…"
              :disabled="scenarioGenerating"
              resize="none"
              class="case-composer-input"
            />
          </div>
        </div>
        <div v-else class="scenario-results-topbar">
          <span class="scenario-results-topbar-label">已选用例 {{ scenarioSelectedCaseIds.length }} 条</span>
          <span class="scenario-results-topbar-hint">下方区域可滚动查看时光轴与步骤详情</span>
        </div>
        </div>

        <div class="scenario-dialog-scroll">
        <div v-if="scenarioGenerating" class="scenario-output-wrap scenario-output-wrap--loading">
          <div class="scenario-batch-progress">
            <span class="think-dot pulse" />
            <span>{{ scenarioPlanningPhase ? '正在拆解边界标签（Planner）…' : `正在并发生成场景（${scenarioSelectedCaseIds.length} 条用例 × 边界标签）…` }}</span>
            <span class="scenario-batch-progress-num">
              {{ scenarioProgress.completed }} / {{ scenarioProgress.total || scenarioTotalExpected }}
            </span>
          </div>
          <el-progress
            :percentage="scenarioProgress.total ? Math.round((scenarioProgress.completed / scenarioProgress.total) * 100) : 0"
            :stroke-width="8"
            :show-text="false"
          />
          <p class="scenario-batch-hint">完成后将一次性汇总展示，请稍候</p>
        </div>

        <div v-else-if="scenarioResultsReady" class="scenario-output-wrap scenario-output-wrap--results">
          <div class="case-toolbar">
            <span class="case-stat">
              已汇总 {{ scenarioTotalParsedCount }} / {{ scenarioTotalExpected }} 个场景
            </span>
            <button
              v-if="activeScenarioJsonFormatted"
              type="button"
              class="case-toolbar-btn"
              @click="copyScenarioJson"
            >
              复制当前 JSON
            </button>
          </div>

          <div v-if="scenarioChosenCases.length > 1" class="scenario-case-tabs">
            <button
              v-for="tc in scenarioChosenCases"
              :key="tc.id"
              type="button"
              class="scenario-case-tab"
              :class="{ active: scenarioActiveCaseId === tc.id }"
              @click="selectScenarioActiveCase(tc.id)"
            >
              {{ tc.title }}
            </button>
          </div>

          <div class="scenario-variant-tabs">
            <button
              v-for="v in scenarioParsedList"
              :key="v.id"
              type="button"
              class="scenario-variant-chip"
              :class="{ active: scenarioActiveVariant === v.id, ok: v.ok }"
              @click="selectScenarioVariant(v.id)"
            >
              <span class="scenario-variant-chip-label">{{ v.label }}</span>
              <span v-if="v.ok" class="scenario-variant-chip-badge">✓</span>
            </button>
          </div>

          <template v-if="activeScenarioParsed">
            <p v-if="activeScenarioParsed.scenario_summary" class="scenario-active-summary">
              {{ activeScenarioParsed.scenario_summary }}
            </p>
            <el-tabs v-model="scenarioResultTab" class="scenario-result-tabs">
              <el-tab-pane label="时光轴" name="timeline">
                <div class="scenario-timeline-layout">
                  <ol class="scenario-timeline">
                    <li
                      v-for="step in activeScenarioTimeline"
                      :key="step.id"
                      class="scenario-timeline-item"
                      :class="{
                        active: scenarioSelectedStepId === step.id,
                        robot: step.source === 'robot_script' || step.actor === 'robot',
                        opponent: step.actor === 'opponent',
                      }"
                      @click="selectTimelineStep(step.id)"
                    >
                      <div class="scenario-timeline-dot" />
                      <div class="scenario-timeline-body">
                        <div class="scenario-timeline-head">
                          <span class="scenario-timeline-step">第 {{ step.step }} 步</span>
                          <span class="scenario-timeline-tag" :class="step.source">
                            {{ step.source === 'robot_script' ? '机器人脚本' : '出牌序列' }}
                          </span>
                          <span class="scenario-timeline-action">{{ timelineStepLabel(step) }}</span>
                        </div>
                        <p v-if="hasStepCards(step.cards)" class="scenario-timeline-cards">
                          {{ formatStepCards(step.cards) }}
                        </p>
                        <p v-if="step.card_type" class="scenario-timeline-meta">
                          牌型 {{ step.card_type }}<template v-if="step.minor_size != null"> · minor {{ step.minor_size }}</template>
                        </p>
                      </div>
                    </li>
                  </ol>
                  <aside v-if="activeScenarioStepDetail" class="scenario-step-detail">
                    <h4 class="scenario-step-detail-title">步骤详情</h4>
                    <dl class="scenario-step-dl">
                      <template v-if="activeScenarioStepDetail.source === 'play_sequence'">
                        <dt>角色</dt><dd>{{ activeScenarioStepDetail.actor || '—' }}</dd>
                        <dt>动作</dt><dd>{{ formatAutomationBtn(activeScenarioStepDetail.action) }}</dd>
                        <dt>牌面</dt><dd>{{ formatStepCards(activeScenarioStepDetail.cards) }}</dd>
                        <dt>牌型</dt>
                        <dd>{{ activeScenarioStepDetail.card_type || '—' }}
                          <template v-if="activeScenarioStepDetail.minor_size != null"> ({{ activeScenarioStepDetail.minor_size }})</template>
                        </dd>
                        <dt v-if="activeScenarioStepDetail.purpose">策略 / 验证点</dt>
                        <dd v-if="activeScenarioStepDetail.purpose">{{ activeScenarioStepDetail.purpose }}</dd>
                        <dt v-if="activeScenarioStepDetail.expected_result">预期</dt>
                        <dd v-if="activeScenarioStepDetail.expected_result">{{ activeScenarioStepDetail.expected_result }}</dd>
                      </template>
                      <template v-else>
                        <dt>指令</dt><dd>{{ formatAutomationBtn(activeScenarioStepDetail.command) }}</dd>
                        <dt>牌面</dt><dd>{{ formatStepCards(activeScenarioStepDetail.cards) }}</dd>
                        <dt>牌型</dt>
                        <dd>{{ activeScenarioStepDetail.card_type || '—' }}
                          <template v-if="activeScenarioStepDetail.minor_size != null"> ({{ activeScenarioStepDetail.minor_size }})</template>
                        </dd>
                        <dt v-if="activeScenarioStepDetail.note">执行说明</dt>
                        <dd v-if="activeScenarioStepDetail.note">{{ activeScenarioStepDetail.note }}</dd>
                      </template>
                    </dl>
                  </aside>
                  <p v-else class="scenario-step-hint">点击左侧步骤查看参数与策略说明</p>
                </div>
                <div
                  v-if="activeScenarioParsed.backend_payload || hasPlaySequence(activeScenarioParsed)"
                  class="scenario-split-panels scenario-split-panels--compact"
                >
                  <div v-if="activeScenarioParsed.backend_payload" class="scenario-panel">
                    <h4 class="scenario-panel-title">发给后端</h4>
                    <pre class="scenario-panel-pre">{{ JSON.stringify(activeScenarioParsed.backend_payload, null, 2) }}</pre>
                  </div>
                  <div v-if="hasPlaySequence(activeScenarioParsed)" class="scenario-panel">
                    <h4 class="scenario-panel-title">对局剧本摘要 (play_sequence)</h4>
                    <p class="scenario-panel-summary">{{ playSequenceSummary(activeScenarioParsed) }}</p>
                    <pre class="scenario-panel-pre">{{
                      JSON.stringify(activeScenarioParsed.play_sequence, null, 2)
                    }}</pre>
                  </div>
                </div>
              </el-tab-pane>
              <el-tab-pane label="JSON 配置" name="json">
                <pre class="scenario-json-pre">{{ activeScenarioJsonFormatted }}</pre>
              </el-tab-pane>
            </el-tabs>
          </template>

        </div>

        <div v-else-if="!scenarioGenerating" class="case-welcome scenario-welcome-sm">
          <p class="case-welcome-desc">右侧已选用例后，点下方「生成全部场景」（最多 3 条并行）</p>
        </div>
        </div>
      </div>

      <template #footer>
        <div class="case-dialog-footer">
          <button type="button" class="case-footer-ghost" @click="scenarioDialogVisible = false">关闭</button>
          <div class="case-dialog-footer-actions">
            <button
              v-if="scenarioGenerating"
              type="button"
              class="case-footer-stop"
              @click="stopScenarioGenerate"
            >
              停止生成
            </button>
            <template v-else>
              <button
                v-if="scenarioResultsReady && scenarioParsedCount > 0"
                type="button"
                class="case-footer-ghost"
                :disabled="scenarioSavingAll"
                @click="saveScenarioToHistory"
              >
                保存当前
              </button>
              <button
                v-if="scenarioResultsReady && scenarioTotalParsedCount > 1"
                type="button"
                class="case-footer-primary"
                :disabled="scenarioSavingAll"
                @click="saveAllScenariosToHistory"
              >
                全部保存 ({{ scenarioTotalParsedCount }})
              </button>
              <button
                v-else-if="scenarioResultsReady && scenarioTotalParsedCount === 1"
                type="button"
                class="case-footer-primary"
                @click="saveScenarioToHistory"
              >
                保存到用例
              </button>
              <button
                type="button"
                :class="scenarioResultsReady ? 'case-footer-secondary case-footer-primary' : 'case-footer-primary'"
                :disabled="!selectedAppId || !scenarioSelectedCaseIds.length"
                @click="startGenerateScenario"
              >
                <el-icon><Collection /></el-icon>
                {{ scenarioResultsReady ? '重新生成' : '生成全部场景' }}
              </button>
            </template>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- 测试组：详情（测试计划 + 运行状态） -->
    <el-dialog
      v-model="testGroupDetailVisible"
      :title="testGroupDetailGroup ? `测试组 · ${testGroupDetailGroup.name}` : '测试组详情'"
      width="1240px"
      :close-on-click-modal="false"
      destroy-on-close
      class="test-group-detail-dialog"
      @close="closeTestGroupDetail()"
    >
      <el-tabs v-model="testGroupDetailTab" class="test-group-detail-tabs" @tab-change="onTestGroupDetailTabChange">
        <el-tab-pane label="测试计划" name="plan">
          <div v-loading="testGroupDetailPlanLoading && !testGroupDetailPlan" class="test-group-plan-body">
            <template v-if="testGroupDetailPlan">
              <p v-if="!testGroupDetailPlan.scenarios.length" class="resource-empty">
                尚未绑定测试场景，请先在测试组设置中绑定场景。
              </p>
              <div v-else class="test-group-plan-layout">
                <aside class="test-group-plan-cases">
                  <h4 class="test-group-plan-aside-title">测试用例</h4>
                  <ul class="test-group-plan-case-list">
                    <li
                      v-for="tc in testGroupPlanCases"
                      :key="tc.id"
                      :class="[
                        'test-group-plan-case-item',
                        { active: testGroupDetailActiveCaseId === tc.id },
                      ]"
                      @click="selectTestGroupPlanCase(tc.id)"
                    >
                      <span class="test-group-plan-case-name">{{ tc.title }}</span>
                      <span class="test-group-plan-case-meta">{{ tc.count }} 场景</span>
                    </li>
                  </ul>
                </aside>

                <aside class="test-group-plan-scenarios">
                  <h4 class="test-group-plan-aside-title">测试场景</h4>
                  <p v-if="testGroupDetailPlan.group_status === 'running'" class="test-group-plan-round-hint">
                    第 {{ testGroupDetailPlan.deal_round_index + 1 }}/{{ testGroupDetailPlan.rounds_per_scenario }} 轮
                    · 场景 {{ testGroupDetailPlan.scenario_round_index + 1 }}/{{ testGroupDetailPlan.scenarios.length }}
                    · 每轮跑完全部场景后再进入下一轮
                  </p>
                  <ul class="test-group-plan-scenario-list">
                    <li
                      v-for="sc in testGroupPlanCaseScenarios"
                      :key="sc.test_scenario_id"
                      :class="[
                        'test-group-plan-scenario-item',
                        {
                          active: testGroupDetailActiveScenario?.test_scenario_id === sc.test_scenario_id,
                          current: sc.is_current,
                          completed: sc.is_completed,
                        },
                      ]"
                      @click="selectTestGroupDetailScenario(sc.test_scenario_id)"
                    >
                      <div class="test-group-plan-scenario-head">
                        <span class="test-group-plan-scenario-idx">{{ sc.order_index + 1 }}</span>
                        <strong>{{ sc.title }}</strong>
                        <span v-if="sc.is_current" class="test-group-plan-tag current">进行中</span>
                        <span v-else-if="sc.is_completed" class="test-group-plan-tag done">已完成</span>
                      </div>
                      <p v-if="sc.summary" class="test-group-plan-scenario-summary">{{ sc.summary }}</p>
                    </li>
                  </ul>
                  <p v-if="!testGroupPlanCaseScenarios.length" class="resource-empty">该用例暂无场景</p>
                </aside>
                <div v-if="testGroupDetailDisplayScenario" class="test-group-plan-main">
                  <div
                    v-if="testGroupDetailScenarioRoundPageCount > 1"
                    class="test-group-scenario-round-bar"
                  >
                    <span class="test-group-plan-page-label">
                      本场景组牌轮次（每轮可能产生不同出牌剧本与结果）
                    </span>
                    <el-pagination
                      :current-page="testGroupDetailSelectedRoundPageNo"
                      :page-size="1"
                      :total="testGroupDetailScenarioRoundPageCount"
                      layout="prev, pager, next"
                      small
                      @current-change="onTestGroupScenarioRoundPageChange"
                    />
                  </div>
                  <p v-if="testGroupDetailDisplayScenario.deal_round_no" class="test-group-round-page-hint">
                    第 {{ testGroupDetailDisplayScenario.deal_round_no }}/{{ testGroupDetailScenarioRoundPageCount }} 次组牌
                    <span v-if="testGroupDetailDisplayScenario.round_page_status === 'planned'" class="test-group-page-planned">
                      （场景规划牌，尚未造牌执行）
                    </span>
                    <span v-else-if="testGroupDetailDisplayScenario.round_page_status === 'pending'" class="test-group-page-pending">
                      （待造牌）
                    </span>
                    <span v-else-if="testGroupDetailDisplayScenario.round_page_status === 'preview'" class="test-group-page-pending">
                      （预览）
                    </span>
                    <span v-else-if="testGroupDetailDisplayScenario.round_page_status === 'completed'" class="test-group-page-done">
                      （已完成）
                    </span>
                    <span v-else-if="testGroupDetailDisplayScenario.is_current" class="test-group-page-running">
                      （进行中）
                    </span>
                  </p>
                  <section class="test-group-plan-card-type test-group-plan-card-type--compact">
                    <h4 class="test-group-plan-section-title">测试牌型</h4>
                    <dl class="test-group-plan-card-dl">
                      <dt>牌型</dt>
                      <dd>{{ formatCardTypePlanLabel(testGroupDetailActiveScenario.card_type_plan.type) }}</dd>
                      <dt v-if="testGroupDetailActiveScenario.card_type_plan.minor_size">连牌长度</dt>
                      <dd v-if="testGroupDetailActiveScenario.card_type_plan.minor_size">
                        {{ testGroupDetailActiveScenario.card_type_plan.minor_size }}
                      </dd>
                    </dl>
                  </section>

                  <section
                    v-if="testGroupDetailRoleKeys.length"
                    class="test-group-deal-bar"
                  >
                    <div class="test-group-deal-bar-head">
                      <h4 class="test-group-plan-section-title">
                        {{ testGroupDetailIsPlannedDealView ? '场景规划牌（必要牌）' : '本局发牌（发给后端）' }}
                      </h4>
                      <span v-if="testGroupDetailBankerRole && !testGroupDetailIsPlannedDealView" class="test-group-deal-banker">
                        地主：<strong>机器人 {{ testGroupDetailBankerRole }}</strong>
                      </span>
                      <span v-else-if="testGroupDetailBankerRole && testGroupDetailIsPlannedDealView" class="test-group-deal-banker test-group-deal-banker--muted">
                        计划地主：机器人 {{ testGroupDetailBankerRole }}
                      </span>
                    </div>
                    <div
                      v-if="testGroupDetailBottomCards.length && !testGroupDetailIsPlannedDealView"
                      class="test-group-bottom-row"
                    >
                      <span class="test-group-bottom-label">底牌</span>
                      <div class="mock-robot-hand-chips">
                        <span
                          v-for="(card, idx) in testGroupDetailBottomCards"
                          :key="`bottom-${card}-${idx}`"
                          class="mock-robot-hand-chip card-chip card-chip--bottom"
                          :class="isRedCardEnum(card) ? 'card-chip--red' : 'card-chip--black'"
                          :title="card"
                        >
                          {{ formatCardEnum(card) }}
                        </span>
                      </div>
                    </div>
                    <div class="test-group-deal-hands-row">
                      <div
                        v-for="role in testGroupDetailRoleKeys"
                        :key="role"
                        class="mock-robot-hand-panel test-group-role-panel"
                        :class="{ 'is-landlord': role === testGroupDetailBankerRole }"
                      >
                        <div class="test-group-deal-role">
                          机器人 {{ role }}
                          <code class="test-group-device-id">{{ roleDeviceId(role) }}</code>
                          <span v-if="role === testGroupDetailBankerRole && !testGroupDetailIsPlannedDealView" class="test-group-landlord-tag">地主</span>
                          <span v-if="role === testGroupDetailProtagonistRole" class="test-group-protagonist-tag">主角</span>
                          <span class="test-group-hand-count">
                            {{ testGroupDetailRoleBaseHand(role).length
                            }}<template
                              v-if="!testGroupDetailIsPlannedDealView && role === testGroupDetailBankerRole && testGroupDetailBottomCards.length"
                            >
                              +{{ testGroupDetailBottomCards.length }}
                            </template>
                            张<template v-if="testGroupDetailIsPlannedDealView">（规划）</template>
                          </span>
                        </div>
                        <div class="mock-robot-hand-chips">
                          <span
                            v-for="(card, idx) in testGroupDetailRoleBaseHand(role)"
                            :key="`${role}-base-${card}-${idx}`"
                            class="mock-robot-hand-chip card-chip"
                            :class="[
                              isRedCardEnum(card) ? 'card-chip--red' : 'card-chip--black',
                              { 'card-chip--planned': testGroupDetailIsPlannedDealView },
                            ]"
                            :title="card"
                          >
                            {{ formatCardEnum(card) }}
                          </span>
                          <template v-if="role === testGroupDetailBankerRole && !testGroupDetailIsPlannedDealView">
                            <span
                              v-for="(card, idx) in testGroupDetailBottomCards"
                              :key="`${role}-bottom-${card}-${idx}`"
                              class="mock-robot-hand-chip card-chip card-chip--bottom"
                              :class="isRedCardEnum(card) ? 'card-chip--red' : 'card-chip--black'"
                              :title="`${card}（底牌）`"
                            >
                              {{ formatCardEnum(card) }}
                            </span>
                          </template>
                        </div>
                      </div>
                    </div>
                  </section>

                  <p
                    v-if="testGroupDetailDisplayScenario.is_current && testGroupDetailDisplayScenario.current_step"
                    class="test-group-current-step-hint"
                  >
                    当前节点：第 {{ testGroupDetailDisplayScenario.current_step }} 步
                  </p>

                  <div class="test-group-script-layout">
                    <section class="test-group-script-col test-group-script-col--play">
                      <h4 class="test-group-script-col-title">
                        {{ testGroupDetailIsPlannedDealView ? '规划出牌剧本' : '出牌剧本' }}
                      </h4>
                      <p class="test-group-script-legend">
                        <span class="legend-planned">规划</span>
                        <span class="legend-extension">续出</span>
                      </p>
                      <p v-if="!testGroupDetailFullTimeline.length" class="resource-empty">暂无完整剧本</p>
                      <ol
                        v-else
                        ref="testGroupScriptListRef"
                        class="test-group-script-list"
                      >
                        <li
                          v-for="step in testGroupDetailFullTimeline"
                          :key="step.id"
                          :data-script-step="step.step"
                          class="test-group-script-item"
                          :class="testGroupStepItemClass(step)"
                          @click="selectTestGroupPlayStep(step.step)"
                        >
                          <span class="test-group-script-step">#{{ step.step }}</span>
                          <span
                            class="test-group-script-tag"
                            :class="{
                              current: isTestGroupStepExecuting(step.step),
                              done: getTestGroupStepResult(step.step)?.status === 'done',
                              pending: getTestGroupStepResult(step.step)?.status === 'pending',
                            }"
                          >{{ fullPlaySourceLabel(step.source) }}</span>
                          <span
                            v-if="isTestGroupStepExecuting(step.step)"
                            class="test-group-script-running-tag"
                          >执行中</span>
                          <span class="test-group-script-label">{{ playTimelineStepLabel(step, testGroupDetailProtagonistRole) }}</span>
                        </li>
                      </ol>
                    </section>

                    <section class="test-group-script-col test-group-script-col--result">
                      <h4 class="test-group-script-col-title">结果对比</h4>
                      <template v-if="testGroupDetailSelectedStepNo">
                        <p class="test-group-result-head">
                          第 {{ testGroupDetailSelectedStepNo }} 步
                          <template v-if="testGroupDetailSelectedStepResult || testGroupDetailSelectedTimelineStep">
                            · 机器人 {{ testGroupDetailSelectedStepResult?.actor || testGroupDetailSelectedTimelineStep?.actor }}
                            · {{ formatAutomationBtn(testGroupDetailSelectedPlayAction) }}
                            <template v-if="testGroupDetailSelectedStepResult?.device_id">
                              · <code>{{ testGroupDetailSelectedStepResult.device_id }}</code>
                            </template>
                            <template v-else-if="testGroupDetailSelectedStepResult?.actor || testGroupDetailSelectedTimelineStep?.actor">
                              · <code>{{ roleDeviceId(String(testGroupDetailSelectedStepResult?.actor || testGroupDetailSelectedTimelineStep?.actor)) }}</code>
                            </template>
                          </template>
                        </p>

                        <div class="test-group-compare-body">
                          <template
                            v-if="
                              testGroupDetailSelectedStepResult?.before_screenshot_url
                              || testGroupDetailSelectedStepResult?.after_screenshot_url
                              || testGroupDetailSelectedStepResult?.status === 'done'
                              || testGroupDetailSelectedStepResult?.status === 'current'
                            "
                          >
                            <div class="test-group-screenshot-row">
                              <div class="test-group-screenshot-box">
                                <span class="test-group-screenshot-label">执行前</span>
                                <img
                                  v-if="testGroupDetailSelectedStepResult.before_screenshot_url"
                                  :src="resolveSnapshotImageUrl(testGroupDetailSelectedStepResult.before_screenshot_url)"
                                  alt="执行前截图"
                                  class="test-group-screenshot-img"
                                >
                                <div v-else class="test-group-screenshot-placeholder">暂无截图</div>
                              </div>
                              <div class="test-group-screenshot-box">
                                <span class="test-group-screenshot-label">执行后</span>
                                <img
                                  v-if="testGroupDetailSelectedStepResult.after_screenshot_url"
                                  :src="resolveSnapshotImageUrl(testGroupDetailSelectedStepResult.after_screenshot_url)"
                                  alt="执行后截图"
                                  class="test-group-screenshot-img"
                                >
                                <div v-else class="test-group-screenshot-placeholder">暂无截图</div>
                              </div>
                            </div>
                            <div
                              v-if="testGroupDetailSelectedStepResult.compare_result"
                              class="test-group-result-compare-bar"
                            >
                              比对结果：{{ testGroupDetailSelectedStepResult.compare_result }}
                            </div>
                          </template>
                          <p v-else class="resource-empty test-group-compare-pending">该步骤尚未执行，暂无对比截图</p>
                        </div>

                        <div class="test-group-play-drawer">
                          <div class="test-group-play-drawer-head">
                            <span class="test-group-play-drawer-title">出什么牌</span>
                            <span
                              v-if="testGroupDetailSelectedStepResult?.status === 'done'"
                              class="test-group-play-drawer-tag done"
                            >已执行</span>
                            <span
                              v-else-if="testGroupDetailSelectedStepResult?.status === 'current'"
                              class="test-group-play-drawer-tag current"
                            >执行中</span>
                            <span v-else class="test-group-play-drawer-tag planned">剧本</span>
                          </div>
                          <div class="test-group-play-drawer-body">
                            <template v-if="testGroupDetailSelectedPlayIsThrow && testGroupDetailSelectedPlayCards.length">
                              <div class="mock-robot-hand-chips test-group-play-drawer-chips">
                                <span
                                  v-for="(card, idx) in testGroupDetailSelectedPlayCards"
                                  :key="`play-${card}-${idx}`"
                                  class="mock-robot-hand-chip card-chip card-chip--play"
                                  :class="isRedCardEnum(card) ? 'card-chip--red' : 'card-chip--black'"
                                  :title="card"
                                >
                                  {{ formatCardEnum(card) }}
                                </span>
                              </div>
                              <p
                                v-if="testGroupDetailSelectedTimelineStep?.card_type"
                                class="test-group-play-drawer-meta"
                              >
                                牌型 {{ formatCardTypePlanLabel(testGroupDetailSelectedTimelineStep.card_type) }}
                                <template v-if="testGroupDetailSelectedTimelineStep.minor_size != null">
                                  · 长度 {{ testGroupDetailSelectedTimelineStep.minor_size }}
                                </template>
                              </p>
                            </template>
                            <p v-else-if="!testGroupDetailSelectedPlayIsThrow && testGroupDetailSelectedPlayAction" class="test-group-play-drawer-pass">
                              {{ formatAutomationBtn(testGroupDetailSelectedPlayAction) }}
                            </p>
                            <p v-else class="resource-empty">本步无出牌</p>
                          </div>
                        </div>
                      </template>
                      <p v-else class="test-group-step-preview-hint">点击左侧出牌步骤查看对比与出牌</p>
                    </section>
                  </div>

                  <TestGroupHistoryPanel
                    :plan="testGroupDetailPlan"
                    :group="testGroupDetailGroup"
                    :records="testGroupDetailHistoryRecords"
                  />
                </div>
              </div>
            </template>
            <p v-else-if="!testGroupDetailPlanLoading" class="resource-empty">暂无测试计划</p>
          </div>
        </el-tab-pane>
        <el-tab-pane label="测试历史" name="history">
          <TestGroupHistoryTab
            :history="testGroupDetailHistory"
            :group="testGroupDetailGroup"
            :loading="testGroupDetailHistoryLoading"
          />
        </el-tab-pane>
        <el-tab-pane
          v-if="testGroupDetailGroup?.status === 'running'"
          label="运行状态"
          name="runtime"
        >
          <div v-loading="testGroupRuntimeLoading && !testGroupRuntimeData" class="test-group-runtime-body">
            <template v-if="testGroupRuntimeData">
              <div class="test-group-runtime-summary">
                <span v-if="testGroupRuntimeData.started_at">开始于 {{ testGroupRuntimeData.started_at }}</span>
                <span v-if="testGroupRuntimeData.current_scenario_title">
                  · 当前场景：{{ testGroupRuntimeData.current_scenario_title }}
                </span>
                <span v-if="testGroupRuntimeData.bound_scenario_count > 1">
                  · 第 {{ testGroupRuntimeData.scenario_round_index + 1 }}/{{ testGroupRuntimeData.bound_scenario_count }} 局
                </span>
                <span
                  v-if="testGroupRuntimeData.group.status !== 'running'"
                  class="test-group-runtime-ended"
                >
                  · 已结束（{{ testGroupStatusLabel(testGroupRuntimeData.group.status) }}）
                </span>
              </div>
              <p v-if="testGroupStopHint(testGroupRuntimeData.group)" class="test-group-stop-hint">
                {{ testGroupStopHint(testGroupRuntimeData.group) }}
              </p>
              <table class="test-group-runtime-table">
                <thead>
                  <tr>
                    <th>角色</th>
                    <th>机器人</th>
                    <th>Worker</th>
                    <th>会话阶段</th>
                    <th>进度</th>
                    <th>会话 ID</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="m in testGroupRuntimeData.members" :key="m.role_id">
                    <td><code>{{ m.role_id }}</code></td>
                    <td>{{ m.device_name || m.device_id }}</td>
                    <td>
                      <span :class="['runtime-worker', m.worker_status]">{{ workerStatusLabel(m.worker_status) }}</span>
                      <span v-if="m.worker_pid" class="runtime-pid">pid {{ m.worker_pid }}</span>
                    </td>
                    <td>
                      <span :class="['runtime-phase', m.session_phase]">{{ sessionPhaseLabel(m.session_phase) }}</span>
                      <span v-if="m.last_error" class="runtime-error" :title="m.last_error">!</span>
                    </td>
                    <td>
                      <template v-if="m.total_steps > 0">{{ m.current_step }}/{{ m.total_steps }}</template>
                      <template v-else>—</template>
                    </td>
                    <td><code class="runtime-session-id">{{ m.session_id || '—' }}</code></td>
                  </tr>
                </tbody>
              </table>
            </template>
            <p v-else-if="!testGroupRuntimeLoading" class="resource-empty">暂无运行数据</p>
          </div>
        </el-tab-pane>
      </el-tabs>
      <template #footer>
        <el-button @click="closeTestGroupDetail()">关闭</el-button>
        <el-button
          v-if="testGroupDetailTab === 'plan'"
          :loading="testGroupDetailPlanLoading"
          @click="loadTestGroupDetailPlan()"
        >
          刷新计划
        </el-button>
        <el-button
          v-if="testGroupDetailTab === 'history'"
          :loading="testGroupDetailHistoryLoading"
          @click="loadTestGroupDetailHistory()"
        >
          刷新历史
        </el-button>
        <el-button
          v-if="testGroupDetailGroup?.status === 'running' && testGroupDetailTab === 'runtime'"
          @click="loadTestGroupRuntime()"
        >
          刷新
        </el-button>
        <el-button
          v-if="testGroupDetailGroup?.status === 'running'"
          type="danger"
          :loading="testGroupStoppingId === testGroupDetailGroup?.id"
          @click="testGroupDetailGroup && handleStopTestGroup(testGroupDetailGroup)"
        >
          中断测试
        </el-button>
      </template>
    </el-dialog>

    <!-- 测试组：设置（房间 + 机器人） -->
    <el-dialog
      v-model="testGroupSettingsVisible"
      :title="testGroupSettingsDialogTitle"
      width="720px"
      :close-on-click-modal="false"
      destroy-on-close
      class="test-group-settings-dialog"
    >
      <div v-loading="testGroupSettingsLoading || testGroupSettingsDevicesLoading" class="test-group-settings-body">
        <section class="test-group-settings-section">
          <h4 class="test-group-settings-section-title">基本信息</h4>
          <div class="test-group-settings-field">
            <label>测试组名称</label>
            <el-input v-model="testGroupSettingsName" placeholder="测试组名称" />
          </div>
        </section>

        <section class="test-group-settings-section">
          <h4 class="test-group-settings-section-title">组牌与轮次</h4>
          <el-alert type="info" :closable="false" show-icon title="组牌规则" class="test-group-settings-rules">
            <pre class="test-group-make-deal-rules-text">{{ TEST_GROUP_MAKE_DEAL_RULES }}</pre>
          </el-alert>
          <div class="test-group-settings-field test-group-settings-field--rounds">
            <label>测试轮数</label>
            <el-input-number
              v-model="testGroupSettingsRoom.rounds_per_scenario"
              :min="1"
              :max="99"
              :step="1"
              controls-position="right"
            />
          </div>
          <p class="test-group-settings-hint">
            默认 1 轮。多轮时先跑完全部场景再进入下一轮；同一场景内可翻页查看各次组牌的剧本与结果。
          </p>
        </section>

        <section class="test-group-settings-section">
          <h4 class="test-group-settings-section-title">测试房间</h4>
          <div class="test-group-settings-grid">
            <div class="test-group-settings-field">
              <label>房间名称（备注）</label>
              <el-input v-model="testGroupSettingsRoom.room_name" placeholder="可选，如 A 桌 / 联调房" />
            </div>
            <div class="test-group-settings-field">
              <label>房间 ID (roomId)</label>
              <el-input-number v-model="testGroupSettingsRoom.room_id" :min="1" :step="1" controls-position="right" />
            </div>
            <div class="test-group-settings-field">
              <label>牌桌设备 ID (game_device_id)</label>
              <el-input v-model="testGroupSettingsRoom.game_device_id" placeholder="MOCK-DEVICE-001" />
            </div>
            <div class="test-group-settings-field">
              <label>赖子 (RazzValue)</label>
              <el-input-number v-model="testGroupSettingsRoom.razz_value" :min="0" :max="15" controls-position="right" />
            </div>
            <div class="test-group-settings-field">
              <label>庄家 (Banker)</label>
              <el-input-number v-model="testGroupSettingsRoom.banker" :min="0" :max="8" controls-position="right" />
            </div>
          </div>
        </section>

        <section
          v-if="testGroupSettingsGroup"
          class="test-group-settings-section"
          :class="{ 'test-group-settings-section--focus': testGroupSettingsFocusMembers }"
        >
          <h4 class="test-group-settings-section-title">机器人绑定</h4>
          <p class="test-group-settings-hint">
            为每个角色选择一台机器人，共 {{ testGroupSettingsGroup.role_count }} 台；保存后将锁定编组
          </p>
          <div class="test-group-settings-members">
            <div
              v-for="roleId in testGroupSettingsRoleIds(testGroupSettingsGroup)"
              :key="roleId"
              class="test-group-settings-member-row"
            >
              <span class="test-group-settings-role">机器人 {{ roleId }}</span>
              <el-select
                v-model="testGroupSettingsMembers[roleId]"
                placeholder="选择设备"
                filterable
                clearable
                class="test-group-settings-device-select"
              >
                <el-option
                  v-for="device in testGroupSettingsDeviceOptions(testGroupSettingsGroup, roleId)"
                  :key="device.device_id"
                  :label="`${device.device_name || device.device_id} (${device.device_id})`"
                  :value="device.device_id"
                />
              </el-select>
            </div>
          </div>
        </section>
      </div>
      <template #footer>
        <el-button @click="testGroupSettingsVisible = false">取消</el-button>
        <el-button type="primary" :loading="testGroupSettingsSaving" @click="confirmTestGroupSettings">
          保存设置
        </el-button>
      </template>
    </el-dialog>

    <!-- 测试组：场景库选择器 -->
    <el-dialog
      v-model="scenarioPickerVisible"
      :title="scenarioPickerGroup ? `选择测试场景 · ${scenarioPickerGroup.name}` : '选择测试场景'"
      width="1180px"
      :close-on-click-modal="false"
      destroy-on-close
      class="scenario-picker-dialog"
    >
      <div v-loading="scenarioLibraryLoading" class="scenario-picker-body">
        <div v-if="scenarioPickerCases.length" class="scenario-picker-layout">
          <aside class="scenario-picker-cases">
            <h4 class="scenario-picker-cases-title">测试用例</h4>
            <div class="scenario-picker-cases-list">
              <button
                v-for="tc in scenarioPickerCases"
                :key="tc.id"
                type="button"
                class="scenario-picker-case-item"
                :class="{ active: scenarioPickerActiveCaseId === tc.id }"
                @click="selectPickerCase(tc.id, { autoSelectAll: false })"
              >
                <span class="scenario-picker-case-name">{{ tc.title }}</span>
                <span class="scenario-picker-case-meta">
                  {{ pickerCaseSelectedCount(tc.id) }}/{{ tc.count }} 场景
                </span>
              </button>
            </div>
          </aside>

          <section class="scenario-picker-scenarios">
            <h4 class="scenario-picker-scenarios-title">测试场景</h4>
            <div class="scenario-picker-toolbar">
              <el-input
                v-model="scenarioKeyword"
                placeholder="搜索当前用例下的场景名 / 摘要"
                clearable
                class="scenario-picker-search"
              />
              <el-select
                v-model="scenarioFilterStatus"
                placeholder="按状态筛选"
                clearable
                class="scenario-picker-filter scenario-picker-filter--status"
              >
                <el-option
                  v-for="st in scenarioStatusFilterOptions"
                  :key="st"
                  :label="st"
                  :value="st"
                />
              </el-select>
            </div>

            <div class="scenario-picker-list-head">
              <el-checkbox
                :model-value="isAllActiveCaseSelected"
                :indeterminate="isActiveCaseIndeterminate"
                :disabled="!activeCaseScenarios.length"
                @update:model-value="toggleSelectAllActiveCase"
              >
                全选当前用例（{{ activeCaseScenarios.length }}）
              </el-checkbox>
              <span class="scenario-picker-selected-count">已选 {{ scenarioSelectedIds.length }} 个</span>
            </div>

            <div v-if="activeCaseScenarios.length" class="scenario-picker-list">
              <label
                v-for="item in activeCaseScenarios"
                :key="item.id"
                class="scenario-picker-row"
                :class="{
                  selected: scenarioSelectedIds.includes(item.id),
                  preview: scenarioPickerPreviewId === item.id,
                }"
                @click="onScenarioRowClick(item.id)"
              >
                <el-checkbox
                  :model-value="scenarioSelectedIds.includes(item.id)"
                  @update:model-value="(v: boolean) => toggleScenarioSelect(item.id, v)"
                  @click.stop
                />
                <div class="scenario-picker-row-main">
                  <div class="scenario-picker-row-title">
                    <span class="scenario-picker-name">{{ item.title || '测试场景' }}</span>
                    <span class="scenario-picker-status">{{ item.status }}</span>
                  </div>
                  <p v-if="item.summary" class="scenario-picker-summary">{{ item.summary }}</p>
                </div>
              </label>
            </div>
            <p v-else-if="!scenarioLibraryLoading" class="scenario-picker-empty">
              {{ scenarioKeyword.trim() || scenarioFilterStatus ? '无匹配场景，请调整筛选条件' : '该用例暂无场景' }}
            </p>
          </section>

          <aside class="scenario-picker-preview">
            <h4 class="scenario-picker-preview-title">牌局预览</h4>
            <template v-if="scenarioPickerPreviewItem && scenarioPickerPreviewJson">
              <div class="scenario-picker-preview-head">
                <strong>{{ scenarioPickerPreviewItem.title }}</strong>
                <span class="scenario-picker-preview-case">{{ scenarioPickerPreviewItem.test_case_title }}</span>
              </div>
              <p v-if="scenarioPickerPreviewItem.summary" class="scenario-picker-preview-summary">
                {{ scenarioPickerPreviewItem.summary }}
              </p>
              <dl v-if="scenarioPickerPreviewCardType" class="scenario-picker-preview-dl">
                <dt>目标牌型</dt>
                <dd>{{ scenarioPickerPreviewCardType }}</dd>
              </dl>
              <div v-if="scenarioPickerPreviewInitHands.length" class="scenario-picker-preview-hands">
                <h5 class="scenario-picker-preview-subtitle">初始手牌</h5>
                <div
                  v-for="[role, cards] in scenarioPickerPreviewInitHands"
                  :key="role"
                  class="scenario-picker-preview-hand-row"
                >
                  <code>机器人 {{ role }}</code>
                  <span>{{ cards.length ? cards.join(', ') : '（空）' }}</span>
                </div>
              </div>
              <div v-if="scenarioPickerPreviewTimeline.length" class="scenario-picker-preview-script">
                <h5 class="scenario-picker-preview-subtitle">出牌剧本</h5>
                <ol class="scenario-picker-preview-timeline">
                  <li
                    v-for="step in scenarioPickerPreviewTimeline"
                    :key="step.id"
                    class="scenario-picker-preview-step"
                  >
                    <span class="scenario-picker-preview-step-no">第 {{ step.step }} 步</span>
                    <span class="scenario-picker-preview-step-who">{{ timelineStepLabel(step) }}</span>
                    <span v-if="hasStepCards(step.cards)" class="scenario-picker-preview-step-cards">
                      {{ formatStepCards(step.cards) }}
                    </span>
                  </li>
                </ol>
              </div>
              <p v-else class="scenario-picker-preview-empty">暂无出牌剧本</p>
            </template>
            <p v-else class="scenario-picker-preview-empty">点击中间列场景查看牌局详情</p>
          </aside>
        </div>
        <p v-else-if="!scenarioLibraryLoading" class="scenario-picker-empty scenario-picker-empty--full">
          当前 App 暂无已保存场景，请先用「场景生成」创建
        </p>
      </div>
      <template #footer>
        <el-button @click="scenarioPickerVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="testGroupActionLoading === scenarioPickerGroup?.id"
          :disabled="!scenarioSelectedIds.length"
          @click="confirmScenarioPickerBind"
        >
          确认绑定（{{ scenarioSelectedIds.length }}）
        </el-button>
      </template>
    </el-dialog>

    <!-- 测试组：手动选择机器人编组 -->
    <el-dialog
      v-model="manualGroupPickerVisible"
      title="手动编组 · 选择机器人"
      width="860px"
      :close-on-click-modal="false"
      destroy-on-close
      class="manual-group-picker-dialog"
    >
      <div v-loading="manualGroupDevicesLoading" class="manual-group-picker-body">
        <p v-if="selectedApp" class="manual-group-picker-hint">
          为角色位 0~{{ manualGroupRoleCount - 1 }} 各指定一台机器人，发牌与对局均按此座位绑定
        </p>

        <div class="manual-group-role-bindings">
          <div class="manual-group-role-bindings-head">
            <span>角色位绑定</span>
          </div>
          <div
            v-for="roleId in manualGroupRoleIds(manualGroupRoleCount)"
            :key="roleId"
            class="manual-group-role-row"
          >
            <span class="manual-group-role-label">机器人 {{ roleId }}</span>
            <el-select
              v-model="manualGroupRoleMembers[roleId]"
              placeholder="选择设备"
              filterable
              clearable
              class="manual-group-role-select"
            >
              <el-option
                v-for="d in manualGroupDeviceOptionsForRole(roleId)"
                :key="d.device_id"
                :label="`${d.device_name || d.device_id} (${d.device_id})`"
                :value="d.device_id"
              />
            </el-select>
          </div>
        </div>

        <div class="manual-group-picker-toolbar">
          <el-input
            v-model="manualGroupKeyword"
            placeholder="搜索设备名 / device_id / IP"
            clearable
            class="manual-group-picker-search"
          />
          <el-select
            v-model="manualGroupStatusFilter"
            placeholder="连接状态"
            clearable
            class="manual-group-picker-filter"
          >
            <el-option
              v-for="st in manualGroupStatusOptions"
              :key="st"
              :label="st"
              :value="st"
            />
          </el-select>
          <el-radio-group v-model="manualGroupSimFilter" size="small" class="manual-group-picker-mode">
            <el-radio-button value="all">全部</el-radio-button>
            <el-radio-button value="real">真实</el-radio-button>
            <el-radio-button value="simulated">模拟</el-radio-button>
          </el-radio-group>
        </div>

        <div class="manual-group-list-head">
          <span>可选机器人（{{ filteredManualGroupDevices.length }}）</span>
        </div>

        <div v-if="filteredManualGroupDevices.length" class="manual-group-list">
          <div
            v-for="device in filteredManualGroupDevices"
            :key="device.device_id"
            class="manual-group-row"
            :class="{
              selected: roleIdForDevice(device.device_id) !== null,
              disabled: isManualGroupDeviceUnavailable(device),
            }"
          >
            <div class="manual-group-row-main">
              <div class="manual-group-row-title">
                <span class="manual-group-name">{{ device.device_name || device.device_id }}</span>
                <span v-if="device.extra?.simulated" class="manual-group-tag">模拟</span>
                <span
                  v-if="manualGroupAssignedDeviceIds.has(device.device_id)"
                  class="manual-group-tag manual-group-tag--busy"
                >已编组</span>
                <span
                  v-else-if="roleIdForDevice(device.device_id) !== null"
                  class="manual-group-tag manual-group-tag--role"
                >角色 {{ roleIdForDevice(device.device_id) }}</span>
                <span class="manual-group-status">{{ deviceEffectiveConnectionStatus(device) }}</span>
              </div>
              <p class="manual-group-meta">{{ device.device_id }} · {{ device.ip || '—' }}</p>
            </div>
          </div>
        </div>
        <p v-else-if="!manualGroupDevicesLoading" class="manual-group-empty">
          {{ manualGroupDevices.length ? '无匹配机器人，请调整筛选条件' : '暂无已注册机器人' }}
        </p>
      </div>
      <template #footer>
        <el-button @click="manualGroupPickerVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="manualGroupCreating"
          :disabled="!manualGroupRoleBindingComplete"
          @click="confirmManualGroupCreate"
        >
          确认编组
        </el-button>
      </template>
    </el-dialog>

    <!-- Mock：模拟场景发牌 -->
    <el-dialog
      v-model="mockDealVisible"
      title="Mock · 模拟场景发牌"
      width="720px"
      :close-on-click-modal="false"
      destroy-on-close
      class="mock-deal-dialog"
    >
      <div v-loading="mockDealLoading" class="mock-deal-body">
        <p v-if="mockDealConfig" class="mock-deal-config-hint">
          roomId={{ mockDealConfig.room_id }} · RazzValue={{ mockDealConfig.razz_value }} · Banker={{ mockDealConfig.banker }}
        </p>
        <p class="mock-deal-desc">
          保留场景必要牌 → 从牌库选取未出过的牌型 → 各角色补满 17 张 → 生成完整发牌参数
        </p>
        <div class="mock-deal-field">
          <label>选择场景</label>
          <el-select
            v-model="mockDealScenarioId"
            placeholder="从当前 App 场景库选择"
            filterable
            class="mock-deal-select"
            @change="mockDealPreview = null"
          >
            <el-option
              v-for="item in scenarioLibrary"
              :key="item.id"
              :label="`${item.test_case_title} · ${item.title}`"
              :value="item.id"
            />
          </el-select>
        </div>
        <div v-if="mockDealPreview" class="mock-deal-preview">
          <div class="mock-deal-preview-head">
            <strong>{{ mockDealPreview.scenario_title }}</strong>
            <span v-if="mockDealPreview.test_case_title">{{ mockDealPreview.test_case_title }}</span>
          </div>
          <div v-if="Object.keys(mockDealPreview.init_hands_summary || {}).length" class="mock-deal-init-hands">
            <div v-for="(cards, role) in mockDealPreview.init_hands_summary" :key="role" class="mock-deal-hand-row">
              <code>机器人 {{ role }}</code>
              <span>{{ cards.join(', ') || '（空）' }}</span>
            </div>
          </div>
          <div v-if="mockDealPreview.fill_meta?.picked_items?.length" class="mock-deal-fill-meta">
            <div class="mock-deal-fill-title">牌库补牌</div>
            <div
              v-for="(pick, idx) in mockDealPreview.fill_meta.picked_items"
              :key="idx"
              class="mock-deal-fill-row"
            >
              <code>{{ pick.role === 'bottom' ? '底牌' : `机器人 ${pick.role}` }}</code>
              <span>{{ pick.card_type }} #{{ pick.item_id }} · {{ pick.cards }}</span>
            </div>
          </div>
          <pre class="mock-deal-json">{{ JSON.stringify(mockDealPreview.payload, null, 2) }}</pre>
        </div>
        <p v-else-if="mockDealScenarioId" class="mock-deal-empty-hint">点击「生成牌组」预览发牌参数</p>
      </div>
      <template #footer>
        <el-button @click="mockDealVisible = false">取消</el-button>
        <el-button :disabled="!mockDealScenarioId" @click="handleMockDealPreview">生成牌组</el-button>
        <el-button type="primary" :disabled="!mockDealScenarioId" :loading="mockDealLoading" @click="handleMockDealSubmit">
          确认发牌
        </el-button>
      </template>
    </el-dialog>

    <!-- Mock：完整场景剧本（play_sequence + 牌库续出） -->
    <el-dialog
      v-model="mockScriptVisible"
      title="Mock · 完整场景剧本"
      width="820px"
      :close-on-click-modal="false"
      destroy-on-close
      class="mock-script-dialog"
    >
      <div v-loading="mockScriptLoading" class="mock-deal-body">
        <p class="mock-deal-desc">
          合并场景原始 play_sequence 与牌权续出：场景结束后牌权落在最后出牌角色，该角色打出牌库组合，其余角色 Pass。
        </p>
        <div class="mock-deal-field">
          <label>选择场景</label>
          <el-select
            v-model="mockScriptScenarioId"
            placeholder="从当前 App 场景库选择"
            filterable
            class="mock-deal-select"
            @change="mockScriptResult = null"
          >
            <el-option
              v-for="item in scenarioLibrary"
              :key="item.id"
              :label="`${item.test_case_title} · ${item.title}`"
              :value="item.id"
            />
          </el-select>
        </div>
        <div v-if="mockScriptResult" class="mock-deal-preview">
          <div class="mock-deal-preview-head">
            <strong>{{ mockScriptResult.scenario_title }}</strong>
            <span v-if="mockScriptResult.test_case_title">{{ mockScriptResult.test_case_title }}</span>
          </div>
          <p class="mock-script-meta">
            续出主角：<code>{{ mockScriptResult.play_script_end?.extension_lead_actor || mockScriptResult.lead_actor }}</code>
            <template v-if="mockScriptResult.play_script_end?.scenario_last_throw_actor">
              · 片段最后出牌 <code>{{ mockScriptResult.play_script_end.scenario_last_throw_actor }}</code> 号
            </template>
            · 场景步数 {{ mockScriptResult.scenario_steps.length }}
            · 续出 {{ mockScriptResult.drain_rounds ?? 0 }} 轮（{{ mockScriptResult.extension_steps.length }} 步）
            · 合计 {{ mockScriptResult.full_play_sequence.length }} 步
          </p>
          <p v-if="mockScriptResult.extension_note" class="mock-script-meta mock-script-note">
            {{ mockScriptResult.extension_note }}
          </p>
          <p v-if="mockScriptResult.lead_library_item" class="mock-script-meta">
            牌库续出：{{ mockScriptResult.lead_library_item.card_type }}
            #{{ mockScriptResult.lead_library_item.item_id }}
            · {{ mockScriptResult.lead_library_item.cards }}
            → {{ (mockScriptResult.lead_library_item.combo_enums || []).join(', ') }}
          </p>
          <el-alert
            v-if="mockScriptResult.extension_steps.length === 0"
            type="warning"
            :closable="false"
            show-icon
            title="未生成牌库续出步骤"
            :description="mockScriptResult.extension_note || '牌权角色在组牌阶段未匹配到牌库条目，或 combo 解析失败。若该 App 曾大量发牌，牌库条目可能已全部标记为已出。'"
            class="mock-script-alert"
          />
          <el-alert
            v-else-if="mockScriptResult.lead_library_source === 'library_catalog'"
            type="info"
            :closable="false"
            show-icon
            title="牌库续出来自兜底选取"
            :description="mockScriptResult.extension_note || '组牌阶段未选中条目，已从牌型库直接选取用于剧本预览。'"
            class="mock-script-alert"
          />
          <div v-if="mockScriptResult.scenario_steps.length" class="mock-script-block">
            <div class="mock-deal-fill-title">scenario_steps（场景原始步骤，{{ mockScriptResult.scenario_steps.length }} 步）</div>
            <pre class="mock-deal-json mock-script-json">{{ JSON.stringify(mockScriptResult.scenario_steps, null, 2) }}</pre>
          </div>
          <div v-if="mockScriptResult.extension_steps.length" class="mock-script-block">
            <div class="mock-deal-fill-title">extension_steps（牌库续出，{{ mockScriptResult.extension_steps.length }} 步）</div>
            <pre class="mock-deal-json mock-script-json">{{ JSON.stringify(mockScriptResult.extension_steps, null, 2) }}</pre>
          </div>
          <div class="mock-script-block">
            <div class="mock-deal-fill-title">full_play_sequence（合并后完整序列，{{ mockScriptResult.full_play_sequence.length }} 步）</div>
            <pre class="mock-deal-json mock-script-json">{{ JSON.stringify(mockScriptResult.full_play_sequence, null, 2) }}</pre>
          </div>
        </div>
        <p v-else-if="mockScriptScenarioId" class="mock-deal-empty-hint">点击「生成剧本」预览完整 play_sequence</p>
      </div>
      <template #footer>
        <el-button @click="mockScriptVisible = false">关闭</el-button>
        <el-button :disabled="!mockScriptScenarioId" @click="handleMockScriptPreview">生成剧本</el-button>
        <el-button type="primary" :disabled="!mockScriptResult?.full_play_sequence?.length" @click="copyMockScriptJson">
          复制完整剧本
        </el-button>
      </template>
    </el-dialog>

    <!-- Mock：Robot 会话编排 -->
    <el-dialog
      v-model="mockRobotVisible"
      title="Mock · Robot 会话编排"
      width="920px"
      destroy-on-close
      append-to-body
      class="mock-robot-dialog"
    >
      <div v-loading="mockRobotLoading" class="mock-deal-body">
        <div class="mock-deal-field">
          <label>选择场景</label>
          <el-select
            v-model="mockRobotScenarioId"
            placeholder="从当前 App 场景库选择"
            filterable
            class="mock-deal-select"
            @change="mockRobotSession = null; mockRobotStatus = null; mockRobotRunResult = null; mockRobotPendingAction = null; mockRobotExchangeLog = []"
          >
            <el-option
              v-for="item in scenarioLibrary"
              :key="item.id"
              :label="`${item.test_case_title} · ${item.title}`"
              :value="item.id"
            />
          </el-select>
        </div>
        <div class="mock-deal-field mock-deal-field--row">
          <div>
            <label>Robot 角色编号</label>
            <el-select v-model="mockRobotRoleId" class="mock-deal-select mock-deal-select--sm">
              <el-option label="0 号" value="0" />
              <el-option label="1 号" value="1" />
              <el-option label="2 号" value="2" />
            </el-select>
          </div>
          <div>
            <label>模拟机器人设备</label>
            <el-select
              v-model="mockRobotDeviceId"
              placeholder="请选择 mock-robot"
              filterable
              class="mock-deal-select"
            >
              <el-option
                v-for="d in mockRobotDevices"
                :key="d.device_id"
                :label="`${d.device_id} (${deviceEffectiveConnectionStatus(d)})`"
                :value="d.device_id"
              />
            </el-select>
          </div>
        </div>
        <div v-if="mockRobotSession" class="mock-deal-preview">
          <p class="mock-script-meta">
            session_id: <code>{{ mockRobotSession.session_id }}</code>
            · game_id: <code>{{ mockRobotSession.game_id }}</code>
          </p>
          <p v-if="mockRobotStatus" class="mock-script-meta">
            phase: <code>{{ mockRobotStatus.phase }}</code>
            · 进度 {{ mockRobotStatus.current_step }}/{{ mockRobotStatus.total_steps }}
            <span v-if="mockRobotStatus.last_error"> · 错误: {{ mockRobotStatus.last_error }}</span>
          </p>
          <div v-if="mockRobotHandCards().length" class="mock-robot-hand-panel">
            <div class="mock-deal-fill-title">
              当前手牌（{{ mockRobotRoleId }} 号 · 剩 {{ mockRobotHandCards().length }} 张）
            </div>
            <div class="mock-robot-hand-chips">
              <span
                v-for="(card, idx) in mockRobotHandCards()"
                :key="`${card}-${idx}`"
                class="mock-robot-hand-chip"
                :class="{ 'mock-robot-hand-chip--pending': isCardInPendingAction(card) }"
                :title="card"
              >
                {{ formatCardEnum(card) }}
              </span>
            </div>
            <p v-if="mockRobotPendingAction && mockRobotPendingAction.action_cards_in_hand === false" class="mock-robot-hand-warn">
              动作牌不在手牌中：{{ (mockRobotPendingAction.missing_cards || []).map(formatCardEnum).join('、') }}
            </p>
          </div>
          <div v-if="mockRobotPendingAction" class="mock-robot-pending">
            <div class="mock-deal-fill-title">当前待执行 Action（已拉取，待汇报）</div>
            <pre class="mock-deal-json mock-script-json">{{ JSON.stringify(mockRobotPendingAction, null, 2) }}</pre>
          </div>
          <div class="mock-robot-action-bar">
            <span class="mock-robot-action-label">阶段准备</span>
            <el-button size="small" @click="handleRobotPrepEnterGame">进入游戏</el-button>
            <el-button size="small" @click="handleRobotPrepApplyInit">初始化</el-button>
            <el-button size="small" @click="handleRobotPrepPerception">上报感知</el-button>
          </div>
          <div class="mock-robot-action-bar mock-robot-action-bar--primary">
            <span class="mock-robot-action-label">动作循环</span>
            <el-button type="primary" size="small" @click="handleRobotFetchNextAction">
              ① 获取 Action
            </el-button>
            <el-button
              type="success"
              size="small"
              :disabled="!mockRobotPendingAction"
              @click="handleRobotReportResult"
            >
              ② 汇报结果
            </el-button>
          </div>
          <div v-if="mockRobotExchangeLog.length" class="mock-robot-exchange">
            <div class="mock-deal-fill-title">收发日志（最新在上）</div>
            <div class="mock-robot-exchange-list">
              <div
                v-for="entry in mockRobotExchangeLog"
                :key="entry.id"
                class="mock-robot-exchange-item"
                :class="{ 'mock-robot-exchange-item--fail': !entry.ok }"
              >
                <div class="mock-robot-exchange-head">
                  <span class="mock-robot-exchange-time">{{ entry.at }}</span>
                  <span class="mock-robot-exchange-method">{{ entry.method }}</span>
                  <span class="mock-robot-exchange-label">{{ entry.label }}</span>
                  <span class="mock-robot-exchange-status">{{ entry.ok ? 'OK' : 'FAIL' }}</span>
                </div>
                <div v-if="entry.request !== undefined" class="mock-robot-exchange-block">
                  <div class="mock-robot-exchange-dir">发送 →</div>
                  <pre class="mock-deal-json mock-robot-exchange-json">{{ JSON.stringify(entry.request, null, 2) }}</pre>
                </div>
                <div class="mock-robot-exchange-block">
                  <div class="mock-robot-exchange-dir">接收 ←</div>
                  <pre class="mock-deal-json mock-robot-exchange-json">{{ JSON.stringify(entry.response, null, 2) }}</pre>
                </div>
              </div>
            </div>
          </div>
        </div>
        <p v-else-if="mockRobotScenarioId" class="mock-deal-empty-hint">选择设备后点击「启动会话」</p>
      </div>
      <template #footer>
        <el-button @click="mockRobotVisible = false">关闭</el-button>
        <el-button :disabled="!mockRobotScenarioId || !mockRobotDeviceId" @click="handleMockRobotStart">
          启动会话
        </el-button>
        <el-button :disabled="!mockRobotSession" @click="handleMockRobotTick">自动 Tick</el-button>
        <el-button type="warning" :disabled="!mockRobotSession" @click="handleMockRobotRun">一键跑通</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.test-hall {
  display: grid;
  grid-template-columns: 1fr minmax(480px, 36vw);
  height: calc(100vh - 56px);
  overflow: hidden;
  background: linear-gradient(160deg, #f0f2ff 0%, #fafbff 40%, #f5f7fa 100%);
}

/* ===== 主聊天区 ===== */
.chat-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
  overflow: hidden;
}

.chat-topbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 16px 10px 12px;
  background: rgba(255, 255, 255, 0.85);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid rgba(99, 102, 241, 0.08);
}

.topbar-start {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  flex: 1;
}

.topbar-mock-wrap {
  position: relative;
  margin-left: auto;
  flex-shrink: 0;
}

.mock-entry-btn {
  border: 1px dashed #cbd5e1;
  background: transparent;
  color: #94a3b8;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  padding: 4px 10px;
  border-radius: 6px;
  cursor: pointer;
  transition: color 0.15s, border-color 0.15s, background 0.15s;
}

.mock-entry-btn:hover,
.mock-entry-btn.active {
  color: #6366f1;
  border-color: #a5b4fc;
  background: #eef2ff;
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.mock-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 100;
  min-width: 220px;
  background: #1e293b;
  border-radius: 12px;
  padding: 8px 0;
  box-shadow: 0 12px 32px rgba(15, 23, 42, 0.35);
}

.topbar-assistants {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.topbar-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.topbar-end {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
  margin-left: auto;
  padding-right: 4px;
}

.topbar-app-wrap {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  min-width: 168px;
  max-width: 220px;
}

.topbar-app-label {
  font-size: 10px;
  font-weight: 600;
  color: #94a3b8;
  line-height: 1;
  padding-right: 2px;
}

.topbar-app-select {
  width: 100%;
}

.topbar-app-select :deep(.el-input__wrapper) {
  border-radius: 10px;
  box-shadow: 0 0 0 1px #e2e8f0 inset;
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.brand-badge {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: linear-gradient(135deg, #6366f1, #8b5cf6);
  color: #fff;
  font-size: 13px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 4px 14px rgba(99, 102, 241, 0.35);
}

.topbar-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: #1e1b4b;
}

.topbar-sub {
  margin: 2px 0 0;
  font-size: 12px;
  color: #94a3b8;
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.mock-menu-title {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: #64748b;
  padding: 4px 14px 8px;
}

.mock-menu-item {
  display: block;
  width: 100%;
  text-align: left;
  border: none;
  background: transparent;
  color: #e2e8f0;
  font-size: 13px;
  padding: 10px 14px;
  cursor: pointer;
}

.mock-menu-item:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.08);
}

.mock-menu-item:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.mock-menu-item--primary {
  color: #6ee7b7;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  margin-top: 4px;
  padding-top: 12px;
}

.mock-menu-item--danger {
  color: #fca5a5;
}

.mock-deal-body {
  min-height: 200px;
}

.mock-deal-config-hint {
  font-size: 12px;
  color: #64748b;
  margin: 0 0 8px;
  font-family: ui-monospace, monospace;
}

.mock-deal-desc {
  font-size: 12px;
  color: #475569;
  margin: 0 0 12px;
  line-height: 1.5;
}

.mock-deal-fill-meta {
  padding: 8px 12px;
  background: #ecfdf5;
  border-bottom: 1px solid #e2e8f0;
  font-size: 12px;
}

.mock-deal-fill-title {
  font-weight: 600;
  color: #047857;
  margin-bottom: 6px;
}

.mock-deal-fill-row {
  display: flex;
  gap: 8px;
  padding: 2px 0;
}

.mock-deal-fill-row code {
  min-width: 72px;
  color: #047857;
}

.mock-deal-field {
  margin-bottom: 16px;
}

.mock-deal-field label {
  display: block;
  font-size: 12px;
  font-weight: 600;
  color: #475569;
  margin-bottom: 6px;
}

.mock-deal-select {
  width: 100%;
}

.mock-deal-preview {
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  overflow: hidden;
}

.mock-deal-preview-head {
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 10px 12px;
  background: #f8fafc;
  font-size: 13px;
  border-bottom: 1px solid #e2e8f0;
}

.mock-deal-init-hands {
  padding: 8px 12px;
  background: #fffbeb;
  border-bottom: 1px solid #e2e8f0;
  font-size: 12px;
}

.mock-deal-hand-row {
  display: flex;
  gap: 8px;
  padding: 3px 0;
}

.mock-deal-hand-row code {
  min-width: 72px;
  color: #b45309;
}

.mock-deal-json {
  margin: 0;
  padding: 12px;
  font-size: 11px;
  line-height: 1.45;
  max-height: 360px;
  overflow: auto;
  background: #0f172a;
  color: #e2e8f0;
}

.mock-script-meta {
  font-size: 13px;
  color: #475569;
  margin: 8px 0;
}

.mock-script-meta code {
  color: #047857;
  font-weight: 600;
}

.mock-script-json {
  max-height: 480px;
}

.mock-deal-field--row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.mock-robot-hand-panel {
  margin: 12px 0;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid #c4b5fd;
  background: linear-gradient(135deg, #faf5ff 0%, #f5f3ff 100%);
}

.mock-robot-hand-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.mock-robot-hand-chip {
  display: inline-block;
  padding: 3px 8px;
  font-size: 12px;
  font-weight: 600;
  border-radius: 6px;
  background: #fff;
  border: 1px solid #ddd6fe;
  color: #5b21b6;
}

.mock-robot-hand-chip--pending {
  background: #fef3c7;
  border-color: #f59e0b;
  color: #b45309;
  box-shadow: 0 0 0 2px rgba(245, 158, 11, 0.25);
}

.mock-robot-hand-warn {
  margin: 8px 0 0;
  font-size: 12px;
  color: #dc2626;
  font-weight: 600;
}

.mock-robot-pending {
  margin: 12px 0;
  border: 1px solid #86efac;
  border-radius: 8px;
  overflow: hidden;
  background: #f0fdf4;
}

.mock-robot-action-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 10px 0;
  padding: 8px 10px;
  background: #f8fafc;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
}

.mock-robot-action-bar--primary {
  background: #eff6ff;
  border-color: #bfdbfe;
}

.mock-robot-action-label {
  font-size: 12px;
  font-weight: 600;
  color: #64748b;
  min-width: 64px;
}

.mock-robot-exchange {
  margin-top: 12px;
}

.mock-robot-exchange-list {
  max-height: 420px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.mock-robot-exchange-item {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 8px 10px;
  background: #fff;
}

.mock-robot-exchange-item--fail {
  border-color: #fecaca;
  background: #fef2f2;
}

.mock-robot-exchange-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  font-size: 12px;
}

.mock-robot-exchange-time {
  color: #94a3b8;
}

.mock-robot-exchange-method {
  font-weight: 700;
  color: #6366f1;
}

.mock-robot-exchange-label {
  flex: 1;
  color: #334155;
  word-break: break-all;
}

.mock-robot-exchange-status {
  font-weight: 700;
  color: #059669;
}

.mock-robot-exchange-item--fail .mock-robot-exchange-status {
  color: #dc2626;
}

.mock-robot-exchange-block {
  margin-top: 6px;
}

.mock-robot-exchange-dir {
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
  margin-bottom: 4px;
}

.mock-robot-exchange-json {
  max-height: 200px;
  font-size: 10px;
}

.mock-deal-empty-hint {
  font-size: 12px;
  color: #94a3b8;
  text-align: center;
  padding: 24px;
}

.app-select {
  display: none;
}

.app-select :deep(.el-input__wrapper) {
  display: none;
}

.gen-case-btn--compact {
  flex: none;
  width: auto;
  min-width: 96px;
  padding: 5px 10px;
  font-size: 11px;
  border-radius: 8px;
}

.gen-case-btn--compact .el-icon {
  font-size: 14px;
}


/* 消息滚动区 */
.chat-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 24px 0;
}

.chat-inner {
  max-width: 820px;
  margin: 0 auto;
  padding: 0 24px;
  display: flex;
  flex-direction: column;
  gap: 28px;
}

.msg-row {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}

.msg-row.user {
  justify-content: flex-end;
}

.msg-col {
  flex: 1;
  min-width: 0;
  max-width: 85%;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.user-col {
  align-items: flex-end;
  flex: unset;
}

/* 头像 */
.ai-avatar {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: linear-gradient(135deg, #6366f1, #818cf8);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  box-shadow: 0 2px 8px rgba(99, 102, 241, 0.3);
}

.user-avatar {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: linear-gradient(135deg, #3b82f6, #60a5fa);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.test-group-avatar {
  background: linear-gradient(135deg, #059669, #34d399);
  box-shadow: 0 2px 8px rgba(5, 150, 105, 0.25);
}

.test-group-card {
  border: 1px solid #bbf7d0;
  border-radius: 16px;
  background: linear-gradient(180deg, #f0fdf4 0%, #ecfdf5 100%);
  padding: 16px 18px;
  box-shadow: 0 4px 16px rgba(16, 185, 129, 0.08);
}

.test-group-card-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.test-group-card-badge {
  font-size: 11px;
  font-weight: 600;
  color: #047857;
  background: #d1fae5;
  padding: 2px 8px;
  border-radius: 999px;
}

.test-group-card-status {
  font-size: 12px;
  color: #059669;
}

.test-group-card-status-warn {
  font-size: 12px;
  color: #b45309;
  margin-left: 6px;
}

.test-group-card-desc {
  margin: 0 0 12px;
  font-size: 13px;
  color: #374151;
  line-height: 1.5;
}

.test-group-bind-list {
  margin: 0 0 14px;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.test-group-bind-list li {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
  padding: 6px 10px;
  background: rgba(255, 255, 255, 0.7);
  border-radius: 8px;
}

.bind-role {
  font-weight: 600;
  color: #047857;
  min-width: 72px;
}

.bind-device {
  color: #1f2937;
  font-family: ui-monospace, monospace;
  font-size: 12px;
}

.test-group-card-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.test-group-scenario-select {
  min-width: 220px;
  flex: 1;
}

.test-group-bound-preview {
  font-size: 12px;
  color: #047857;
  margin-bottom: 10px;
  padding: 6px 10px;
  background: rgba(255, 255, 255, 0.8);
  border-radius: 8px;
}

/* 场景库选择器弹框 */
.scenario-picker-body {
  min-height: 360px;
}

.scenario-picker-layout {
  display: grid;
  grid-template-columns: 200px minmax(200px, 260px) minmax(0, 1fr);
  gap: 14px;
  min-height: 400px;
}

.scenario-picker-cases {
  display: flex;
  flex-direction: column;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #f8fafc;
  overflow: hidden;
}

.scenario-picker-cases-title {
  margin: 0;
  padding: 10px 12px;
  font-size: 12px;
  font-weight: 600;
  color: #4f46e5;
  background: #eef2ff;
  border-bottom: 1px solid #e0e7ff;
}

.scenario-picker-cases-list {
  flex: 1;
  overflow-y: auto;
  max-height: 420px;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.scenario-picker-case-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  width: 100%;
  padding: 10px 12px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: #fff;
  text-align: left;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}

.scenario-picker-case-item:hover {
  background: #f1f5f9;
}

.scenario-picker-case-item.active {
  background: #eef2ff;
  border-color: #c7d2fe;
}

.scenario-picker-case-name {
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  line-height: 1.4;
}

.scenario-picker-case-item.active .scenario-picker-case-name {
  color: #4338ca;
}

.scenario-picker-case-meta {
  font-size: 11px;
  color: #64748b;
}

.scenario-picker-scenarios {
  display: flex;
  flex-direction: column;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  overflow: hidden;
  min-height: 0;
}

.scenario-picker-scenarios-title {
  margin: 0;
  padding: 10px 12px;
  font-size: 12px;
  font-weight: 600;
  color: #0f766e;
  background: #f0fdfa;
  border-bottom: 1px solid #ccfbf1;
}

.scenario-picker-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
  padding: 10px 12px 0;
}

.scenario-picker-search {
  flex: 1;
  min-width: 200px;
}

.scenario-picker-filter {
  width: 160px;
}

.scenario-picker-filter--status {
  width: 120px;
}

.scenario-picker-list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
  padding: 0 12px;
  font-size: 12px;
}

.scenario-picker-hint {
  color: #64748b;
}

.scenario-picker-selected-count {
  margin-left: auto;
  font-weight: 600;
  color: #4f46e5;
}

.scenario-picker-list {
  flex: 1;
  overflow-y: auto;
  max-height: 320px;
  margin: 0 12px 12px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}

.scenario-picker-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-bottom: 1px solid #f1f5f9;
  cursor: pointer;
  transition: background 0.15s;
}

.scenario-picker-row:last-child {
  border-bottom: none;
}

.scenario-picker-row:hover,
.scenario-picker-row.selected,
.scenario-picker-row.preview {
  background: #f8fafc;
}

.scenario-picker-row.selected {
  background: #eef2ff;
}

.scenario-picker-row.preview {
  box-shadow: inset 3px 0 0 #6366f1;
}

.scenario-picker-row-main {
  flex: 1;
  min-width: 0;
}

.scenario-picker-row-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
}

.scenario-picker-case {
  font-size: 11px;
  color: #6366f1;
  background: #eef2ff;
  padding: 1px 6px;
  border-radius: 4px;
}

.scenario-picker-name {
  font-size: 13px;
  font-weight: 600;
  color: #1e293b;
}

.scenario-picker-status {
  font-size: 10px;
  color: #64748b;
  text-transform: uppercase;
}

.scenario-picker-summary {
  margin: 0 0 4px;
  font-size: 12px;
  color: #64748b;
  line-height: 1.4;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.scenario-picker-time {
  font-size: 11px;
  color: #94a3b8;
}

.scenario-picker-empty {
  text-align: center;
  color: #94a3b8;
  padding: 48px 16px;
  font-size: 13px;
}

.scenario-picker-empty--full {
  padding: 80px 16px;
}

.scenario-picker-preview {
  display: flex;
  flex-direction: column;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  overflow: hidden;
  min-height: 0;
}

.scenario-picker-preview-title {
  margin: 0;
  padding: 10px 12px;
  font-size: 12px;
  font-weight: 600;
  color: #b45309;
  background: #fffbeb;
  border-bottom: 1px solid #fde68a;
}

.scenario-picker-preview-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px 12px 0;
}

.scenario-picker-preview-head strong {
  font-size: 14px;
  color: #1e293b;
}

.scenario-picker-preview-case {
  font-size: 12px;
  color: #64748b;
}

.scenario-picker-preview-summary {
  margin: 8px 12px 0;
  font-size: 12px;
  line-height: 1.5;
  color: #475569;
}

.scenario-picker-preview-dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 4px 10px;
  margin: 10px 12px 0;
  font-size: 12px;
}

.scenario-picker-preview-dl dt {
  color: #64748b;
}

.scenario-picker-preview-dl dd {
  margin: 0;
  color: #334155;
  font-weight: 500;
}

.scenario-picker-preview-hands,
.scenario-picker-preview-script {
  padding: 0 12px;
  margin-top: 10px;
}

.scenario-picker-preview-subtitle {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  color: #475569;
}

.scenario-picker-preview-hand-row {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-bottom: 8px;
  font-size: 11px;
  color: #334155;
}

.scenario-picker-preview-hand-row code {
  font-size: 11px;
  color: #6366f1;
}

.scenario-picker-preview-timeline {
  margin: 0;
  padding: 0 0 0 18px;
  max-height: 220px;
  overflow-y: auto;
}

.scenario-picker-preview-step {
  margin-bottom: 8px;
  font-size: 11px;
  line-height: 1.45;
  color: #334155;
}

.scenario-picker-preview-step-no {
  color: #64748b;
  margin-right: 6px;
}

.scenario-picker-preview-step-who {
  font-weight: 600;
  margin-right: 6px;
}

.scenario-picker-preview-step-cards {
  color: #0f766e;
}

.scenario-picker-preview-empty {
  margin: 0;
  padding: 24px 12px;
  font-size: 12px;
  color: #94a3b8;
  text-align: center;
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}

@media (max-width: 768px) {
  .scenario-picker-layout {
    grid-template-columns: 1fr;
  }

  .scenario-picker-cases-list {
    max-height: 160px;
  }
}

.manual-group-picker-body {
  min-height: 200px;
}

.manual-group-picker-hint {
  margin: 0 0 12px;
  font-size: 12px;
  color: #64748b;
}

.manual-group-picker-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}

.manual-group-picker-search {
  flex: 1;
  min-width: 200px;
}

.manual-group-picker-filter {
  width: 140px;
}

.manual-group-picker-mode {
  flex-shrink: 0;
}

.manual-group-role-bindings {
  margin-bottom: 14px;
  padding: 12px;
  border: 1px solid #e0e7ff;
  border-radius: 8px;
  background: #f8faff;
}

.manual-group-role-bindings-head {
  font-size: 12px;
  font-weight: 600;
  color: #4338ca;
  margin-bottom: 10px;
}

.manual-group-role-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
}

.manual-group-role-row:last-child {
  margin-bottom: 0;
}

.manual-group-role-label {
  min-width: 72px;
  font-size: 12px;
  font-weight: 600;
  color: #4338ca;
}

.manual-group-role-select {
  flex: 1;
}

.manual-group-tag--role {
  color: #4338ca;
  background: #eef2ff;
}

.manual-group-selected-panel {
  margin-bottom: 12px;
  padding: 10px 12px;
  border: 1px solid #e0e7ff;
  border-radius: 8px;
  background: #f8faff;
}

.manual-group-selected-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  font-weight: 600;
  color: #4338ca;
  margin-bottom: 8px;
}

.manual-group-selected-tip {
  font-weight: 400;
  color: #64748b;
}

.manual-group-selected-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.manual-group-selected-list li {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  padding: 6px 8px;
  background: #fff;
  border-radius: 6px;
  border: 1px solid #e2e8f0;
}

.manual-group-selected-list code {
  min-width: 20px;
  text-align: center;
  font-weight: 700;
  color: #4f46e5;
  background: #eef2ff;
  border-radius: 4px;
  padding: 2px 6px;
}

.manual-group-selected-name {
  font-weight: 600;
  color: #334155;
}

.manual-group-selected-id {
  color: #94a3b8;
  font-size: 11px;
  margin-left: auto;
}

.manual-group-remove-btn {
  border: none;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
  display: flex;
  align-items: center;
  padding: 2px;
}

.manual-group-remove-btn:hover {
  color: #ef4444;
}

.manual-group-list-head {
  font-size: 12px;
  font-weight: 600;
  color: #64748b;
  margin-bottom: 8px;
}

.manual-group-list {
  max-height: 320px;
  overflow-y: auto;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}

.manual-group-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-bottom: 1px solid #f1f5f9;
  cursor: pointer;
  transition: background 0.12s;
}

.manual-group-row:last-child {
  border-bottom: none;
}

.manual-group-row:hover:not(.disabled),
.manual-group-row.selected {
  background: #f8fafc;
}

.manual-group-row.selected {
  background: #eef2ff;
}

.manual-group-row.disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.manual-group-row-main {
  flex: 1;
  min-width: 0;
}

.manual-group-row-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13px;
}

.manual-group-name {
  font-weight: 600;
  color: #334155;
}

.manual-group-tag {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
  background: #fef3c7;
  color: #b45309;
}

.manual-group-tag--busy {
  background: #fee2e2;
  color: #b91c1c;
}

.manual-group-status {
  margin-left: auto;
  font-size: 11px;
  color: #64748b;
}

.manual-group-meta {
  margin: 4px 0 0;
  font-size: 11px;
  color: #94a3b8;
}

.manual-group-empty {
  text-align: center;
  color: #94a3b8;
  font-size: 13px;
  padding: 24px 0;
}

/* 深度思考块 */
.think-block {
  border: 1px solid #e0e7ff;
  border-radius: 14px;
  background: linear-gradient(180deg, #fafaff 0%, #f5f3ff 100%);
  overflow: hidden;
  transition: border-color 0.3s, box-shadow 0.3s;
}

.think-block.active {
  border-color: #c7d2fe;
  box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.08);
}

.think-block.done {
  border-color: #e2e8f0;
  background: #f8fafc;
}

.think-toggle {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border: none;
  background: transparent;
  cursor: pointer;
  font-size: 13px;
  color: #6366f1;
  font-weight: 500;
}

.think-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #6366f1;
  flex-shrink: 0;
}

.think-dot.pulse {
  animation: dotPulse 1.2s ease-in-out infinite;
}

@keyframes dotPulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(0.85); }
}

.think-title { flex: 1; text-align: left; }

.think-chevron {
  color: #a5b4fc;
  font-size: 14px;
}

.think-content {
  padding: 0 14px 14px;
  font-size: 13px;
  line-height: 1.75;
  color: #64748b;
  max-height: 280px;
  overflow-y: auto;
  border-top: 1px solid #eef2ff;
  padding-top: 12px;
  margin: 0 14px 14px;
}

/* 打字机光标 */
.typewriter {
  white-space: pre-wrap;
  word-break: break-word;
}

.caret {
  display: inline-block;
  width: 2px;
  height: 1em;
  background: #6366f1;
  margin-left: 2px;
  vertical-align: text-bottom;
  animation: caretBlink 0.7s step-end infinite;
}

@keyframes caretBlink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}

.think-dots {
  display: inline-flex;
  gap: 3px;
  align-items: center;
}

.think-dots i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #818cf8;
  animation: dotBounce 1.2s ease-in-out infinite;
}

.think-dots i:nth-child(2) { animation-delay: 0.15s; }
.think-dots i:nth-child(3) { animation-delay: 0.3s; }

.think-dots.lg i {
  width: 8px;
  height: 8px;
}

@keyframes dotBounce {
  0%, 60%, 100% { transform: translateY(0); opacity: 0.4; }
  30% { transform: translateY(-4px); opacity: 1; }
}

/* 回答块 */
.answer-block {
  padding: 14px 18px;
  border-radius: 14px;
  background: #fff;
  border: 1px solid #e2e8f0;
  font-size: 14px;
  line-height: 1.75;
  color: #1e293b;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}

.answer-block.streaming {
  border-color: #c7d2fe;
  box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.06);
}

.answer-placeholder {
  padding: 16px;
  display: flex;
  justify-content: center;
}

.caret-only {
  display: inline-flex;
  align-items: center;
  min-height: 1.5em;
}

/* 用户气泡 */
.user-bubble {
  padding: 12px 16px;
  border-radius: 16px 16px 4px 16px;
  background: linear-gradient(135deg, #6366f1, #7c3aed);
  color: #fff;
  font-size: 14px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
  box-shadow: 0 4px 14px rgba(99, 102, 241, 0.25);
}

.file-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  background: #eef2ff;
  border-radius: 8px;
  font-size: 12px;
  color: #4f46e5;
  cursor: pointer;
}

.file-snippet {
  max-width: 100%;
  padding: 10px;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 8px;
  font-size: 11px;
  color: #92400e;
  max-height: 120px;
  overflow-y: auto;
  white-space: pre-wrap;
  word-break: break-all;
}

.msg-time {
  font-size: 11px;
  color: #cbd5e1;
}

/* ===== 输入区 ===== */
.chat-composer {
  flex-shrink: 0;
  padding: 12px 24px 20px;
  background: transparent;
}

.composer-box {
  max-width: 820px;
  margin: 0 auto;
  border: 1.5px solid #c7d2fe;
  border-radius: 16px;
  background: #fff;
  box-shadow: 0 4px 24px rgba(99, 102, 241, 0.08);
  overflow: hidden;
  transition: border-color 0.2s, box-shadow 0.2s;
}

.composer-box:focus-within {
  border-color: #818cf8;
  box-shadow: 0 4px 28px rgba(99, 102, 241, 0.15);
}

.composer-attach {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 10px 14px 0;
  padding: 8px 12px;
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  border-radius: 8px;
  font-size: 12px;
  color: #15803d;
}

.attach-remove {
  margin-left: auto;
  border: none;
  background: transparent;
  cursor: pointer;
  color: #ef4444;
  display: flex;
  padding: 2px;
}

.composer-input {
  width: 100%;
  border: none;
  outline: none;
  resize: none;
  padding: 16px 18px 8px;
  font-size: 14px;
  line-height: 1.6;
  color: #1e293b;
  font-family: inherit;
  min-height: 52px;
  max-height: 160px;
  box-sizing: border-box;
}

.composer-input::placeholder {
  color: #94a3b8;
}

.composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px 12px;
  border-top: 1px solid #f1f5f9;
}

.composer-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tool-btn {
  width: 32px;
  height: 32px;
  border: none;
  border-radius: 8px;
  background: #f1f5f9;
  color: #64748b;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background 0.15s;
}

.tool-btn:hover:not(:disabled) {
  background: #e0e7ff;
  color: #6366f1;
}

.tool-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.composer-hint {
  font-size: 11px;
  color: #94a3b8;
}

.composer-send {
  display: flex;
  align-items: center;
  gap: 10px;
}

.char-count {
  font-size: 11px;
  color: #cbd5e1;
}

.send-btn {
  width: 36px;
  height: 36px;
  border: none;
  border-radius: 10px;
  background: linear-gradient(135deg, #6366f1, #7c3aed);
  color: #fff;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: transform 0.15s, opacity 0.15s;
  box-shadow: 0 2px 8px rgba(99, 102, 241, 0.4);
}

.send-btn:hover:not(:disabled) {
  transform: scale(1.05);
}

.send-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
  box-shadow: none;
}

.send-btn.stop {
  background: #ef4444;
  box-shadow: 0 2px 8px rgba(239, 68, 68, 0.35);
}

.stop-icon {
  width: 12px;
  height: 12px;
  background: #fff;
  border-radius: 2px;
}

.composer-disclaimer {
  max-width: 820px;
  margin: 10px auto 0;
  text-align: center;
  font-size: 11px;
  color: #94a3b8;
}

/* ===== 右侧面板（2×2 四宫格） ===== */
.resource-panel {
  min-height: 0;
  height: 100%;
  overflow: hidden;
  padding: 12px;
  background: rgba(255, 255, 255, 0.6);
  backdrop-filter: blur(8px);
  border-left: 1px solid rgba(99, 102, 241, 0.08);
  display: grid;
  grid-template-columns: 1fr 1fr;
  grid-template-rows: 1fr 1fr;
  gap: 12px;
  align-content: stretch;
}

.resource-card {
  background: #fff;
  border-radius: 14px;
  border: 1px solid #e2e8f0;
  overflow: hidden;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.resource-card--test-groups,
.resource-card--rules-docs,
.resource-card--cases,
.resource-card--card-types {
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.resource-body--card-types {
  flex: 1;
  min-height: 0;
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.resource-card--test-groups .resource-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.simulate-robot-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-bottom: 10px;
  padding: 8px 10px;
  background: #fffbeb;
  border: 1px dashed #fcd34d;
  border-radius: 10px;
}

.simulate-robot-label {
  font-size: 11px;
  font-weight: 600;
  color: #b45309;
  margin-right: 2px;
}

.test-group-hint {
  margin: 0 0 10px;
  font-size: 11px;
  color: #64748b;
  line-height: 1.4;
}

.test-group-stop-hint {
  margin: 4px 0 0;
  font-size: 11px;
  color: #dc2626;
  line-height: 1.35;
}

.test-group-row {
  padding: 10px 0;
  border-bottom: 1px solid #f1f5f9;
}

.test-group-row:last-child {
  border-bottom: none;
}

.test-group-row-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
}

.test-group-row-head-end {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.test-group-delete-btn {
  width: 24px;
  height: 24px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background 0.15s, color 0.15s;
}

.test-group-delete-btn:hover:not(:disabled) {
  background: #fee2e2;
  color: #dc2626;
}

.test-group-delete-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.test-group-settings-btn {
  width: 24px;
  height: 24px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background 0.15s, color 0.15s;
}

.test-group-settings-btn:hover:not(:disabled) {
  background: #eef2ff;
  color: #4f46e5;
}

.test-group-settings-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.test-group-assign-tag {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #64748b;
  white-space: nowrap;
}

.test-group-adjust-btn {
  height: 22px;
  padding: 0 8px;
  border: 1px solid #c7d2fe;
  border-radius: 5px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 11px;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.15s, border-color 0.15s;
}

.test-group-adjust-btn:hover {
  background: #e0e7ff;
  border-color: #a5b4fc;
}

.test-group-row-head.is-clickable {
  cursor: pointer;
}

.test-group-row-head.is-clickable:hover strong {
  color: #2563eb;
}

.test-group-plan-body {
  min-height: 320px;
}

.test-group-plan-layout {
  display: grid;
  grid-template-columns: 200px 220px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.test-group-plan-cases {
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #f8fafc;
  overflow: hidden;
}

.test-group-plan-case-list {
  list-style: none;
  margin: 0;
  padding: 6px;
  max-height: 520px;
  overflow-y: auto;
}

.test-group-plan-case-item {
  padding: 10px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.15s;
  margin-bottom: 4px;
}

.test-group-plan-case-item:hover {
  background: #f1f5f9;
}

.test-group-plan-case-item.active {
  background: #eef2ff;
  box-shadow: inset 3px 0 0 #6366f1;
}

.test-group-plan-case-name {
  display: block;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  line-height: 1.4;
}

.test-group-plan-case-item.active .test-group-plan-case-name {
  color: #4338ca;
}

.test-group-plan-case-meta {
  display: block;
  margin-top: 4px;
  font-size: 11px;
  color: #64748b;
}

.test-group-plan-scenarios {
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  overflow: hidden;
}

.test-group-plan-cases .test-group-plan-aside-title,
.test-group-plan-scenarios .test-group-plan-aside-title {
  padding: 10px 12px 0;
  margin-bottom: 8px;
}

.test-group-plan-scenarios .test-group-plan-round-hint,
.test-group-plan-scenarios .test-group-plan-scenario-list,
.test-group-plan-scenarios .resource-empty {
  margin-left: 12px;
  margin-right: 12px;
}

.test-group-plan-scenarios .test-group-plan-scenario-list {
  max-height: 480px;
  overflow-y: auto;
  padding-bottom: 12px;
}

.test-group-plan-top-bar {
  grid-column: 1 / -1;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.test-group-make-deal-rules-text {
  margin: 0;
  white-space: pre-wrap;
  font-size: 12px;
  line-height: 1.55;
  font-family: inherit;
  color: #475569;
}

.test-group-plan-page-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 8px 10px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
}

.test-group-plan-page-label {
  font-size: 12px;
  color: #475569;
}

.test-group-round-page-hint {
  margin: 0 0 10px;
  font-size: 12px;
  color: #64748b;
}

.test-group-scenario-round-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
  padding: 8px 10px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
}

.test-group-page-pending {
  color: #94a3b8;
}

.test-group-page-planned {
  color: #7c3aed;
}

.test-group-deal-banker--muted {
  font-weight: 500;
  color: #64748b;
}

.card-chip--planned {
  border-style: dashed;
  border-color: #c4b5fd;
  background: #faf5ff;
}

.test-group-page-done {
  color: #16a34a;
}

.test-group-page-running {
  color: #2563eb;
}

.test-group-settings-rules {
  margin-bottom: 12px;
}

.test-group-settings-field--rounds {
  margin-top: 12px;
}

.test-group-deal-rules-fold {
  margin: 0 0 10px;
  padding: 8px 10px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
  font-size: 12px;
}

.test-group-deal-rules-fold summary {
  cursor: pointer;
  font-weight: 600;
  color: #475569;
  user-select: none;
}

.test-group-deal-rules-fold[open] summary {
  margin-bottom: 8px;
}

.test-group-plan-aside-title,
.test-group-plan-section-title {
  margin: 0 0 10px;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
}

.test-group-plan-round-hint {
  margin: 0 0 8px;
  font-size: 11px;
  color: #64748b;
}

.test-group-plan-scenario-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.test-group-plan-scenario-item {
  padding: 8px 10px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}

.test-group-plan-scenario-item:hover {
  border-color: #c7d2fe;
  background: #f8fafc;
}

.test-group-plan-scenario-item.active {
  border-color: #818cf8;
  background: #eef2ff;
}

.test-group-plan-scenario-item.current {
  border-left: 3px solid #4f46e5;
}

.test-group-plan-scenario-item.completed {
  opacity: 0.75;
}

.test-group-plan-scenario-head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 12px;
}

.test-group-plan-scenario-idx {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #e2e8f0;
  color: #475569;
  font-size: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.test-group-plan-scenario-item.active .test-group-plan-scenario-idx {
  background: #4f46e5;
  color: #fff;
}

.test-group-plan-scenario-case {
  margin: 4px 0 0;
  font-size: 11px;
  color: #64748b;
}

.test-group-plan-scenario-summary {
  margin: 4px 0 0;
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.35;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.test-group-plan-tag {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 4px;
}

.test-group-plan-tag.current {
  background: #dbeafe;
  color: #1d4ed8;
}

.test-group-plan-tag.done {
  background: #dcfce7;
  color: #15803d;
}

.test-group-plan-main {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.test-group-plan-card-type {
  padding: 12px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
}

.test-group-plan-card-dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 4px 12px;
  margin: 0;
  font-size: 12px;
}

.test-group-plan-card-dl dt {
  color: #64748b;
}

.test-group-plan-card-dl dd {
  margin: 0;
  color: #1e293b;
}

.test-group-plan-verify {
  margin: 10px 0 0;
  padding-left: 18px;
  font-size: 11px;
  color: #475569;
  line-height: 1.45;
}

.test-group-plan-script {
  min-width: 0;
}

.test-group-plan-card-type--compact {
  padding: 10px 12px;
}

.test-group-deal-bar {
  padding: 12px;
  border: 1px solid #dbeafe;
  border-radius: 8px;
  background: linear-gradient(180deg, #f8fbff 0%, #f1f5f9 100%);
}

.test-group-deal-bar-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.test-group-deal-bar-head .test-group-plan-section-title {
  margin: 0;
}

.test-group-deal-banker {
  font-size: 12px;
  color: #1d4ed8;
}

.test-group-deal-hands-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.test-group-role-panel {
  margin: 0;
  min-height: 88px;
}

.test-group-role-panel.is-landlord {
  border-color: #fbbf24;
  background: linear-gradient(135deg, #fffbeb 0%, #fef3c7 100%);
}

.test-group-bottom-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 10px;
  padding: 8px 10px;
  border-radius: 6px;
  background: #fff7ed;
  border: 1px dashed #fdba74;
}

.test-group-bottom-label {
  flex-shrink: 0;
  font-size: 11px;
  font-weight: 600;
  color: #c2410c;
  padding-top: 4px;
}

.card-chip {
  min-width: 34px;
  text-align: center;
  font-size: 11px;
  line-height: 1.2;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

.card-chip--red {
  color: #dc2626 !important;
  border-color: #fecaca !important;
  background: #fff1f2 !important;
}

.card-chip--black {
  color: #1e293b !important;
  border-color: #cbd5e1 !important;
  background: #f8fafc !important;
}

.card-chip--bottom {
  border-style: dashed;
  border-color: #f59e0b !important;
  background: #fffbeb !important;
}

.card-chip--play {
  min-width: 42px;
  padding: 6px 10px;
  font-size: 13px;
  font-weight: 700;
}

.test-group-script-layout {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  min-width: 0;
}

.test-group-device-id {
  font-size: 10px;
  font-weight: 400;
  color: #64748b;
  background: #f1f5f9;
  padding: 1px 5px;
  border-radius: 4px;
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.test-group-result-head {
  margin: 0;
  padding: 8px 10px;
  font-size: 12px;
  color: #334155;
  border-bottom: 1px solid #f1f5f9;
}

.test-group-result-head code {
  font-size: 11px;
  color: #0369a1;
}

.test-group-screenshot-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  padding: 10px;
}

.test-group-screenshot-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.test-group-screenshot-label {
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
}

.test-group-screenshot-img {
  width: 100%;
  max-height: 200px;
  object-fit: contain;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #f8fafc;
}

.test-group-screenshot-placeholder {
  height: 120px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  color: #94a3b8;
  border: 1px dashed #cbd5e1;
  border-radius: 6px;
  background: #f8fafc;
}

.test-group-result-compare-bar {
  margin: 0 10px 8px;
  padding: 4px 8px;
  font-size: 11px;
  color: #059669;
  background: #ecfdf5;
  border-radius: 4px;
}

.test-group-result-json-wrap {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  border-top: 1px solid #f1f5f9;
}

.test-group-result-json-title {
  padding: 6px 10px;
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
}

.test-group-result-json {
  margin: 0;
  padding: 8px 10px 10px;
  font-size: 10px;
  line-height: 1.45;
  max-height: 220px;
  overflow: auto;
  background: #0f172a;
  color: #e2e8f0;
  flex: 1;
}

.test-group-script-col--result {
  max-height: 480px;
  display: flex;
  flex-direction: column;
}

.test-group-compare-body {
  flex-shrink: 0;
}

.test-group-compare-pending {
  padding: 12px 10px;
  margin: 0;
}

.test-group-play-drawer {
  margin-top: auto;
  border-top: 2px solid #e2e8f0;
  background: linear-gradient(180deg, #f8fafc 0%, #fff 100%);
  flex-shrink: 0;
}

.test-group-play-drawer-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-bottom: 1px solid #e2e8f0;
}

.test-group-play-drawer-title {
  font-size: 12px;
  font-weight: 600;
  color: #334155;
}

.test-group-play-drawer-tag {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
}

.test-group-play-drawer-tag.done {
  background: #dcfce7;
  color: #15803d;
}

.test-group-play-drawer-tag.current {
  background: #dbeafe;
  color: #1d4ed8;
}

.test-group-play-drawer-tag.planned {
  background: #f1f5f9;
  color: #64748b;
}

.test-group-play-drawer-body {
  padding: 10px;
  min-height: 72px;
}

.test-group-play-drawer-chips {
  justify-content: center;
}

.test-group-play-drawer-meta {
  margin: 8px 0 0;
  text-align: center;
  font-size: 11px;
  color: #64748b;
}

.test-group-play-drawer-pass {
  margin: 0;
  text-align: center;
  font-size: 14px;
  font-weight: 600;
  color: #475569;
  padding: 12px 0;
}

.test-group-script-col--result .resource-empty,
.test-group-script-col--result .test-group-step-preview-hint {
  padding: 24px 10px;
  text-align: center;
  font-size: 11px;
  color: #94a3b8;
}

.test-group-script-legend {
  display: flex;
  gap: 10px;
  margin: 0 0 6px;
  padding: 0 10px;
  font-size: 10px;
}

.test-group-script-legend .legend-planned::before,
.test-group-script-legend .legend-extension::before {
  content: '';
  display: inline-block;
  width: 10px;
  height: 10px;
  margin-right: 4px;
  border-radius: 2px;
  vertical-align: -1px;
}

.test-group-script-legend .legend-planned::before {
  background: #dbeafe;
  border: 1px solid #93c5fd;
}

.test-group-script-legend .legend-extension::before {
  background: #fae8ff;
  border: 1px solid #e9d5ff;
}

.test-group-script-item--planned {
  background: #eff6ff;
  border-color: #bfdbfe;
}

.test-group-script-item--extension {
  background: #faf5ff;
  border-color: #e9d5ff;
}

.test-group-script-item {
  cursor: pointer;
}

.test-group-script-item.active {
  border-color: #6366f1;
  box-shadow: inset 0 0 0 1px #6366f1;
}

.test-group-step-preview {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fff;
  display: flex;
  flex-direction: column;
  max-height: 420px;
  min-width: 0;
}

.test-group-step-preview .test-group-script-col-title {
  flex-shrink: 0;
}

.test-group-step-preview-meta {
  margin: 0;
  padding: 0 10px 8px;
  font-size: 12px;
  color: #334155;
  font-weight: 600;
}

.test-group-step-preview-type {
  margin: 0;
  padding: 0 10px 8px;
  font-size: 11px;
  color: #64748b;
}

.test-group-step-preview-cards {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 4px 10px 10px;
  justify-content: center;
}

.test-group-step-preview-note {
  margin: 0;
  padding: 8px 10px;
  font-size: 11px;
  color: #475569;
  line-height: 1.45;
  border-top: 1px solid #f1f5f9;
}

.test-group-step-preview-hint {
  margin: 0;
  padding: 16px 10px;
  font-size: 11px;
  color: #94a3b8;
  text-align: center;
}

.test-group-script-columns {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  min-width: 0;
}

.test-group-deal-role {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  color: #334155;
  margin-bottom: 6px;
}

.test-group-landlord-tag {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 4px;
  background: #fef3c7;
  color: #b45309;
  font-weight: 500;
}

.test-group-protagonist-tag {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 4px;
  background: #ede9fe;
  color: #7c3aed;
  font-weight: 600;
  border: 1px solid #c4b5fd;
}

.test-group-hand-count {
  margin-left: auto;
  font-size: 10px;
  font-weight: 400;
  color: #94a3b8;
}

.test-group-current-step-hint {
  margin: 0;
  padding: 6px 10px;
  font-size: 12px;
  color: #1d4ed8;
  background: #eff6ff;
  border-radius: 6px;
  border: 1px solid #bfdbfe;
}

.test-group-script-col {
  min-width: 0;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fff;
  display: flex;
  flex-direction: column;
  max-height: 420px;
}

.test-group-script-col-title {
  margin: 0;
  padding: 8px 10px;
  font-size: 12px;
  font-weight: 600;
  color: #334155;
  border-bottom: 1px solid #f1f5f9;
  background: #f8fafc;
  border-radius: 8px 8px 0 0;
}

.test-group-script-list {
  list-style: none;
  margin: 0;
  padding: 6px;
  overflow-y: auto;
  flex: 1;
  scroll-behavior: smooth;
}

.test-group-script-item {
  padding: 6px 8px;
  margin-bottom: 4px;
  border-radius: 6px;
  border: 1px solid transparent;
  font-size: 11px;
  cursor: pointer;
  transition:
    background-color 0.2s ease,
    border-color 0.2s ease,
    box-shadow 0.2s ease,
    opacity 0.2s ease;
}

.test-group-script-item.current,
.test-group-script-item.executing {
  border-color: #2563eb;
  background: linear-gradient(90deg, #dbeafe 0%, #eff6ff 100%);
  box-shadow: 0 0 0 1px #93c5fd, inset 3px 0 0 #2563eb;
  animation: test-group-step-pulse 1.8s ease-in-out infinite;
}

.test-group-script-item.executing .test-group-script-step {
  color: #1d4ed8;
}

.test-group-script-item.active {
  border-color: #6366f1;
  background: #eef2ff;
  box-shadow: inset 0 0 0 1px #6366f1;
}

.test-group-script-item.status-done {
  opacity: 0.88;
}

.test-group-script-item.status-pending {
  opacity: 0.72;
}

.test-group-script-item.status-failed {
  border-color: #fca5a5;
  background: #fef2f2;
}

.test-group-script-running-tag {
  display: inline-block;
  margin: 0 4px;
  padding: 0 5px;
  font-size: 10px;
  font-weight: 600;
  line-height: 16px;
  color: #1d4ed8;
  background: #bfdbfe;
  border-radius: 4px;
  vertical-align: middle;
}

@keyframes test-group-step-pulse {
  0%,
  100% {
    box-shadow: 0 0 0 1px #93c5fd, inset 3px 0 0 #2563eb;
  }

  50% {
    box-shadow: 0 0 0 2px #60a5fa, inset 3px 0 0 #1d4ed8;
  }
}

.test-group-script-step {
  display: inline-block;
  min-width: 28px;
  font-weight: 600;
  color: #64748b;
}

.test-group-script-tag {
  display: inline-block;
  margin: 0 4px;
  padding: 0 4px;
  font-size: 10px;
  border-radius: 3px;
  background: #f1f5f9;
  color: #64748b;
}

.test-group-script-tag.current {
  background: #dbeafe;
  color: #1d4ed8;
}

.test-group-script-tag.done {
  background: #dcfce7;
  color: #15803d;
}

.test-group-script-tag.pending {
  background: #f1f5f9;
  color: #94a3b8;
}

.test-group-script-label {
  color: #1e293b;
}

.test-group-script-cards {
  margin: 4px 0 0;
  color: #475569;
  line-height: 1.35;
}

.test-group-result-compare {
  margin: 2px 0 0;
  color: #059669;
  font-size: 10px;
}

.test-group-view-btn,
.test-group-stop-btn {
  height: 22px;
  padding: 0 8px;
  font-size: 11px;
  border-radius: 5px;
  border: 1px solid #e2e8f0;
  background: #fff;
  cursor: pointer;
  line-height: 1.4;
  white-space: nowrap;
}

.test-group-view-btn:hover {
  color: #2563eb;
  border-color: #93c5fd;
}

.test-group-stop-btn {
  color: #dc2626;
  border-color: #fecaca;
}

.test-group-stop-btn:hover:not(:disabled) {
  background: #fef2f2;
  border-color: #f87171;
}

.test-group-stop-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.test-group-runtime-summary {
  font-size: 12px;
  color: #64748b;
  margin-bottom: 12px;
  line-height: 1.5;
}

.test-group-runtime-ended {
  color: #dc2626;
}

.test-group-runtime-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.test-group-runtime-table th,
.test-group-runtime-table td {
  padding: 8px 10px;
  border-bottom: 1px solid #f1f5f9;
  text-align: left;
  vertical-align: top;
}

.test-group-runtime-table th {
  color: #64748b;
  font-weight: 600;
  background: #f8fafc;
}

.runtime-worker.connected {
  color: #16a34a;
}

.runtime-worker.connecting {
  color: #ca8a04;
}

.runtime-worker.disconnected,
.runtime-worker.error {
  color: #dc2626;
}

.runtime-pid {
  display: block;
  font-size: 10px;
  color: #94a3b8;
}

.runtime-phase.completed {
  color: #16a34a;
}

.runtime-phase.failed {
  color: #dc2626;
}

.runtime-error {
  margin-left: 4px;
  color: #dc2626;
  font-weight: 700;
  cursor: help;
}

.runtime-session-id {
  font-size: 10px;
  word-break: break-all;
}

.test-group-settings-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.test-group-settings-section-title {
  margin: 0 0 10px;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
}

.test-group-settings-hint {
  margin: 0 0 10px;
  font-size: 12px;
  color: #64748b;
}

.test-group-settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.test-group-settings-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.test-group-settings-field label {
  font-size: 12px;
  color: #64748b;
}

.test-group-settings-members {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.test-group-settings-member-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.test-group-settings-role {
  min-width: 72px;
  font-size: 12px;
  font-weight: 600;
  color: #4338ca;
}

.test-group-settings-device-select {
  flex: 1;
}

.test-group-status {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  font-weight: 600;
}

.test-group-status.forming {
  color: #b45309;
  background: #fef3c7;
}

.test-group-status.ready {
  color: #047857;
  background: #d1fae5;
}

.test-group-status.running {
  color: #1d4ed8;
  background: #dbeafe;
}

.test-group-row-meta {
  font-size: 11px;
  color: #64748b;
  margin-top: 4px;
}

.test-group-mini-members {
  margin: 6px 0 0;
  padding: 0;
  list-style: none;
  font-size: 11px;
  color: #475569;
}

.test-group-mini-members li {
  padding: 2px 0;
}

.test-group-mini-members li.is-editable {
  cursor: pointer;
  border-radius: 4px;
  padding: 2px 4px;
  margin: 0 -4px;
}

.test-group-mini-members li.is-editable:hover {
  background: #eef2ff;
  color: #4338ca;
}

.test-group-settings-section--focus {
  padding: 12px;
  margin: -4px -4px 0;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}

.test-group-mini-members code {
  display: inline-block;
  min-width: 18px;
  text-align: center;
  background: #f1f5f9;
  border-radius: 4px;
  margin-right: 4px;
  font-size: 10px;
}

.resource-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 12px;
  font-size: 12px;
  font-weight: 600;
  color: #334155;
  border-bottom: 1px solid #f1f5f9;
  background: #fafbfc;
  flex-shrink: 0;
}

.resource-count-badge {
  margin-left: auto;
  font-size: 11px;
  font-weight: 600;
  color: #4f46e5;
  background: #eef2ff;
  padding: 2px 8px;
  border-radius: 10px;
}

.resource-card--rules-docs {
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.resource-head-upload {
  margin-left: auto;
}

.resource-head-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 4px;
}

.resource-head-actions .resource-action-btn {
  margin-left: 0;
}

.resource-rules-docs-tabs {
  display: flex;
  flex-direction: column;
  min-height: 0;
  flex: 1;
  overflow: hidden;
}

.resource-rules-docs-tabs :deep(.el-tabs__header) {
  margin: 0;
  padding: 0 8px;
  border-bottom: 1px solid #f1f5f9;
  background: #fafbfc;
}

.resource-rules-docs-tabs :deep(.el-tabs__nav-wrap::after) {
  display: none;
}

.resource-rules-docs-tabs :deep(.el-tabs__item) {
  height: 36px;
  padding: 0 10px;
  font-size: 12px;
  font-weight: 500;
  color: #64748b;
}

.resource-rules-docs-tabs :deep(.el-tabs__item.is-active) {
  color: #4f46e5;
  font-weight: 600;
}

.resource-rules-docs-tabs :deep(.el-tabs__active-bar) {
  background-color: #6366f1;
  height: 2px;
}

.resource-rules-docs-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.resource-rules-docs-tabs :deep(.el-tab-pane) {
  height: 100%;
}

.resource-tab-label {
  vertical-align: middle;
}

.resource-tab-count {
  display: inline-block;
  margin-left: 4px;
  padding: 0 5px;
  font-size: 10px;
  font-weight: 600;
  line-height: 1.5;
  color: #4f46e5;
  background: #eef2ff;
  border-radius: 8px;
  vertical-align: middle;
}

.resource-tab-body {
  padding: 8px;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.resource-card--cases {
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.tc-batch-toolbar {
  display: flex;
  gap: 6px;
  padding: 6px 8px 0;
  border-bottom: 1px solid #f1f5f9;
  flex-shrink: 0;
}

.tc-batch-btn {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 6px 8px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fff;
  font-size: 11px;
  font-weight: 500;
  color: #475569;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}

.tc-batch-btn:hover:not(:disabled) {
  background: #eef2ff;
  border-color: #c7d2fe;
  color: #4f46e5;
}

.tc-batch-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.tc-batch-btn--danger:hover:not(:disabled) {
  background: #fef2f2;
  border-color: #fecaca;
  color: #dc2626;
}

.report-dialog-body {
  min-height: 200px;
}

.report-summary-cards {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
  margin-bottom: 12px;
}

.report-stat-card {
  padding: 12px;
  border-radius: 10px;
  background: linear-gradient(135deg, #eef2ff, #faf5ff);
  border: 1px solid #e0e7ff;
  text-align: center;
}

.report-stat-num {
  display: block;
  font-size: 22px;
  font-weight: 700;
  color: #4f46e5;
}

.report-stat-label {
  font-size: 11px;
  color: #64748b;
}

.report-meta {
  margin: 0 0 12px;
  font-size: 12px;
  color: #94a3b8;
}

.report-table-wrap {
  max-height: 45vh;
  overflow: auto;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}

.report-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.report-table th,
.report-table td {
  padding: 8px 10px;
  border-bottom: 1px solid #f1f5f9;
  text-align: left;
}

.report-table th {
  background: #f8fafc;
  font-weight: 600;
  color: #64748b;
  position: sticky;
  top: 0;
}

.report-cell-title {
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.report-cell-sub {
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #94a3b8;
}

@media (max-width: 640px) {
  .report-summary-cards {
    grid-template-columns: repeat(2, 1fr);
  }
}

.resource-body--cases {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.test-case-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  border-left: 3px solid transparent;
  transition: background 0.15s, border-color 0.15s;
}

.test-case-row:hover {
  background: #f8fafc;
}

.test-case-row--has-scenarios,
.test-case-row--ready {
  background: #f5f3ff;
  border-left-color: #a78bfa;
}

.test-case-row--pass {
  background: #f0fdf4;
  border-left-color: #22c55e;
}

.test-case-row--fail {
  background: #fef2f2;
  border-left-color: #ef4444;
}

.test-case-row--running {
  background: #eff6ff;
  border-left-color: #3b82f6;
}

.test-case-row--selected {
  background: #eef2ff !important;
  border-left-color: #6366f1 !important;
  outline: 1px solid #c7d2fe;
}

.test-case-icon {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: linear-gradient(135deg, #eef2ff, #ede9fe);
  color: #6366f1;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  font-size: 14px;
}

.test-case-icon--saved {
  background: linear-gradient(135deg, #ede9fe, #ddd6fe);
  color: #7c3aed;
}

.test-case-scenario-badge {
  display: inline-block;
  margin-left: 4px;
  padding: 0 5px;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 600;
  color: #5b21b6;
  background: #ede9fe;
  line-height: 1.5;
  vertical-align: middle;
}

.test-case-status.ready {
  color: #7c3aed;
}

.test-case-text {
  flex: 1;
  min-width: 0;
}

.test-case-title {
  display: block;
  font-size: 12px;
  font-weight: 500;
  color: #334155;
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.test-case-meta {
  display: block;
  font-size: 10px;
  color: #94a3b8;
  margin-top: 2px;
}

.test-case-status {
  font-weight: 500;
}

.test-case-status.pending {
  color: #64748b;
}

.test-case-status.pass {
  color: #16a34a;
}

.test-case-status.fail {
  color: #dc2626;
}

.test-case-status.running {
  color: #6366f1;
}

.resource-body {
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-height: 0;
}

.rule-chip {
  padding: 8px 12px;
  background: #f5f3ff;
  border: 1px solid #ede9fe;
  border-radius: 8px;
  font-size: 12px;
  color: #5b21b6;
  line-height: 1.5;
}

.rule-chip.clickable {
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: space-between;
  transition: background 0.15s, border-color 0.15s;
}

.rule-chip.clickable:hover {
  background: #ede9fe;
  border-color: #c4b5fd;
}

.rule-chip-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rule-chip-arrow {
  color: #a78bfa;
  font-size: 14px;
  margin-left: 8px;
  flex-shrink: 0;
}

.doc-row {
  display: flex;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  transition: background 0.15s;
}

.doc-row:hover {
  background: #f8fafc;
}

.doc-icon-wrap {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: #eef2ff;
  color: #6366f1;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.doc-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.doc-title {
  font-size: 12px;
  font-weight: 500;
  color: #334155;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-meta {
  font-size: 10px;
  color: #94a3b8;
}

.resource-empty {
  text-align: center;
  font-size: 12px;
  color: #94a3b8;
  padding: 16px 8px;
  margin: 0;
}

/* 牌型列表 — 单元格内两列 */
.card-type-list {
  list-style: none;
  margin: 0;
  padding: 6px;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  align-content: start;
}

.card-type-list-item {
  margin: 0;
  padding: 0;
  min-width: 0;
}

.card-type-list-main {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  width: 100%;
  height: 100%;
  padding: 8px;
  border: 1px solid #f1f5f9;
  background: #fafbfc;
  border-radius: 8px;
  cursor: pointer;
  text-align: left;
  transition: background 0.15s, border-color 0.15s;
  gap: 4px;
  box-sizing: border-box;
}

.card-type-list-main:hover {
  background: #f1f5f9;
  border-color: #e2e8f0;
}

.card-type-list-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  width: 100%;
}

.card-type-played-badge {
  font-size: 10px;
  color: #16a34a;
  background: #dcfce7;
  padding: 1px 6px;
  border-radius: 4px;
}

.card-type-played-cell {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
}

.card-type-play-count {
  font-size: 11px;
  font-weight: 600;
  color: #15803d;
  line-height: 1;
}

.card-type-detail-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: 70vh;
  min-height: 360px;
}

.card-type-detail-table-wrap {
  flex: 1;
  min-height: 240px;
  overflow: hidden;
}

.card-type-detail-toolbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  flex-shrink: 0;
}

.card-type-detail-filters {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.card-type-detail-total {
  font-size: 13px;
  color: #64748b;
}

.card-type-detail-pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: 4px;
}

.card-type-left {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  width: 100%;
  min-width: 0;
}

.card-type-name {
  font-size: 12px;
  font-weight: 600;
  color: #334155;
  line-height: 1.2;
}

.card-type-code {
  font-size: 10px;
  background: #f1f5f9;
  color: #6366f1;
  padding: 1px 5px;
  border-radius: 3px;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.card-type-count {
  font-size: 10px;
  color: #94a3b8;
}

/* 规则详情 */
.rule-detail-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.rule-meta-bar {
  display: flex;
  gap: 12px;
  font-size: 12px;
  color: #94a3b8;
}

.rule-version {
  background: #f1f5f9;
  padding: 2px 8px;
  border-radius: 4px;
}

.rule-markdown {
  font-size: 14px;
  line-height: 1.8;
  color: #1e293b;
  max-height: 60vh;
  overflow-y: auto;
  padding: 16px;
  background: #fafbff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}

.rule-markdown :deep(h1),
.rule-markdown :deep(h2),
.rule-markdown :deep(h3) {
  margin: 16px 0 8px;
  color: #1e1b4b;
}

.rule-markdown :deep(h2) {
  font-size: 18px;
  padding-bottom: 6px;
  border-bottom: 1px solid #e2e8f0;
}

.rule-markdown :deep(h3) {
  font-size: 15px;
}

.rule-markdown :deep(p) {
  margin: 6px 0;
}

.rule-markdown :deep(code) {
  background: #f1f5f9;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 13px;
  color: #6366f1;
}

.rule-markdown :deep(pre) {
  background: #1e293b;
  color: #e2e8f0;
  padding: 12px 16px;
  border-radius: 8px;
  overflow-x: auto;
  font-size: 13px;
}

.rule-markdown :deep(table) {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  margin: 8px 0;
}

.rule-markdown :deep(th),
.rule-markdown :deep(td) {
  border: 1px solid #e2e8f0;
  padding: 6px 10px;
  text-align: left;
}

.rule-markdown :deep(th) {
  background: #f1f5f9;
  font-weight: 600;
}

.rule-markdown :deep(ul),
.rule-markdown :deep(ol) {
  padding-left: 20px;
  margin: 6px 0;
}

.rule-markdown :deep(li) {
  margin: 3px 0;
}

.resource-action-btn {
  margin-left: auto;
  width: 28px;
  height: 28px;
  border: none;
  border-radius: 6px;
  background: #eef2ff;
  color: #6366f1;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background 0.15s;
}

.resource-action-btn:hover:not(:disabled) {
  background: #ddd6fe;
}

.resource-action-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.doc-delete-btn {
  margin-left: auto;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: #cbd5e1;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  transition: background 0.15s, color 0.15s;
}

.doc-delete-btn:hover {
  background: #fef2f2;
  color: #ef4444;
}

/* ===== 上传对话框 ===== */
.upload-dialog-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.upload-dropzone {
  border: 2px dashed #c7d2fe;
  border-radius: 14px;
  padding: 32px 20px;
  text-align: center;
  cursor: pointer;
  background: #fafbff;
  transition: border-color 0.2s, background 0.2s;
}

.upload-dropzone:hover {
  border-color: #818cf8;
  background: #f0f2ff;
}

.dropzone-icon {
  font-size: 40px;
  color: #a5b4fc;
  margin-bottom: 8px;
}

.dropzone-hint {
  font-size: 14px;
  color: #475569;
  margin: 0 0 4px;
}

.dropzone-tip {
  font-size: 11px;
  color: #94a3b8;
  margin: 0;
}

.dropzone-file {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  margin-bottom: 8px;
}

.dropzone-file-icon {
  color: #6366f1;
  font-size: 22px;
}

.dropzone-file-name {
  font-size: 14px;
  font-weight: 500;
  color: #1e293b;
}

.dropzone-file-size {
  font-size: 12px;
  color: #94a3b8;
}

.dropzone-reselect {
  border: none;
  background: transparent;
  color: #6366f1;
  font-size: 12px;
  cursor: pointer;
}

.dropzone-reselect:hover {
  text-decoration: underline;
}

.upload-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.upload-label {
  font-size: 13px;
  font-weight: 500;
  color: #475569;
}

.upload-tip-row {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 12px;
  color: #94a3b8;
  background: #f8fafc;
  padding: 10px 12px;
  border-radius: 8px;
}

.upload-tip-row .el-icon {
  color: #6366f1;
  margin-top: 1px;
  flex-shrink: 0;
}

/* ===== 生成测试用例 ===== */
.gen-case-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 10px 16px;
  border: 1.5px dashed #c7d2fe;
  border-radius: 12px;
  background: linear-gradient(135deg, #fafbff, #f0f2ff);
  color: #6366f1;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.35;
  cursor: pointer;
  transition: background 0.2s, border-color 0.2s, transform 0.15s;
}

.gen-case-btn:hover:not(:disabled) {
  background: linear-gradient(135deg, #eef2ff, #ddd6fe);
  border-color: #818cf8;
  transform: translateY(-1px);
}

.gen-case-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.gen-case-btn--scenario {
  border-style: solid;
  border-color: #ddd6fe;
  background: linear-gradient(135deg, #faf5ff, #f5f3ff);
  color: #7c3aed;
}

.gen-case-btn--scenario:hover:not(:disabled) {
  background: linear-gradient(135deg, #ede9fe, #ddd6fe);
  border-color: #a78bfa;
}

.test-case-row {
  cursor: pointer;
}

.scenario-case-pick-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}

.scenario-badge {
  background: linear-gradient(135deg, #7c3aed, #a855f7);
}

.scenario-case-preview {
  padding: 12px 14px;
  border-radius: 12px;
  background: #fff;
  border: 1px solid #e0e7ff;
}

.scenario-case-label {
  font-size: 11px;
  color: #94a3b8;
  display: block;
  margin-bottom: 4px;
}

.scenario-case-prompt,
.scenario-case-expected {
  margin: 6px 0 0;
  font-size: 12px;
  color: #64748b;
  line-height: 1.5;
}

.scenario-no-case {
  padding: 12px;
}

.scenario-output-wrap {
  border-radius: 14px;
  background: #fff;
  border: 1px solid #e2e8f0;
  overflow: visible;
}

.scenario-output-wrap--results {
  display: flex;
  flex-direction: column;
}

.scenario-json-pre {
  margin: 0;
  padding: 14px 16px;
  max-height: none;
  overflow: visible;
  font-size: 12px;
  line-height: 1.6;
  font-family: 'SF Mono', 'Menlo', 'Consolas', monospace;
  color: #334155;
  background: #fafbff;
  white-space: pre-wrap;
  word-break: break-word;
}

.scenario-split-panels {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  padding: 10px 12px 12px;
  border-top: 1px solid #f1f5f9;
}

@media (max-width: 720px) {
  .scenario-split-panels {
    grid-template-columns: 1fr;
  }
}

.scenario-panel {
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  overflow: hidden;
}

.scenario-panel-title {
  margin: 0;
  padding: 8px 12px;
  font-size: 12px;
  font-weight: 600;
  color: #4f46e5;
  background: #eef2ff;
  border-bottom: 1px solid #e0e7ff;
}

.scenario-panel-summary {
  margin: 0;
  padding: 6px 12px;
  font-size: 11px;
  color: #64748b;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}

.scenario-panel-pre {
  margin: 0;
  padding: 10px 12px;
  max-height: 20vh;
  overflow: auto;
  font-size: 11px;
  line-height: 1.5;
  font-family: 'SF Mono', 'Menlo', 'Consolas', monospace;
}

.scenario-welcome-sm {
  padding: 24px;
}

.scenario-picker-block {
  margin-bottom: 12px;
}

.scenario-picker-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.scenario-picker-limit {
  font-size: 11px;
  font-weight: 600;
  color: #7c3aed;
}

.scenario-transfer {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  gap: 12px;
  align-items: stretch;
}

.scenario-transfer-panel {
  min-width: 0;
  display: flex;
  flex-direction: column;
  border: 1px solid #cbd5e1;
  border-radius: 10px;
  background: #fff;
  overflow: hidden;
}

.scenario-transfer-panel--chosen {
  border-color: #c4b5fd;
  background: #faf5ff;
}

.scenario-transfer-panel-title {
  margin: 0;
  padding: 10px 12px;
  font-size: 12px;
  font-weight: 700;
  color: #334155;
  text-align: center;
  border-bottom: 1px solid #e2e8f0;
  background: #f8fafc;
}

.scenario-transfer-panel--chosen .scenario-transfer-panel-title {
  color: #5b21b6;
  background: #ede9fe;
  border-bottom-color: #ddd6fe;
}

.scenario-transfer-list {
  flex: 1;
  min-height: 140px;
  max-height: 200px;
  overflow-y: auto;
  padding: 8px 10px;
}

.scenario-transfer-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 4px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 12px;
  line-height: 1.45;
}

.scenario-transfer-row:hover {
  background: #f1f5f9;
}

.scenario-transfer-panel--chosen .scenario-transfer-row:hover {
  background: #f3e8ff;
}

.scenario-transfer-checkbox {
  margin-top: 2px;
  flex-shrink: 0;
  accent-color: #7c3aed;
}

.scenario-transfer-label {
  flex: 1;
  min-width: 0;
  word-break: break-all;
  color: #334155;
}

.scenario-transfer-empty {
  margin: 0;
  padding: 16px 8px;
  font-size: 11px;
  color: #94a3b8;
  text-align: center;
}

.scenario-transfer-actions {
  display: flex;
  gap: 6px;
  padding: 8px 10px;
  border-top: 1px solid #e2e8f0;
  background: #f8fafc;
}

.scenario-transfer-panel--chosen .scenario-transfer-actions {
  background: #f5f3ff;
  border-top-color: #ede9fe;
}

.scenario-transfer-action-btn {
  flex: 1;
  padding: 5px 8px;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #fff;
  font-size: 11px;
  color: #475569;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}

.scenario-transfer-action-btn:hover:not(:disabled) {
  border-color: #c7d2fe;
  color: #4f46e5;
  background: #eef2ff;
}

.scenario-transfer-action-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.scenario-transfer-mid {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 8px 4px;
  min-width: 88px;
}

.scenario-transfer-arrow {
  font-size: 14px;
  font-weight: 700;
  color: #a78bfa;
  letter-spacing: -2px;
  line-height: 1;
}

.scenario-transfer-arrow--back {
  color: #c4b5fd;
}

.scenario-transfer-main-btn {
  width: 100%;
  padding: 8px 10px;
  border: none;
  border-radius: 8px;
  background: linear-gradient(135deg, #6366f1, #7c3aed);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  transition: opacity 0.15s, transform 0.1s;
}

.scenario-transfer-main-btn:hover:not(:disabled) {
  transform: translateY(-1px);
  opacity: 0.95;
}

.scenario-transfer-main-btn--remove {
  background: #fff;
  color: #7c3aed;
  border: 1px solid #c4b5fd;
}

.scenario-transfer-main-btn--remove:hover:not(:disabled) {
  background: #f5f3ff;
}

.scenario-transfer-main-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
  transform: none;
}

@media (max-width: 720px) {
  .scenario-transfer {
    grid-template-columns: 1fr;
    grid-template-rows: auto auto auto;
  }

  .scenario-transfer-mid {
    flex-direction: row;
    flex-wrap: wrap;
    justify-content: center;
    min-width: 0;
  }
}

.scenario-batch-progress {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 16px 8px;
  font-size: 13px;
  color: #475569;
}

.scenario-batch-progress-num {
  margin-left: auto;
  font-weight: 600;
  color: #7c3aed;
}

.scenario-output-wrap--loading {
  padding-bottom: 14px;
}

.scenario-output-wrap--loading :deep(.el-progress) {
  padding: 0 16px 8px;
}

.scenario-batch-hint {
  margin: 0;
  padding: 0 16px 12px;
  font-size: 12px;
  color: #94a3b8;
}

.scenario-case-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 12px;
  border-bottom: 1px solid #f1f5f9;
}

.scenario-case-tab {
  max-width: 100%;
  padding: 5px 12px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  background: #fff;
  font-size: 12px;
  color: #475569;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.scenario-case-tab.active {
  border-color: #7c3aed;
  background: #f5f3ff;
  color: #5b21b6;
  font-weight: 600;
}

.scenario-case-pick-title {
  display: block;
  font-size: 13px;
  font-weight: 600;
  color: #1e293b;
  margin-bottom: 4px;
}

.scenario-case-pick-prompt {
  display: block;
  font-size: 11px;
  color: #64748b;
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.scenario-variant-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 12px;
  border-bottom: 1px solid #f1f5f9;
}

.scenario-variant-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  font-size: 12px;
  color: #64748b;
  cursor: pointer;
  transition: all 0.15s;
}

.scenario-variant-chip.active {
  border-color: #7c3aed;
  background: #f5f3ff;
  color: #5b21b6;
  font-weight: 600;
}

.scenario-variant-chip.ok .scenario-variant-chip-badge {
  color: #16a34a;
}

.scenario-variant-chip.streaming {
  border-color: #fcd34d;
  background: #fffbeb;
}

.scenario-variant-chip-badge.spin {
  animation: pulse 1s infinite;
}

.scenario-active-summary {
  margin: 0;
  padding: 10px 14px;
  font-size: 12px;
  color: #475569;
  background: #faf5ff;
  border-bottom: 1px solid #f3e8ff;
}

.scenario-result-tabs {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.scenario-result-tabs :deep(.el-tabs__header) {
  margin: 0 12px;
  flex-shrink: 0;
}

.scenario-result-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
  padding: 0 12px 12px;
  overflow: visible;
}

.scenario-result-tabs :deep(.el-tab-pane) {
  max-height: min(52vh, 560px);
  overflow-y: auto;
  padding-right: 4px;
}

.scenario-timeline-layout {
  display: grid;
  grid-template-columns: 1fr minmax(200px, 280px);
  gap: 12px;
  align-items: start;
}

@media (max-width: 800px) {
  .scenario-timeline-layout {
    grid-template-columns: 1fr;
  }
}

.scenario-timeline {
  list-style: none;
  margin: 12px 0 0;
  padding: 0 0 0 8px;
  border-left: 2px solid #e2e8f0;
}

.scenario-timeline-item {
  position: relative;
  padding: 0 0 16px 20px;
  cursor: pointer;
}

.scenario-timeline-item:last-child {
  padding-bottom: 4px;
}

.scenario-timeline-dot {
  position: absolute;
  left: -7px;
  top: 4px;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #94a3b8;
  border: 2px solid #fff;
  box-shadow: 0 0 0 1px #e2e8f0;
}

.scenario-timeline-item.robot .scenario-timeline-dot {
  background: #7c3aed;
}

.scenario-timeline-item.opponent .scenario-timeline-dot {
  background: #f59e0b;
}

.scenario-timeline-item.active .scenario-timeline-dot {
  box-shadow: 0 0 0 2px #7c3aed;
  transform: scale(1.15);
}

.scenario-timeline-body {
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px solid transparent;
  transition: background 0.15s, border-color 0.15s;
}

.scenario-timeline-item:hover .scenario-timeline-body,
.scenario-timeline-item.active .scenario-timeline-body {
  background: #f8fafc;
  border-color: #e2e8f0;
}

.scenario-timeline-item.active .scenario-timeline-body {
  background: #f5f3ff;
  border-color: #ddd6fe;
}

.scenario-timeline-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12px;
}

.scenario-timeline-step {
  font-weight: 600;
  color: #1e293b;
}

.scenario-timeline-tag {
  font-size: 10px;
  padding: 2px 6px;
  border-radius: 4px;
  background: #e2e8f0;
  color: #475569;
}

.scenario-timeline-tag.robot_script {
  background: #ede9fe;
  color: #5b21b6;
}

.scenario-timeline-action {
  color: #64748b;
}

.scenario-timeline-cards {
  margin: 6px 0 0;
  font-size: 12px;
  font-family: 'SF Mono', Menlo, Consolas, monospace;
  color: #334155;
  word-break: break-all;
}

.scenario-timeline-meta {
  margin: 4px 0 0;
  font-size: 11px;
  color: #94a3b8;
}

.scenario-step-detail {
  margin-top: 12px;
  padding: 12px;
  border-radius: 12px;
  background: #fff;
  border: 1px solid #e2e8f0;
  max-height: min(40vh, 360px);
  overflow-y: auto;
  position: sticky;
  top: 0;
}

.scenario-step-detail-title {
  margin: 0 0 10px;
  font-size: 13px;
  font-weight: 600;
  color: #1e293b;
}

.scenario-step-dl {
  margin: 0;
  font-size: 12px;
}

.scenario-step-dl dt {
  color: #94a3b8;
  font-weight: 500;
  margin-top: 8px;
}

.scenario-step-dl dt:first-child {
  margin-top: 0;
}

.scenario-step-dl dd {
  margin: 2px 0 0;
  color: #334155;
  line-height: 1.5;
}

.scenario-step-hint {
  margin: 12px 0 0;
  font-size: 12px;
  color: #94a3b8;
  align-self: center;
}

.scenario-split-panels--compact {
  margin-top: 8px;
}

.scenario-stream-preview {
  min-height: 80px;
}

.case-footer-secondary {
  background: #f1f5f9 !important;
  color: #475569 !important;
  border: 1px solid #e2e8f0 !important;
}

.inline-hint {
  margin: 0;
}

/* 测试用例详情弹窗 */
.test-case-detail-shell {
  min-height: 320px;
}

.test-case-detail-tabs :deep(.el-tabs__content) {
  padding-top: 8px;
}

.tab-count {
  margin-left: 4px;
  font-size: 11px;
  color: #6366f1;
  background: #eef2ff;
  padding: 0 6px;
  border-radius: 8px;
}

.tc-detail-block {
  margin-bottom: 16px;
  padding: 12px 14px;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}

.tc-detail-label {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  color: #64748b;
}

.tc-detail-text {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: #334155;
  white-space: pre-wrap;
  word-break: break-word;
}

.tc-detail-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.tc-tag {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 6px;
  background: #f1f5f9;
  color: #475569;
}

.tc-scenario-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tc-scenario-list :deep(.el-collapse) {
  border: none;
}

.tc-scenario-list :deep(.el-collapse-item) {
  margin-bottom: 8px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  overflow: hidden;
  background: #fff;
}

.tc-scenario-list :deep(.el-collapse-item__header) {
  padding: 0 12px;
  height: auto;
  min-height: 44px;
  border: none;
  background: #fafbff;
}

.tc-scenario-list :deep(.el-collapse-item__wrap) {
  border: none;
}

.tc-scenario-list :deep(.el-collapse-item__content) {
  padding: 12px 14px 14px;
}

.tc-scenario-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  gap: 8px;
  padding-right: 8px;
}

.tc-scenario-title {
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  text-align: left;
}

.tc-scenario-time {
  font-size: 11px;
  color: #94a3b8;
  flex-shrink: 0;
}

.tc-scenario-head-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.tc-scenario-delete-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
}

.tc-scenario-delete-btn:hover:not(:disabled) {
  color: #ef4444;
  background: #fef2f2;
}

.tc-scenario-delete-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.tc-scenario-summary {
  margin: 0 0 12px;
  font-size: 13px;
  color: #64748b;
  line-height: 1.5;
}

.tc-scenario-section {
  margin-top: 12px;
}

.tc-play-seq-summary {
  margin: 0 0 8px;
}

.tc-play-seq-timeline {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tc-play-seq-item {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  font-size: 12px;
}

.tc-play-seq-step {
  font-weight: 600;
  color: #4f46e5;
}

.tc-play-seq-who {
  color: #334155;
}

.tc-play-seq-cards {
  color: #0f766e;
  font-family: ui-monospace, monospace;
}

.tc-play-seq-purpose {
  color: #64748b;
  flex: 1 1 100%;
}

.tc-play-seq-empty {
  color: #94a3b8;
  font-style: italic;
}

.tc-section-title {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  color: #4f46e5;
}

.tc-json-details {
  margin-top: 10px;
}

.tc-json-details summary {
  font-size: 12px;
  color: #6366f1;
  cursor: pointer;
  margin-bottom: 8px;
}

.tc-exec-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.tc-exec-table th,
.tc-exec-table td {
  border: 1px solid #e2e8f0;
  padding: 8px 10px;
  text-align: left;
}

.tc-exec-table th {
  background: #f8fafc;
  color: #64748b;
  font-weight: 600;
}

.tc-exec-empty {
  text-align: center;
  color: #94a3b8;
  font-style: italic;
  padding: 20px 10px !important;
}

.tc-exec-placeholder {
  border-radius: 10px;
  border: 1px dashed #cbd5e1;
  background: #f8fafc;
  overflow: hidden;
}

/* ===== 测试用例生成弹窗（对齐测试大厅 / 聊天室） ===== */
:deep(.case-gen-dialog) {
  border-radius: 20px;
  overflow: hidden;
  background: linear-gradient(165deg, #f0f2ff 0%, #fafbff 45%, #fff 100%);
  box-shadow: 0 24px 64px rgba(99, 102, 241, 0.18);
}

:deep(.case-gen-dialog .el-dialog__header) {
  padding: 0;
  margin: 0;
  border-bottom: 1px solid rgba(99, 102, 241, 0.1);
  background: rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(12px);
}

:deep(.case-gen-dialog .el-dialog__headerbtn) {
  top: 18px;
  right: 18px;
  width: 32px;
  height: 32px;
}

:deep(.case-gen-dialog .el-dialog__body) {
  padding: 16px 20px 8px;
}

:deep(.scenario-gen-dialog.el-dialog) {
  max-height: 92vh;
  margin-top: 4vh !important;
  margin-bottom: 4vh !important;
  display: flex !important;
  flex-direction: column !important;
}

:deep(.scenario-gen-dialog .el-dialog__body) {
  flex: 1 1 auto;
  min-height: 0;
  max-height: calc(92vh - 128px);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  padding: 12px 20px 8px;
}

.scenario-dialog-shell {
  flex: 1;
  min-height: 0;
  max-height: none;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.scenario-dialog-top {
  flex-shrink: 0;
}

.scenario-dialog-scroll {
  flex: 1;
  min-height: 200px;
  overflow-y: auto;
  overflow-x: hidden;
  -webkit-overflow-scrolling: touch;
  padding-right: 2px;
}

.scenario-dialog-scroll::-webkit-scrollbar {
  width: 6px;
}

.scenario-dialog-scroll::-webkit-scrollbar-thumb {
  background: #c7d2fe;
  border-radius: 3px;
}

.scenario-results-topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  padding: 8px 12px;
  border-radius: 10px;
  background: #f5f3ff;
  border: 1px solid #ddd6fe;
  font-size: 12px;
}

.scenario-results-topbar-label {
  font-weight: 600;
  color: #5b21b6;
}

.scenario-results-topbar-hint {
  color: #94a3b8;
}

:deep(.case-gen-dialog .el-dialog__footer) {
  padding: 12px 20px 18px;
  border-top: 1px solid rgba(99, 102, 241, 0.08);
  background: rgba(255, 255, 255, 0.75);
}

.case-dialog-header {
  padding: 16px 52px 16px 20px;
}

.case-dialog-header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.case-dialog-badge {
  width: 44px;
  height: 44px;
  font-size: 12px;
  flex-shrink: 0;
}

.case-dialog-title {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
  color: #1e1b4b;
}

.case-dialog-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: #94a3b8;
}

.case-dialog-shell {
  display: flex;
  flex-direction: column;
  gap: 14px;
  max-height: min(68vh, 640px);
  overflow-y: auto;
}

.case-dialog-shell:not(.scenario-dialog-shell) {
  max-height: min(68vh, 640px);
  overflow-y: auto;
}

/* 功能说明 */
.case-intro {
  padding: 14px 16px;
  border-radius: 12px;
  background: linear-gradient(135deg, #eef2ff 0%, #faf5ff 100%);
  border: 1px solid #e0e7ff;
}

.case-intro-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.75;
  color: #475569;
}

.case-intro-text strong {
  color: #4f46e5;
  font-weight: 600;
}

/* 测试要求输入 */
.case-composer {
  flex-shrink: 0;
}

.case-input-label {
  display: block;
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 500;
  color: #334155;
}

.case-composer-inner {
  padding: 10px 12px;
  border: 1.5px solid #c7d2fe;
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 2px 12px rgba(99, 102, 241, 0.06);
  transition: border-color 0.2s, box-shadow 0.2s;
}

.case-composer-inner:focus-within {
  border-color: #818cf8;
  box-shadow: 0 4px 20px rgba(99, 102, 241, 0.12);
}

.case-composer-input :deep(.el-textarea__inner) {
  border: none;
  box-shadow: none !important;
  padding: 2px 0;
  font-size: 14px;
  line-height: 1.65;
  color: #1e293b;
  background: transparent;
}

/* 三路进度卡片 — 同 think-block 风格 */
.case-stream-cards {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
}

.case-stream-card {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  padding: 10px 12px;
  border-radius: 12px;
  background: #fff;
  border: 1px solid #e2e8f0;
  transition: border-color 0.2s, box-shadow 0.2s;
}

.case-stream-card.active {
  border-color: #c7d2fe;
  box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.08);
}

.case-stream-card.done {
  border-color: #bbf7d0;
  background: linear-gradient(135deg, #fff, #f0fdf4);
}

.case-stream-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #cbd5e1;
  flex-shrink: 0;
}

.case-stream-card.active .case-stream-dot {
  background: #6366f1;
  animation: dotPulse 1.2s ease-in-out infinite;
}

.case-stream-card.done .case-stream-dot {
  background: #22c55e;
}

.case-stream-label {
  font-size: 13px;
  font-weight: 600;
  color: #334155;
}

.case-stream-status {
  margin-left: auto;
  font-size: 11px;
  color: #94a3b8;
}

.case-stream-status.done {
  color: #15803d;
  font-weight: 500;
}

/* 导入条 */
.case-import-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  background: linear-gradient(135deg, #eef2ff, #f5f3ff);
  border: 1px solid #c7d2fe;
  border-radius: 12px;
}

.case-import-count {
  font-size: 12px;
  color: #64748b;
  margin-left: auto;
}

.case-import-count strong {
  color: #4f46e5;
}

.case-import-btn {
  padding: 7px 16px;
  border: none;
  border-radius: 10px;
  background: linear-gradient(135deg, #6366f1, #7c3aed);
  color: #fff;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  box-shadow: 0 2px 10px rgba(99, 102, 241, 0.35);
  transition: opacity 0.15s, transform 0.15s;
}

.case-import-btn:hover:not(:disabled) {
  transform: translateY(-1px);
}

.case-import-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  transform: none;
}

.csv-table tr.selected td {
  background: #eef2ff !important;
}

/* Tabs — 胶囊风格 */
.case-tabs {
  margin: 0;
}

.case-tabs :deep(.el-tabs__header) {
  margin: 0 0 10px;
  border: none;
}

.case-tabs :deep(.el-tabs__nav-wrap::after) {
  display: none;
}

.case-tabs :deep(.el-tabs__nav) {
  gap: 6px;
  border: none;
}

.case-tabs :deep(.el-tabs__item) {
  height: 34px;
  padding: 0 16px !important;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 500;
  color: #64748b;
  border: 1px solid transparent;
  transition: all 0.15s;
}

.case-tabs :deep(.el-tabs__item:hover) {
  color: #6366f1;
  background: #f8fafc;
}

.case-tabs :deep(.el-tabs__item.is-active) {
  color: #4f46e5;
  background: #fff;
  border-color: #c7d2fe;
  box-shadow: 0 2px 8px rgba(99, 102, 241, 0.12);
}

.case-tabs :deep(.el-tabs__active-bar) {
  display: none;
}

.case-tab-content {
  display: flex;
  flex-direction: column;
  min-height: 200px;
}

.case-result-card {
  border-radius: 14px;
  background: #fff;
  border: 1px solid #e2e8f0;
  overflow: hidden;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
}

.case-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  background: rgba(248, 250, 252, 0.9);
  border-bottom: 1px solid #f1f5f9;
}

.case-stat {
  font-size: 12px;
  color: #94a3b8;
}

.case-stat-num {
  font-size: 15px;
  font-weight: 600;
  color: #4f46e5;
}

.case-toolbar-btn {
  border: none;
  background: transparent;
  font-size: 12px;
  color: #6366f1;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 6px;
  transition: background 0.15s;
}

.case-toolbar-btn:hover {
  background: #eef2ff;
}

.case-stream-panel {
  padding: 14px 16px;
}

.case-stream-hint {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 10px;
  font-size: 13px;
  font-weight: 500;
  color: #6366f1;
}

.case-markdown {
  padding: 14px 16px;
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: #475569;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: 'SF Mono', 'Menlo', 'Consolas', monospace;
  background: #fafbff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  max-height: 28vh;
  overflow-y: auto;
}

.case-welcome {
  text-align: center;
  padding: 48px 24px;
  border-radius: 14px;
  background: #fff;
  border: 1px dashed #c7d2fe;
}

.case-welcome-icon {
  width: 56px;
  height: 56px;
  margin: 0 auto 16px;
  border-radius: 16px;
  background: linear-gradient(135deg, #eef2ff, #ede9fe);
  color: #6366f1;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 28px;
}

.case-welcome-title {
  margin: 0 0 8px;
  font-size: 15px;
  font-weight: 600;
  color: #334155;
}

.case-welcome-desc {
  margin: 0;
  font-size: 13px;
  color: #94a3b8;
  line-height: 1.6;
}

.case-dialog-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
}

.case-dialog-footer-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.case-footer-ghost {
  padding: 9px 20px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  color: #64748b;
  font-size: 14px;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s;
}

.case-footer-ghost:hover {
  border-color: #c7d2fe;
  color: #4f46e5;
}

.case-footer-primary {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 9px 22px;
  border: none;
  border-radius: 10px;
  background: linear-gradient(135deg, #6366f1, #7c3aed);
  color: #fff;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  box-shadow: 0 4px 14px rgba(99, 102, 241, 0.35);
  transition: transform 0.15s, opacity 0.15s;
}

.case-footer-primary:hover:not(:disabled) {
  transform: translateY(-1px);
}

.case-footer-primary:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  transform: none;
  box-shadow: none;
}

.case-footer-stop {
  padding: 9px 22px;
  border: none;
  border-radius: 10px;
  background: #ef4444;
  color: #fff;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  box-shadow: 0 2px 10px rgba(239, 68, 68, 0.35);
}

.case-table-wrap {
  max-height: 42vh;
  overflow: auto;
}

.csv-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.csv-table th,
.csv-table td {
  border-bottom: 1px solid #f1f5f9;
  padding: 8px 10px;
  text-align: left;
  white-space: nowrap;
}

.csv-table th {
  background: #fafbff;
  font-weight: 600;
  color: #4338ca;
  position: sticky;
  top: 0;
  z-index: 1;
  border-bottom: 1px solid #e2e8f0;
}

.csv-table tbody tr:hover td {
  background: #f8fafc;
}

.csv-table td code {
  background: #f1f5f9;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 11px;
  color: #6366f1;
}

.cell-scenario {
  max-width: 180px;
  white-space: normal !important;
  word-break: break-word;
}

.direction-tag {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 10px;
  font-size: 11px;
  font-weight: 500;
}

.direction-tag.正向 {
  background: #dcfce7;
  color: #15803d;
}

.direction-tag.逆向 {
  background: #fee2e2;
  color: #dc2626;
}

.direction-tag.边界 {
  background: #fef3c7;
  color: #d97706;
}
</style>
