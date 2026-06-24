<script setup lang="ts">
import { formatAutomationCards } from '@/constants/automationEnums'

export interface HistoryRobotEvent {
  id: string
  step: number
  actionLabel: string
  cards: string[]
  cardType: string
  source: string
  purpose: string
  status: string
  compareResult: string
  beforeUrl: string
  afterUrl: string
  autoSkipped?: boolean
  skipReason?: string
  isSetup?: boolean
  setupOrder?: number
}

const props = defineProps<{
  ev: HistoryRobotEvent
  rowIdx: number
  sourceLabel: (source: string) => string
  statusLabel: (status: string) => string
  skipReasonLabel?: (reason: string) => string
  resolveImageUrl: (url: string) => string
  snapshotState: (eventId: string, kind: 'before' | 'after') => 'loading' | 'loaded' | 'error'
  bindSnapshotImg: (el: Element | null, eventId: string, kind: 'before' | 'after') => void
  onSnapshotLoad: (eventId: string, kind: 'before' | 'after') => void
  onSnapshotError: (eventId: string, kind: 'before' | 'after') => void
}>()

function isSkipped() {
  return props.ev.status === 'skipped' || !!props.ev.autoSkipped
}

function skipHint() {
  if (props.skipReasonLabel) return props.skipReasonLabel(props.ev.skipReason || '')
  return props.ev.skipReason || '未实际上报，系统自动标记跳过'
}

function stepLabel() {
  if (props.ev.isSetup) return `进房 · ${props.ev.actionLabel}`
  return `全局第 ${props.ev.step} 步`
}
</script>

