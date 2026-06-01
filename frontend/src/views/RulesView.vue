<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { Edit, Delete, Plus, Search, View, Document } from '@element-plus/icons-vue'
import {
  fetchGameRules,
  createGameRule,
  updateGameRule,
  deleteGameRule,
  type GameRule,
} from '@/api/gameRules'

const rules = ref<GameRule[]>([])
const loading = ref(false)
const keyword = ref('')
const typeFilter = ref('all')

const ruleTypeOptions = [
  { label: '全部', value: 'all' },
  { label: '扑克牌', value: 'card' },
  { label: '麻将', value: 'mahjong' },
  { label: '骰子', value: 'dice' },
  { label: '棋类', value: 'board' },
  { label: '其他', value: 'other' },
]

const typeMeta: Record<string, { label: string; color: string; bg: string }> = {
  card: { label: '扑克牌', color: '#2563eb', bg: '#eff6ff' },
  mahjong: { label: '麻将', color: '#059669', bg: '#ecfdf5' },
  dice: { label: '骰子', color: '#d97706', bg: '#fffbeb' },
  board: { label: '棋类', color: '#7c3aed', bg: '#f5f3ff' },
  other: { label: '其他', color: '#64748b', bg: '#f1f5f9' },
}

function getTypeMeta(type: string) {
  return typeMeta[type] || typeMeta.other
}

const filteredRules = computed(() => {
  if (typeFilter.value === 'all') return rules.value
  return rules.value.filter((r) => r.rule_type === typeFilter.value)
})

async function loadData() {
  loading.value = true
  try {
    const { data } = await fetchGameRules(keyword.value || undefined)
    rules.value = data
  } catch {
    ElMessage.error('加载规则列表失败')
  } finally {
    loading.value = false
  }
}

let searchTimer: ReturnType<typeof setTimeout> | null = null
watch(keyword, () => {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => loadData(), 300)
})

// ---- 详情抽屉 ----
const drawerVisible = ref(false)
const currentRule = ref<GameRule | null>(null)

function openDetail(row: GameRule) {
  currentRule.value = row
  drawerVisible.value = true
}

// ---- 新增/编辑弹窗 ----
const dialogVisible = ref(false)
const isEditing = ref(false)
const editingId = ref('')
const formRef = ref<FormInstance>()

const form = reactive({
  rule_name: '',
  rule_type: 'card',
  description: '',
  content: '',
  version: '1.0',
})

const formRules: FormRules = {
  rule_name: [{ required: true, message: '请输入标题', trigger: 'blur' }],
  content: [{ required: true, message: '请输入规则内容', trigger: 'blur' }],
}

function openCreate() {
  isEditing.value = false
  editingId.value = ''
  form.rule_name = ''
  form.rule_type = 'card'
  form.description = ''
  form.content = ''
  form.version = '1.0'
  dialogVisible.value = true
}

function openEdit(row: GameRule) {
  isEditing.value = true
  editingId.value = row.id
  form.rule_name = row.rule_name
  form.rule_type = row.rule_type
  form.description = row.description
  form.content = row.content
  form.version = row.version
  dialogVisible.value = true
  drawerVisible.value = false
}

async function handleSubmit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  const payload = {
    rule_name: form.rule_name,
    rule_type: form.rule_type,
    description: form.description,
    content: form.content,
    version: form.version,
    is_active: true,
  }

  try {
    if (isEditing.value) {
      await updateGameRule(editingId.value, payload)
      ElMessage.success('更新成功')
    } else {
      await createGameRule(payload)
      ElMessage.success('创建成功')
    }
    dialogVisible.value = false
    await loadData()
  } catch {
    ElMessage.error('操作失败')
  }
}

async function handleDelete(row: GameRule) {
  try {
    await ElMessageBox.confirm(`确定删除规则「${row.rule_name}」？`, '确认删除', { type: 'warning' })
    await deleteGameRule(row.id)
    ElMessage.success('已删除')
    drawerVisible.value = false
    await loadData()
  } catch { /* 取消 */ }
}

onMounted(() => loadData())
</script>

