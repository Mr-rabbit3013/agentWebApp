<script setup lang="ts">
import { computed, toRef, watch } from 'vue'
import type { TestGroup, TestGroupPlan, TestGroupRunRecord } from '@/api/testGroups'
import { formatAutomationCards } from '@/constants/automationEnums'
import HistoryRobotEventCard from '@/components/HistoryRobotEventCard.vue'
import {
  useTestGroupHistory,
  recordTitle,
  recordStatusLabel,
  sourceLabel,
  statusTagLabel,
  skipReasonLabel,
  isSkippedEvent,
  eventSeqLabel,
  resolveSnapshotImageUrl,
  runRecordKey,
} from '@/composables/useTestGroupHistory'

const props = withDefaults(
  defineProps<{
    plan: TestGroupPlan | null
    group: TestGroup | null
    records: TestGroupRunRecord[]
    showTitle?: boolean
  }>(),
  { showTitle: true },
)

const planRef = toRef(props, 'plan')
const groupRef = toRef(props, 'group')
const recordsRef = computed(() => props.records)

const {
  viewMode,
  selectedEventId,
  robotProfiles,
  snapshotLoadState,
  bindSnapshotImg,
  onSnapshotLoad,
  onSnapshotError,
  resetSnapshotLoadStates,
  syncExpandedRecords,
  isRecordExpanded,
  toggleRecord,
  selectEvent,
  eventsForRecord,
  robotsForRecord,
  maxRobotEventsInRecord,
  robotEventAtRow,
} = useTestGroupHistory(planRef, groupRef, recordsRef)

watch(
  recordsRef,
  () => {
    resetSnapshotLoadStates()
    selectedEventId.value = ''
    syncExpandedRecords(true)
  },
  { immediate: true },
)

watch(viewMode, (mode) => {
  if (mode === 'robots') syncExpandedRecords(true)
})
</script>

