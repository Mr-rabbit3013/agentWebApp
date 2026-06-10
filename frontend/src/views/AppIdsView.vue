<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { Edit, Delete, Plus, Search, View, Key, Refresh, Top, Bottom } from '@element-plus/icons-vue'
import {
  fetchAppIdRules,
  createAppIdRule,
  updateAppIdRule,
  deleteAppIdRule,
  regenerateAppMatchSetup,
  type AppIdRule,
  type AppMatchSetup,
  type MatchSetupActionItem,
} from '@/api/appIds'
import { fetchGameRules, type GameRule } from '@/api/gameRules'
import { BTN_ENUM_LABELS } from '@/constants/automationEnums'

const appIds = ref<AppIdRule[]>([])
const rulePool = ref<GameRule[]>([])
const loading = ref(false)
const rulesLoading = ref(false)
const generatingMatchSetup = ref(false)
const keyword = ref('')

const btnOptions = Object.entries(BTN_ENUM_LABELS).map(([value, label]) => ({
  value,
  label: `${label} (${value})`,
}))

function formatBtn(command: string) {
  if (!command) return '—'
  const label = BTN_ENUM_LABELS[command]
  return label ? `${label}` : command
}

function emptyMatchSetup(): AppMatchSetup {
  return {
    protagonist_actions: [],
    supporting_actions: [],
    config: {},
    setup_title: '',
    setup_summary: '',
    verify_points: [],
    generated_at: '',
  }
}

function reindexActions(actions: MatchSetupActionItem[]) {
  actions.forEach((a, i) => {
    a.step = i + 1
  })
}

function addAction(actions: MatchSetupActionItem[]) {
  actions.push({ step: actions.length + 1, command: 'Btn_Ready', cards: [], purpose: '' })
}

function removeAction(actions: MatchSetupActionItem[], index: number) {
  actions.splice(index, 1)
  reindexActions(actions)
}

function moveAction(actions: MatchSetupActionItem[], index: number, dir: -1 | 1) {
  const next = index + dir
  if (next < 0 || next >= actions.length) return
  const tmp = actions[index]
  actions[index] = actions[next]
  actions[next] = tmp
  reindexActions(actions)
}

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

const hasMatchSetup = computed(
  () =>
    (form.match_setup.protagonist_actions?.length || 0) > 0 ||
    (form.match_setup.supporting_actions?.length || 0) > 0,
)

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
  role_count: 3,
  deck_count: 1 as 1 | 2,
  hand_size: 17,
  bottom_size: 3,
  test_rules: [] as string[],
  generate_match_setup: true,
  match_setup: emptyMatchSetup(),
})

function deckConfigPayload() {
  return {
    deck_count: form.deck_count,
    hand_size: form.hand_size,
    bottom_size: form.bottom_size,
  }
}

const formRules: FormRules = {
  app_id: [{ required: true, message: '请输入 AppID', trigger: 'blur' }],
  name: [{ required: true, message: '请输入名称', trigger: 'blur' }],
  role_count: [{ required: true, message: '请指定角色数量', trigger: 'change' }],
}

function applyMatchSetupFromRow(row?: AppMatchSetup | null) {
  const ms = row || emptyMatchSetup()
  form.match_setup = {
    ...emptyMatchSetup(),
    ...ms,
    protagonist_actions: [...(ms.protagonist_actions || [])],
    supporting_actions: [...(ms.supporting_actions || [])],
  }
}

function openCreate() {
  isEditing.value = false
  editingId.value = ''
  form.app_id = ''
  form.name = ''
  form.description = ''
  form.role_count = 3
  form.deck_count = 1
  form.hand_size = 17
  form.bottom_size = 3
  form.test_rules = []
  form.generate_match_setup = true
  applyMatchSetupFromRow(null)
  loadRulePool()
  dialogVisible.value = true
}