<template>
  <div class="rules-page">
    <p class="page-desc">棋牌游戏规则文档管理</p>

    <!-- 工具栏 -->
    <div class="toolbar">
      <div class="toolbar-left">
        <el-input
          v-model="keyword"
          placeholder="搜索标题、描述或内容..."
          :prefix-icon="Search"
          clearable
          class="search-input"
        />
        <div class="type-filters">
          <button
            v-for="opt in ruleTypeOptions"
            :key="opt.value"
            :class="['type-chip', { active: typeFilter === opt.value }]"
            @click="typeFilter = opt.value"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>
      <el-button type="primary" :icon="Plus" class="add-btn" @click="openCreate">
        新增规则
      </el-button>
    </div>

    <!-- 统计 -->
    <div class="stats-bar">
      <span class="stats-count">共 <strong>{{ filteredRules.length }}</strong> 条规则</span>
      <span v-if="keyword" class="stats-hint">搜索：「{{ keyword }}」</span>
    </div>

    <!-- 列表 -->
    <div v-loading="loading" class="rule-list">
      <div v-if="!loading && filteredRules.length === 0" class="empty-wrap">
        <el-empty description="暂无规则文档">
          <el-button type="primary" :icon="Plus" @click="openCreate">创建第一条规则</el-button>
        </el-empty>
      </div>

      <div
        v-for="rule in filteredRules"
        :key="rule.id"
        class="rule-item"
        @click="openDetail(rule)"
      >
        <div class="rule-icon" :style="{ background: getTypeMeta(rule.rule_type).bg, color: getTypeMeta(rule.rule_type).color }">
          <el-icon :size="22"><Document /></el-icon>
        </div>

        <div class="rule-body">
          <div class="rule-top">
            <h3 class="rule-title">{{ rule.rule_name }}</h3>
            <span class="type-badge" :style="{ color: getTypeMeta(rule.rule_type).color, background: getTypeMeta(rule.rule_type).bg }">
              {{ getTypeMeta(rule.rule_type).label }}
            </span>
            <span class="version-tag">v{{ rule.version }}</span>
          </div>
          <p class="rule-desc">{{ rule.description || '暂无描述' }}</p>
          <div class="rule-meta">
            <span>{{ rule.created_at }}</span>
          </div>
        </div>

        <div class="rule-actions" @click.stop>
          <el-tooltip content="查看详情" placement="top">
            <el-button circle size="small" :icon="View" @click="openDetail(rule)" />
          </el-tooltip>
          <el-tooltip content="编辑" placement="top">
            <el-button circle size="small" type="primary" plain :icon="Edit" @click="openEdit(rule)" />
          </el-tooltip>
          <el-tooltip content="删除" placement="top">
            <el-button circle size="small" type="danger" plain :icon="Delete" @click="handleDelete(rule)" />
          </el-tooltip>
        </div>
      </div>
    </div>
  </div>

  <!-- 详情抽屉 -->
  <el-drawer
    v-model="drawerVisible"
    :title="currentRule?.rule_name || '规则详情'"
    size="520px"
    destroy-on-close
    class="detail-drawer"
  >
    <template v-if="currentRule">
      <div class="drawer-meta">
        <span class="type-badge" :style="{ color: getTypeMeta(currentRule.rule_type).color, background: getTypeMeta(currentRule.rule_type).bg }">
          {{ getTypeMeta(currentRule.rule_type).label }}
        </span>
        <span class="version-tag">v{{ currentRule.version }}</span>
        <span class="drawer-time">{{ currentRule.created_at }}</span>
      </div>

      <div v-if="currentRule.description" class="drawer-section">
        <div class="section-label">描述</div>
        <p class="drawer-desc">{{ currentRule.description }}</p>
      </div>

      <div class="drawer-section">
        <div class="section-label">规则内容</div>
        <pre class="drawer-content">{{ currentRule.content }}</pre>
      </div>

      <div class="drawer-footer">
        <el-button type="primary" :icon="Edit" @click="openEdit(currentRule)">编辑</el-button>
        <el-button type="danger" plain :icon="Delete" @click="handleDelete(currentRule)">删除</el-button>
      </div>
    </template>
  </el-drawer>

  <!-- 新增/编辑弹窗 -->
  <el-dialog
    v-model="dialogVisible"
    :title="isEditing ? '编辑规则' : '新增规则'"
    width="680px"
    destroy-on-close
    class="rule-dialog"
  >
    <el-form ref="formRef" :model="form" :rules="formRules" label-position="top">
      <el-row :gutter="16">
        <el-col :span="14">
          <el-form-item label="标题" prop="rule_name">
            <el-input v-model="form.rule_name" placeholder="例如：斗地主测试规则" />
          </el-form-item>
        </el-col>
        <el-col :span="5">
          <el-form-item label="类型">
            <el-select v-model="form.rule_type" style="width: 100%">
              <el-option v-for="opt in ruleTypeOptions.filter(o => o.value !== 'all')" :key="opt.value" :label="opt.label" :value="opt.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="5">
          <el-form-item label="版本">
            <el-input v-model="form.version" placeholder="1.0" />
          </el-form-item>
        </el-col>
      </el-row>

      <el-form-item label="描述">
        <el-input v-model="form.description" type="textarea" :rows="2" placeholder="简要说明该规则的用途" />
      </el-form-item>

      <el-form-item label="规则内容" prop="content">
        <el-input v-model="form.content" type="textarea" :rows="12" placeholder="详细规则内容，支持 Markdown" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" @click="handleSubmit">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.rules-page {
  padding: 24px 28px;
  max-width: 1000px;
  margin: 0 auto;
}

