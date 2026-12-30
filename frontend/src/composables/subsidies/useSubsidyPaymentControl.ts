// Контроль «выписка ↔ закупки» по субсидии — сверка исполненных платежей из
// банковской выписки со статьями расходов и закупками. Один источник данных
// (ПРАВИЛО №6) для баннера (SubsidyPaymentControlBanner.vue) и диалога
// (SubsidyPaymentControlDialog.vue + вкладки) — оба читают это состояние, не
// дублируют fetch. Контракт бэкенда — см. .planning/quick/2026-10-05-payment-control/PLAN.md:
//   GET  /subsidies/{id}/payment-control
//   GET  /subsidies/{id}/payment-control/codes
//   PUT  /subsidies/{id}/payment-control/codes            { codes }
//   GET  /subsidies/{id}/payment-control/bank-payments/{bp_id}/candidates
//   POST /subsidies/{id}/payment-control/bank-payments/{bp_id}/attach       { purchase_id }
//   POST /subsidies/{id}/payment-control/bank-payments/{bp_id}/attach-combo { purchase_ids, merge_purchases }
//   GET  /subsidies/{id}/payment-control/find-discrepancy?amount=...
//   POST /subsidies/{id}/payment-control/bank-payments/{bp_id}/create-purchase  { feo_category_id? }
import { ref } from 'vue'
import { apiFetch } from '@/api'
import { useLatestRequest } from '@/composables/useLatestRequest'
import { filenameFromContentDisposition } from '@/utils/contentDisposition'
import type {
  PaymentControlBatchCombosResponse,
  PaymentControlCandidate,
  PaymentControlCandidatesResponse,
  PaymentControlCodesResponse,
  PaymentControlData,
  PaymentControlDiscrepancyResponse,
} from '@/composables/subsidies/paymentControlTypes'
export type * from '@/composables/subsidies/controlSheetTypes'
export type * from '@/composables/subsidies/paymentControlTypes'

