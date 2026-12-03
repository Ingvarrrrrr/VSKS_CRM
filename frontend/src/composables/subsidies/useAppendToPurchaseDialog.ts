// Единое состояние диалога «Добавить в закупку…» (AppendToPurchaseDialog.vue) —
// открывается из FeoLevel5Panel.vue, FeoBulkMoveBar.vue, NotStartedPlanDialog.vue
// и SubsidyPurchasesPanel.vue (Правило №6 — один экземпляр диалога и одна точка входа).
import { ref } from 'vue'
import { useToast } from '@/composables/useToast'
import type { FeoPlanPosition } from '@/composables/useFeoPlannedResiduals'
import type { FeoPlannedItem } from './types'

export interface AppendPlanItemInput {
  feo_planned_item_id: number
  name: string
  residual_quantity: number | null
  residual_amount?: number | null
  unit?: string | null
  unit_price?: number | null
}

export interface AppendFromPlanResponse {
  purchase_id?: number
  wish_id?: number | null
  added_count?: number
  items_count?: number
  reapproval_triggered?: boolean
  reapproval_reason?: string | null
  message?: string | null
}

export const APPEND_BLOCKED_TOOLTIP =
  'Нельзя добавить в закупку: в плане не указаны количество и цена за единицу'

export function formatAppendSkippedMessage(skippedCount: number): string {
  return `Пропущено ${skippedCount} поз. (для переноса в закупку в плане должны быть указаны количество и цена за единицу, а также остаток > 0)`
}

export function hasUnpurchasedResidual(row: FeoPlanPosition | null | undefined): boolean {
  if (!row) return false
  return (
    Number(row.planned_quantity) > 0
    && Number(row.residual_quantity) > 0
    && Number(row.unit_price) > 0
  )
}

export function canAppendNotStartedItem(
  item: { planned_quantity?: number | null; residual_quantity?: number | null; unit_price?: number | null } | null | undefined,
): boolean {
  if (!item) return false
  if (item.planned_quantity != null && Number(item.planned_quantity) <= 0) return false
  return Number(item.residual_quantity) > 0 && Number(item.unit_price) > 0
}

const open = ref(false)
const items = ref<AppendPlanItemInput[]>([])
const fromBulkSelection = ref(false)
const skippedCount = ref(0)

function openWithItems(
  list: AppendPlanItemInput[],
  opts?: { fromBulk?: boolean; skippedCount?: number },
) {
  if (!list.length) return
  items.value = list
  fromBulkSelection.value = !!opts?.fromBulk
  skippedCount.value = opts?.skippedCount ?? 0
  open.value = true
}

function setOpen(v: boolean) {
  open.value = v
  if (!v) {
    fromBulkSelection.value = false
    skippedCount.value = 0
  }
}

function close() {
  setOpen(false)
}

export function buildAppendItemsFromSelection(
  selectedIds: Iterable<number>,
  residualRowFor: (id: number) => FeoPlanPosition | null,
  comparisonData: Record<number, { planned: FeoPlannedItem[] }>,
): { items: AppendPlanItemInput[]; skippedCount: number } {
  const byCompId = new Map<number, FeoPlannedItem>()
  for (const data of Object.values(comparisonData)) {
    for (const p of data.planned) byCompId.set(p.id, p)
  }
  const result: AppendPlanItemInput[] = []
  let skipped = 0
  for (const id of selectedIds) {
    if (!(id > 0)) {
      skipped++
      continue
    }
    const resRow = residualRowFor(id)
    const compItem = byCompId.get(id)
    if (resRow) {
      if (!hasUnpurchasedResidual(resRow)) {
        skipped++
        continue
      }
    } else if (compItem) {
      if (!(Number(compItem.quantity) > 0 && Number(compItem.unit_price) > 0)) {
        skipped++
        continue
      }
    } else {
      skipped++
      continue
    }
    const rq = resRow ? Number(resRow.residual_quantity) : Number(compItem!.quantity)
    const unitPrice = resRow ? Number(resRow.unit_price) : Number(compItem!.unit_price)
    const ra = resRow
      ? (Number(resRow.residual) > 0 ? Number(resRow.residual) : null)
      : (compItem?.amount != null && Number(compItem.amount) > 0 ? Number(compItem.amount) : null)
    result.push({
      feo_planned_item_id: id,
      name: resRow?.name || compItem?.name || `Позиция #${id}`,
      residual_quantity: rq,
      residual_amount: ra,
      unit: resRow?.unit || compItem?.unit || null,
      unit_price: unitPrice,
    })
  }
  return { items: result, skippedCount: skipped }
}

function openFromSelection(
  selectedIds: Set<number>,
  residualRowFor: (id: number) => FeoPlanPosition | null,
  comparisonData: Record<number, { planned: FeoPlannedItem[] }>,
) {
  const toast = useToast()
  const { items: result, skippedCount: skipped } = buildAppendItemsFromSelection(
    selectedIds,
    residualRowFor,
    comparisonData,
  )
  if (!result.length) {
    toast.addToast(
      'Нет доступных для переноса позиций (для переноса в закупку в плане должны быть указаны количество и цена за единицу, а также остаток > 0)',
      'warning',
    )
    return
  }
  if (skipped > 0) {
    toast.addToast(formatAppendSkippedMessage(skipped), 'warning')
  }
  openWithItems(result, { fromBulk: true, skippedCount: skipped })
}

export function useAppendToPurchaseDialog() {
  return {
    open,
    items,
    fromBulkSelection,
    skippedCount,
    openWithItems,
    openFromSelection,
    setOpen,
    close,
  }
}
