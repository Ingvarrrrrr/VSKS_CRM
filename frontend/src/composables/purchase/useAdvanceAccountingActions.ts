import { ref, type ComputedRef, type Ref } from 'vue'
import { apiFetch } from '@/api'
import type { AutoFillAccountingCodesResponse } from '@/components/items/types'
import type { ToastType } from '@/composables/useToast'

interface AccountingItemLike {
  id?: number
  okpd2_code?: string | null
  kosgu_code?: string | null
  debit_account?: string | null
  codes_locked_by_user?: boolean
}

export function useAdvanceAccountingActions(opts: {
  purchaseId: ComputedRef<number | null>
  purchaseNumber: ComputedRef<string | null | undefined>
  items: Ref<AccountingItemLike[]>
  showSnack: (text: string, color?: ToastType) => void
}) {
  const autoFillingAccountingCodes = ref(false)
  const ao1Downloading = ref(false)

  async function autoFillAccountingCodes(): Promise<void> {
    if (!opts.purchaseId.value || autoFillingAccountingCodes.value) return
    autoFillingAccountingCodes.value = true
    try {
      const res = await apiFetch<AutoFillAccountingCodesResponse>(
        `/purchases/${opts.purchaseId.value}/auto-fill-accounting-codes`,
        { method: 'POST', body: { force: false } },
      )
      const byId = new Map((res?.items || []).map(it => [it.id, it]))
      for (const item of opts.items.value) {
        if (item.id == null) continue
        const updated = byId.get(item.id)
        if (!updated) continue
        item.okpd2_code = updated.okpd2_code ?? null
        item.kosgu_code = updated.kosgu_code ?? null
        item.debit_account = updated.debit_account ?? null
        item.codes_locked_by_user = !!updated.codes_locked_by_user
      }
      const count = res?.updated_count ?? 0
      const skipped = res?.skipped_locked ?? 0
      if (skipped > 0 && count === 0) {
        opts.showSnack(`Подобрано кодов: 0 (все ${skipped} поз. закреплены вручную)`, 'info')
      } else if (skipped > 0) {
        opts.showSnack(`Подобрано кодов: ${count} (пропущено вручную: ${skipped})`, 'success')
      } else {
        opts.showSnack(`Подобрано кодов: ${count}`, count > 0 ? 'success' : 'info')
      }
    } catch {
      // apiFetch raises global ApiErrorDialog on HTTP error
    } finally {
      autoFillingAccountingCodes.value = false
    }
  }

  async function downloadAo1Excel(): Promise<void> {
    if (!opts.purchaseId.value || ao1Downloading.value) return
    ao1Downloading.value = true
    try {
      const blob = await apiFetch<Blob>(
        `/purchases/${opts.purchaseId.value}/advance-report-ao1.xlsx`,
        { responseType: 'blob' },
      )
      const num = (opts.purchaseNumber.value || String(opts.purchaseId.value))
        .replace(/[\\/:*?"<>|\r\n]+/g, '_')
        .trim()
      const filename = `AO-1_${num || opts.purchaseId.value}.xlsx`
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch {
      // apiFetch raises global ApiErrorDialog on HTTP error
    } finally {
      ao1Downloading.value = false
    }
  }

  return {
    autoFillingAccountingCodes,
    ao1Downloading,
    autoFillAccountingCodes,
    downloadAo1Excel,
  }
}
