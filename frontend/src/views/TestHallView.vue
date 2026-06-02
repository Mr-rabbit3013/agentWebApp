<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  Upload, Document, Refresh, Promotion, Close,
  Collection, ArrowDown, ArrowUp, InfoFilled,
} from '@element-plus/icons-vue'
import { fetchAppIdRules, type AppIdRule } from '@/api/appIds'
import { fetchDocuments, uploadDocumentFile, deleteDocument, type Document as AppDocument } from '@/api/documents'
import { fetchSessions, fetchRecords, streamChat, streamGenerateCases, type ChatRecord } from '@/api/chat'

const apps = ref<AppIdRule[]>([])
const selectedAppId = ref('')
const selectedApp = ref<AppIdRule | null>(null)
const appDocuments = ref<AppDocument[]>([])
const docsLoading = ref(false)

async function loadAppResources() {
  if (!selectedAppId.value) { appDocuments.value = []; return }
  docsLoading.value = true
  try {
    const { data } = await fetchDocuments(selectedAppId.value)
    appDocuments.value = data.documents || []
  } catch { appDocuments.value = [] }
  finally { docsLoading.value = false }
}

async function loadApps() {
  try {
    const { data } = await fetchAppIdRules()
    apps.value = data
    if (data.length > 0 && !selectedAppId.value) selectedAppId.value = data[0].id
    selectedApp.value = apps.value.find((a) => a.id === selectedAppId.value) || null
    if (selectedApp.value) { await loadAppResources(); await loadChatSession() }
  } catch { ElMessage.warning('加载应用列表失败') }
}

onMounted(() => loadApps())

watch(selectedAppId, async (id) => {
  if (!id) return
  try { const { data } = await fetchAppIdRules(); apps.value = data } catch {}
  selectedApp.value = apps.value.find((a) => a.id === id) || null
  await loadAppResources()
  await loadChatSession()
})

type StreamPhase = 'idle' | 'thinking' | 'answer' | 'done'

interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  time: string
  phase?: StreamPhase
  thinking?: string
  thinkCollapsed?: boolean
  hasFile?: boolean
  fileName?: string
  fileContent?: string
  fileCollapsed?: boolean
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
const caseThinking = ref('')
const caseContent = ref('')
const caseThinkCollapsed = ref(false)
const caseAbort = ref<AbortController | null>(null)

function openCaseDialog() {
  caseGenerating.value = false
  caseThinking.value = ''
  caseContent.value = ''
  caseThinkCollapsed.value = false
  caseDialogVisible.value = true
  startGenerateCases()
}

function startGenerateCases() {
  if (!selectedAppId.value) return
  caseGenerating.value = true
  caseThinking.value = ''
  caseContent.value = ''
  caseThinkCollapsed.value = false

  const abortCtrl = streamGenerateCases(
    { app_id: selectedAppId.value, content: '生成斗地主出牌测试用例' },
    (token) => {
      caseThinking.value += token
    },
    (token) => {
      caseContent.value += token
      caseThinkCollapsed.value = true
    },
    () => {
      caseGenerating.value = false
      caseThinkCollapsed.value = true
      caseAbort.value = null
    },
    (err) => {
      caseGenerating.value = false
      caseThinkCollapsed.value = true
      caseAbort.value = null
      ElMessage.error(err)
    },
  )
  caseAbort.value = abortCtrl
}

