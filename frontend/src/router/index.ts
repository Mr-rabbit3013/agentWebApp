import { createRouter, createWebHistory } from 'vue-router'
import MainLayout from '@/layouts/MainLayout.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      component: MainLayout,
      redirect: '/dashboard',
      children: [
        {
          path: 'test-hall',
          name: 'TestHall',
          component: () => import('@/views/TestHallView.vue'),
          meta: { title: '测试大厅' },
        },
        {
          path: 'dashboard',
          name: 'Dashboard',
          component: () => import('@/views/DashboardView.vue'),
          meta: { title: '仪表盘' },
        },
        {
          path: 'test-history',
          name: 'TestHistory',
          component: () => import('@/views/TestHistoryView.vue'),
          meta: { title: '测试历史' },
        },
        {
          path: 'documents',
          name: 'Documents',
          component: () => import('@/views/DocumentsView.vue'),
          meta: { title: '工具文档' },
        },
        {
          path: 'rules',
          name: 'Rules',
          component: () => import('@/views/RulesView.vue'),
          meta: { title: '测试规则' },
        },
        {
          path: 'app-ids',
          name: 'AppIds',
          component: () => import('@/views/AppIdsView.vue'),
          meta: { title: 'AppID 管理' },
        },
        {
          path: 'model-configs',
          name: 'ModelConfigs',
          component: () => import('@/views/ModelConfigsView.vue'),
          meta: { title: '模型配置管理' },
        },
      ],
    },
  ],
})

router.afterEach((to) => {
  const title = (to.meta.title as string) || 'AgentWebApp'
  document.title = `${title} - AgentWebApp`
})

export default router