<template>
  <section class="test-group-history-panel">
    <h4 v-if="showTitle" class="test-group-history-section-title">出牌过程</h4>

    <div v-if="robotProfiles.length" class="test-group-history-legend">
      <span
        v-for="robot in robotProfiles"
        :key="robot.key"
        class="test-group-history-robot-chip"
        :style="{ borderColor: robot.color, color: robot.color }"
      >
        {{ robot.label }}
        <template v-if="robot.deviceName || robot.deviceId">
          · {{ robot.deviceName || robot.deviceId }}
        </template>
      </span>
    </div>

    <p v-if="records.length" class="test-group-history-hint">
      共 {{ records.length }} 条轮次记录 · 默认「机器人维度」全展开，可切换「事件线」按全局顺序查看
    </p>

    <ul v-if="records.length" class="test-group-history-records">
      <li
        v-for="(record, idx) in records"
        :key="runRecordKey(record, idx)"
        class="test-group-history-record"
      >
        <button
          type="button"
          class="test-group-history-record-head"
          @click="toggleRecord(record, idx)"
        >
          <span>{{ recordTitle(record, idx) }}</span>
          <span class="test-group-history-record-status">{{ recordStatusLabel(record.status) }}</span>
        </button>

        <div v-if="isRecordExpanded(record, idx)" class="test-group-history-record-body">
          <div class="test-group-history-view-tabs">
            <button
              type="button"
              :class="['test-group-history-view-tab', { active: viewMode === 'events' }]"
              @click="viewMode = 'events'"
            >
              事件线
            </button>
            <button
              type="button"
              :class="['test-group-history-view-tab', { active: viewMode === 'robots' }]"
              @click="viewMode = 'robots'"
            >
              机器人维度
            </button>
          </div>

          <template v-if="eventsForRecord(record, idx).length">
            <div v-if="viewMode === 'events'" class="history-event-layout">
              <ol class="history-event-timeline">
                <li
                  v-for="ev in eventsForRecord(record, idx)"
                  :key="ev.id"
                  :class="[
                    'history-event-item',
                    {
                      active: selectedEventId === ev.id,
                      'is-skipped': isSkippedEvent(ev),
                    },
                  ]"
                  @click="selectEvent(ev.id)"
                >
                  <div
                    class="history-event-dot"
                    :class="{ skipped: isSkippedEvent(ev) }"
                    :style="isSkippedEvent(ev)
                      ? {}
                      : { borderColor: ev.robot.color, background: selectedEventId === ev.id ? ev.robot.color : '#fff' }"
                  />
                  <div class="history-event-body" :class="{ 'is-skipped': isSkippedEvent(ev) }">
                    <div v-if="isSkippedEvent(ev)" class="history-event-skip-banner">
                      <span class="history-event-skip-icon" aria-hidden="true">⏭</span>
                      {{ skipReasonLabel(ev.skipReason) }}
                    </div>
                    <div class="history-event-head">
                      <span
                        class="history-robot-badge"
                        :style="{ background: `${ev.robot.color}18`, color: ev.robot.color, borderColor: `${ev.robot.color}55` }"
                      >
                        {{ ev.robot.label }}
                      </span>
                      <span v-if="ev.robot.deviceId" class="history-event-device">
                        <code>{{ ev.robot.deviceId }}</code>
                        <span v-if="ev.robot.deviceName"> · {{ ev.robot.deviceName }}</span>
                      </span>
                      <span class="history-event-seq">{{ eventSeqLabel(ev) }}</span>
                      <span class="history-event-status" :class="ev.status">{{ statusTagLabel(ev.status) }}</span>
                    </div>
                    <div class="history-event-action">
                      <span class="history-event-source">{{ sourceLabel(ev.source) }}</span>
                      <strong>{{ ev.actionLabel }}</strong>
                    </div>
                    <p v-if="ev.cards.length" class="history-event-cards">
                      {{ formatAutomationCards(ev.cards) }}
                    </p>
                    <p v-if="ev.cardType" class="history-event-meta">牌型 {{ ev.cardType }}</p>
                    <p v-if="ev.purpose" class="history-event-meta">{{ ev.purpose }}</p>
                    <p v-if="ev.compareResult && !isSkippedEvent(ev)" class="history-event-compare">比对：{{ ev.compareResult }}</p>
                    <div
                      v-if="selectedEventId === ev.id && (ev.beforeUrl || ev.afterUrl)"
                      class="history-event-shots"
                    >
                      <div class="history-event-shot">
                        <span class="history-event-shot-label">执行前</span>
                        <img
                          v-if="ev.beforeUrl"
                          :src="resolveSnapshotImageUrl(ev.beforeUrl)"
                          alt="执行前"
                          class="history-event-shot-img"
                        >
                        <span v-else class="history-event-shot-empty">无</span>
                      </div>
                      <div class="history-event-shot">
                        <span class="history-event-shot-label">执行后</span>
                        <img
                          v-if="ev.afterUrl"
                          :src="resolveSnapshotImageUrl(ev.afterUrl)"
                          alt="执行后"
                          class="history-event-shot-img"
                        >
                        <span v-else class="history-event-shot-empty">无</span>
                      </div>
                    </div>
                  </div>
                </li>
              </ol>
              <p class="history-event-hint">点击事件可展开该次出牌的前后截图</p>
            </div>

            <div v-else class="history-robot-round">
              <div
                v-if="robotsForRecord(record, idx).length"
                class="history-robot-grid"
                :style="{ '--robot-cols': robotsForRecord(record, idx).length }"
              >
                <div class="history-robot-grid-heads">
                  <header
                    v-for="robot in robotsForRecord(record, idx)"
                    :key="`head-${robot.key}`"
                    class="history-robot-grid-head"
                    :style="{ borderTopColor: robot.color }"
                  >
                    <span
                      class="history-robot-badge history-robot-badge--lg"
                      :style="{ background: `${robot.color}18`, color: robot.color, borderColor: `${robot.color}55` }"
                    >
                      {{ robot.label }}
                    </span>
                    <span v-if="robot.deviceId" class="history-robot-device">
                      <code>{{ robot.deviceId }}</code>
                    </span>
                    <span v-if="robot.deviceName" class="history-robot-device-name">{{ robot.deviceName }}</span>
                  </header>
                </div>

                <template v-if="maxRobotEventsInRecord(record, idx) > 0">
                  <div
                    v-for="rowIdx in maxRobotEventsInRecord(record, idx)"
                    :key="`row-${rowIdx}`"
                    class="history-robot-grid-row"
                  >
                    <div
                      v-for="robot in robotsForRecord(record, idx)"
                      :key="`${robot.key}-${rowIdx}`"
                      class="history-robot-grid-cell"
                    >
                      <HistoryRobotEventCard
                        v-if="robotEventAtRow(record, idx, robot.key, rowIdx - 1)"
                        :ev="robotEventAtRow(record, idx, robot.key, rowIdx - 1)!"
                        :row-idx="rowIdx"
                        :source-label="sourceLabel"
                        :status-label="statusTagLabel"
                        :skip-reason-label="skipReasonLabel"
                        :resolve-image-url="resolveSnapshotImageUrl"
                        :snapshot-state="snapshotLoadState"
                        :bind-snapshot-img="bindSnapshotImg"
                        :on-snapshot-load="onSnapshotLoad"
                        :on-snapshot-error="onSnapshotError"
                      />
                      <div v-else class="history-robot-event-card history-robot-event-card--empty">
                        <span class="history-robot-event-empty-label">本轮无第 {{ rowIdx }} 次出牌</span>
                      </div>
                    </div>
                  </div>
                </template>
                <p v-else class="history-robot-grid-empty">该轮暂无出牌记录</p>
              </div>
            </div>
          </template>
          <p v-else class="test-group-history-empty">该轮暂无已执行的事件</p>
        </div>
      </li>
    </ul>
    <p v-else class="test-group-history-empty">暂无出牌记录，任务运行后将在此展示事件线与机器人维度</p>
  </section>
</template>

<style scoped>
@import '@/styles/test-group-history.css';
</style>
