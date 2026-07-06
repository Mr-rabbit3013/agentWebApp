<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, Refresh, WarningFilled } from '@element-plus/icons-vue'
import {
  fetchTestDataStats,
  purgeTestData,
  type TestDataStats,
} from '@/api/systemSettings'

const loading = ref(false)
const purging = ref(false)
const stats = ref<TestDataStats>({
  test_cases: 0,
  test_scenarios: 0,
  test_groups: 0,
  card_type_played: 0,
  running_test_groups: 0,
})

async function loadStats() {
  loading.value = true
  try {
    const { data } = await fetchTestDataStats()
    stats.value = data
  } catch {
    ElMessage.warning('加载测试数据统计失败')
  } finally {
    loading.value = false
  }
}

async function confirmPurge() {
  if (stats.value.running_test_groups > 0) {
    ElMessage.warning('仍有测试组正在运行，请先在测试大厅停止测试后再清理')
    return
  }

  const total =
    stats.value.test_cases +
    stats.value.test_scenarios +
    stats.value.test_groups +
    stats.value.card_type_played
  if (total <= 0) {
    ElMessage.info('当前没有可清理的测试数据')
    return
  }

  try {
    await ElMessageBox.confirm(
      '此操作将永久删除所有测试用例、测试场景、测试组及牌局运行/归档记录，且不可恢复。AppID、模型配置、文档与设备注册不受影响。',
      '确认清理全部测试数据？',
      {
        type: 'warning',
        confirmButtonText: '确认清理',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      },
    )
    await ElMessageBox.prompt('请输入「确认清理」以继续', '二次确认', {
      confirmButtonText: '执行清理',
      cancelButtonText: '取消',
      inputPattern: /^确认清理$/,
      inputErrorMessage: '请输入「确认清理」',
      confirmButtonClass: 'el-button--danger',
    })
  } catch {
    return
  }

  purging.value = true
  try {
    const { data } = await purgeTestData()
    ElMessage.success(data.message || '测试数据已清理')
    await loadStats()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } } }
    ElMessage.error(err?.response?.data?.detail || '清理失败')
  } finally {
    purging.value = false
  }
}

onMounted(() => {
  loadStats()
})
</script>

<template>
  <div class="settings-page" v-loading="loading || purging">
    <div class="page-card">
      <div class="page-header">
        <div>
          <h2 class="page-title">系统设置</h2>
          <p class="page-desc">管理平台级配置与数据维护操作</p>
        </div>
        <el-button :icon="Refresh" @click="loadStats">刷新统计</el-button>
      </div>

      <div class="form-section danger-section">
        <div class="section-header">
          <el-icon class="danger-icon"><WarningFilled /></el-icon>
          <span class="section-title">测试数据清理</span>
        </div>
        <p class="section-desc">
          清理所有测试用例、测试场景、测试组，以及牌局运行/归档数据和造牌去重记录。不会删除 AppID、模型配置、工具文档与机器人设备。
        </p>

        <el-alert
          v-if="stats.running_test_groups > 0"
          type="warning"
          :closable="false"
          show-icon
          class="running-alert"
          :title="`当前有 ${stats.running_test_groups} 个测试组正在运行，需先停止后才能清理`"
        />

        <div class="stats-grid">
          <div class="stat-item">
            <span class="stat-label">测试用例</span>
            <span class="stat-value">{{ stats.test_cases }}</span>
          </div>
          <div class="stat-item">
            <span class="stat-label">测试场景</span>
            <span class="stat-value">{{ stats.test_scenarios }}</span>
          </div>
          <div class="stat-item">
            <span class="stat-label">测试组</span>
            <span class="stat-value">{{ stats.test_groups }}</span>
          </div>
          <div class="stat-item">
            <span class="stat-label">造牌去重记录</span>
            <span class="stat-value">{{ stats.card_type_played }}</span>
          </div>
        </div>

        <el-button type="danger" :icon="Delete" :loading="purging" @click="confirmPurge">
          清理全部测试数据
        </el-button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.settings-page {
  padding: 24px;
  min-height: 100%;
}

.page-card {
  max-width: 880px;
  margin: 0 auto;
  background: #fff;
  border-radius: 12px;
  border: 1px solid #e5e7eb;
  padding: 28px 32px;
}

.page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 28px;
}

.page-title {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
  color: #0f172a;
}

.page-desc {
  margin: 6px 0 0;
  font-size: 14px;
  color: #64748b;
}

.form-section {
  border-top: 1px solid #f1f5f9;
  padding-top: 24px;
}

.section-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.section-title {
  font-size: 16px;
  font-weight: 600;
  color: #0f172a;
}

.section-desc {
  margin: 0 0 20px;
  font-size: 14px;
  line-height: 1.6;
  color: #64748b;
}

.danger-section {
  border: 1px solid #fecaca;
  border-radius: 10px;
  padding: 20px 24px;
  background: #fffbfb;
}

.danger-icon {
  color: #ef4444;
  font-size: 18px;
}

.running-alert {
  margin-bottom: 16px;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}

.stat-item {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 14px 16px;
}

.stat-label {
  display: block;
  font-size: 12px;
  color: #94a3b8;
  margin-bottom: 6px;
}

.stat-value {
  font-size: 24px;
  font-weight: 700;
  color: #0f172a;
}

@media (max-width: 768px) {
  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
