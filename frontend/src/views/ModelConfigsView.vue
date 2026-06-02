<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { fetchModelConfigs, createModelConfig, updateModelConfig, type ModelConfig } from '@/api/modelConfigs'

const configs = ref<ModelConfig[]>([])
const currentId = ref('')
const saving = ref(false)
const loading = ref(false)
const originalMaskedKey = ref('')

const form = reactive({
  name: '',
  provider: 'openai',
  model: '',
  api_key: '',
  base_url: '',
  organization: '',
  temperature: 0.7,
  max_tokens: 128000,
  top_p: 1,
  frequency_penalty: 0,
  presence_penalty: 0,
  timeout_seconds: 60,
  description: '',
  is_default: false,
  is_active: true,
})

const providerOptions = [
  { label: 'OpenAI', value: 'openai' },
  { label: 'Azure OpenAI', value: 'azure' },
  { label: '自定义（兼容 OpenAI）', value: 'custom' },
]

async function loadData() {
  loading.value = true
  try {
    const { data } = await fetchModelConfigs()
    configs.value = data
    if (data.length > 0) {
      const first = data[0]
      currentId.value = first.id
      form.name = first.name
      form.provider = first.provider
      form.model = first.model
      form.api_key = first.api_key_masked || ''
      originalMaskedKey.value = first.api_key_masked || ''
      form.base_url = first.base_url
      form.organization = first.organization
      form.temperature = first.temperature
      form.max_tokens = first.max_tokens
      form.top_p = first.top_p
      form.frequency_penalty = first.frequency_penalty
      form.presence_penalty = first.presence_penalty
      form.timeout_seconds = first.timeout_seconds
      form.description = first.description
      form.is_default = first.is_default
      form.is_active = first.is_active
    }
  } catch {
    ElMessage.warning('加载配置失败')
  } finally {
    loading.value = false
  }
}

function switchConfig(id: string) {
  const cfg = configs.value.find((c) => c.id === id)
  if (!cfg) return
  currentId.value = cfg.id
  form.name = cfg.name
  form.provider = cfg.provider
  form.model = cfg.model
  form.api_key = cfg.api_key_masked || ''
  originalMaskedKey.value = cfg.api_key_masked || ''
  form.base_url = cfg.base_url
  form.organization = cfg.organization
  form.temperature = cfg.temperature
  form.max_tokens = cfg.max_tokens
  form.top_p = cfg.top_p
  form.frequency_penalty = cfg.frequency_penalty
  form.presence_penalty = cfg.presence_penalty
  form.timeout_seconds = cfg.timeout_seconds
  form.description = cfg.description
  form.is_default = cfg.is_default
  form.is_active = cfg.is_active
}

async function handleSave() {
  if (!form.model) {
    ElMessage.warning('请填写模型 ID')
    return
  }

  const payload = {
    name: form.name || form.model,
    provider: form.provider,
    model: form.model,
    base_url: form.base_url,
    organization: form.organization,
    temperature: form.temperature,
    max_tokens: form.max_tokens,
    top_p: form.top_p,
    frequency_penalty: form.frequency_penalty,
    presence_penalty: form.presence_penalty,
    timeout_seconds: form.timeout_seconds,
    description: form.description,
    is_default: form.is_default,
    is_active: form.is_active,
  }

  saving.value = true
  try {
    let saved: ModelConfig
    if (currentId.value) {
      const updatePayload = { ...payload } as Record<string, unknown>
      if (form.api_key && form.api_key !== originalMaskedKey.value) {
        updatePayload.api_key = form.api_key
      }
      const { data } = await updateModelConfig(currentId.value, updatePayload)
      saved = data
    } else {
      if (!form.api_key) {
        ElMessage.warning('请填写 API Key')
        saving.value = false
        return
      }
      const { data } = await createModelConfig({ ...payload, api_key: form.api_key })
      saved = data
    }
    currentId.value = saved.id
    ElMessage.success('保存成功')
    await loadData()
    switchConfig(saved.id)
  } catch {
    ElMessage.error('保存失败')
  } finally {
    saving.value = false
  }
}

