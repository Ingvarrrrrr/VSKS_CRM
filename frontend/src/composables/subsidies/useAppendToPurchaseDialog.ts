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

export function hasUnpurchasedResidual(row: FeoPlanPosition | null | undefined): boolean {
  if (!row) return false
  if (Number(row.residual_quantity) > 0) return true
  if (row.planned_quantity == null && Number(row.residual) > 0) return true
  return false
}

const open = ref(false)
const items = ref<AppendPlanItemInput[]>([])
const fromBulkSelection = ref(false)

function openWithItems(list: AppendPlanItemInput[], opts?: { fromBulk?: boolean }) {
  if (!list.length) return
  items.value = list
  fromBulkSelection.value = !!opts?.fromBulk
  open.value = true
}

function setOpen(v: boolean) {
  open.value = v
  if (!v) fromBulkSelection.value = false
}

function close() {
  setOpen(false)
}

function openFromSelection(
  selectedIds: Set<number>,
  residualRowFor: (id: number) => FeoPlanPosition | null,
  comparisonData: Record<number, { planned: FeoPlannedItem[] }>,
) {
  const toast = useToast()
  const byCompId = new Map<number, FeoPlannedItem>()
  for (const data of Object.values(comparisonData)) {
    for (const p of data.planned) byCompId.set(p.id, p)
  }
  const result: AppendPlanItemInput[] = []
  for (const id of selectedIds) {
    if (!(id > 0)) continue
    const resRow = residualRowFor(id)
    if (resRow && !hasUnpurchasedResidual(resRow)) continue
    const compItem = byCompId.get(id)
    if (!resRow && !compItem) continue
    const rq = resRow
      ? (Number(resRow.residual_quantity) > 0 ? Number(resRow.residual_quantity) : null)
      : (compItem?.quantity != null ? Number(compItem.quantity) : null)
    result.push({
      feo_planned_item_id: id,
      name: resRow?.name || compItem?.name || `Позиция #${id}`,
      residual_quantity: rq,
      unit: resRow?.unit || compItem?.unit || null,
      unit_price: resRow?.unit_price ?? (compItem?.unit_price != null ? Number(compItem.unit_price) : null),
    })
  }
  if (!result.length) {
    toast.addToast('У выбранных позиций нет незакупленного остатка', 'warning')
    return
  }
  openWithItems(result, { fromBulk: true })
}

export function useAppendToPurchaseDialog() {
  return {
    open,
    items,
    fromBulkSelection,
    openWithItems,
    openFromSelection,
    setOpen,
    close,
  }
}
