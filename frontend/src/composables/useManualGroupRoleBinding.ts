import { computed, ref, watch, type ComputedRef, type Ref } from 'vue'
import type { ClientDevice } from '@/api/devices'

export function emptyManualGroupRoleMembers(roleCount: number): Record<number, string> {
  return Object.fromEntries(Array.from({ length: roleCount }, (_, i) => [i, '']))
}

export function manualGroupRoleIds(roleCount: number): number[] {
  return Array.from({ length: roleCount }, (_, i) => i)
}

export function isManualGroupRoleBindingComplete(
  roleCount: number,
  members: Record<number, string>,
): boolean {
  const chosen = manualGroupRoleIds(roleCount)
    .map((r) => members[r]?.trim())
    .filter(Boolean)
  return chosen.length === roleCount && new Set(chosen).size === roleCount
}

export function manualGroupMembersPayload(
  roleCount: number,
  members: Record<number, string>,
): { role_id: number; device_id: string }[] {
  return manualGroupRoleIds(roleCount).map((role_id) => ({
    role_id,
    device_id: (members[role_id] || '').trim(),
  }))
}

export function useManualGroupRoleBinding(
  roleCount: ComputedRef<number>,
  manualGroupDevices: Ref<ClientDevice[]>,
  manualGroupAssignedDeviceIds: ComputedRef<Set<string>>,
  deviceEffectiveConnectionStatus: (device: ClientDevice) => string,
) {
  const manualGroupRoleMembers = ref<Record<number, string>>({})

  watch(
    roleCount,
    (n) => {
      manualGroupRoleMembers.value = emptyManualGroupRoleMembers(n)
    },
    { immediate: true },
  )

  function resetManualGroupRoleMembers() {
    manualGroupRoleMembers.value = emptyManualGroupRoleMembers(roleCount.value)
  }

  function manualGroupDeviceOptionsForRole(roleId: number) {
    return manualGroupDevices.value.filter((d) => {
      if (manualGroupAssignedDeviceIds.value.has(d.device_id)) return false
      const st = deviceEffectiveConnectionStatus(d)
      if (!['connected', 'connecting'].includes(st) && !d.extra?.simulated) return false
      const takenByOther = manualGroupRoleIds(roleCount.value).some(
        (rid) => rid !== roleId && manualGroupRoleMembers.value[rid] === d.device_id,
      )
      return !takenByOther
    })
  }

  const manualGroupRoleBindingComplete = computed(() =>
    isManualGroupRoleBindingComplete(roleCount.value, manualGroupRoleMembers.value),
  )

  function roleIdForDevice(deviceId: string): number | null {
    for (const roleId of manualGroupRoleIds(roleCount.value)) {
      if (manualGroupRoleMembers.value[roleId] === deviceId) return roleId
    }
    return null
  }

  return {
    manualGroupRoleMembers,
    resetManualGroupRoleMembers,
    manualGroupDeviceOptionsForRole,
    manualGroupRoleBindingComplete,
    roleIdForDevice,
  }
}
