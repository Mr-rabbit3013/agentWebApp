<script setup lang="ts">
defineProps<{
  modelValue: boolean
  src: string
  title?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    :title="title || '截图预览'"
    width="min(960px, 96vw)"
    append-to-body
    destroy-on-close
    class="history-snapshot-preview-dialog"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-if="src" class="history-snapshot-preview-body">
      <img :src="src" :alt="title || '截图'" class="history-snapshot-preview-img">
    </div>
    <p v-else class="history-snapshot-preview-empty">暂无图片</p>
  </el-dialog>
</template>

<style scoped>
.history-snapshot-preview-body {
  display: flex;
  justify-content: center;
  align-items: center;
  max-height: min(78vh, 900px);
  overflow: auto;
  background: #0f172a;
  border-radius: 8px;
  padding: 8px;
}

.history-snapshot-preview-img {
  display: block;
  max-width: 100%;
  max-height: min(76vh, 880px);
  width: auto;
  height: auto;
  object-fit: contain;
  border-radius: 4px;
}

.history-snapshot-preview-empty {
  margin: 0;
  padding: 32px;
  text-align: center;
  color: #94a3b8;
  font-size: 13px;
}

:deep(.history-snapshot-preview-dialog .el-dialog__body) {
  padding-top: 8px;
}
</style>
