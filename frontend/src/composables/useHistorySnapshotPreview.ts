import { ref } from 'vue'

export function useHistorySnapshotPreview() {
  const previewVisible = ref(false)
  const previewSrc = ref('')
  const previewTitle = ref('截图预览')

  function openPreview(src: string, title = '截图预览') {
    if (!src) return
    previewSrc.value = src
    previewTitle.value = title
    previewVisible.value = true
  }

  function closePreview() {
    previewVisible.value = false
  }

  return {
    previewVisible,
    previewSrc,
    previewTitle,
    openPreview,
    closePreview,
  }
}