function openEdit(row: AppIdRule) {
  isEditing.value = true
  editingId.value = row.id
  form.app_id = row.app_id
  form.name = row.name
  form.description = row.description || ''
  form.role_count = row.role_count ?? 3
  form.deck_count = row.deck_config?.deck_count ?? 1
  form.hand_size = row.deck_config?.hand_size ?? 17
  form.bottom_size = row.deck_config?.bottom_size ?? 3
  form.test_rules = row.test_rules || []
  form.generate_match_setup = false
  applyMatchSetupFromRow(row.match_setup)
  loadRulePool()
  dialogVisible.value = true
  drawerVisible.value = false
}

async function handleRegenerateMatchSetup() {
  if (!form.test_rules.length) {
    ElMessage.warning('请先选择测试规则')
    return
  }
  if (!isEditing.value) {
    ElMessage.info('保存 AppID 后可重新生成，创建时将自动生成')
    return
  }
  generatingMatchSetup.value = true
  try {
    const { data } = await regenerateAppMatchSetup(editingId.value)
    applyMatchSetupFromRow(data.match_setup)
    ElMessage.success('已重新生成进局初始化配置')
  } catch (e: unknown) {
    const msg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    ElMessage.error(msg || 'AI 生成失败')
  } finally {
    generatingMatchSetup.value = false
  }
}

