<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { TestGroup, TestGroupHistory, TestGroupHistoryEntry, TestGroupPlan, TestGroupStepResult } from '@/api/testGroups'
import TestGroupHistoryPanel from '@/components/TestGroupHistoryPanel.vue'
import {
  buildFullPlayTimeline,
  formatCardTypePlanLabel,
  formatStepCards,
  fullPlaySourceLabel,
  hasStepCards,
  timelineStepLabel,
} from '@/utils/testGroupPlan'
import { formatAutomationBtn } from '@/constants/automationEnums'

const props = defineProps<{
  history: TestGroupHistory | null
  group: TestGroup | null
  loading?: boolean
}>()

const selectedKey = ref('')

const navEntries = computed(() => props.history?.entries || [])

const selectedEntry = computed((): TestGroupHistoryEntry | null => {
  if (!navEntries.value.length) return null
  const hit = navEntries.value.find((e) => e.key === selectedKey.value)
  return hit || navEntries.value[navEntries.value.length - 1]
})

const historyRecords = computed(() => selectedEntry.value?.run_records || [])

const planForPanel = computed((): TestGroupPlan | null => {
  const h = props.history
  if (!h) return null
  return {
    group_id: h.group_id,
    group_name: h.group_name,
    group_status: h.group_status,
    scenario_round_index: 0,
    deal_round_index: 0,
    rounds_per_scenario: 1,
    current_deal_round_no: 0,
    make_deal_rules: '',
    role_devices: h.role_devices || {},
    scenarios: [],
  }
})

const scriptTimeline = computed(() =>
  buildFullPlayTimeline(selectedEntry.value?.full_play_sequence || []),
)

const stepResults = computed(() => selectedEntry.value?.step_results || [])

function getStepResult(stepNo: number): TestGroupStepResult | null {
  return stepResults.value.find((s) => s.step === stepNo) || null
}

function stepStatusLabel(status?: string): string {
  if (status === 'done') return '已执行'
  if (status === 'failed') return '失败'
  if (status === 'skipped') return '已跳过'
  if (status === 'current') return '执行中'
  return status || '待执行'
}

function stepStatusClass(status?: string): string {
  if (status === 'done') return 'is-done'
  if (status === 'failed') return 'is-failed'
  if (status === 'skipped') return 'is-skipped'
  if (status === 'current') return 'is-current'
  return 'is-pending'
}

function selectEntry(key: string) {
  selectedKey.value = key
}

watch(
  navEntries,
  (list) => {
    if (!list.length) {
      selectedKey.value = ''
      return
    }
    if (!list.some((e) => e.key === selectedKey.value)) {
      selectedKey.value = list[list.length - 1].key
    }
  },
  { immediate: true },
)
</script>

