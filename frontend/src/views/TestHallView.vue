<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Select, Upload, Download, Document, Refresh } from '@element-plus/icons-vue'
import { fetchAppIdRules, type AppIdRule } from '@/api/appIds'
import { fetchDocuments, type Document as AppDocument } from '@/api/documents'
import { fetchSessions, fetchRecords, streamChat, type ChatRecord } from '@/api/chat'

// ===== 应用选择 =====
const apps = ref<AppIdRule[]>([])
const selectedAppId = ref('')
const selectedApp = ref<AppIdRule | null>(null)

// ===== 规则 & 测试合集 =====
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

// ===== 聊天消息 =====
interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  time: string
  streaming?: boolean
  thinking?: string
  thinkingDone?: boolean
  thinkCollapsed?: boolean
  hasFile?: boolean
  fileName?: string
  fileContent?: string
  collapsed?: boolean
}

const messages = ref<ChatMessage[]>([])
const inputText = ref('')
const sending = ref(false)
const chatContainer = ref<HTMLElement>()
const sessionId = ref<string | null>(null)
const streamAbort = ref<AbortController | null>(null)

let _msgId = 0
function nextMsgId() { return `msg_${++_msgId}` }

const WELCOME_MESSAGE = '你好，我是畅唐游戏测试助手，有什么可以帮助你的？'

function scrollToBottom() {
  nextTick(() => {
    if (chatContainer.value) {
      chatContainer.value.scrollTop = chatContainer.value.scrollHeight
    }
  })
}

// ===== 文件上传 =====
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

// ===== 会话加载 =====
async function loadChatSession() {
  if (!selectedAppId.value) { messages.value = []; sessionId.value = null; return }
  try {
    const { data: sessions } = await fetchSessions(selectedAppId.value)
    if (sessions.length > 0) {
      sessionId.value = sessions[0].id
      const { data: records } = await fetchRecords(sessionId.value!)
      messages.value = records.map((r: ChatRecord) => ({
        id: nextMsgId(), role: r.role as 'user' | 'assistant',
        content: r.content, time: r.created_at ? r.created_at.slice(11, 16) : '',
      }))
    } else { sessionId.value = null; messages.value = [] }
    if (messages.value.length === 0) {
      messages.value.push({ id: nextMsgId(), role: 'assistant', content: WELCOME_MESSAGE, time: _now() })
    }
  } catch {
    messages.value = [{ id: nextMsgId(), role: 'assistant', content: WELCOME_MESSAGE, time: _now() }]
  }
  scrollToBottom()
}

function _now() { return new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) }

