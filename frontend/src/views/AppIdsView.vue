<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { Edit, Delete, Plus, Search, View, Key } from '@element-plus/icons-vue'
import {
  fetchAppIdRules,
  createAppIdRule,
  updateAppIdRule,
  deleteAppIdRule,
  type AppIdRule,
} from '@/api/appIds'
import { fetchGameRules, type GameRule } from '@/api/gameRules'

const appIds = ref<AppIdRule[]>([])
const rulePool = ref<GameRule[]>([])
const loading = ref(false)
const rulesLoading = ref(false)
const keyword = ref('')

const typeLabels: Record<string, string> = {
  card: '扑克牌',
  mahjong: '麻将',
  dice: '骰子',
  board: '棋类',
  other: '其他',
}

function ruleOptionLabel(rule: GameRule) {
  const type = typeLabels[rule.rule_type] || rule.rule_type
  return `${rule.rule_name}（${type}）`
}

const filteredAppIds = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  if (!q) return appIds.value
  return appIds.value.filter(
    (item) =>
      item.app_id.toLowerCase().includes(q) ||
      item.name.toLowerCase().includes(q) ||
      (item.description || '').toLowerCase().includes(q) ||
      item.test_rules.some((r) => r.toLowerCase().includes(q)),
  )
})

async function loadRulePool() {
  rulesLoading.value = true
  try {
    const { data } = await fetchGameRules()
    rulePool.value = data.filter((r) => r.is_active !== false)
  } catch {
    rulePool.value = []
  } finally {
    rulesLoading.value = false
  }
}

async function loadData() {
  loading.value = true
  try {
    const { data } = await fetchAppIdRules()
    appIds.value = data
  } catch {
    ElMessage.error('加载 AppID 列表失败')
  } finally {
    loading.value = false
  }
}

// ---- 详情抽屉 ----
const drawerVisible = ref(false)
const currentApp = ref<AppIdRule | null>(null)

function openDetail(row: AppIdRule) {
  currentApp.value = row
  drawerVisible.value = true
}

// ---- 新增/编辑弹窗 ----
const dialogVisible = ref(false)
const isEditing = ref(false)
const editingId = ref('')
const formRef = ref<FormInstance>()

const form = reactive({
  app_id: '',
  name: '',
  description: '',
  test_rules: [] as string[],
})

const formRules: FormRules = {
  app_id: [{ required: true, message: '请输入 AppID', trigger: 'blur' }],
  name: [{ required: true, message: '请输入名称', trigger: 'blur' }],
}

function openCreate() {
  isEditing.value = false
  editingId.value = ''
  form.app_id = ''
  form.name = ''
  form.description = ''
  form.test_rules = []
  loadRulePool()
  dialogVisible.value = true
}

function openEdit(row: AppIdRule) {
  isEditing.value = true
  editingId.value = row.id
  form.app_id = row.app_id
  form.name = row.name
  form.description = row.description || ''
  form.test_rules = row.test_rules || []
  loadRulePool()
  dialogVisible.value = true
  drawerVisible.value = false
}

async function handleSubmit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  const payload = {
    app_id: form.app_id,
    name: form.name,
    description: form.description,
    test_rules: form.test_rules,
  }

  try {
    if (isEditing.value) {
      await updateAppIdRule(editingId.value, payload)
      ElMessage.success('更新成功')
    } else {
      await createAppIdRule(payload)
      ElMessage.success('创建成功')
    }
    dialogVisible.value = false
    await loadData()
  } catch {
    ElMessage.error('操作失败')
  }
}

async function handleDelete(row: AppIdRule) {
  try {
    await ElMessageBox.confirm(`确定删除 AppID「${row.app_id}」？`, '确认删除', { type: 'warning' })
    await deleteAppIdRule(row.id)
    ElMessage.success('已删除')
    drawerVisible.value = false
    await loadData()
  } catch { /* 取消 */ }
}

onMounted(() => {
  loadRulePool()
  loadData()
})
</script>

