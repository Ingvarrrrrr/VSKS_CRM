import { nextTick, ref, type Ref } from 'vue'
import type { ForecastItem, PatchForecastItemPayload } from '@/api/forecasts'
import { QUARTER_MONTH_INDICES } from '@/composables/forecasts/format'

export type FeoRowKind = 'contracting' | 'payment'

export function useFeoTableInteractions(
  activeInputRef: Ref<HTMLInputElement[] | null>,
  onPatchItem: (itemId: number, payload: PatchForecastItemPayload) => void,
) {
  const hoveredColKey = ref<string | null>(null)
  const hoveredRowKey = ref<string | null>(null)
  const hoveredItemId = ref<number | null>(null)

  function setFeoHover(colKey: string | null, itemId: number | null, kind: FeoRowKind | null) {
    hoveredColKey.value = colKey
    hoveredItemId.value = itemId
    hoveredRowKey.value = itemId !== null && kind !== null ? `${itemId}-${kind}` : null
  }

  function clearFeoHover() {
    setFeoHover(null, null, null)
  }

  function isQuarterColActive(qi: number): boolean {
    if (!hoveredColKey.value) return false
    if (hoveredColKey.value === `qt-${qi}`) return true
    return QUARTER_MONTH_INDICES[qi].some(mIdx => hoveredColKey.value === `m-${mIdx}`)
  }

  function feoColClass(colKey: string, extra?: string) {
    const active = hoveredColKey.value === colKey
    const dimmed = hoveredColKey.value !== null && !active
    return [extra, { 'col-cross-active': active, 'col-cross-dimmed': dimmed }]
  }

  const editingKey = ref<string | null>(null)
  const editingValue = ref<string>('')
  const originalValue = ref<number>(0)

  function monthVal(item: ForecastItem, kind: FeoRowKind, mIdx: number): number {
    const arr = kind === 'contracting' ? item.contracting_months : item.payment_months
    return Number(arr?.[mIdx] || 0)
  }

  function isEditing(itemId: number, kind: FeoRowKind, mIdx: number): boolean {
    return editingKey.value === `${itemId}:${kind}:${mIdx}`
  }

  async function startEditCell(item: ForecastItem, kind: FeoRowKind, mIdx: number) {
    const cur = monthVal(item, kind, mIdx)
    editingKey.value = `${item.id}:${kind}:${mIdx}`
    originalValue.value = Math.round(cur)
    editingValue.value = String(Math.round(cur))
    await nextTick()
    const inp = activeInputRef.value?.[0]
    if (inp) {
      inp.focus()
      inp.select()
    }
  }

  function cancelEdit() {
    editingKey.value = null
  }

  function commitEdit(item: ForecastItem, kind: FeoRowKind, mIdx: number) {
    const key = `${item.id}:${kind}:${mIdx}`
    if (editingKey.value !== key) return
    editingKey.value = null
    const parsed = Number(editingValue.value)
    if (Number.isNaN(parsed) || parsed < 0) return
    if (Math.round(parsed) === Math.round(originalValue.value)) return

    const base = kind === 'contracting' ? [...item.contracting_months] : [...item.payment_months]
    while (base.length < 12) base.push(0)
    base[mIdx] = parsed
    if (kind === 'contracting') {
      onPatchItem(item.id, { contracting_months: base })
    } else {
      onPatchItem(item.id, { payment_months: base })
    }
  }

  return {
    hoveredColKey,
    hoveredRowKey,
    hoveredItemId,
    setFeoHover,
    clearFeoHover,
    isQuarterColActive,
    feoColClass,
    editingValue,
    activeInputRef,
    isEditing,
    startEditCell,
    cancelEdit,
    commitEdit,
  }
}