<template>
  <div v-loading="loading" class="test-group-history-tab">
    <template v-if="navEntries.length">
      <div class="test-group-history-tab-layout">
        <aside class="test-group-history-nav">
          <h4 class="test-group-history-nav-title">已完成记录</h4>
          <ul class="test-group-history-nav-list">
            <li
              v-for="entry in navEntries"
              :key="entry.key"
              class="test-group-history-nav-item"
              :class="{ active: selectedKey === entry.key, 'is-stale': entry.data_lost }"
              @click="selectEntry(entry.key)"
            >
              <div class="test-group-history-nav-item-head">
                <span class="test-group-history-nav-idx">{{ entry.scenario_index + 1 }}</span>
                <strong class="test-group-history-nav-scenario">{{ entry.scenario_title }}</strong>
              </div>
              <p v-if="entry.test_case_title" class="test-group-history-nav-case">
                {{ entry.test_case_title }}
              </p>
              <div class="test-group-history-nav-meta">
                <span class="test-group-history-nav-round">第 {{ entry.deal_round_no }} 轮</span>
                <span v-if="entry.data_lost" class="test-group-history-nav-stale">执行数据丢失</span>
                <span v-else class="test-group-history-nav-status">{{ entry.status === 'failed' ? '失败' : '已完成' }}</span>
              </div>
            </li>
          </ul>
        </aside>

        <main v-if="selectedEntry" class="test-group-history-detail">
          <header class="test-group-history-detail-head">
            <div>
              <h4 class="test-group-history-detail-title">{{ selectedEntry.scenario_title }}</h4>
              <p v-if="selectedEntry.test_case_title" class="test-group-history-detail-sub">
                {{ selectedEntry.test_case_title }} · 第 {{ selectedEntry.deal_round_no }} 轮组牌
                <template v-if="selectedEntry.play_script_end?.extension_lead_actor">
                  · 续出主角 {{ selectedEntry.play_script_end.extension_lead_actor }} 号
                </template>
              </p>
            </div>
            <span class="test-group-history-detail-badge">
              场景 #{{ selectedEntry.scenario_index + 1 }}
            </span>
          </header>

          <div v-if="selectedEntry.data_lost" class="test-group-history-stale-banner">
            该轮已跑完，但归档里只有占位步骤（pending）且 runtime 缓存已被清空，事件线与截图无法恢复，需重新跑测。
          </div>

          <section v-if="scriptTimeline.length" class="test-group-history-script">
            <h5 class="test-group-history-section-title">执行步骤与逻辑</h5>
            <p class="test-group-history-section-hint">
              牌型：{{ formatCardTypePlanLabel(selectedEntry.card_type_plan?.type || '') }}
              · 共 {{ scriptTimeline.length }} 步
              <template v-if="selectedEntry.data_lost"> · 以下为剧本步骤，无实际执行记录</template>
            </p>
            <ol class="test-group-history-script-list">
              <li
                v-for="step in scriptTimeline"
                :key="step.id"
                class="test-group-history-script-item"
                :class="stepStatusClass(getStepResult(step.step)?.status)"
              >
                <div class="test-group-history-script-item-head">
                  <span class="test-group-history-script-no">第 {{ step.step }} 步</span>
                  <span class="test-group-history-script-who">{{ timelineStepLabel(step) }}</span>
                  <span class="test-group-history-script-source">{{ fullPlaySourceLabel(step.source) }}</span>
                  <span
                    class="test-group-history-script-status"
                    :class="stepStatusClass(getStepResult(step.step)?.status)"
                  >
                    {{ stepStatusLabel(getStepResult(step.step)?.status) }}
                  </span>
                </div>
                <div class="test-group-history-script-action">
                  <strong>{{ formatAutomationBtn(step.action || step.command || '') }}</strong>
                  <span v-if="hasStepCards(step.cards)" class="test-group-history-script-cards">
                    {{ formatStepCards(step.cards) }}
                  </span>
                </div>
                <p v-if="step.purpose || step.note" class="test-group-history-script-purpose">
                  {{ step.purpose || step.note }}
                </p>
                <p
                  v-if="getStepResult(step.step)?.compare_result"
                  class="test-group-history-script-compare"
                >
                  比对：{{ getStepResult(step.step)?.compare_result }}
                </p>
                <p
                  v-if="getStepResult(step.step)?.auto_skipped && getStepResult(step.step)?.auto_reason"
                  class="test-group-history-script-skip"
                >
                  跳过：{{ getStepResult(step.step)?.auto_reason }}
                </p>
              </li>
            </ol>
          </section>

          <TestGroupHistoryPanel
            v-if="!selectedEntry.data_lost"
            :plan="planForPanel"
            :group="group"
            :records="historyRecords"
            :show-title="true"
          />
        </main>
      </div>
    </template>
    <p v-else-if="!loading" class="test-group-history-tab-empty">
      暂无已完成的场景记录。场景跑完后点「刷新历史」查看；运行中的任务仅展示已归档轮次。
    </p>
  </div>
</template>

<style scoped>
@import '@/styles/test-group-history-tab.css';
</style>
