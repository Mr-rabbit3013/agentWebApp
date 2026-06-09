<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { fetchDashboardStats, type Device } from '@/api/dashboard'
import { unregisterDevice } from '@/api/devices'
import { useAppStore } from '@/stores/app'

const appStore = useAppStore()
const loading = ref(true)
const unregisteringId = ref('')
const stats = ref({
  total_devices: 0,
  online_devices: 0,
  offline_devices: 0,
})
const devices = ref<Device[]>([])
const currentPage = ref(1)
const totalPages = ref(1)
const pageSize = 10

const onlineRate = computed(() => {
  if (stats.value.total_devices === 0) return 0
  return Math.round((stats.value.online_devices / stats.value.total_devices) * 100)
})

async function loadStats() {
  loading.value = true
  try {
    const { data } = await fetchDashboardStats(currentPage.value, pageSize)
    stats.value = {
      total_devices: data.total_devices,
      online_devices: data.online_devices,
      offline_devices: data.offline_devices,
    }
    devices.value = data.devices
    totalPages.value = data.total_pages
    appStore.setApiStatus('online')
  } catch {
    appStore.setApiStatus('offline')
  } finally {
    loading.value = false
  }
}

function handlePageChange(page: number) {
  currentPage.value = page
  loadStats()
}

function isOnline(row: Device) {
  if (row.status === 'connected' || row.status === 'connecting') return true
  return row.connection_status === 'connected' || row.connection_status === 'connecting'
}

function statusTagType(row: Device) {
  if (isOnline(row)) return 'success'
  if (row.status === 'error') return 'danger'
  if (row.status === 'unregistered') return 'info'
  return 'warning'
}

function statusText(row: Device) {
  const map: Record<string, string> = {
    offline: '离线',
    connecting: '连接中',
    connected: '已连接',
    error: '异常',
    unregistered: '已解除注册',
  }
  if (map[row.status]) return map[row.status]
  if (isOnline(row)) return '在线'
  return row.status || '未知'
}

function connText(row: Device) {
  const map: Record<string, string> = {
    disconnected: '未连接',
    connecting: '连接中',
    connected: '已连接',
    error: '异常',
  }
  return map[row.connection_status] || row.connection_status || '—'
}

function displayName(row: Device) {
  return row.device_name?.trim() || row.device_id
}

async function handleUnregister(row: Device) {
  try {
    await ElMessageBox.confirm(
      `确定解除注册设备「${displayName(row)}」？将结束对应子进程并标记为已解除注册。`,
      '解除注册',
      { type: 'warning', confirmButtonText: '解除注册', cancelButtonText: '取消' },
    )
  } catch {
    return
  }

  unregisteringId.value = row.device_id
  try {
    const { data } = await unregisterDevice(row.device_id)
    ElMessage.success(data.message || '已解除注册')
    await loadStats()
  } catch (err: unknown) {
    const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
    ElMessage.error(typeof msg === 'string' ? msg : '解除注册失败')
  } finally {
    unregisteringId.value = ''
  }
}

function canUnregister(row: Device) {
  return row.status !== 'unregistered'
}

onMounted(() => {
  loadStats()
})
</script>

