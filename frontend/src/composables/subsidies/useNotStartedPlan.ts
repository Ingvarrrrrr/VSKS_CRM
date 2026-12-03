// «Запланировано, но работа не начата» — единый singleton-источник данных
// GET /api/subsidies/{id}/not-started для баннера (NotStartedPlanBanner.vue),
// диалога (NotStartedPlanDialog.vue) и группы «Вне закупок (остаток плана)» в
// режиме «По закупкам» (SubsidyPurchasesPanel.vue) — Правило №6.
import { ref } from 'vue'
import { apiFetch } from '@/api'
import { useLatestRequest } from '@/composables/useLatestRequest'
import { describeApiError } from '@/utils/apiErrorMessage'
import { onFeoPlanChanged } from './feoPlanChangeBus'

export interface NotStartedPlannedItem {
  feo_planned_item_id: number
  name: string
  feo_category_id: number
  feo_category_name: string
  path: string
  residual_quantity: number | null
  unit: string | null
  unit_price: number | null
  residual_amount: number
  planned_quantity: number | null
  planned_amount: number | null
}

export interface NotStartedPurchase {
  id: number
  subject: string
  registry_number: string | null
  purchase_number: string | number | null
  feo_category_id: number | null
  feo_category_name: string
  path: string
  amount: number
  status: string | null
  status_label: string | null
}

export interface NotStartedPlanData {
  total_amount: number
  items_count: number
  planned_items: NotStartedPlannedItem[]
  not_started_purchases: NotStartedPurchase[]
}

function toOptNum(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

function normalizePlannedItem(raw: any): NotStartedPlannedItem {
  const path = String(raw?.category_path ?? raw?.path ?? raw?.feo_path ?? raw?.feo_category_name ?? raw?.category_name ?? '').trim()
  const catName = String(raw?.feo_category_name ?? raw?.category_name ?? '').trim() || path
  const residualAmount = Number(raw?.residual_amount ?? raw?.amount ?? raw?.planned_amount ?? 0)
  return {
    feo_planned_item_id: Number(raw?.feo_planned_item_id ?? raw?.planned_item_id ?? raw?.id ?? 0),
    name: String(raw?.name ?? '').trim() || `Позиция #${raw?.id ?? ''}`,
    feo_category_id: Number(raw?.feo_category_id ?? raw?.category_id ?? 0),
    feo_category_name: catName || 'Без категории ФЭО',
    path: path || catName,
    residual_quantity: toOptNum(raw?.residual_quantity ?? raw?.quantity),
    unit: raw?.unit ?? null,
    unit_price: toOptNum(raw?.unit_price),
    residual_amount: Number.isFinite(residualAmount) ? residualAmount : 0,
    planned_quantity: toOptNum(raw?.planned_quantity),
    planned_amount: toOptNum(raw?.planned_amount),
  }
}

function normalizePurchase(raw: any): NotStartedPurchase {
  const catName = String(raw?.feo_category_name ?? raw?.category_name ?? '').trim()
  const path = String(raw?.path ?? raw?.feo_path ?? catName).trim()
  const amount = Number(raw?.amount ?? raw?.planned_total_price ?? raw?.total_amount ?? 0)
  return {
    id: Number(raw?.id ?? raw?.purchase_id ?? 0),
    subject: String(raw?.subject ?? raw?.item_name ?? raw?.name ?? '').trim() || `Закупка #${raw?.id ?? raw?.purchase_id ?? ''}`,
    registry_number: raw?.registry_number ?? null,
    purchase_number: raw?.purchase_number ?? null,
    feo_category_id: toOptNum(raw?.feo_category_id ?? raw?.category_id),
    feo_category_name: catName || path || 'Без статьи ФЭО',
    path: path || catName,
    amount: Number.isFinite(amount) ? amount : 0,
    status: raw?.status ?? null,
    status_label: raw?.status_label ?? null,
  }
}

const data = ref<NotStartedPlanData | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const currentSubsidyId = ref<number | null>(null)
const reqGuard = useLatestRequest()
let busTimer: ReturnType<typeof setTimeout> | null = null

async function load(subsidyId: number | null | undefined, opts?: { silent?: boolean }) {
  if (!subsidyId) {
    currentSubsidyId.value = null
    data.value = null
    error.value = null
    return
  }
  const switching = currentSubsidyId.value !== subsidyId
  currentSubsidyId.value = subsidyId
  if (switching && !opts?.silent) {
    data.value = null
    error.value = null
  }
  const token = reqGuard.next()
  if (!opts?.silent) loading.value = true
  error.value = null
  try {
    const raw = await apiFetch<any>(`/subsidies/${subsidyId}/not-started`, {
      suppressErrorDialog: true,
    })
    if (!reqGuard.isCurrent(token) || currentSubsidyId.value !== subsidyId) return
    const plannedItems = Array.isArray(raw?.planned_items)
      ? raw.planned_items.map(normalizePlannedItem).filter((x: NotStartedPlannedItem) => x.feo_planned_item_id > 0)
      : []
    const purchases = Array.isArray(raw?.not_started_purchases)
      ? raw.not_started_purchases.map(normalizePurchase).filter((x: NotStartedPurchase) => x.id > 0)
      : []
    const totalAmount = Number(raw?.total_amount ?? 0)
    const itemsCount = Number(raw?.items_count ?? plannedItems.length)
    data.value = {
      total_amount: Number.isFinite(totalAmount) ? totalAmount : 0,
      items_count: Number.isFinite(itemsCount) ? itemsCount : plannedItems.length,
      planned_items: plannedItems,
      not_started_purchases: purchases,
    }
  } catch (e: any) {
    if (!reqGuard.isCurrent(token) || currentSubsidyId.value !== subsidyId) return
    error.value = describeApiError(e, { fallback: 'Не удалось загрузить неначатые позиции плана' })
    if (switching) data.value = null
  } finally {
    if (reqGuard.isCurrent(token)) loading.value = false
  }
}

onFeoPlanChanged(() => {
  if (!currentSubsidyId.value) return
  if (busTimer) clearTimeout(busTimer)
  busTimer = setTimeout(() => {
    busTimer = null
    if (currentSubsidyId.value) void load(currentSubsidyId.value, { silent: true })
  }, 120)
})

export function useNotStartedPlan() {
  return {
    data,
    loading,
    error,
    currentSubsidyId,
    load,
    reload: () => load(currentSubsidyId.value),
  }
}