.page-desc {
  margin: 0 0 20px;
  font-size: 14px;
  color: #64748b;
}

/* ---- 工具栏 ---- */
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  margin-bottom: 16px;
}

.toolbar-left {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.search-input {
  max-width: 360px;
}

.search-input :deep(.el-input__wrapper) {
  border-radius: 10px;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06);
}

.type-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.type-chip {
  padding: 5px 14px;
  border-radius: 20px;
  border: 1px solid #e2e8f0;
  background: #fff;
  color: #64748b;
  font-size: 13px;
  cursor: pointer;
  transition: all 0.15s;
}

.type-chip:hover {
  border-color: #cbd5e1;
  color: #334155;
}

.type-chip.active {
  background: #3b82f6;
  border-color: #3b82f6;
  color: #fff;
}

.add-btn {
  border-radius: 10px;
  padding: 10px 20px;
  flex-shrink: 0;
}

/* ---- 统计 ---- */
.stats-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
  font-size: 13px;
  color: #94a3b8;
}

.stats-count strong {
  color: #0f172a;
  font-weight: 600;
}

.stats-hint {
  color: #64748b;
}

/* ---- 列表 ---- */
.rule-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 200px;
}

.empty-wrap {
  padding: 48px 0;
  background: #fff;
  border-radius: 14px;
  border: 1px dashed #e2e8f0;
}

.rule-item {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  padding: 18px 20px;
  background: #fff;
  border: 1px solid #e8edf3;
  border-radius: 14px;
  cursor: pointer;
  transition: box-shadow 0.2s, border-color 0.2s, transform 0.15s;
}

.rule-item:hover {
  border-color: #cbd5e1;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.06);
  transform: translateY(-1px);
}

.rule-icon {
  width: 48px;
  height: 48px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.rule-body {
  flex: 1;
  min-width: 0;
}

.rule-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}

.rule-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: #0f172a;
}

.type-badge {
  padding: 2px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 500;
}

.version-tag {
  padding: 2px 8px;
  border-radius: 6px;
  background: #f1f5f9;
  color: #64748b;
  font-size: 12px;
  font-weight: 500;
}

.rule-desc {
  margin: 0 0 8px;
  font-size: 13px;
  color: #64748b;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rule-meta {
  font-size: 12px;
  color: #94a3b8;
}

.rule-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
  opacity: 0.5;
  transition: opacity 0.15s;
}

.rule-item:hover .rule-actions {
  opacity: 1;
}

/* ---- 抽屉 ---- */
.drawer-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 20px;
  flex-wrap: wrap;
}

.drawer-time {
  font-size: 13px;
  color: #94a3b8;
  margin-left: auto;
}

.drawer-section {
  margin-bottom: 20px;
}

.section-label {
  font-size: 12px;
  font-weight: 600;
  color: #94a3b8;
  text-transform: uppercase;
  letter-spacing: 0.5px;
  margin-bottom: 8px;
}

.drawer-desc {
  margin: 0;
  font-size: 14px;
  color: #475569;
  line-height: 1.6;
}

.drawer-content {
  margin: 0;
  padding: 16px;
  background: #f8fafc;
  border: 1px solid #e8edf3;
  border-radius: 10px;
  font-size: 14px;
  line-height: 1.8;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  color: #334155;
  max-height: calc(100vh - 320px);
  overflow-y: auto;
}

.drawer-footer {
  display: flex;
  gap: 10px;
  padding-top: 16px;
  border-top: 1px solid #f1f5f9;
}
</style>
