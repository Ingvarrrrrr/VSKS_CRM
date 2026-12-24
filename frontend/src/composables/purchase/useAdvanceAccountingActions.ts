import { ref, type ComputedRef, type Ref } from 'vue'
import { apiFetch } from '@/api'
import { useAccountingCodesCatalog } from '@/composables/useAccountingCodesCatalog'
import { filenameFromContentDisposition } from '@/utils/contentDisposition'
import type { AutoFillAccountingCodesResponse } from '@/components/items/types'
import type { ToastType } from '@/composables/useToast'

interface AccountingItemLike {
  id?: number
  item_type?: string | null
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
  const downloadingAo1 = ref(false)
  const downloadingAo1Word = ref(false)
  const { ensureOkpd2Option } = useAccountingCodesCatalog()

  async function autoFillAccountingCodes(): Promise<void> {
    if (!opts.purchaseId.value || autoFillingAccountingCodes.value) return
    autoFillingAccountingCodes.value = true
    try {
      const res = await apiFetch<AutoFillAccountingCodesResponse>(
        `/purchases/${opts.purchaseId.value}/auto-fill-accounting-codes`,
        { method: 'POST', body: { force: false } },
      )
      const byId = new Map((res?.items || []).map(it => [it.id, it]))
      const codesToPreload = new Set<string>()
      for (const item of opts.items.value) {
        if (item.id == null) continue
        const updated = byId.get(item.id)
        if (!updated) continue
        item.okpd2_code = updated.okpd2_code ?? null
        item.kosgu_code = updated.kosgu_code ?? null
        item.debit_account = updated.debit_account ?? null
        item.codes_locked_by_user = !!updated.codes_locked_by_user
        if (updated.item_type) {
          item.item_type = updated.item_type
        }
        if (item.okpd2_code) codesToPreload.add(item.okpd2_code)
      }
      if (codesToPreload.size > 0) {
        await Promise.all(Array.from(codesToPreload).map(code => ensureOkpd2Option(code)))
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
    } catch (err: any) {
      opts.showSnack(err?.payload?.message || err?.detail || err?.message || 'Ошибка автоподбора кодов', 'error')
    } finally {
      autoFillingAccountingCodes.value = false
    }
  }

  async function downloadAo1File(params: {
    loadingRef: Ref<boolean>
    endpointSuffix: string
    filenamePrefix: string
    ext: string
    label: string
  }): Promise<void> {
    const id = opts.purchaseId.value
    if (!id || params.loadingRef.value) return
    params.loadingRef.value = true
    try {
      const token = localStorage.getItem('auth_token')
      const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {}
      const res = await fetch(`/api/purchases/${id}/${params.endpointSuffix}`, {
        credentials: 'include',
        headers,
      })
      if (!res.ok) {
        let msg = `Не удалось выгрузить АО-1 (HTTP ${res.status})`
        const text = await res.text().catch(() => '')
        if (text) {
          try {
            const parsed = JSON.parse(text)
            msg = parsed?.detail?.message || parsed?.detail || parsed?.message || msg
          } catch {
            msg = text.slice(0, 200)
          }
        }
        opts.showSnack(msg, 'error')
        return
      }
      const blob = await res.blob()
      if (!blob || blob.size === 0) {
        opts.showSnack('Сервер вернул пустой файл АО-1', 'error')
        return
      }
      const rawNum = String(opts.purchaseNumber.value ?? id)
        .replace(/[\\/:*?"<>|\r\n]+/g, '_')
        .trim()
      const num = rawNum || String(id)
      const fallback = `${params.filenamePrefix}${num}.${params.ext}`
      const filename = filenameFromContentDisposition(res.headers.get('Content-Disposition'), fallback)

      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      a.style.display = 'none'
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (err: any) {
      opts.showSnack(err?.message || `Ошибка скачивания ${params.label}`, 'error')
    } finally {
      params.loadingRef.value = false
    }
  }

  function downloadAo1Excel(): Promise<void> {
    return downloadAo1File({
      loadingRef: downloadingAo1,
      endpointSuffix: 'advance-report-ao1.xlsx',
      filenamePrefix: '1C_AO-1_',
      ext: 'xlsx',
      label: 'АО-1 (Excel)',
    })
  }

  function downloadAo1Word(employeeUserId?: number | null): Promise<void> {
    const qs = employeeUserId != null ? `?employee_user_id=${encodeURIComponent(String(employeeUserId))}` : ''
    return downloadAo1File({
      loadingRef: downloadingAo1Word,
      endpointSuffix: `advance-report-ao1.docx${qs}`,
      filenamePrefix: 'AO-1_',
      ext: 'docx',
      label: 'АО-1 (Word)',
    })
  }

  return {
    autoFillingAccountingCodes,
    downloadingAo1,
    downloadingAo1Word,
    autoFillAccountingCodes,
    downloadAo1Excel,
    downloadAo1Word,
  }
}
