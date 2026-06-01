import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useAppStore = defineStore('app', () => {
  const apiStatus = ref<'unknown' | 'online' | 'offline'>('unknown')

  function setApiStatus(status: 'unknown' | 'online' | 'offline') {
    apiStatus.value = status
  }

  return {
    apiStatus,
    setApiStatus,
  }
})