export function useSubsidyPaymentControl() {
  const data = ref<PaymentControlData | null>(null)
  const loading = ref(false)
  const loadError = ref<string | null>(null)

  const codesData = ref<PaymentControlCodesResponse | null>(null)
  const codesLoading = ref(false)
  const codesSaving = ref(false)

  let currentSubsidyId: number | null | undefined = null
  const loadGuard = useLatestRequest()
  const codesGuard = useLatestRequest()

  async function load(subsidyId: number | null | undefined) {
    currentSubsidyId = subsidyId
    const token = loadGuard.next()
    if (!subsidyId) { data.value = null; return }
    loading.value = true
    loadError.value = null
    try {
      const res = await apiFetch<PaymentControlData>(`/subsidies/${subsidyId}/payment-control`)
      if (!loadGuard.isCurrent(token)) return
      data.value = res
    } catch (e: any) {
      if (!loadGuard.isCurrent(token)) return
      loadError.value = e?.payload?.message || e?.detail || e?.message || 'Не удалось загрузить сверку по выписке'
      data.value = null
    } finally {
      if (loadGuard.isCurrent(token)) loading.value = false
    }
  }

  async function reload() {
    if (currentSubsidyId) await load(currentSubsidyId)
  }

  async function loadCodes(subsidyId: number | null | undefined) {
    const token = codesGuard.next()
    if (!subsidyId) { codesData.value = null; return }
    codesLoading.value = true
    try {
      const res = await apiFetch<PaymentControlCodesResponse>(`/subsidies/${subsidyId}/payment-control/codes`)
      if (!codesGuard.isCurrent(token)) return
      codesData.value = res
    } finally {
      if (codesGuard.isCurrent(token)) codesLoading.value = false
    }
  }

  async function saveCodes(subsidyId: number, codes: string[]): Promise<PaymentControlCodesResponse> {
    codesSaving.value = true
    try {
      const res = await apiFetch<PaymentControlCodesResponse>(`/subsidies/${subsidyId}/payment-control/codes`, {
        method: 'PUT',
        body: JSON.stringify({ codes }),
      })
      codesData.value = res
      return res
    } finally {
      codesSaving.value = false
    }
  }

  async function fetchCandidates(subsidyId: number, bpId: number): Promise<PaymentControlCandidate[]> {
    const res = await apiFetch<PaymentControlCandidatesResponse>(
      `/subsidies/${subsidyId}/payment-control/bank-payments/${bpId}/candidates`,
    )
    return res.items || []
  }

  async function fetchCandidatesFull(subsidyId: number, bpId: number): Promise<PaymentControlCandidatesResponse> {
    return apiFetch<PaymentControlCandidatesResponse>(
      `/subsidies/${subsidyId}/payment-control/bank-payments/${bpId}/candidates`,
    )
  }

  async function attachPurchase(
    subsidyId: number,
    bpId: number,
    purchaseId: number,
    fixAmount?: boolean,
  ): Promise<{ ok: boolean; warnings: string[]; fixed_amount?: { from: number; to: number } }> {
    return apiFetch(`/subsidies/${subsidyId}/payment-control/bank-payments/${bpId}/attach`, {
      method: 'POST',
      body: JSON.stringify(fixAmount ? { purchase_id: purchaseId, fix_amount: true } : { purchase_id: purchaseId }),
    })
  }

  async function attachCombo(
    subsidyId: number,
    bpId: number,
    purchaseIds: number[],
    mergePurchases = true,
    approveAmountDiff = false,
  ): Promise<{ ok: boolean; merged: boolean; primary_purchase_id: number; registry_number: string | null; merged_count: number; warnings: string[] }> {
    return apiFetch(`/subsidies/${subsidyId}/payment-control/bank-payments/${bpId}/attach-combo`, {
      method: 'POST',
      body: JSON.stringify({
        purchase_ids: purchaseIds,
        merge_purchases: mergePurchases,
        approve_amount_diff: approveAmountDiff,
      }),
    })
  }

  async function findDiscrepancy(
    subsidyId: number,
    amount: number,
  ): Promise<PaymentControlDiscrepancyResponse> {
    return apiFetch<PaymentControlDiscrepancyResponse>(
      `/subsidies/${subsidyId}/payment-control/find-discrepancy?amount=${encodeURIComponent(amount)}`,
    )
  }

  const exporting = ref(false)
  async function exportXlsx(subsidyId: number): Promise<void> {
    exporting.value = true
    try {
      const res = await fetch(`/api/subsidies/${subsidyId}/payment-control/export.xlsx`, {
        headers: {},
      })
      if (!res.ok) {
        let msg = `HTTP ${res.status}`
        try { const j = await res.json(); if (j?.message) msg = j.message } catch { /* not json */ }
        throw new Error(msg)
      }
      const blob = await res.blob()
      const filename = filenameFromContentDisposition(
        res.headers.get('Content-Disposition'),
        `Сверка_выписки_${subsidyId}.xlsx`,
      )
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } finally {
      exporting.value = false
    }
  }

  async function createPurchaseFromPayment(
    subsidyId: number,
    bpId: number,
    feoCategoryId?: number | null,
  ): Promise<{ purchase_id: number; registry_number: string | null; warnings: string[] }> {
    return apiFetch(`/subsidies/${subsidyId}/payment-control/bank-payments/${bpId}/create-purchase`, {
      method: 'POST',
      body: JSON.stringify(feoCategoryId != null ? { feo_category_id: feoCategoryId } : {}),
    })
  }

  async function getBatchCombos(subsidyId: number): Promise<PaymentControlBatchCombosResponse> {
    return apiFetch<PaymentControlBatchCombosResponse>(`/subsidies/${subsidyId}/payment-control/batch-combos`)
  }

  async function batchApplyCombos(
    subsidyId: number,
    matches: { bank_payment_id: number; purchase_ids: number[]; merge_purchases: boolean; approve_amount_diff?: boolean }[],
  ): Promise<{ applied: number; errors: { bank_payment_id: number; error: string }[] }> {
    return apiFetch(`/subsidies/${subsidyId}/payment-control/batch-apply-combos`, {
      method: 'POST',
      body: JSON.stringify({ matches }),
    })
  }

  async function detachPurchase(
    subsidyId: number,
    bpId: number,
  ): Promise<{ ok: boolean; detached_count: number }> {
    return apiFetch(`/subsidies/${subsidyId}/payment-control/bank-payments/${bpId}/detach`, {
      method: 'POST',
    })
  }

  return {
    data, loading, loadError, load, reload,
    codesData, codesLoading, codesSaving, loadCodes, saveCodes,
    fetchCandidates, fetchCandidatesFull, attachPurchase, attachCombo, detachPurchase, findDiscrepancy, createPurchaseFromPayment,
    exporting, exportXlsx,
    getBatchCombos, batchApplyCombos,
  }
}
