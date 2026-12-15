import { ref } from 'vue'
import { apiFetch } from '@/api'
import { isLoggedIn } from '@/composables/useAuthFlag'

// Единый счётчик «мои согласования» — закупки + заявки + превышения плана
// ФЭО (GET /api/approvals/my-pending/count). По образцу totalUnread из
// useChat.ts: module-level ref, общий на всё приложение, обновляется
// периодическим REST-поллингом (для трёх разнородных сущностей нет единого
// WebSocket-события, поэтому вместо push — poll + ручной refresh сразу после
// решения по любому согласованию).
export const myPendingApprovalsCount = ref(0)

let pollTimer: ReturnType<typeof setInterval> | null = null
let listenersBound = false

function onVisibilityChange() {
  if (typeof document !== 'undefined' && !document.hidden) {
    refreshMyPendingApprovals()
  }
}

function onWindowFocus() {
  refreshMyPendingApprovals()
}

export async function refreshMyPendingApprovals() {
  if (!isLoggedIn()) return
  try {
    const data = await apiFetch<{ total: number }>('/approvals/my-pending/count', { background: true })
    myPendingApprovalsCount.value = data.total ?? 0
  } catch (e: any) {
    // Не роняем бейдж/поллинг из-за одной неудачной попытки — просто оставляем
    // прежнее значение. Ошибка при этом не глотается молча: видна в консоли.
    console.warn('[approvals-badge] refresh failed:', e?.payload?.message || e?.message)
  }
}

export function initApprovalsBadge() {
  refreshMyPendingApprovals()
  if (!pollTimer) {
    pollTimer = setInterval(refreshMyPendingApprovals, 60_000)
  }
  if (!listenersBound) {
    listenersBound = true
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onVisibilityChange)
    }
    if (typeof window !== 'undefined') {
      window.addEventListener('focus', onWindowFocus)
    }
  }
}

export function destroyApprovalsBadge() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
  if (listenersBound) {
    listenersBound = false
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
    if (typeof window !== 'undefined') {
      window.removeEventListener('focus', onWindowFocus)
    }
  }
}