<template>
  <div class="appids-page">
    <p class="page-desc">应用标识与应用测试规则绑定管理</p>

    <!-- 工具栏 -->
    <div class="toolbar">
      <el-input
        v-model="keyword"
        placeholder="搜索 AppID、名称、描述或规则..."
        :prefix-icon="Search"
        clearable
        class="search-input"
      />
      <el-button type="primary" :icon="Plus" class="add-btn" @click="openCreate">
        新增 AppID
      </el-button>
    </div>

    <!-- 统计 -->
    <div class="stats-bar">
      <span class="stats-count">共 <strong>{{ filteredAppIds.length }}</strong> 个应用</span>
      <span v-if="keyword" class="stats-hint">搜索：「{{ keyword }}」</span>
    </div>

    <!-- 列表 -->
    <div v-loading="loading" class="app-list">
      <div v-if="!loading && filteredAppIds.length === 0" class="empty-wrap">
        <el-empty description="暂无 AppID">
          <el-button type="primary" :icon="Plus" @click="openCreate">创建第一个 AppID</el-button>
        </el-empty>
      </div>

      <div
        v-for="item in filteredAppIds"
        :key="item.id"
        class="app-item"
        @click="openDetail(item)"
      >
        <div class="app-icon">
          <el-icon :size="22"><Key /></el-icon>
        </div>

        <div class="app-body">
          <div class="app-top">
            <h3 class="app-name">{{ item.name }}</h3>
            <span class="app-id-tag">{{ item.app_id }}</span>
            <span class="rules-count-tag">{{ item.test_rules?.length || 0 }} 条规则</span>
          </div>
          <p class="app-desc">{{ item.description || '暂无描述' }}</p>
          <div class="app-meta">
            <span>{{ item.created_at }}</span>
          </div>
        </div>

        <div class="app-actions" @click.stop>
          <el-tooltip content="查看详情" placement="top">
            <el-button circle size="small" :icon="View" @click="openDetail(item)" />
          </el-tooltip>
          <el-tooltip content="编辑" placement="top">
            <el-button circle size="small" type="primary" plain :icon="Edit" @click="openEdit(item)" />
          </el-tooltip>
          <el-tooltip content="删除" placement="top">
            <el-button circle size="small" type="danger" plain :icon="Delete" @click="handleDelete(item)" />
          </el-tooltip>
        </div>
      </div>
    </div>
  </div>

  <!-- 详情抽屉 -->
  <el-drawer
    v-model="drawerVisible"
    :title="currentApp?.name || 'AppID 详情'"
    size="520px"
    destroy-on-close
  >
    <template v-if="currentApp">
      <div class="drawer-meta">
        <span class="app-id-tag">{{ currentApp.app_id }}</span>
        <span class="rules-count-tag">{{ currentApp.test_rules?.length || 0 }} 条规则</span>
        <span class="drawer-time">{{ currentApp.created_at }}</span>
      </div>

      <div v-if="currentApp.description" class="drawer-section">
        <div class="section-label">描述</div>
        <p class="drawer-desc">{{ currentApp.description }}</p>
      </div>

      <div class="drawer-section">
        <div class="section-label">关联测试规则</div>
        <div v-if="currentApp.test_rules?.length" class="rule-tags">
          <span v-for="rule in currentApp.test_rules" :key="rule" class="rule-tag">{{ rule }}</span>
        </div>
        <p v-else class="drawer-empty">暂未关联测试规则</p>
      </div>

      <div class="drawer-footer">
        <el-button type="primary" :icon="Edit" @click="openEdit(currentApp)">编辑</el-button>
        <el-button type="danger" plain :icon="Delete" @click="handleDelete(currentApp)">删除</el-button>
      </div>
    </template>
  </el-drawer>

  <!-- 新增/编辑弹窗 -->
  <el-dialog
    v-model="dialogVisible"
    :title="isEditing ? '编辑 AppID' : '新增 AppID'"
    width="560px"
    destroy-on-close
  >
    <el-form ref="formRef" :model="form" :rules="formRules" label-position="top">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="AppID" prop="app_id">
            <el-input v-model="form.app_id" placeholder="例如：app-001" :disabled="isEditing" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="名称" prop="name">
            <el-input v-model="form.name" placeholder="应用名称" />
          </el-form-item>
        </el-col>
      </el-row>

      <el-form-item label="描述">
        <el-input v-model="form.description" type="textarea" :rows="2" placeholder="可选描述" />
      </el-form-item>

      <el-form-item label="测试规则（从规则库选取）">
        <el-select
          v-model="form.test_rules"
          multiple
          filterable
          :loading="rulesLoading"
          :disabled="rulesLoading"
          no-data-text="规则库为空，请先在「测试规则」页新增"
          placeholder="搜索并选择测试规则标题"
          style="width: 100%"
        >
          <el-option
            v-for="rule in rulePool"
            :key="rule.id"
            :label="ruleOptionLabel(rule)"
            :value="rule.rule_name"
          />
        </el-select>
        <div class="select-hint">
          已选 {{ form.test_rules.length }} 条规则
          <span v-if="!rulesLoading && rulePool.length === 0"> · 暂无可用规则</span>
        </div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" @click="handleSubmit">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.appids-page {
  padding: 24px 28px;
  max-width: 1000px;
  margin: 0 auto;
}

.page-desc {
  margin: 0 0 20px;
  font-size: 14px;
  color: #64748b;
}

.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  margin-bottom: 16px;
}

.search-input {
  max-width: 360px;
  flex: 1;
}

.search-input :deep(.el-input__wrapper) {
  border-radius: 10px;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06);
}

.add-btn {
  border-radius: 10px;
  padding: 10px 20px;
  flex-shrink: 0;
}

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

.app-list {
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

.app-item {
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

.app-item:hover {
  border-color: #cbd5e1;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.06);
  transform: translateY(-1px);
}

.app-icon {
  width: 48px;
  height: 48px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: #eef2ff;
  color: #4f46e5;
}

.app-body {
  flex: 1;
  min-width: 0;
}

.app-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}

.app-name {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: #0f172a;
}

.app-id-tag {
  padding: 2px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 500;
  background: #eef2ff;
  color: #4f46e5;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.rules-count-tag {
  padding: 2px 8px;
  border-radius: 6px;
  background: #f1f5f9;
  color: #64748b;
  font-size: 12px;
  font-weight: 500;
}

.app-desc {
  margin: 0 0 8px;
  font-size: 13px;
  color: #64748b;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.app-meta {
  font-size: 12px;
  color: #94a3b8;
}

.app-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
  opacity: 0.5;
  transition: opacity 0.15s;
}

.app-item:hover .app-actions {
  opacity: 1;
}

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

.drawer-empty {
  margin: 0;
  font-size: 14px;
  color: #94a3b8;
}

.rule-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.rule-tag {
  padding: 4px 12px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e8edf3;
  font-size: 13px;
  color: #334155;
}

.drawer-footer {
  display: flex;
  gap: 10px;
  padding-top: 16px;
  border-top: 1px solid #f1f5f9;
}

.select-hint {
  margin-top: 4px;
  font-size: 12px;
  color: #94a3b8;
}
</style>