<template>
  <article class="history-robot-event-card" :class="{ 'is-skipped': isSkipped() }">
    <div v-if="isSkipped()" class="history-robot-skip-banner" :title="skipHint()">
      <span class="history-robot-skip-icon" aria-hidden="true">⏭</span>
      <span class="history-robot-skip-text">{{ skipHint() }}</span>
    </div>
    <div class="history-robot-slot history-robot-slot--head">
      <span class="history-robot-event-index">#{{ rowIdx }}</span>
      <span class="history-robot-event-step">{{ stepLabel() }}</span>
      <span class="history-event-status" :class="ev.status">{{ statusLabel(ev.status) }}</span>
    </div>
    <div class="history-robot-slot history-robot-slot--action" :class="{ 'is-skipped': isSkipped() }">
      <span class="history-event-source">{{ sourceLabel(ev.source) }}</span>
      <strong class="history-robot-action-text" :title="ev.actionLabel">{{ ev.actionLabel }}</strong>
    </div>
    <div class="history-robot-slot history-robot-slot--cards">
      <p
        v-if="ev.cards.length"
        class="history-event-cards history-event-cards--robot"
        :title="formatAutomationCards(ev.cards)"
      >
        {{ formatAutomationCards(ev.cards) }}
      </p>
      <p v-else class="history-robot-cards-empty">—</p>
    </div>
    <div class="history-robot-slot history-robot-slot--meta" :title="ev.cardType || ''">
      <span class="history-robot-slot-label">牌型</span>
      <span class="history-robot-slot-value">{{ ev.cardType || '—' }}</span>
    </div>
    <div class="history-robot-slot history-robot-slot--purpose" :title="ev.purpose || ''">
      <span class="history-robot-slot-label">说明</span>
      <span class="history-robot-slot-value">{{ ev.purpose || '—' }}</span>
    </div>
    <div class="history-robot-slot history-robot-slot--compare" :title="isSkipped() ? skipHint() : (ev.compareResult || '')">
      <span class="history-robot-slot-label">比对</span>
      <span class="history-robot-slot-value" :class="{ 'is-skipped': isSkipped() }">
        {{ isSkipped() ? '已跳过' : (ev.compareResult || '—') }}
      </span>
    </div>
    <div class="history-robot-slot history-robot-slot--shots" :class="{ 'is-skipped': isSkipped() }">
      <div v-if="ev.isSetup && !ev.afterUrl" class="history-robot-skip-shots">
        <span>进房 RPC 无截图</span>
      </div>
      <div v-else-if="ev.isSetup && ev.afterUrl" class="history-event-shots history-event-shots--robot history-event-shots--setup">
        <div class="history-event-shot history-event-shot--robot history-event-shot--setup-full">
          <span class="history-event-shot-label">执行截图</span>
          <div class="history-shot-frame history-shot-frame--robot">
            <div v-if="snapshotState(ev.id, 'after') === 'loading'" class="history-shot-loading">
              <span class="history-shot-spinner" />
              <span class="history-shot-loading-text">加载中</span>
            </div>
            <div v-else-if="snapshotState(ev.id, 'after') === 'error'" class="history-shot-error">
              加载失败
            </div>
            <img
              :ref="(el) => bindSnapshotImg(el as Element, ev.id, 'after')"
              :src="resolveImageUrl(ev.afterUrl)"
              alt="执行截图"
              class="history-shot-img history-shot-img--robot"
              :class="{ 'is-visible': snapshotState(ev.id, 'after') === 'loaded' }"
              @load="onSnapshotLoad(ev.id, 'after')"
              @error="onSnapshotError(ev.id, 'after')"
            >
          </div>
        </div>
      </div>
      <div v-else-if="isSkipped()" class="history-robot-skip-shots">
        <span>跳过步骤无截图</span>
      </div>
      <div v-else class="history-event-shots history-event-shots--robot">
        <div class="history-event-shot history-event-shot--robot">
          <span class="history-event-shot-label">执行前</span>
          <div v-if="ev.beforeUrl" class="history-shot-frame history-shot-frame--robot">
            <div v-if="snapshotState(ev.id, 'before') === 'loading'" class="history-shot-loading">
              <span class="history-shot-spinner" />
              <span class="history-shot-loading-text">加载中</span>
            </div>
            <div v-else-if="snapshotState(ev.id, 'before') === 'error'" class="history-shot-error">
              加载失败
            </div>
            <img
              :ref="(el) => bindSnapshotImg(el as Element, ev.id, 'before')"
              :src="resolveImageUrl(ev.beforeUrl)"
              alt="执行前"
              class="history-shot-img history-shot-img--robot"
              :class="{ 'is-visible': snapshotState(ev.id, 'before') === 'loaded' }"
              @load="onSnapshotLoad(ev.id, 'before')"
              @error="onSnapshotError(ev.id, 'before')"
            >
          </div>
          <div v-else class="history-shot-frame history-shot-frame--robot history-shot-frame--empty">
            <span class="history-event-shot-empty">无</span>
          </div>
        </div>
        <div class="history-event-shot history-event-shot--robot">
          <span class="history-event-shot-label">执行后</span>
          <div v-if="ev.afterUrl" class="history-shot-frame history-shot-frame--robot">
            <div v-if="snapshotState(ev.id, 'after') === 'loading'" class="history-shot-loading">
              <span class="history-shot-spinner" />
              <span class="history-shot-loading-text">加载中</span>
            </div>
            <div v-else-if="snapshotState(ev.id, 'after') === 'error'" class="history-shot-error">
              加载失败
            </div>
            <img
              :ref="(el) => bindSnapshotImg(el as Element, ev.id, 'after')"
              :src="resolveImageUrl(ev.afterUrl)"
              alt="执行后"
              class="history-shot-img history-shot-img--robot"
              :class="{ 'is-visible': snapshotState(ev.id, 'after') === 'loaded' }"
              @load="onSnapshotLoad(ev.id, 'after')"
              @error="onSnapshotError(ev.id, 'after')"
            >
          </div>
          <div v-else class="history-shot-frame history-shot-frame--robot history-shot-frame--empty">
            <span class="history-event-shot-empty">无</span>
          </div>
        </div>
      </div>
    </div>
  </article>
</template>

<style scoped>
.history-robot-event-card {
  display: flex;
  flex-direction: column;
  height: 100%;
  padding: 8px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fff;
  box-sizing: border-box;
  overflow: hidden;
}