<template>
  <div class="dashboard">
    <el-row :gutter="20" class="stats-row">
      <el-col :span="8">
        <el-card shadow="never" class="stat-card stat-total" v-loading="loading">
          <div class="stat-icon">
            <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>
          </div>
          <div class="stat-info">
            <span class="stat-label">设备总数</span>
            <span class="stat-value">{{ stats.total_devices }}</span>
          </div>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card shadow="never" class="stat-card stat-online" v-loading="loading">
          <div class="stat-icon">
            <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>
          </div>
          <div class="stat-info">
            <span class="stat-label">在线设备</span>
            <span class="stat-value">{{ stats.online_devices }}</span>
          </div>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card shadow="never" class="stat-card stat-offline" v-loading="loading">
          <div class="stat-icon">
            <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="12" cy="12" r="10"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/></svg>
          </div>
          <div class="stat-info">
            <span class="stat-label">离线设备</span>
            <span class="stat-value">{{ stats.offline_devices }}</span>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" class="rate-card" v-loading="loading">
      <div class="rate-header">
        <span>在线率</span>
        <span class="rate-percent">{{ onlineRate }}%</span>
      </div>
      <el-progress
        :percentage="onlineRate"
        :stroke-width="12"
        :color="onlineRate > 60 ? '#22c55e' : onlineRate > 30 ? '#f59e0b' : '#ef4444'"
      />
    </el-card>

    <el-card shadow="never" class="table-card">
      <template #header>
        <div class="table-header">
          <span class="table-title">RPA 客户端设备</span>
          <el-button size="small" :loading="loading" @click="loadStats">刷新</el-button>
        </div>
      </template>
      <el-table :data="devices" v-loading="loading" stripe empty-text="暂无设备，请先由客户端调用注册接口">
        <el-table-column label="设备名称" min-width="120">
          <template #default="{ row }">{{ displayName(row) }}</template>
        </el-table-column>
        <el-table-column prop="device_id" label="设备 ID" min-width="140" show-overflow-tooltip />
        <el-table-column prop="ip" label="IP" width="130" />
        <el-table-column prop="port" label="端口" width="72" align="center" />
        <el-table-column prop="target_id" label="Target ID" min-width="120" show-overflow-tooltip />
        <el-table-column label="数据库状态" width="110" align="center">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row)" size="small">{{ statusText(row) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="连接状态" width="96" align="center">
          <template #default="{ row }">{{ connText(row) }}</template>
        </el-table-column>
        <el-table-column label="子进程 PID" width="96" align="center">
          <template #default="{ row }">{{ row.subprocess_pid ?? '—' }}</template>
        </el-table-column>
        <el-table-column prop="last_seen_at" label="最后活跃" width="160" />
        <el-table-column prop="last_error" label="最近错误" min-width="160" show-overflow-tooltip />
        <el-table-column label="操作" width="110" fixed="right" align="center">
          <template #default="{ row }">
            <el-button
              v-if="canUnregister(row)"
              type="danger"
              link
              size="small"
              :loading="unregisteringId === row.device_id"
              @click="handleUnregister(row)"
            >
              解除注册
            </el-button>
            <span v-else class="muted-text">—</span>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination-wrap">
        <el-pagination
          v-model:current-page="currentPage"
          :page-size="pageSize"
          :total="stats.total_devices"
          :pager-count="5"
          background
          layout="prev, pager, next"
          @current-change="handlePageChange"
        />
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.dashboard {
  max-width: 1400px;
}

.stats-row {
  margin-bottom: 20px;
}

.stat-card {
  border-radius: 12px;
  border: 1px solid #e2e8f0;
}

.stat-card :deep(.el-card__body) {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 20px 24px;
}

.stat-icon {
  width: 56px;
  height: 56px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.stat-total .stat-icon {
  background: #dbeafe;
  color: #3b82f6;
}

.stat-online .stat-icon {
  background: #dcfce7;
  color: #22c55e;
}

.stat-offline .stat-icon {
  background: #fee2e2;
  color: #ef4444;
}

.stat-info {
  display: flex;
  flex-direction: column;
}

.stat-label {
  font-size: 13px;
  color: #64748b;
}

.stat-value {
  font-size: 28px;
  font-weight: 700;
  color: #0f172a;
}

.rate-card {
  margin-bottom: 20px;
  border-radius: 12px;
  border: 1px solid #e2e8f0;
}

.rate-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
  font-size: 14px;
  color: #475569;
}

.rate-percent {
  font-weight: 700;
  font-size: 18px;
  color: #0f172a;
}

.table-card {
  border-radius: 12px;
  border: 1px solid #e2e8f0;
}

.table-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.table-title {
  font-weight: 600;
  font-size: 15px;
}

.pagination-wrap {
  display: flex;
  justify-content: center;
  margin-top: 20px;
}

.muted-text {
  color: #94a3b8;
  font-size: 12px;
}
</style>