async function handleSubmit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  const autoGenerate = !isEditing.value && form.generate_match_setup && form.test_rules.length > 0

  generatingMatchSetup.value = autoGenerate

  try {
    if (isEditing.value) {
      await updateAppIdRule(editingId.value, {
        app_id: form.app_id,
        name: form.name,
        description: form.description,
        role_count: form.role_count,
        deck_config: deckConfigPayload(),
        test_rules: form.test_rules,
        match_setup: form.match_setup,
      })
      ElMessage.success('更新成功')
    } else {
      await createAppIdRule({
        app_id: form.app_id,
        name: form.name,
        description: form.description,
        role_count: form.role_count,
        deck_config: deckConfigPayload(),
        test_rules: form.test_rules,
        generate_match_setup: autoGenerate,
        match_setup: hasMatchSetup.value ? form.match_setup : undefined,
      })
      ElMessage.success(autoGenerate ? '创建成功，已生成进局初始化配置' : '创建成功')
    }
    dialogVisible.value = false
    await loadData()
  } catch (e: unknown) {
    const msg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    ElMessage.error(msg || '操作失败')
  } finally {
    generatingMatchSetup.value = false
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

    <div class="stats-bar">
      <span class="stats-count">共 <strong>{{ filteredAppIds.length }}</strong> 个应用</span>
      <span v-if="keyword" class="stats-hint">搜索：「{{ keyword }}」</span>
    </div>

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
            <span class="rules-count-tag">{{ item.role_count ?? 3 }} 角色</span>
            <span
              v-if="item.match_setup?.protagonist_actions?.length"
              class="setup-tag"
            >已配置进局初始化</span>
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

  <el-drawer
    v-model="drawerVisible"
    :title="currentApp?.name || 'AppID 详情'"
    size="560px"
    destroy-on-close
  >
    <template v-if="currentApp">
      <div class="drawer-meta">
        <span class="app-id-tag">{{ currentApp.app_id }}</span>
        <span class="rules-count-tag">{{ currentApp.test_rules?.length || 0 }} 条规则</span>
        <span class="rules-count-tag">{{ currentApp.role_count ?? 3 }} 角色</span>
        <span class="drawer-time">{{ currentApp.created_at }}</span>
      </div>

      <div class="drawer-section">
        <div class="section-label">角色数量</div>
        <p class="drawer-desc">本应用测试房间固定 {{ currentApp.role_count ?? 3 }} 个机器人，编号为 0 ~ {{ (currentApp.role_count ?? 3) - 1 }}</p>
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

      <div v-if="currentApp.match_setup" class="drawer-section">
        <div class="section-label">进局初始化</div>
        <p v-if="currentApp.match_setup.setup_summary" class="setup-summary">
          {{ currentApp.match_setup.setup_summary }}
        </p>

        <div class="setup-block">
          <div class="setup-block-title">测试主角执行动作</div>
          <p class="setup-block-hint">先手角色的初始化进入牌局逻辑（如斗地主中的地主、麻将中首个出牌者）</p>
          <ul v-if="currentApp.match_setup.protagonist_actions?.length" class="action-readonly-list">
            <li v-for="act in currentApp.match_setup.protagonist_actions" :key="'p-' + act.step">
              <span class="action-step">{{ act.step }}</span>
              <span class="action-cmd">{{ formatBtn(act.command) }}</span>
              <span class="action-purpose">{{ act.purpose || '—' }}</span>
            </li>
          </ul>
          <p v-else class="drawer-empty">暂无</p>
        </div>

        <div class="setup-block">
          <div class="setup-block-title">陪打配角执行动作</div>
          <p class="setup-block-hint">后手角色的前置配合逻辑，各配角共用同一套动作序列</p>
          <ul v-if="currentApp.match_setup.supporting_actions?.length" class="action-readonly-list">
            <li v-for="act in currentApp.match_setup.supporting_actions" :key="'s-' + act.step">
              <span class="action-step">{{ act.step }}</span>
              <span class="action-cmd">{{ formatBtn(act.command) }}</span>
              <span class="action-purpose">{{ act.purpose || '—' }}</span>
            </li>
          </ul>
          <p v-else class="drawer-empty">暂无</p>
        </div>
      </div>

      <div class="drawer-footer">
        <el-button type="primary" :icon="Edit" @click="openEdit(currentApp)">编辑</el-button>
        <el-button type="danger" plain :icon="Delete" @click="handleDelete(currentApp)">删除</el-button>
      </div>
    </template>
  </el-drawer>

  <el-dialog
    v-model="dialogVisible"
    :title="isEditing ? '编辑 AppID' : '新增 AppID'"
    width="720px"
    destroy-on-close
    :close-on-click-modal="!generatingMatchSetup"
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

      <el-form-item label="角色数量" prop="role_count">
        <el-input-number v-model="form.role_count" :min="2" :max="9" :step="1" />
        <div class="select-hint">
          测试房间机器人数量；角色编号为 0 ~ {{ form.role_count - 1 }}（如斗地主填 3，双扣填 4）
        </div>
      </el-form-item>

      <el-form-item label="发牌配置">
        <div class="deck-config-row">
          <span class="deck-config-label">牌副</span>
          <el-radio-group v-model="form.deck_count">
            <el-radio-button :value="1">一副 (54)</el-radio-button>
            <el-radio-button :value="2">两副 (108)</el-radio-button>
          </el-radio-group>
          <span class="deck-config-label">每人</span>
          <el-input-number v-model="form.hand_size" :min="1" :max="54" />
          <span class="deck-config-label">张 · 底牌</span>
          <el-input-number v-model="form.bottom_size" :min="0" :max="20" />
          <span class="deck-config-label">张</span>
        </div>
        <div class="select-hint">
          斗地主默认 1 副、3 人各 17 张 + 底牌 3 张；场景 init_hands 只写必要牌，Mock 组牌时自动补满
        </div>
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
          <span v-if="!isEditing && form.test_rules.length"> · 保存时将 AI 生成进局初始化配置</span>
        </div>
      </el-form-item>

      <div v-loading="generatingMatchSetup" class="match-setup-panel">
        <div class="match-setup-panel-head">
          <span class="match-setup-panel-title">进局初始化配置</span>
          <el-button
            v-if="isEditing"
            size="small"
            :icon="Refresh"
            :loading="generatingMatchSetup"
            :disabled="!form.test_rules.length"
            @click="handleRegenerateMatchSetup"
          >
            AI 重新生成
          </el-button>
        </div>

        <div class="setup-block">
          <div class="setup-block-title">测试主角执行动作</div>
          <p class="setup-block-hint">先手角色的初始化进入牌局逻辑；保存后由 protagonist_robot_id 对应机器人执行</p>
          <div v-for="(act, idx) in form.match_setup.protagonist_actions" :key="'ep-' + idx" class="action-edit-row">
            <span class="action-step-badge">{{ idx + 1 }}</span>
            <el-select v-model="act.command" filterable placeholder="操作" class="action-cmd-select">
              <el-option v-for="opt in btnOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
            </el-select>
            <el-input v-model="act.purpose" placeholder="说明（可选）" class="action-purpose-input" />
            <el-button circle size="small" :icon="Top" :disabled="idx === 0" @click="moveAction(form.match_setup.protagonist_actions, idx, -1)" />
            <el-button circle size="small" :icon="Bottom" :disabled="idx === form.match_setup.protagonist_actions.length - 1" @click="moveAction(form.match_setup.protagonist_actions, idx, 1)" />
            <el-button circle size="small" type="danger" plain :icon="Delete" @click="removeAction(form.match_setup.protagonist_actions, idx)" />
          </div>
          <el-button size="small" :icon="Plus" @click="addAction(form.match_setup.protagonist_actions)">添加步骤</el-button>
        </div>

        <div class="setup-block">
          <div class="setup-block-title">陪打配角执行动作</div>
          <p class="setup-block-hint">后手角色的前置配合逻辑；各配角机器人共用此序列，由调用方拆分派发</p>
          <div v-for="(act, idx) in form.match_setup.supporting_actions" :key="'es-' + idx" class="action-edit-row">
            <span class="action-step-badge">{{ idx + 1 }}</span>
            <el-select v-model="act.command" filterable placeholder="操作" class="action-cmd-select">
              <el-option v-for="opt in btnOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
            </el-select>
            <el-input v-model="act.purpose" placeholder="说明（可选）" class="action-purpose-input" />
            <el-button circle size="small" :icon="Top" :disabled="idx === 0" @click="moveAction(form.match_setup.supporting_actions, idx, -1)" />
            <el-button circle size="small" :icon="Bottom" :disabled="idx === form.match_setup.supporting_actions.length - 1" @click="moveAction(form.match_setup.supporting_actions, idx, 1)" />
            <el-button circle size="small" type="danger" plain :icon="Delete" @click="removeAction(form.match_setup.supporting_actions, idx)" />
          </div>
          <el-button size="small" :icon="Plus" @click="addAction(form.match_setup.supporting_actions)">添加步骤</el-button>
        </div>
      </div>
    </el-form>
    <template #footer>
      <el-button :disabled="generatingMatchSetup" @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="generatingMatchSetup" @click="handleSubmit">
        {{ generatingMatchSetup ? 'AI 生成配置中…' : '保存' }}
      </el-button>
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

.rules-count-tag,
.setup-tag {
  padding: 2px 8px;
  border-radius: 6px;
  background: #f1f5f9;
  color: #64748b;
  font-size: 12px;
  font-weight: 500;
}

.setup-tag {
  background: #ecfdf5;
  color: #059669;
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

.drawer-desc,
.setup-summary {
  margin: 0 0 12px;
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

.setup-block {
  margin-bottom: 16px;
  padding: 12px 14px;
  background: #f8fafc;
  border-radius: 10px;
  border: 1px solid #e8edf3;
}

.setup-block-title {
  font-size: 14px;
  font-weight: 600;
  color: #0f172a;
  margin-bottom: 4px;
}

.setup-block-hint {
  margin: 0 0 10px;
  font-size: 12px;
  color: #94a3b8;
  line-height: 1.5;
}

.action-readonly-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.action-readonly-list li {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 0;
  font-size: 13px;
  border-bottom: 1px dashed #e2e8f0;
}

.action-readonly-list li:last-child {
  border-bottom: none;
}

.action-step {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 12px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.action-cmd {
  font-weight: 500;
  color: #334155;
  min-width: 72px;
}

.action-purpose {
  color: #64748b;
  flex: 1;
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

.deck-config-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.deck-config-label {
  font-size: 13px;
  color: #64748b;
}

.match-setup-panel {
  margin-top: 8px;
  padding-top: 16px;
  border-top: 1px solid #f1f5f9;
}

.match-setup-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.match-setup-panel-title {
  font-size: 14px;
  font-weight: 600;
  color: #0f172a;
}

.action-edit-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.action-step-badge {
  width: 26px;
  text-align: center;
  font-size: 12px;
  font-weight: 600;
  color: #4f46e5;
  flex-shrink: 0;
}

.action-cmd-select {
  width: 200px;
}

.action-purpose-input {
  flex: 1;
  min-width: 140px;
}
</style>
