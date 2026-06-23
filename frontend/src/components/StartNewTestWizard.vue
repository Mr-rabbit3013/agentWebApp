<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Close } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import type { AppIdRule } from '@/api/appIds'
import { fetchAppIdRules } from '@/api/appIds'
import { fetchDevices, type ClientDevice } from '@/api/devices'
import {
  bindTestGroupScenarios,
  createTestGroupManually,
  fetchAppScenarioLibrary,
  fetchTestGroups,
  startTestGroup,
  type AppScenarioLibraryItem,
  type TestGroup,
} from '@/api/testGroups'
import {
  formatCardTypePlanLabel,
  formatStepCards,
  hasStepCards,
  savedScenarioPlaySteps,
  timelineStepLabel,
} from '@/utils/testGroupPlan'

const props = defineProps<{
  modelValue: boolean
  apps?: AppIdRule[]
}>()

const emit = defineEmits<{
  'update:modelValue': [boolean]
  started: [TestGroup]
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const step = ref(0)
const stepLoading = ref(false)
const localApps = ref<AppIdRule[]>([])
const selectedAppId = ref('')
const createdGroup = ref<TestGroup | null>(null)

const activeTestGroups = ref<TestGroup[]>([])

const manualGroupDevicesLoading = ref(false)
const manualGroupDevices = ref<ClientDevice[]>([])
const manualGroupKeyword = ref('')
const manualGroupStatusFilter = ref('')
const manualGroupSimFilter = ref<'all' | 'simulated' | 'real'>('all')
const manualGroupSelectedIds = ref<string[]>([])

const scenarioLibraryLoading = ref(false)
const scenarioLibrary = ref<AppScenarioLibraryItem[]>([])
const scenarioKeyword = ref('')
const scenarioFilterStatus = ref('')
const scenarioPickerActiveCaseId = ref('')
const scenarioSelectedIds = ref<string[]>([])
const scenarioPickerPreviewId = ref('')

const appsList = computed(() => (props.apps?.length ? props.apps : localApps.value))

const selectedApp = computed(() => appsList.value.find((a) => a.id === selectedAppId.value) || null)

const manualGroupRoleCount = computed(() => selectedApp.value?.role_count ?? 3)

const manualGroupAssignedDeviceIds = computed(() => {
  const ids = new Set<string>()
  for (const g of activeTestGroups.value) {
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

const manualGroupSelectedDevices = computed(() =>
  manualGroupSelectedIds.value
    .map((id) => manualGroupDevices.value.find((d) => d.device_id === id))
    .filter(Boolean) as ClientDevice[],
)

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

const selectedScenarioItems = computed(() =>
  scenarioSelectedIds.value
    .map((id) => scenarioLibrary.value.find((s) => s.id === id))
    .filter(Boolean) as AppScenarioLibraryItem[],
)

const dialogTitle = computed(() => {
  if (step.value === 0) return '开始新测试 · 选择编组'
  if (step.value === 1) return `开始新测试 · 选择场景${createdGroup.value ? ` · ${createdGroup.value.name}` : ''}`
  return '开始新测试 · 确认并开始'
})

const dialogWidth = computed(() => (step.value === 1 ? '1180px' : step.value === 0 ? '860px' : '640px'))

function isSimulatedDevice(device: ClientDevice) {
  if (device.extra?.simulated) return true
  const id = (device.device_id || '').toLowerCase()
  return id.startsWith('mock-robot') || id.startsWith('virtual-robot')
}

function deviceEffectiveConnectionStatus(device: ClientDevice) {
  if (isSimulatedDevice(device)) return 'connected'
  return device.connection_status || device.status || 'offline'
}

function isManualGroupDeviceDisabled(device: ClientDevice) {
  if (manualGroupAssignedDeviceIds.value.has(device.device_id)) return true
  const st = deviceEffectiveConnectionStatus(device)
  if (!['connected', 'connecting'].includes(st)) return true
  if (
    manualGroupSelectedIds.value.length >= manualGroupRoleCount.value
    && !manualGroupSelectedIds.value.includes(device.device_id)
  ) {
    return true
  }
  return false
}

function toggleManualGroupDevice(deviceId: string, checked: boolean) {
  if (checked) {
    if (manualGroupSelectedIds.value.includes(deviceId)) return
    if (manualGroupSelectedIds.value.length >= manualGroupRoleCount.value) {
      ElMessage.warning(`最多选择 ${manualGroupRoleCount.value} 台机器人`)
      return
    }
    manualGroupSelectedIds.value = [...manualGroupSelectedIds.value, deviceId]
  } else {
    manualGroupSelectedIds.value = manualGroupSelectedIds.value.filter((id) => id !== deviceId)
  }
}

function onManualGroupRowClick(device: ClientDevice) {
  if (isManualGroupDeviceDisabled(device) && !manualGroupSelectedIds.value.includes(device.device_id)) {
    return
  }
  toggleManualGroupDevice(
    device.device_id,
    !manualGroupSelectedIds.value.includes(device.device_id),
  )
}

function removeManualGroupSelection(deviceId: string) {
  manualGroupSelectedIds.value = manualGroupSelectedIds.value.filter((id) => id !== deviceId)
}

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

async function loadActiveTestGroups() {
  const list: TestGroup[] = []
  for (const app of appsList.value) {
    try {
      const { data } = await fetchTestGroups(app.id, false)
      list.push(...data)
    } catch {
      /* ignore per-app failure */
    }
  }
  activeTestGroups.value = list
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

function resetWizard() {
  step.value = 0
  stepLoading.value = false
  createdGroup.value = null
  manualGroupKeyword.value = ''
  manualGroupStatusFilter.value = ''
  manualGroupSimFilter.value = 'all'
  manualGroupSelectedIds.value = []
  scenarioKeyword.value = ''
  scenarioFilterStatus.value = ''
  scenarioPickerActiveCaseId.value = ''
  scenarioSelectedIds.value = []
  scenarioPickerPreviewId.value = ''
  scenarioLibrary.value = []
}

async function initWizard() {
  resetWizard()
  if (!props.apps?.length) {
    try {
      const { data } = await fetchAppIdRules()
      localApps.value = data || []
    } catch {
      localApps.value = []
    }
  }
  if (!selectedAppId.value && appsList.value.length) {
    selectedAppId.value = appsList.value[0].id
  }
  await loadActiveTestGroups()
  await loadManualGroupDevices()
}

async function handleCreateGroup() {
  if (!selectedAppId.value) {
    ElMessage.warning('请选择测试应用')
    return
  }
  if (manualGroupSelectedIds.value.length !== manualGroupRoleCount.value) {
    ElMessage.warning(`请选择 ${manualGroupRoleCount.value} 台机器人`)
    return
  }
  stepLoading.value = true
  try {
    const { data: group } = await createTestGroupManually({
      app_id: selectedAppId.value,
      device_ids: [...manualGroupSelectedIds.value],
    })
    createdGroup.value = group
    ElMessage.success(`测试组「${group.name}」已创建`)
    await loadActiveTestGroups()
    scenarioSelectedIds.value = []
    await loadScenarioLibrary()
    initScenarioPickerAfterLoad()
    step.value = 1
  } catch (e: unknown) {
    const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    ElMessage.error(detail || '创建测试组失败')
    await loadActiveTestGroups()
  } finally {
    stepLoading.value = false
  }
}

async function handleBindScenarios() {
  const group = createdGroup.value
  if (!group) return
  if (!scenarioSelectedIds.value.length) {
    ElMessage.warning('请至少选择一个测试场景')
    return
  }
  const payload = scenarioSelectedIds.value.map((id) => {
    const item = scenarioLibrary.value.find((s) => s.id === id)
    return { test_scenario_id: id, test_case_id: item?.test_case_id || '' }
  })
  stepLoading.value = true
  try {
    const { data: updated } = await bindTestGroupScenarios(group.id, payload)
    createdGroup.value = updated
    ElMessage.success(`已绑定 ${payload.length} 个测试场景`)
    step.value = 2
  } catch (e: unknown) {
    const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    ElMessage.error(detail || '绑定失败')
  } finally {
    stepLoading.value = false
  }
}

async function handleStartTest() {
  const group = createdGroup.value
  if (!group) return
  if (!(group.bound_scenarios?.length || group.test_scenario_id)) {
    ElMessage.warning('请先绑定测试场景')
    return
  }
  if (group.status !== 'ready') {
    ElMessage.warning(
      `测试组未满桌或未就绪（${group.member_count}/${group.role_count} 台，状态 ${group.status}）`,
    )
    return
  }
  stepLoading.value = true
  try {
    const { data } = await startTestGroup(group.id)
    ElMessage.success(data.message || '测试已开始')
    visible.value = false
    emit('started', data.group || group)
  } catch (e: unknown) {
    const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    ElMessage.error(detail || '启动失败')
  } finally {
    stepLoading.value = false
  }
}

function handleCancel() {
  visible.value = false
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) void initWizard()
  },
)

watch(selectedAppId, () => {
  manualGroupSelectedIds.value = []
})
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="dialogTitle"
    :width="dialogWidth"
    :close-on-click-modal="false"
    destroy-on-close
    class="start-new-test-wizard"
  >
    <el-steps :active="step" finish-status="success" align-center class="wizard-steps">
      <el-step title="编组" description="应用与机器人" />
      <el-step title="场景" description="用例与场景" />
      <el-step title="开始" description="确认启动" />
    </el-steps>

    <!-- Step 0: 应用 + 手动编组 -->
    <div v-show="step === 0" v-loading="manualGroupDevicesLoading" class="manual-group-picker-body">
      <div class="wizard-app-row">
        <label for="wizard-app-select">测试应用</label>
        <el-select
          id="wizard-app-select"
          v-model="selectedAppId"
          placeholder="选择应用"
          class="wizard-app-select"
        >
          <el-option v-for="app in appsList" :key="app.id" :label="app.name" :value="app.id" />
        </el-select>
      </div>

      <p v-if="selectedApp" class="manual-group-picker-hint">
        需要选择 {{ manualGroupRoleCount }} 台机器人 · 按选择顺序分配绑定编号 0~{{ manualGroupRoleCount - 1 }}
      </p>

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
          <el-option v-for="st in manualGroupStatusOptions" :key="st" :label="st" :value="st" />
        </el-select>
        <el-radio-group v-model="manualGroupSimFilter" size="small" class="manual-group-picker-mode">
          <el-radio-button value="all">全部</el-radio-button>
          <el-radio-button value="real">真实</el-radio-button>
          <el-radio-button value="simulated">模拟</el-radio-button>
        </el-radio-group>
      </div>

      <div v-if="manualGroupSelectedDevices.length" class="manual-group-selected-panel">
        <div class="manual-group-selected-head">
          <span>已选 {{ manualGroupSelectedIds.length }}/{{ manualGroupRoleCount }}</span>
          <span class="manual-group-selected-tip">按选择顺序分配 role_id</span>
        </div>
        <ul class="manual-group-selected-list">
          <li v-for="(device, idx) in manualGroupSelectedDevices" :key="device.device_id">
            <code>{{ idx }}</code>
            <span class="manual-group-selected-name">{{ device.device_name || device.device_id }}</span>
            <span class="manual-group-selected-id">{{ device.device_id }}</span>
            <button type="button" class="manual-group-remove-btn" @click="removeManualGroupSelection(device.device_id)">
              <el-icon><Close /></el-icon>
            </button>
          </li>
        </ul>
      </div>

      <div class="manual-group-list-head">
        <span>可选机器人（{{ filteredManualGroupDevices.length }}）</span>
      </div>

      <div v-if="filteredManualGroupDevices.length" class="manual-group-list">
        <label
          v-for="device in filteredManualGroupDevices"
          :key="device.device_id"
          class="manual-group-row"
          :class="{
            selected: manualGroupSelectedIds.includes(device.device_id),
            disabled: isManualGroupDeviceDisabled(device) && !manualGroupSelectedIds.includes(device.device_id),
          }"
          @click="onManualGroupRowClick(device)"
        >
          <el-checkbox
            :model-value="manualGroupSelectedIds.includes(device.device_id)"
            :disabled="isManualGroupDeviceDisabled(device) && !manualGroupSelectedIds.includes(device.device_id)"
            @update:model-value="(v: boolean) => toggleManualGroupDevice(device.device_id, v)"
            @click.stop
          />
          <div class="manual-group-row-main">
            <div class="manual-group-row-title">
              <span class="manual-group-name">{{ device.device_name || device.device_id }}</span>
              <span v-if="device.extra?.simulated" class="manual-group-tag">模拟</span>
              <span
                v-if="manualGroupAssignedDeviceIds.has(device.device_id)"
                class="manual-group-tag manual-group-tag--busy"
              >已编组</span>
              <span class="manual-group-status">{{ deviceEffectiveConnectionStatus(device) }}</span>
            </div>
            <p class="manual-group-meta">{{ device.device_id }} · {{ device.ip || '—' }}</p>
          </div>
        </label>
      </div>
      <p v-else-if="!manualGroupDevicesLoading" class="manual-group-empty">
        {{ manualGroupDevices.length ? '无匹配机器人，请调整筛选条件' : '暂无已注册机器人' }}
      </p>
    </div>

    <!-- Step 1: 场景选择 -->
    <div v-show="step === 1" v-loading="scenarioLibraryLoading" class="scenario-picker-body">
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
              <el-option v-for="st in scenarioStatusFilterOptions" :key="st" :label="st" :value="st" />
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
                  v-for="s in scenarioPickerPreviewTimeline"
                  :key="s.id"
                  class="scenario-picker-preview-step"
                >
                  <span class="scenario-picker-preview-step-no">第 {{ s.step }} 步</span>
                  <span class="scenario-picker-preview-step-who">{{ timelineStepLabel(s) }}</span>
                  <span v-if="hasStepCards(s.cards)" class="scenario-picker-preview-step-cards">
                    {{ formatStepCards(s.cards) }}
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

    <!-- Step 2: 确认 -->
    <div v-show="step === 2" class="wizard-confirm">
      <div class="wizard-confirm-block">
        <h4>测试组</h4>
        <ul class="wizard-confirm-list">
          <li>名称：{{ createdGroup?.name || '—' }}</li>
          <li>应用：{{ selectedApp?.name || selectedAppId }}</li>
          <li>机器人：{{ createdGroup?.member_count }}/{{ createdGroup?.role_count }} 台</li>
        </ul>
      </div>
      <div class="wizard-confirm-block">
        <h4>机器人绑定</h4>
        <ul class="wizard-confirm-list">
          <li v-for="m in createdGroup?.members || []" :key="m.device_id">
            <code>{{ m.role_id }}</code> ← {{ m.device_name || m.device_id }}
          </li>
        </ul>
      </div>
      <div class="wizard-confirm-block">
        <h4>绑定场景（{{ selectedScenarioItems.length }}）</h4>
        <ul class="wizard-confirm-list">
          <li v-for="sc in selectedScenarioItems" :key="sc.id">
            {{ sc.test_case_title }} · {{ sc.title || '测试场景' }}
          </li>
        </ul>
      </div>
    </div>

    <template #footer>
      <el-button @click="handleCancel">取消</el-button>
      <template v-if="step === 0">
        <el-button
          type="primary"
          :loading="stepLoading"
          :disabled="manualGroupSelectedIds.length !== manualGroupRoleCount || !selectedAppId"
          @click="handleCreateGroup"
        >
          创建编组并继续（{{ manualGroupSelectedIds.length }}/{{ manualGroupRoleCount }}）
        </el-button>
      </template>
      <template v-else-if="step === 1">
        <el-button
          type="primary"
          :loading="stepLoading"
          :disabled="!scenarioSelectedIds.length"
          @click="handleBindScenarios"
        >
          绑定场景并继续（{{ scenarioSelectedIds.length }}）
        </el-button>
      </template>
      <template v-else>
        <el-button type="primary" :loading="stepLoading" @click="handleStartTest">
          开始测试
        </el-button>
      </template>
    </template>
  </el-dialog>
</template>

<style scoped>
@import '@/styles/start-new-test-wizard.css';
</style>
