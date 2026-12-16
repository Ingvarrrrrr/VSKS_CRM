import { defineStore } from 'pinia'
import { ref } from 'vue'
import { apiFetch } from '../api'

export const useAuthStore = defineStore('auth', () => {
  const effectiveTabs = ref<Set<string>>(new Set())
  const effectiveActions = ref<Set<string>>(new Set())
  const userRole = ref<string>(localStorage.getItem('user_role') || '')
  const loaded = ref(false)
  // 152-ФЗ (владелец, 2026-10-14): Telegram выключен на сервере —
  // единственный источник истины settings.TELEGRAM_ENABLED, читаем его
  // из GET /api/users/me (поле telegram_enabled), а не заводим новый запрос.
  // Безопасный дефолт до загрузки/при сбое — false (скрыть).
  const telegramEnabled = ref(false)

  async function loadPermissions(orgId?: number | string | null) {
    const qs = orgId ? `?org_id=${orgId}` : ''
    try {
      const me = await apiFetch<any>(`/users/me${qs}`)
      effectiveTabs.value = new Set(me?.permissions?.tabs ?? [])
      effectiveActions.value = new Set(me?.permissions?.actions ?? [])
      loaded.value = true
      telegramEnabled.value = me?.telegram_enabled === true
      if (me?.role) {
        localStorage.setItem('user_role', me.role)
        userRole.value = me.role
      } else {
        userRole.value = localStorage.getItem('user_role') || ''
      }
    } catch (e) {
      console.warn('[auth] loadPermissions failed', e)
      effectiveTabs.value = new Set()
      effectiveActions.value = new Set()
      loaded.value = true  // fail-open — don't block router forever
      telegramEnabled.value = false
    }
  }

  function hasTab(key: string): boolean {
    const role = userRole.value || localStorage.getItem('user_role')
    if (role === 'superadmin') return true
    return effectiveTabs.value.has(key)
  }

  function hasAction(key: string): boolean {
    const role = userRole.value || localStorage.getItem('user_role')
    if (role === 'superadmin') return true
    return effectiveActions.value.has(key)
  }

  function clear() {
    effectiveTabs.value = new Set()
    effectiveActions.value = new Set()
    userRole.value = ''
    loaded.value = false
    telegramEnabled.value = false
  }

  return { effectiveTabs, effectiveActions, userRole, loaded, telegramEnabled, loadPermissions, hasTab, hasAction, clear }
})
