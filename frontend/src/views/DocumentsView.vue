<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Document as DocIcon, Collection, Plus, Upload } from '@element-plus/icons-vue'
import { marked } from 'marked'
import Papa from 'papaparse'
import {
  fetchDocuments,
  fetchDocumentContent,
  uploadDocument,
  type Document,
} from '@/api/documents'
import { fetchAppIdRules, type AppIdRule } from '@/api/appIds'

// ===== 文档列表 =====
const documents = ref<Document[]>([])
const loading = ref(true)

onMounted(async () => {
  await loadDocs()
})

async function loadDocs() {
  loading.value = true
  try {
    const { data } = await fetchDocuments()
    documents.value = data.documents || []
  } catch {
    documents.value = []
    ElMessage.error('加载文档列表失败')
  } finally {
    loading.value = false
  }
}

// ===== 内容抽屉 =====
const drawerVisible = ref(false)
const currentDoc = ref<Document | null>(null)
const docContent = ref('')
const contentLoading = ref(false)

function getFileExtension(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot > -1 ? name.slice(dot + 1).toLowerCase() : ''
}

function renderMarkdown(text: string): string {
  return marked.parse(text, { async: false }) as string
}

interface CsvRow {
  [key: string]: string
}

const csvHeaders = ref<string[]>([])
const csvRows = ref<CsvRow[]>([])

function parseCsv(text: string) {
  const result = Papa.parse<CsvRow>(text, {
    header: true,
    skipEmptyLines: true,
    trimHeaders: true,
  })
  csvHeaders.value = result.meta.fields || []
  csvRows.value = result.data
}

async function openContent(row: Document) {
  currentDoc.value = row
  drawerVisible.value = true
  contentLoading.value = true
  docContent.value = ''
  csvHeaders.value = []
  csvRows.value = []

  try {
    const { data } = await fetchDocumentContent(row.id)
    docContent.value = data.content
    if (isCsvFile(row.name)) {
      parseCsv(data.content)
    }
  } catch {
    ElMessage.error('加载文档内容失败')
    docContent.value = ''
  } finally {
    contentLoading.value = false
  }
}

// ===== 上传弹窗 =====
const uploadVisible = ref(false)
const apps = ref<AppIdRule[]>([])
const uploadForm = ref({
  app_id: '',
  filename: '',
  description: '',
  content: '',
})
const uploading = ref(false)
const appListLoaded = ref(false)

async function loadAppList() {
  if (appListLoaded.value) return
  try {
    const { data } = await fetchAppIdRules()
    apps.value = data
    appListLoaded.value = true
  } catch {
    ElMessage.warning('加载应用列表失败')
  }
}

function openUpload() {
  loadAppList()
  uploadForm.value = { app_id: '', filename: '', description: '', content: '' }
  uploadVisible.value = true
}

async function handleUpload() {
  if (!uploadForm.value.app_id || !uploadForm.value.filename || !uploadForm.value.content) {
    ElMessage.warning('请填写应用、文件名和内容')
    return
  }
  uploading.value = true
  try {
    await uploadDocument({
      app_id: uploadForm.value.app_id,
      filename: uploadForm.value.filename,
      content: uploadForm.value.content,
      description: uploadForm.value.description,
    })
    ElMessage.success('上传成功')
    uploadVisible.value = false
    await loadDocs()
  } catch {
    ElMessage.error('上传失败')
  } finally {
    uploading.value = false
  }
}

function handleFileSelect(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  uploadForm.value.filename = file.name
  const reader = new FileReader()
  reader.onload = () => {
    uploadForm.value.content = (reader.result as string) || ''
  }
  reader.readAsText(file)
}

function isMarkdownFile(name: string) {
  const ext = getFileExtension(name)
  return ['md', 'markdown', 'txt', 'text'].includes(ext)
}

function isCsvFile(name: string) {
  const ext = getFileExtension(name)
  return ['csv', 'tsv'].includes(ext)
}

// ===== 搜索 =====
const keyword = ref('')
const fileInputRef = ref<HTMLInputElement>()
const filteredDocs = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  if (!q) return documents.value
  return documents.value.filter(
    (d) =>
      d.name.toLowerCase().includes(q) ||
      (d.description || '').toLowerCase().includes(q),
  )
})
</script>