async function handleNew() {
  currentId.value = ''
  form.name = ''
  form.provider = 'openai'
  form.model = ''
  form.api_key = ''
  originalMaskedKey.value = ''
  form.base_url = ''
  form.organization = ''
  form.temperature = 0.7
  form.max_tokens = 128000
  form.top_p = 1
  form.frequency_penalty = 0
  form.presence_penalty = 0
  form.timeout_seconds = 60
  form.description = ''
  form.is_default = false
  form.is_active = true
}

onMounted(() => loadData())
</script>

<template>
  <div class="config-page">
    <div class="page-header">
      <div>
        <h2>模型配置</h2>
        <p class="page-desc">配置大模型接入参数：API Key、模型 ID 及 OpenAI 兼容参数，保存后生效</p>
      </div>
      <div class="header-right">
        <el-select
          v-if="configs.length > 0"
          v-model="currentId"
          placeholder="选择已有配置"
          style="width: 220px"
          @change="switchConfig"
        >
          <el-option
            v-for="cfg in configs"
            :key="cfg.id"
            :label="`${cfg.name}（${cfg.model}）`"
            :value="cfg.id"
          />
        </el-select>
        <el-button type="primary" @click="handleNew">新建配置</el-button>
      </div>
    </div>

    <div v-loading="loading" class="form-wrapper">
      <div class="form-card">
        <!-- Section: 连接信息 -->
        <div class="form-section">
          <div class="section-header">
            <span class="section-dot" />
            <span class="section-title">连接信息</span>
          </div>

          <el-row :gutter="20">
            <el-col :span="12">
              <div class="field">
                <label class="field-label">配置名称</label>
                <el-input v-model="form.name" placeholder="例如：生产环境" />
              </div>
            </el-col>
            <el-col :span="6">
              <div class="field">
                <label class="field-label">提供商</label>
                <el-select v-model="form.provider" style="width: 100%">
                  <el-option v-for="opt in providerOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
                </el-select>
              </div>
            </el-col>
            <el-col :span="6">
              <div class="field">
                <label class="field-label"><span class="field-required">*</span> 模型 ID</label>
                <el-input v-model="form.model" placeholder="gpt-4o-mini" />
              </div>
            </el-col>
          </el-row>

          <el-row :gutter="20">
            <el-col :span="12">
              <div class="field">
                <label class="field-label">
                  <span v-if="!currentId" class="field-required">*</span>
                  API Key
                  <span v-if="currentId" class="field-hint">（留空则不修改）</span>
                </label>
                <el-input
                  v-model="form.api_key"
                  type="password"
                  show-password
                  placeholder="sk-..."
                  autocomplete="new-password"
                />
              </div>
            </el-col>
            <el-col :span="12">
              <div class="field">
                <label class="field-label">Base URL
                  <span class="field-hint">（可选）</span>
                </label>
                <el-input v-model="form.base_url" placeholder="https://api.openai.com/v1" />
              </div>
            </el-col>
          </el-row>

          <el-row :gutter="20">
            <el-col :span="12">
              <div class="field">
                <label class="field-label">Organization ID
                  <span class="field-hint">（可选）</span>
                </label>
                <el-input v-model="form.organization" placeholder="org-..." />
              </div>
            </el-col>
            <el-col :span="12">
              <div class="field">
                <label class="field-label">描述
                  <span class="field-hint">（可选）</span>
                </label>
                <el-input v-model="form.description" placeholder="备注用途、环境等" />
              </div>
            </el-col>
          </el-row>
        </div>

        <!-- Section: 模型参数 -->
        <div class="form-section">
          <div class="section-header">
            <span class="section-dot" />
            <span class="section-title">模型参数</span>
          </div>

          <el-row :gutter="20">
            <el-col :span="8">
              <div class="field">
                <label class="field-label">Temperature</label>
                <el-input-number v-model="form.temperature" :min="0" :max="2" :step="0.1" :precision="1" style="width: 100%" />
                <span class="field-hint">值越高输出越随机，0~2</span>
              </div>
            </el-col>
            <el-col :span="8">
              <div class="field">
                <label class="field-label">Max Tokens</label>
                <el-input-number v-model="form.max_tokens" :min="1" :max="128000" :step="256" style="width: 100%" />
                <span class="field-hint">单次回复最大长度</span>
              </div>
            </el-col>
            <el-col :span="8">
              <div class="field">
                <label class="field-label">Top P</label>
                <el-input-number v-model="form.top_p" :min="0" :max="1" :step="0.05" :precision="2" style="width: 100%" />
                <span class="field-hint">核采样概率阈值，0~1</span>
              </div>
            </el-col>
          </el-row>

          <el-row :gutter="20">
            <el-col :span="8">
              <div class="field">
                <label class="field-label">Frequency Penalty</label>
                <el-input-number v-model="form.frequency_penalty" :min="-2" :max="2" :step="0.1" :precision="1" style="width: 100%" />
                <span class="field-hint">降低重复词，-2~2</span>
              </div>
            </el-col>
            <el-col :span="8">
              <div class="field">
                <label class="field-label">Presence Penalty</label>
                <el-input-number v-model="form.presence_penalty" :min="-2" :max="2" :step="0.1" :precision="1" style="width: 100%" />
                <span class="field-hint">鼓励新话题，-2~2</span>
              </div>
            </el-col>
            <el-col :span="8">
              <div class="field">
                <label class="field-label">超时（秒）</label>
                <el-input-number v-model="form.timeout_seconds" :min="5" :max="600" :step="5" style="width: 100%" />
                <span class="field-hint">请求超时时间</span>
              </div>
            </el-col>
          </el-row>
        </div>

        <!-- Section: 开关 -->
        <div class="form-section switches-section">
          <el-checkbox v-model="form.is_default" class="switch-item">设为默认配置</el-checkbox>
          <el-checkbox v-model="form.is_active" class="switch-item">启用</el-checkbox>
        </div>

        <!-- 保存按钮 -->
        <div class="form-actions">
          <el-button type="primary" size="large" :loading="saving" @click="handleSave">
            {{ currentId ? '保存修改' : '保存配置' }}
          </el-button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.config-page {
  padding: 24px 32px;
  max-width: 860px;
  margin: 0 auto;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 24px;
}

