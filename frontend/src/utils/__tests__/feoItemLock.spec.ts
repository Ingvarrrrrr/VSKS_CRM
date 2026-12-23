import { describe, expect, it } from 'vitest'
import {
  feoLockChipLabel,
  isItemFeoCategoryLocked,
  isWishItemCategoryLockedByPlan,
  shouldKeepPlannedItemOnCategoryChange,
} from '../feoItemLock'

describe('feoItemLock — from_plan SSOT', () => {
  it('ручная заявка с присвоенной предсуществующей плановой позицией (кейс №300 Любарец) НЕ блокируется и не имеет чипа "из плана"', () => {
    const lubaretsItem = {
      from_plan: false,
      feo_planned_item_id: 57149,
      planned_item_auto_created: false,
      wish_item_id: null,
    }
    expect(isItemFeoCategoryLocked(lubaretsItem)).toBe(false)
    expect(isWishItemCategoryLockedByPlan(lubaretsItem, true)).toBe(false)
    expect(feoLockChipLabel(lubaretsItem, true)).toBeNull()
    expect(shouldKeepPlannedItemOnCategoryChange(lubaretsItem)).toBe(false)
  })

  it('автосозданная плановая позиция при согласовании заявки НЕ блокируется и сохраняется в payload для переноса', () => {
    const autoItem = {
      from_plan: false,
      feo_planned_item_id: 501,
      planned_item_auto_created: true,
      wish_item_id: null,
    }
    expect(isItemFeoCategoryLocked(autoItem)).toBe(false)
    expect(isWishItemCategoryLockedByPlan(autoItem, true)).toBe(false)
    expect(feoLockChipLabel(autoItem, true)).toBeNull()
    expect(shouldKeepPlannedItemOnCategoryChange(autoItem)).toBe(true)
  })

  it('позиция из Плана закупок (from_plan=true) блокируется и показывает чип "из плана" / "из заявки"', () => {
    const planWishItem = {
      from_plan: true,
      feo_planned_item_id: 57149,
      planned_item_auto_created: false,
      wish_item_id: null,
    }
    const planPurchaseItem = {
      from_plan: true,
      feo_planned_item_id: 57149,
      wish_item_id: 10,
    }
    expect(isItemFeoCategoryLocked(planWishItem)).toBe(true)
    expect(isWishItemCategoryLockedByPlan(planWishItem, true)).toBe(true)
    expect(isWishItemCategoryLockedByPlan(planWishItem, false)).toBe(false)
    expect(feoLockChipLabel(planWishItem, true)).toBe('из плана')
    expect(feoLockChipLabel(planPurchaseItem, false)).toBe('из заявки')
    expect(shouldKeepPlannedItemOnCategoryChange(planWishItem)).toBe(true)
  })
})
