<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { fetchDashboardStats, type Device } from '@/api/dashboard'
import { useAppStore } from '@/stores/app'

const appStore = useAppStore()
const loading = ref(true)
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

const statusTagType = (status: string) => (status === 'online' ? 'success' : 'danger')
const statusText = (status: string) => (status === 'online' ? '在线' : '离线')

onMounted(() => {
  loadStats()
})
</script>

<template>
  <div class="dashboard">
    <!-- 统计卡片 -->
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

    <!-- 在线率进度 -->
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

    <!-- 设备列表 -->
    <el-card shadow="never" class="table-card">
      <template #header>
        <span class="table-title">设备列表</span>
      </template>
      <el-table :data="devices" v-loading="loading" stripe empty-text="暂无设备数据">
        <el-table-column prop="name" label="设备名称" min-width="140" />
        <el-table-column prop="hostname" label="主机名" min-width="140" />
        <el-table-column prop="ip" label="IP 地址" width="150" />
        <el-table-column prop="os" label="操作系统" width="120" />
        <el-table-column label="状态" width="80" align="center">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" size="small">{{ statusText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="cpu_usage" label="CPU" width="80" align="center">
          <template #default="{ row }">{{ row.cpu_usage }}%</template>
        </el-table-column>
        <el-table-column prop="memory_usage" label="内存" width="80" align="center">
          <template #default="{ row }">{{ row.memory_usage }}%</template>
        </el-table-column>
      </el-table>

      <!-- 分页 -->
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
  max-width: 1200px;
}

/* 统计卡片 */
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

/* 在线率 */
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

/* 设备列表 */
.table-card {
  border-radius: 12px;
  border: 1px solid #e2e8f0;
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
</style>