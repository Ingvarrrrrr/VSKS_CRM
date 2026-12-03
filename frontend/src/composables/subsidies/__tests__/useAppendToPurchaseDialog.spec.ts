import { describe, it, expect } from 'vitest'
import {
  buildAppendItemsFromSelection,
  canAppendNotStartedItem,
  hasUnpurchasedResidual,
} from '../useAppendToPurchaseDialog'
import type { FeoPlanPosition } from '@/composables/useFeoPlannedResiduals'

function makePos(overrides: Partial<FeoPlanPosition> = {}): FeoPlanPosition {
  return {
    id: 1,
    name: 'Тест',
    path: 'Раздел',
    category_id: 10,
    kind: 'planned_item',
    planned_quantity: 1,
    unit: 'шт',
    planned_amount: 1000,
    unit_price: 1000,
    consumed: 0,
    consumed_quantity: 0,
    residual: 1000,
    residual_quantity: 1,
    key: 'planned_item:1',
    ...overrides,
  }
}

describe('useAppendToPurchaseDialog helpers', () => {
  it('hasUnpurchasedResidual requires planned_quantity > 0, residual_quantity > 0 and unit_price > 0', () => {
    expect(hasUnpurchasedResidual(null)).toBe(false)
    expect(hasUnpurchasedResidual(makePos({ planned_quantity: 5, residual_quantity: 2, unit_price: 100, residual: 200 }))).toBe(true)
    expect(hasUnpurchasedResidual(makePos({ planned_quantity: 5, residual_quantity: 0, unit_price: 100, residual: 200 }))).toBe(false)
    // Суммовые позиции без количества или без цены за ед. запрещены
    expect(hasUnpurchasedResidual(makePos({ planned_quantity: 0, residual_quantity: 0, unit_price: 50000, residual: 50000 }))).toBe(false)
    expect(hasUnpurchasedResidual(makePos({ planned_quantity: null, residual_quantity: 0, unit_price: 50000, residual: 50000 }))).toBe(false)
    expect(hasUnpurchasedResidual(makePos({ planned_quantity: 0, residual_quantity: 2, unit_price: 50000, residual: 50000 }))).toBe(false)
    expect(hasUnpurchasedResidual(makePos({ planned_quantity: 5, residual_quantity: 2, unit_price: 0, residual: 200 }))).toBe(false)
    expect(hasUnpurchasedResidual(makePos({ planned_quantity: 5, residual_quantity: 2, unit_price: null, residual: 200 }))).toBe(false)
    expect(hasUnpurchasedResidual(makePos({ planned_quantity: 0, residual_quantity: 0, residual: 0 }))).toBe(false)
  })

  it('canAppendNotStartedItem checks residual_quantity > 0 and unit_price > 0 (and planned_quantity if present)', () => {
    expect(canAppendNotStartedItem(null)).toBe(false)
    expect(canAppendNotStartedItem({ residual_quantity: 3, unit_price: 500, planned_quantity: null })).toBe(true)
    expect(canAppendNotStartedItem({ residual_quantity: 3, unit_price: 500, planned_quantity: 5 })).toBe(true)
    expect(canAppendNotStartedItem({ residual_quantity: 0, unit_price: 500, planned_quantity: null })).toBe(false)
    expect(canAppendNotStartedItem({ residual_quantity: 3, unit_price: 0, planned_quantity: null })).toBe(false)
    expect(canAppendNotStartedItem({ residual_quantity: 3, unit_price: null, planned_quantity: null })).toBe(false)
    expect(canAppendNotStartedItem({ residual_quantity: 3, unit_price: 500, planned_quantity: 0 })).toBe(false)
  })

  it('buildAppendItemsFromSelection skips sum-only and zero-price items and keeps multiple valid items', () => {
    const byId = new Map<number, FeoPlanPosition>([
      [101, makePos({ id: 101, name: 'Ноутбук', planned_quantity: 3, residual_quantity: 2, unit: 'шт', unit_price: 50000, residual: 100000 })],
      [102, makePos({ id: 102, name: 'ГСМ (суммовая)', planned_quantity: 0, residual_quantity: 0, unit: '', unit_price: 50000, residual: 50000 })],
      [103, makePos({ id: 103, name: 'Уже куплено', planned_quantity: 1, residual_quantity: 0, unit_price: 1000, residual: 0 })],
      [105, makePos({ id: 105, name: 'Без цены за ед.', planned_quantity: 10, residual_quantity: 10, unit: 'л', unit_price: 0, residual: 0 })],
    ])
    const res = buildAppendItemsFromSelection(
      new Set([101, 102, 103, 104, 105, 106]),
      (id) => byId.get(id) ?? null,
      {
        99: {
          planned: [
            { id: 104, name: 'Из другой таблицы', quantity: 4, unit: 'усл', unit_price: 2500, amount: 10000 } as any,
            { id: 106, name: 'Суммовая из другой таблицы', quantity: 0, unit: '', unit_price: 0, amount: 15000 } as any,
          ],
        },
      },
    )
    expect(res.skippedCount).toBe(4) // 102 (sum-only), 103 (no residual), 105 (unit_price=0), 106 (compItem sum-only)
    expect(res.items.map(i => i.feo_planned_item_id)).toEqual([101, 104])
    expect(res.items[0]).toEqual({
      feo_planned_item_id: 101,
      name: 'Ноутбук',
      residual_quantity: 2,
      residual_amount: 100000,
      unit: 'шт',
      unit_price: 50000,
    })
    expect(res.items[1]).toEqual({
      feo_planned_item_id: 104,
      name: 'Из другой таблицы',
      residual_quantity: 4,
      residual_amount: 10000,
      unit: 'усл',
      unit_price: 2500,
    })
  })
})