.history-robot-event-card.is-skipped {
  border-color: #fdba74;
  border-style: dashed;
  background: linear-gradient(180deg, #fffbf5 0%, #fff7ed 100%);
}

.history-robot-skip-banner {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  margin-bottom: 6px;
  padding: 5px 8px;
  border-radius: 6px;
  background: #ffedd5;
  border: 1px solid #fed7aa;
  font-size: 10px;
  line-height: 1.4;
  color: #9a3412;
}

.history-robot-skip-icon {
  flex-shrink: 0;
}

.history-robot-skip-text {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}

.history-robot-event-card.is-skipped .history-robot-event-index {
  background: #ffedd5;
  color: #c2410c;
}

.history-robot-slot--action.is-skipped {
  border-color: #fed7aa;
  background: #fff7ed;
}

.history-robot-slot--action.is-skipped .history-robot-action-text {
  color: #9a3412;
  text-decoration: line-through;
  text-decoration-color: #fdba74;
}

.history-robot-slot-value.is-skipped {
  color: #c2410c;
  font-weight: 600;
}

.history-robot-slot--shots.is-skipped {
  min-height: 136px;
}

.history-robot-skip-shots {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  min-height: 120px;
  border: 1px dashed #fdba74;
  border-radius: 6px;
  background: repeating-linear-gradient(
    -45deg,
    #fff7ed,
    #fff7ed 6px,
    #ffedd5 6px,
    #ffedd5 12px
  );
  font-size: 11px;
  color: #c2410c;
}

.history-event-status.skipped {
  background: #ffedd5;
  color: #c2410c;
  border: 1px solid #fed7aa;
}

.history-robot-slot {
  flex-shrink: 0;
  overflow: hidden;
  box-sizing: border-box;
}

.history-robot-slot--head {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  margin-bottom: 4px;
}

.history-robot-event-index {
  flex-shrink: 0;
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 10px;
  font-weight: 700;
}

.history-robot-event-step {
  flex: 1;
  min-width: 0;
  font-size: 10px;
  color: #94a3b8;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.history-event-status {
  flex-shrink: 0;
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #64748b;
}

.history-event-status.done {
  background: #ecfdf5;
  color: #059669;
}

.history-event-status.failed {
  background: #fef2f2;
  color: #dc2626;
}

.history-robot-slot--action {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 40px;
  padding: 0 8px;
  margin-bottom: 4px;
  border: 1px solid #f1f5f9;
  border-radius: 6px;
  background: #fafbfd;
}

.history-event-source {
  flex-shrink: 0;
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
  background: #eef2ff;
  color: #4f46e5;
}

.history-robot-action-text {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  font-weight: 600;
  color: #1e293b;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.history-robot-slot--cards {
  height: 40px;
  padding: 6px 8px;
  margin-bottom: 4px;
  border: 1px solid #f1f5f9;
  border-radius: 6px;
  background: #f8fafc;
}

.history-event-cards--robot {
  margin: 0;
  font-size: 12px;
  line-height: 14px;
  color: #334155;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  word-break: break-all;
}

.history-robot-cards-empty {
  margin: 0;
  font-size: 12px;
  line-height: 28px;
  color: #cbd5e1;
  text-align: center;
}

.history-robot-slot--meta,
.history-robot-slot--compare {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 22px;
  margin-bottom: 4px;
  padding: 0 8px;
  font-size: 11px;
}

.history-robot-slot--purpose {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  height: 36px;
  margin-bottom: 4px;
  padding: 4px 8px;
  font-size: 11px;
}

.history-robot-slot-label {
  flex-shrink: 0;
  color: #94a3b8;
}

.history-robot-slot-value {
  flex: 1;
  min-width: 0;
  color: #475569;
  overflow: hidden;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-height: 14px;
}

.history-robot-slot--meta .history-robot-slot-value,
.history-robot-slot--compare .history-robot-slot-value {
  -webkit-line-clamp: 1;
  white-space: nowrap;
  display: block;
  text-overflow: ellipsis;
}

.history-robot-slot--shots {
  flex: 1 0 136px;
  min-height: 136px;
  max-height: 136px;
}

.history-event-shots--setup {
  grid-template-columns: 1fr;
}

.history-event-shot--setup-full {
  grid-column: 1 / -1;
}

.history-event-shots--robot {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  height: 100%;
}

.history-event-shot--robot {
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.history-event-shot-label {
  flex-shrink: 0;
  height: 16px;
  margin-bottom: 0;
  font-size: 10px;
  line-height: 16px;
  color: #94a3b8;
}

.history-shot-frame--robot {
  position: relative;
  flex: 1;
  height: 120px;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #f1f5f9;
  overflow: hidden;
}

.history-shot-frame--empty {
  display: flex;
  align-items: center;
  justify-content: center;
}

.history-shot-loading {
  position: absolute;
  inset: 0;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  background: linear-gradient(110deg, #f1f5f9 8%, #e8eef5 18%, #f1f5f9 33%);
  background-size: 200% 100%;
  animation: history-shot-shimmer 1.2s linear infinite;
}

.history-shot-spinner {
  width: 22px;
  height: 22px;
  border: 2px solid #cbd5e1;
  border-top-color: #6366f1;
  border-radius: 50%;
  animation: history-shot-spin 0.75s linear infinite;
}

.history-shot-loading-text {
  font-size: 10px;
  color: #94a3b8;
}

.history-shot-error {
  position: absolute;
  inset: 0;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  color: #dc2626;
  background: #fef2f2;
}

.history-shot-img--robot {
  width: 100%;
  height: 100%;
  object-fit: contain;
  opacity: 0;
  transition: opacity 0.2s ease;
}

.history-shot-img--robot.is-visible {
  opacity: 1;
}

.history-event-shot-empty {
  font-size: 11px;
  color: #cbd5e1;
}

@keyframes history-shot-shimmer {
  0% {
    background-position: 200% 0;
  }
  100% {
    background-position: -200% 0;
  }
}

@keyframes history-shot-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