<template>
  <div class="docs-page">
    <!-- Header -->
    <div class="page-header">
      <div class="header-left">
        <h2>工具文档</h2>
        <p class="subtitle">已上传的文档内容，支持 Markdown 和 CSV 渲染预览</p>
      </div>
      <div class="header-actions">
        <el-input
          v-model="keyword"
          placeholder="搜索文档名称或描述..."
          prefix-icon="Search"
          clearable
          class="search-input"
        />
        <el-button type="primary" :icon="Plus" class="add-btn" @click="openUpload">
          上传文档
        </el-button>
      </div>
    </div>

    <!-- Empty -->
    <el-empty
      v-if="!loading && filteredDocs.length === 0"
      description="暂无文档"
    >
      <el-button type="primary" :icon="Upload" @click="openUpload">上传第一个文档</el-button>
    </el-empty>

    <!-- Document Grid -->
    <el-row v-loading="loading" :gutter="20">
      <el-col v-for="doc in filteredDocs" :key="doc.id" :xs="24" :sm="12" :md="8" class="doc-col">
        <el-card shadow="hover" class="doc-card" @click="openContent(doc)">
          <template #header>
            <div class="doc-header">
              <el-icon size="20" :color="isCsvFile(doc.name) ? '#d97706' : '#3b82f6'">
                <DocIcon />
              </el-icon>
              <span class="doc-name">{{ doc.name }}</span>
              <el-tag
                size="small"
                :type="isMarkdownFile(doc.name) ? '' : isCsvFile(doc.name) ? 'warning' : 'info'"
                effect="plain"
              >
                {{ getFileExtension(doc.name).toUpperCase() }}
              </el-tag>
            </div>
          </template>

          <p class="doc-desc">{{ doc.description || '暂无描述' }}</p>

          <el-divider />

          <div class="rules-section">
            <div class="rules-label">
              <el-icon size="14"><Collection /></el-icon>
              关联规则
            </div>
            <template v-if="doc.rules?.length">
              <el-tag v-for="(rule, i) in doc.rules" :key="i" size="small" class="rule-tag">
                {{ rule }}
              </el-tag>
            </template>
            <span v-else class="no-rules">暂无</span>
          </div>

          <div class="doc-meta">
            <span>{{ doc.uploaded_at }}</span>
            <span>{{ (doc.size / 1024).toFixed(1) }} KB</span>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>

  <!-- Content Drawer -->
  <el-drawer
    v-model="drawerVisible"
    :title="currentDoc?.name || '文档内容'"
    size="720px"
    destroy-on-close
    class="content-drawer"
  >
    <!-- Loading -->
    <div v-if="contentLoading" class="content-loading">
      <el-skeleton :rows="10" animated />
    </div>

    <!-- Markdown 渲染 -->
    <div
      v-else-if="currentDoc && isMarkdownFile(currentDoc.name) && docContent"
      class="markdown-body"
      v-html="renderMarkdown(docContent)"
    />

    <!-- CSV 表格渲染 -->
    <div
      v-else-if="currentDoc && isCsvFile(currentDoc.name) && docContent"
      class="csv-table-wrap"
    >
      <p class="csv-hint">
        CSV 文件 · {{ csvRows.length }} 行 · {{ csvHeaders.length }} 列
      </p>
      <div class="csv-table">
        <table>
          <thead>
            <tr>
              <th v-for="(h, hi) in csvHeaders" :key="hi">{{ h }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, ri) in csvRows" :key="ri">
              <td v-for="(h, hi) in csvHeaders" :key="hi">{{ row[h] || '--' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 纯文本兜底 -->
    <pre
      v-else-if="currentDoc && docContent"
      class="plain-text"
    >{{ docContent }}</pre>

    <!-- 无内容 -->
    <el-empty v-else description="文档内容为空" :image-size="60" />
  </el-drawer>

  <!-- Upload Dialog -->
  <el-dialog
    v-model="uploadVisible"
    title="上传文档"
    width="640px"
    destroy-on-close
    class="upload-dialog"
  >
    <el-form label-position="top">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="所属应用 *" required>
            <el-select
              v-model="uploadForm.app_id"
              placeholder="选择 AppID"
              style="width: 100%"
              filterable
            >
              <el-option
                v-for="app in apps"
                :key="app.id"
                :label="`${app.name} (${app.app_id})`"
                :value="app.id"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="文件名 *" required>
            <el-input v-model="uploadForm.filename" placeholder="例如：测试文档.md" />
          </el-form-item>
        </el-col>
      </el-row>

      <el-form-item label="描述">
        <el-input v-model="uploadForm.description" type="textarea" :rows="2" placeholder="可选描述" />
      </el-form-item>

      <el-form-item label="内容 *" required>
        <div class="content-actions">
          <el-button size="small" text :icon="Upload" @click="fileInputRef?.click()">
            从文件导入
          </el-button>
        </div>
        <input
          ref="fileInputRef"
          type="file"
          accept=".md,.markdown,.txt,.csv,.tsv,.json,.yaml,.yml"
          style="display: none"
          @change="handleFileSelect"
        />
        <el-input
          v-model="uploadForm.content"
          type="textarea"
          :rows="14"
          placeholder="粘贴文档内容，或点击「从文件导入」选择文件"
          class="content-textarea"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="uploadVisible = false">取消</el-button>
      <el-button type="primary" :icon="Upload" :loading="uploading" @click="handleUpload">
        上传
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.docs-page {
  padding: 24px 32px;
  max-width: 1200px;
  margin: 0 auto;
}

/* ---- Header ---- */
.page-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  margin-bottom: 24px;
}

.page-header h2 {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
  color: #0f172a;
}

.subtitle {
  margin: 4px 0 0;
  color: #64748b;
  font-size: 14px;
}

.header-actions {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-shrink: 0;
}

.search-input {
  width: 240px;
}

.search-input :deep(.el-input__wrapper) {
  border-radius: 10px;
}

.add-btn {
  border-radius: 10px;
  padding: 10px 20px;
}

/* ---- Cards ---- */
.doc-col {
  margin-bottom: 20px;
}

.doc-card {
  border-radius: 12px;
  border: 1px solid #e2e8f0;
  transition: box-shadow 0.2s, border-color 0.2s, transform 0.15s;
  cursor: pointer;
}

.doc-card:hover {
  border-color: #cbd5e1;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.06);
  transform: translateY(-2px);
}

.doc-card :deep(.el-card__header) {
  padding: 14px 18px;
  border-bottom: 1px solid #f1f5f9;
}

.doc-card :deep(.el-card__body) {
  padding: 14px 18px;
}

.doc-header {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: nowrap;
}

.doc-name {
  font-weight: 600;
  font-size: 14px;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-desc {
  color: #475569;
  font-size: 13px;
  line-height: 1.5;
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rules-section {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.rules-label {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: #64748b;
  margin-right: 2px;
}

.rule-tag {
  margin: 1px 0;
}

.no-rules {
  color: #94a3b8;
  font-size: 12px;
}

.doc-meta {
  display: flex;
  justify-content: space-between;
  margin-top: 12px;
  font-size: 11px;
  color: #94a3b8;
}

/* ---- Content Drawer ---- */
.content-loading {
  padding: 8px 0;
}

/* Markdown 渲染样式 */
.markdown-body {
  padding: 4px 0;
  font-size: 14px;
  line-height: 1.8;
  color: #334155;
  word-break: break-word;
}

.markdown-body :deep(h1),
.markdown-body :deep(h2),
.markdown-body :deep(h3),
.markdown-body :deep(h4) {
  margin-top: 24px;
  margin-bottom: 12px;
  font-weight: 600;
  color: #0f172a;
  line-height: 1.4;
}

.markdown-body :deep(h1) { font-size: 22px; border-bottom: 2px solid #e8edf3; padding-bottom: 8px; }
.markdown-body :deep(h2) { font-size: 19px; border-bottom: 1px solid #f1f5f9; padding-bottom: 6px; }
.markdown-body :deep(h3) { font-size: 16px; }
.markdown-body :deep(h4) { font-size: 14px; }

.markdown-body :deep(p) {
  margin: 0 0 12px;
}

.markdown-body :deep(ul),
.markdown-body :deep(ol) {
  margin: 0 0 12px;
  padding-left: 24px;
}

.markdown-body :deep(li) {
  margin-bottom: 4px;
}

.markdown-body :deep(code) {
  padding: 2px 6px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #e11d48;
  font-size: 13px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.markdown-body :deep(pre) {
  margin: 0 0 16px;
  padding: 14px 16px;
  border-radius: 8px;
  background: #0f172a;
  color: #e2e8f0;
  overflow-x: auto;
}

.markdown-body :deep(pre code) {
  padding: 0;
  background: none;
  color: inherit;
  font-size: 13px;
}

.markdown-body :deep(blockquote) {
  margin: 0 0 12px;
  padding: 8px 16px;
  border-left: 3px solid #3b82f6;
  background: #eff6ff;
  border-radius: 0 6px 6px 0;
  color: #475569;
}

.markdown-body :deep(table) {
  width: 100%;
  border-collapse: collapse;
  margin-bottom: 16px;
  font-size: 13px;
}

.markdown-body :deep(th),
.markdown-body :deep(td) {
  padding: 8px 12px;
  border: 1px solid #e2e8f0;
  text-align: left;
}

.markdown-body :deep(th) {
  background: #f8fafc;
  font-weight: 600;
  color: #475569;
}

.markdown-body :deep(a) {
  color: #3b82f6;
  text-decoration: underline;
}

.markdown-body :deep(hr) {
  border: none;
  border-top: 1px solid #e2e8f0;
  margin: 20px 0;
}

.markdown-body :deep(img) {
  max-width: 100%;
  border-radius: 6px;
}

/* CSV 表格 */
.csv-table-wrap {
  padding: 4px 0;
}

.csv-hint {
  margin: 0 0 12px;
  font-size: 13px;
  color: #64748b;
}

.csv-table {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  overflow: auto;
  max-height: calc(100vh - 200px);
  background: #fff;
}

.csv-table table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.csv-table th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: #f1f5f9;
  color: #475569;
  font-weight: 600;
  padding: 10px 12px;
  text-align: left;
  white-space: nowrap;
  border-bottom: 2px solid #e2e8f0;
}

.csv-table td {
  padding: 8px 12px;
  border-bottom: 1px solid #f1f5f9;
  color: #334155;
  white-space: nowrap;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.csv-table tbody tr:nth-child(even) {
  background: #fafbfc;
}

.csv-table tbody tr:hover {
  background: #eff6ff;
}

/* 纯文本兜底 */
.plain-text {
  margin: 0;
  padding: 14px 16px;
  background: #f8fafc;
  border: 1px solid #e8edf3;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  color: #334155;
  max-height: calc(100vh - 160px);
  overflow-y: auto;
}

/* Upload Dialog */
.content-actions {
  margin-bottom: 6px;
}

.content-textarea :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 13px;
  line-height: 1.6;
}
</style>