<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { DataAnalysis, Document, Setting, ChatDotRound, List, Collection } from '@element-plus/icons-vue'

const route = useRoute()
const router = useRouter()

function navigate(path: string) {
  router.push(path)
}
</script>

<template>
  <el-container class="layout">
    <el-aside width="250px" class="aside">
      <!-- 品牌标识 -->
      <div class="brand">
        <span class="brand-title">AgentWebApp</span>
        <span class="brand-subtitle">大模型测试平台</span>
      </div>

      <!-- 上部导航 -->
      <div class="nav-top">
        <div
          :class="['nav-item', { active: route.path === '/task-center' }]"
          @click="navigate('/task-center')"
        >
          <el-icon><List /></el-icon>
          <span>任务中心</span>
        </div>
        <div
          :class="['nav-item', { active: route.path === '/case-management' }]"
          @click="navigate('/case-management')"
        >
          <el-icon><Collection /></el-icon>
          <span>用例管理</span>
        </div>
        <div
          :class="['nav-item', { active: route.path === '/test-hall' }]"
          @click="navigate('/test-hall')"
        >
          <el-icon><ChatDotRound /></el-icon>
          <span>测试大厅</span>
        </div>
        <div
          :class="['nav-item', { active: route.path === '/dashboard' }]"
          @click="navigate('/dashboard')"
        >
          <el-icon><DataAnalysis /></el-icon>
          <span>仪表盘</span>
        </div>
      </div>

      <!-- 底部导航：文档管理 + 系统管理 -->
      <div class="nav-bottom">
        <!-- 文档管理（折叠） -->
        <el-menu
          class="sub-menu"
          text-color="#cbd5e1"
          active-text-color="#ffffff"
          background-color="transparent"
        >
          <el-sub-menu index="docs-group">
            <template #title>
              <el-icon><Document /></el-icon>
              <span>文档管理</span>
            </template>
            <el-menu-item index="/documents" @click="navigate('/documents')">
              工具文档
            </el-menu-item>
            <el-menu-item index="/rules" @click="navigate('/rules')">
              测试规则
            </el-menu-item>
          </el-sub-menu>
        </el-menu>

        <!-- 系统管理（折叠） -->
        <el-menu
          class="sub-menu"
          text-color="#cbd5e1"
          active-text-color="#ffffff"
          background-color="transparent"
        >
          <el-sub-menu index="sys-group">
            <template #title>
              <el-icon><Setting /></el-icon>
              <span>系统管理</span>
            </template>
            <el-menu-item index="/app-ids" @click="navigate('/app-ids')">
              AppID 管理
            </el-menu-item>
            <el-menu-item index="/model-configs" @click="navigate('/model-configs')">
              模型配置管理
            </el-menu-item>
            <el-menu-item index="/system-settings" @click="navigate('/system-settings')">
              系统设置
            </el-menu-item>
          </el-sub-menu>
        </el-menu>
      </div>
    </el-aside>

    <el-container>
      <el-header class="header">
        <h1>{{ route.meta.title || 'AgentWebApp' }}</h1>
      </el-header>
      <el-main class="main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout {
  min-height: 100vh;
}

/* ---- 左侧侧边栏 ---- */
.aside {
  background: #0f172a;
  color: #e2e8f0;
  border-right: 1px solid #1e293b;
  display: flex;
  flex-direction: column;
}

.brand {
  padding: 24px 20px 16px;
  border-bottom: 1px solid #1e293b;
  flex-shrink: 0;
}

.brand-title {
  display: block;
  font-size: 19px;
  font-weight: 700;
  color: #fff;
}

.brand-subtitle {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  color: #94a3b8;
}

/* ---- 上部导航 ---- */
.nav-top {
  padding: 8px;
  flex-shrink: 0;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  height: 44px;
  margin: 2px 0;
  border-radius: 8px;
  font-size: 14px;
  color: #cbd5e1;
  cursor: pointer;
  user-select: none;
  transition: background 0.15s, color 0.15s;
}

.nav-item:hover {
  background: rgba(255, 255, 255, 0.08);
  color: #fff;
}

.nav-item.active {
  background: linear-gradient(135deg, #3b82f6, #6366f1);
  color: #fff;
}

/* ---- 底部导航 ---- */
.nav-bottom {
  margin-top: auto;
  padding: 0 4px 8px;
  flex-shrink: 0;
}

.sub-menu {
  border-right: none !important;
  background: transparent;
}

.sub-menu :deep(.el-sub-menu__title) {
  color: #cbd5e1;
  font-size: 14px;
  height: 44px;
  line-height: 44px;
  margin: 2px 4px;
  border-radius: 8px;
}

.sub-menu :deep(.el-sub-menu__title):hover {
  background: rgba(255, 255, 255, 0.08);
  color: #fff;
}

.sub-menu :deep(.el-menu .el-menu-item) {
  min-width: auto;
  padding-left: 56px !important;
  font-size: 13px;
  height: 38px;
  line-height: 38px;
  margin: 1px 8px;
  border-radius: 6px;
  color: #94a3b8;
}

.sub-menu :deep(.el-menu .el-menu-item:hover) {
  color: #fff;
  background: rgba(255, 255, 255, 0.06);
}

.sub-menu :deep(.el-menu .el-menu-item.is-active) {
  color: #fff;
  background: rgba(59, 130, 246, 0.2);
}

/* ---- 右侧内容 ---- */
.header {
  display: flex;
  align-items: center;
  background: #fff;
  border-bottom: 1px solid #e5e7eb;
  padding: 0 24px;
  height: 56px;
}

.header h1 {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  color: #0f172a;
}

.main {
  background: #f1f5f9;
  padding: 0;
}
</style>