// ===== 发送消息 =====
async function sendMessage() {
  const text = inputText.value.trim()
  if (!text || sending.value) return
  if (!selectedAppId.value) { ElMessage.warning('请先选择一个应用'); return }

  const now = _now()
  const hasAttachment = !!attachedFile.value

  const userMsg: ChatMessage = {
    id: nextMsgId(), role: 'user', content: text, time: now,
    hasFile: hasAttachment,
    fileName: attachedFile.value?.name,
    fileContent: attachedFile.value?.content,
    collapsed: true,
  }
  messages.value.push(userMsg)
  inputText.value = ''
  scrollToBottom()

  let fullContent = text
  if (attachedFile.value) {
    fullContent += `\n\n[附件: ${attachedFile.value.name}]\n${attachedFile.value.content}`
  }
  attachedFile.value = null

  const aiMsg: ChatMessage = {
    id: nextMsgId(), role: 'assistant', content: '', time: _now(), streaming: true, thinkCollapsed: false,
  }
  messages.value.push(aiMsg)
  sending.value = true
  scrollToBottom()

  const abortCtrl = streamChat(
    { app_id: selectedAppId.value, content: fullContent, session_id: sessionId.value },
    // onThinking
    (token) => {
      aiMsg.thinking = (aiMsg.thinking || '') + token
      scrollToBottom()
    },
    // onAnswer
    (token) => {
      aiMsg.thinkingDone = true
      aiMsg.content += token
      scrollToBottom()
    },
    // onDone
    (full, sid) => {
      aiMsg.streaming = false
      if (aiMsg.thinking) aiMsg.thinkingDone = true
      if (!sessionId.value) sessionId.value = sid
      sending.value = false
      streamAbort.value = null
    },
    // onError
    (err) => {
      aiMsg.content = aiMsg.content || '请求失败，请稍后重试'
      aiMsg.streaming = false
      aiMsg.thinkingDone = true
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
  if (last?.streaming) last.streaming = false
}

function resetChat() {
  messages.value = [{ id: nextMsgId(), role: 'assistant', content: WELCOME_MESSAGE, time: _now() }]
  sessionId.value = null
  attachedFile.value = null
}

function toggleCollapse(msg: ChatMessage) { msg.collapsed = !msg.collapsed }
</script>

<template>
  <div class="test-hall">
    <!-- 左侧聊天区 -->
    <div class="chat-area">
      <!-- 顶部导航栏 -->
      <div class="chat-navbar">
        <div class="nav-left">
          <el-select
            v-model="selectedAppId"
            placeholder="选择应用"
            size="default"
            class="app-selector"
          >
            <el-option v-for="app in apps" :key="app.id" :label="app.name" :value="app.id" />
          </el-select>
        </div>
        <span class="nav-title">畅唐测试助手</span>
        <div class="nav-right">
          <el-button link :icon="Refresh" @click="resetChat" class="reset-btn">重置</el-button>
        </div>
      </div>

      <!-- 消息列表 -->
      <div ref="chatContainer" class="chat-body">
        <div v-for="msg in messages" :key="msg.id" :class="['bubble-row', msg.role]">
          <!-- AI 头像 -->
          <div v-if="msg.role === 'assistant'" class="avatar ai-avatar">AI</div>
          <div class="bubble-wrap">
            <!-- 附件标签 -->
            <div v-if="msg.hasFile && msg.fileName" class="file-hint" @click="toggleCollapse(msg)">
              <el-icon><Document /></el-icon>
              <span>{{ msg.fileName }}</span>
              <el-icon :class="{ rotated: !msg.collapsed }"><Download /></el-icon>
            </div>
            <!-- 附件内容 -->
            <div v-if="msg.hasFile && msg.fileContent && !msg.collapsed" class="file-preview">
              <code>{{ msg.fileContent.slice(0, 2000) }}{{ msg.fileContent.length > 2000 ? '...' : '' }}</code>
            </div>
            <!-- thinking 卡片 -->
            <div v-if="msg.role === 'assistant' && msg.thinking != null" :class="['think-card', { done: msg.thinkingDone }]">
              <div class="think-header" @click="msg.thinkCollapsed = !msg.thinkCollapsed">
                <span class="think-icon">🧠</span>
                <span class="think-label">{{ msg.thinkingDone ? '已深度思考' : '思考中…' }}</span>
                <span class="think-arrow">{{ msg.thinkCollapsed ? '▸' : '▾' }}</span>
              </div>
              <div v-if="!msg.thinkCollapsed" class="think-body">
                <template v-if="msg.thinkingDone">{{ msg.thinking }}</template>
                <template v-else>{{ msg.thinking }}<span class="cursor">|</span></template>
              </div>
            </div>
            <!-- 气泡 -->
            <div :class="['bubble', msg.role, { streaming: msg.streaming }]">
              <span v-if="msg.content">{{ msg.content }}</span>
              <span v-else class="empty">&nbsp;</span>
              <span v-if="msg.streaming && msg.thinkingDone" class="cursor">|</span>
            </div>
            <span class="time">{{ msg.time }}<span v-if="msg.streaming" class="generating"> 生成中…</span></span>
          </div>
          <!-- 用户头像 -->
          <div v-if="msg.role === 'user'" class="avatar user-avatar">U</div>
        </div>
      </div>

      <!-- 输入区（固定在底部） -->
      <div class="chat-footer">
        <!-- 附件预览条 -->
        <div v-if="attachedFile" class="attach-preview">
          <el-icon><Document /></el-icon>
          <span class="file-name">{{ attachedFile.name }}</span>
          <el-button link type="danger" size="small" @click="removeAttachedFile">移除</el-button>
        </div>
        <!-- 输入工具栏 -->
        <div class="footer-tools">
          <input ref="fileInputRef" type="file" accept=".txt,.csv,.json,.md,.log" style="display:none" @change="handleFileChange" />
          <el-button :icon="Upload" size="small" text @click="triggerFileUpload" :disabled="sending" />
        </div>
        <!-- 输入框 + 发送 -->
        <div class="footer-input-row">
          <el-input
            v-model="inputText"
            type="textarea"
            :rows="1"
            :autosize="{ minRows: 1, maxRows: 4 }"
            placeholder="输入消息"
            resize="none"
            :disabled="sending"
            class="msg-input"
            @keydown.enter.exact.prevent="sendMessage"
          />
          <el-button
            v-if="sending"
            type="danger"
            size="small"
            round
            @click="stopStreaming"
          >
            停止
          </el-button>
          <el-button
            v-else
            type="primary"
            size="small"
            round
            :disabled="!inputText.trim()"
            @click="sendMessage"
          >
            发送
          </el-button>
        </div>
      </div>
    </div>

    <!-- 右侧面板 -->
    <div class="side-panel">
      <!-- 测试规则 -->
      <div class="panel-section">
        <div class="section-title">测试规则</div>
        <template v-if="selectedApp?.test_rules?.length">
          <div v-for="(rule, i) in selectedApp.test_rules" :key="i" class="rule-item">
            <span class="rule-dot" />
            <span>{{ rule }}</span>
          </div>
        </template>
        <div v-else class="empty-tip">未绑定测试规则</div>
      </div>

      <!-- 测试合集 -->
      <div class="panel-section">
        <div class="section-title">测试合集</div>
        <div v-loading="docsLoading" style="min-height:40px">
          <template v-if="!docsLoading && appDocuments.length">
            <div v-for="doc in appDocuments" :key="doc.id" class="doc-item">
              <el-icon class="doc-icon"><Document /></el-icon>
              <div class="doc-info">
                <span class="doc-name">{{ doc.name }}</span>
                <span class="doc-meta">{{ doc.uploaded_at }} · {{ (doc.size / 1024).toFixed(1) }} KB</span>
              </div>
            </div>
          </template>
          <div v-else-if="!docsLoading" class="empty-tip">暂无测试合集</div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* ===== 整体布局 ===== */
.test-hall {
  display: grid;
  grid-template-columns: 1fr 280px;
  height: calc(100vh - 56px);
  overflow: hidden;
  background: #f5f5f5;
}

/* ===== 左侧聊天区 ===== */
.chat-area {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #ededed;
  overflow: hidden;
}

/* ---- 顶部导航栏 ---- */
.chat-navbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 50px;
  padding: 0 16px;
  background: #1a1a1a;
  color: #fff;
  flex-shrink: 0;
}
.nav-left { flex: 1; }
.nav-title { font-size: 17px; font-weight: 600; }
.nav-right { flex: 1; display: flex; justify-content: flex-end; }
.reset-btn { color: #fff; font-size: 14px; }
.app-selector { width: 180px; }
.app-selector :deep(.el-input__wrapper) {
  background: rgba(255,255,255,0.15);
  border: none;
  box-shadow: none;
}
.app-selector :deep(.el-input__inner) { color: #fff; }
.app-selector :deep(.el-input__inner::placeholder) { color: rgba(255,255,255,0.5); }
.app-selector :deep(.el-input__suffix) { color: rgba(255,255,255,0.6); }

/* ---- 消息列表 ---- */
.chat-body {
  flex: 1;
  overflow-y: auto;
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

/* 气泡行 */
.bubble-row {
  display: flex;
  gap: 8px;
  max-width: 100%;
}
.bubble-row.user {
  flex-direction: row-reverse;
}

/* 头像 */
.avatar {
  width: 36px;
  height: 36px;
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 600;
  flex-shrink: 0;
  color: #fff;
}
.ai-avatar { background: #07c160; }
.user-avatar { background: #576b95; }

/* 气泡包裹 */
.bubble-wrap {
  max-width: 70%;
  display: flex;
  flex-direction: column;
}
.bubble-row.user .bubble-wrap { align-items: flex-end; }

/* 附件提示 */
.file-hint {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  margin-bottom: 4px;
  font-size: 11px;
  color: #576b95;
  background: #e8edf5;
  border-radius: 4px;
  cursor: pointer;
  max-width: 100%;
  overflow: hidden;
}
.file-hint span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.file-hint .rotated { transform: rotate(180deg); }
.file-preview {
  margin-bottom: 4px;
  padding: 8px;
  background: #fffbf0;
  border: 1px solid #f0d88a;
  border-radius: 6px;
  max-height: 120px;
  overflow-y: auto;
  font-size: 11px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
  color: #8b6914;
}

/* 气泡 */
.bubble {
  padding: 10px 14px;
  border-radius: 8px;
  font-size: 14px;
  line-height: 1.6;
  word-break: break-word;
  white-space: pre-wrap;
  position: relative;
}
.bubble.assistant {
  background: #fff;
  color: #1a1a1a;
  border-top-left-radius: 2px;
}
.bubble.user {
  background: #95ec69;
  color: #1a1a1a;
  border-top-right-radius: 2px;
}
.bubble.streaming {
  background: #fff;
  border: 1px dashed #07c160;
}
.bubble .empty { color: transparent; }
.bubble .cursor {
  color: #07c160;
  font-weight: 700;
  animation: blink 0.8s infinite;
  margin-left: 2px;
}
@keyframes blink { 0%,100% { opacity: 1; } 50% { opacity: 0; } }

/* Thinking 卡片 */
.think-card {
  margin-bottom: 6px;
  border: 1px solid #e0d5f5;
  border-radius: 8px;
  background: #f8f5ff;
  overflow: hidden;
  font-size: 13px;
  color: #5b4a8a;
  transition: border-color 0.3s;
}
.think-card.done { border-color: #d5c8f0; }
.think-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  cursor: pointer;
  user-select: none;
  font-weight: 500;
}
.think-header:hover { background: #f0ebff; }
.think-icon { font-size: 14px; }
.think-label { flex: 1; font-size: 12px; }
.think-arrow { font-size: 10px; color: #a894d6; }
.think-body {
  padding: 8px 12px;
  border-top: 1px solid #e8e0f5;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 260px;
  overflow-y: auto;
  background: #faf7ff;
  font-size: 12px;
  color: #6b5790;
}

/* 时间 */
.time { font-size: 11px; color: #b2b2b2; margin-top: 2px; display: flex; align-items: center; gap: 4px; }
.generating { color: #07c160; font-size: 10px; animation: pulse 1.2s infinite; }
@keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: 0.5; } }

/* ---- 底部输入区 ---- */
.chat-footer {
  flex-shrink: 0;
  background: #f7f7f7;
  border-top: 1px solid #e0e0e0;
  padding: 8px 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.attach-preview {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  background: #e8f5e9;
  border: 1px solid #c8e6c9;
  border-radius: 6px;
  font-size: 12px;
  color: #2e7d32;
}
.file-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.footer-tools { display: flex; align-items: center; }
.footer-input-row {
  display: flex;
  align-items: flex-end;
  gap: 8px;
}
.msg-input {
  flex: 1;
}
.msg-input :deep(.el-textarea__inner) {
  border-radius: 8px;
  background: #fff;
  border: 1px solid #e0e0e0;
  line-height: 1.5;
  padding: 8px 12px;
  font-size: 14px;
}
.msg-input :deep(.el-textarea__inner):focus {
  border-color: #07c160;
  box-shadow: 0 0 0 1px rgba(7,193,96,0.2);
}

/* ===== 右侧面板 ===== */
.side-panel {
  overflow-y: auto;
  padding: 16px;
  background: #fff;
  display: flex;
  flex-direction: column;
  gap: 20px;
  border-left: 1px solid #e8e8e8;
}
.panel-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.section-title {
  font-size: 14px;
  font-weight: 600;
  color: #1a1a1a;
  padding-bottom: 8px;
  border-bottom: 1px solid #f0f0f0;
}
.rule-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  background: #f8f9fa;
  border-radius: 6px;
  font-size: 13px;
  color: #333;
}
.rule-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #07c160;
  flex-shrink: 0;
}
.doc-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  background: #f8f9fa;
  border-radius: 6px;
}
.doc-icon { color: #576b95; margin-top: 1px; flex-shrink: 0; }
.doc-info { display: flex; flex-direction: column; gap: 2px; }
.doc-name { font-size: 13px; color: #333; }
.doc-meta { font-size: 11px; color: #b2b2b2; }
.empty-tip { font-size: 13px; color: #b2b2b2; text-align: center; padding: 12px 0; }
</style>