.page-header h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  color: #0f172a;
}

.page-desc {
  margin: 4px 0 0;
  font-size: 13px;
  color: #94a3b8;
}

.header-right {
  display: flex;
  gap: 10px;
  flex-shrink: 0;
}

.form-wrapper {
  min-height: 200px;
}

.form-card {
  background: #fff;
  border: 1px solid #e8edf3;
  border-radius: 14px;
  padding: 28px 28px 20px;
}

.form-section {
  margin-bottom: 24px;
}

.section-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 18px;
}

.section-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #3b82f6;
  flex-shrink: 0;
}

.section-title {
  font-size: 15px;
  font-weight: 600;
  color: #0f172a;
}

.field {
  margin-bottom: 18px;
}

.field-label {
  display: block;
  margin-bottom: 6px;
  font-size: 13px;
  font-weight: 500;
  color: #475569;
}

.field-required {
  color: #ef4444;
  margin-right: 2px;
}

.field-hint {
  font-weight: 400;
  color: #94a3b8;
  font-size: 12px;
}

.switches-section {
  display: flex;
  align-items: center;
  gap: 24px;
  padding: 12px 0;
  border-top: 1px solid #f1f5f9;
  border-bottom: 1px solid #f1f5f9;
}

.switch-item {
  margin: 0;
  font-size: 14px;
  color: #334155;
}

.form-actions {
  display: flex;
  justify-content: flex-end;
  padding-top: 16px;
}

.form-actions .el-button {
  padding: 10px 32px;
  border-radius: 10px;
  font-size: 15px;
}

.el-input-number {
  width: 100%;
}

.el-row {
  margin-bottom: 0;
}
</style>