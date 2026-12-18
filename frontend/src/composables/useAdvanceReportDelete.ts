import { computed, reactive, type Ref } from 'vue'
import { apiFetch } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { ADMIN_ROLES } from '@/constants/roles'
import type { ToastType } from '@/composables/useToast'
import type { AdvanceDeleteTarget } from '@/components/advance/AdvanceDeleteDialog.vue'

export interface DeletableAdvanceReport extends AdvanceDeleteTarget {
  reimbursement_user_id?: number | null
}

function formatDeleteError(err: any): string {
  const status = err?.status
  const detail = err?.detail || err?.message
  if (status === 403) {
    return detail ? `${detail} (403)` : 'Нет прав на удаление (403)'
  }
  return detail || 'Ошибка удаления'
}

export function useAdvanceReportDelete<T extends DeletableAdvanceReport>(opts: {
  items: Ref<T[]>
  selected: Ref<number[]>
  load: () => Promise<void>
  showSnack: (text: string, color?: ToastType) => void
}) {
  const authStore = useAuthStore()

  function canDeleteReport(item: DeletableAdvanceReport | null | undefined): boolean {
    if (!item) return false
    const userRole = authStore.userRole || localStorage.getItem('user_role') || ''
    if ((ADMIN_ROLES as readonly string[]).includes(userRole)) return true

    const currentUserId = Number(localStorage.getItem('user_id') || '0')
    if (currentUserId > 0 && item.reimbursement_user_id === currentUserId) return true

    if (userRole === 'manager' && authStore.hasTab('purchases')) return true
    return false
  }

  const deletableSelectedIds = computed(() => {
    const byId = new Map(opts.items.value.map(it => [it.id, it]))
    return opts.selected.value.filter(id => canDeleteReport(byId.get(id)))
  })

  const deleteDialog = reactive<{
    show: boolean
    single: DeletableAdvanceReport | null
    bulk: boolean
    deleting: boolean
  }>({
    show: false,
    single: null,
    bulk: false,
    deleting: false,
  })

  function openDeleteSingle(item: DeletableAdvanceReport) {
    deleteDialog.single = item
    deleteDialog.bulk = false
    deleteDialog.show = true
  }

  function openDeleteBulk() {
    if (deletableSelectedIds.value.length === 0) return
    deleteDialog.single = null
    deleteDialog.bulk = true
    deleteDialog.show = true
  }

  async function confirmDelete() {
    deleteDialog.deleting = true
    try {
      if (deleteDialog.bulk) {
        const ids = [...deletableSelectedIds.value]
        if (ids.length === 0) {
          deleteDialog.show = false
          return
        }
        const results = await Promise.allSettled(
          ids.map(id => apiFetch(`/purchases/${id}`, { method: 'DELETE', suppressErrorDialog: true })),
        )
        let okCount = 0
        const errors: string[] = []
        for (const r of results) {
          if (r.status === 'fulfilled') okCount += 1
          else errors.push(formatDeleteError(r.reason))
        }
        deleteDialog.show = false
        opts.selected.value = []
        if (okCount > 0) await opts.load()
        if (errors.length === 0) {
          opts.showSnack(`Удалено авансовых отчётов: ${okCount}`, 'success')
        } else if (okCount > 0) {
          opts.showSnack(`Удалено: ${okCount}, не удалось: ${errors.length} (${errors[0]})`, 'warning')
        } else {
          opts.showSnack(`Не удалось удалить выбранные отчёты: ${errors[0]}`, 'error')
        }
      } else if (deleteDialog.single) {
        const id = deleteDialog.single.id
        await apiFetch(`/purchases/${id}`, { method: 'DELETE', suppressErrorDialog: true })
        deleteDialog.show = false
        opts.selected.value = []
        await opts.load()
        opts.showSnack('Авансовый отчёт удалён', 'success')
      }
    } catch (err: any) {
      deleteDialog.show = false
      opts.showSnack(formatDeleteError(err), 'error')
    } finally {
      deleteDialog.deleting = false
    }
  }

  return {
    canDeleteReport,
    deletableSelectedIds,
    deleteDialog,
    openDeleteSingle,
    openDeleteBulk,
    confirmDelete,
  }
}