function stopCaseGenerate() {
  caseAbort.value?.abort()
  caseGenerating.value = false
  caseAbort.value = null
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
</script>

<template>
  <div class="test-hall">
    <!-- 主聊天区 -->
    <div class="chat-main">
      <!-- 顶栏 -->
      <header class="chat-topbar">
        <div class="topbar-left">
          <div class="brand-badge">CT</div>
          <div class="topbar-info">
            <h1 class="topbar-title">测试聊天室</h1>
            <p v-if="selectedApp" class="topbar-sub">{{ selectedApp.name }} · {{ selectedApp.app_id }}</p>
            <p v-else class="topbar-sub">请选择应用后开始测试</p>
          </div>
        </div>
        <div class="topbar-actions">
          <el-select v-model="selectedAppId" placeholder="选择应用" class="app-select" size="default">
            <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
          </el-select>
          <el-button :icon="Refresh" circle @click="resetChat" title="重置会话" />
        </div>
      </header>

      <!-- 消息区 -->
      <div ref="chatContainer" class="chat-scroll">
        <div class="chat-inner">
          <div v-for="msg in messages" :key="msg.id" :class="['msg-row', msg.role]">
            <!-- AI -->
            <template v-if="msg.role === 'assistant'">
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
            <template v-else>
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
      <section class="resource-card">
        <header class="resource-head">
          <el-icon><Collection /></el-icon>
          <span>测试规则</span>
        </header>
        <div class="resource-body">
          <template v-if="selectedApp?.test_rules?.length">
            <div v-for="(rule, i) in selectedApp.test_rules" :key="i" class="rule-chip">
              {{ rule }}
            </div>
          </template>
          <p v-else class="resource-empty">未绑定测试规则</p>
        </div>
      </section>

      <section class="resource-card">
        <header class="resource-head">
          <el-icon><Document /></el-icon>
          <span>测试合集</span>
          <button type="button" class="resource-action-btn" title="上传文档" :disabled="!selectedAppId" @click="openUploadDialog">
            <el-icon><Upload /></el-icon>
          </button>
        </header>
        <div v-loading="docsLoading" class="resource-body">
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
          <p v-else-if="!docsLoading" class="resource-empty">暂无测试合集文档</p>
        </div>
      </section>

      <button type="button" class="gen-case-btn" :disabled="!selectedAppId || caseGenerating" @click="openCaseDialog">
        <el-icon><Promotion /></el-icon>
        <span>AI 生成测试用例</span>
      </button>
    </aside>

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
    <el-dialog v-model="caseDialogVisible" title="生成测试用例" width="900px" :close-on-click-modal="false" destroy-on-close @closed="stopCaseGenerate">
      <div class="case-dialog-body">
        <!-- 深度思考区 -->
        <div v-if="caseThinking || caseGenerating" :class="['think-block', 'case-think', { active: caseGenerating && !caseContent, done: !!caseContent }]">
          <button type="button" class="think-toggle" @click="caseThinkCollapsed = !caseThinkCollapsed">
            <span class="think-dot" :class="{ pulse: caseGenerating && !caseContent }" />
            <span class="think-title">
              {{ caseGenerating && !caseContent ? '正在分析牌型数据…' : '推理过程' }}
            </span>
            <span v-if="caseGenerating && !caseContent" class="think-dots"><i /><i /><i /></span>
            <el-icon class="think-chevron">
              <ArrowUp v-if="!caseThinkCollapsed" />
              <ArrowDown v-else />
            </el-icon>
          </button>
          <div v-show="!caseThinkCollapsed" class="think-content case-think-content">
            <span class="typewriter">{{ caseThinking }}</span>
            <span v-if="caseGenerating && !caseContent" class="caret" />
          </div>
        </div>

        <!-- 生成的表格 -->
        <div v-if="caseContent" class="case-output">
          <div class="case-toolbar">
            <span class="case-stat">已生成 {{ caseContent.length }} 字符</span>
            <el-button v-if="caseContent" size="small" text @click="navigator.clipboard?.writeText(caseContent)">复制</el-button>
          </div>
          <pre class="case-markdown">{{ caseContent }}<span v-if="caseGenerating" class="caret" /></pre>
        </div>

        <!-- 空状态 -->
        <div v-if="!caseGenerating && !caseContent && !caseThinking" class="case-empty">
          <p>点击"AI 生成测试用例"按钮开始</p>
        </div>
      </div>
      <template #footer>
        <el-button v-if="caseGenerating" type="danger" @click="stopCaseGenerate">停止生成</el-button>
        <el-button v-else @click="caseDialogVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.test-hall {
  display: grid;
  grid-template-columns: 1fr 300px;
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
  padding: 14px 24px;
  background: rgba(255, 255, 255, 0.85);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid rgba(99, 102, 241, 0.08);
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

.app-select {
  width: 180px;
}

.app-select :deep(.el-input__wrapper) {
  border-radius: 10px;
  box-shadow: 0 0 0 1px #e2e8f0 inset;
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

/* ===== 右侧面板 ===== */
.resource-panel {
  overflow-y: auto;
  padding: 20px 16px;
  background: rgba(255, 255, 255, 0.6);
  backdrop-filter: blur(8px);
  border-left: 1px solid rgba(99, 102, 241, 0.08);
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.resource-card {
  background: #fff;
  border-radius: 14px;
  border: 1px solid #e2e8f0;
  overflow: hidden;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
}

.resource-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 14px;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  border-bottom: 1px solid #f1f5f9;
  background: #fafbfc;
}

.resource-body {
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 48px;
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
  gap: 8px;
  width: 100%;
  padding: 12px 0;
  border: 1.5px dashed #c7d2fe;
  border-radius: 12px;
  background: linear-gradient(135deg, #fafbff, #f0f2ff);
  color: #6366f1;
  font-size: 13px;
  font-weight: 500;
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

.case-dialog-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-height: 60vh;
  overflow-y: auto;
}

.case-think {
  margin: 0;
}

.case-think-content {
  max-height: 180px;
  overflow-y: auto;
}

.case-output {
  background: #fafbff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  overflow: hidden;
}

.case-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 14px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}

.case-stat {
  font-size: 12px;
  color: #94a3b8;
}

.case-markdown {
  padding: 16px;
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: #334155;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: 'SF Mono', 'Menlo', 'Consolas', monospace;
  background: #fff;
  max-height: 50vh;
  overflow-y: auto;
}

.case-empty {
  text-align: center;
  padding: 40px;
  color: #94a3b8;
}

/* 表格样式 */
.case-markdown :deep(table) {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.case-markdown :deep(th),
.case-markdown :deep(td) {
  border: 1px solid #e2e8f0;
  padding: 6px 8px;
  text-align: left;
}

.case-markdown :deep(th) {
  background: #f1f5f9;
  font-weight: 600;
  color: #475569;
}

.case-markdown :deep(tr:hover) {
  background: #f8fafc;
}
</style>
