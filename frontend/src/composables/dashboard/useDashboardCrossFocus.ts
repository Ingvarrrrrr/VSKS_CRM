import { ref, computed, type ComputedRef } from 'vue'

export type FocusStage =
  | 'budget' | 'plan' | 'ordered' | 'contracts' | 'delivered'
  | 'paid' | 'unpaid' | 'free' | 'economy' | 'redistributable'

export interface CrossFocusSubsidyRef {
  id: number
  budget: number
  planSchedule: number
  ordered: number
  contracted: number
  delivered: number
  paid: number
  deliveredUnpaid: number
  remaining: number
  economy: number | null
  redistributable: number
  methodsSet: Set<string>
  monthsSet: Set<number>
}

export interface CrossFocusRiskRef {
  key: string
  subsidyId: number
  stage?: FocusStage
}

export function stageValueForSubsidy(sub: CrossFocusSubsidyRef, stage: FocusStage): number {
  switch (stage) {
    case 'budget': return sub.budget
    case 'plan': return sub.planSchedule
    case 'ordered': return sub.ordered
    case 'contracts': return sub.contracted
    case 'delivered': return sub.delivered
    case 'paid': return sub.paid
    case 'unpaid': return sub.deliveredUnpaid
    case 'free': return Math.abs(sub.budget - sub.planSchedule)
    case 'economy': return sub.economy == null ? 0 : Math.abs(sub.economy)
    case 'redistributable': return sub.redistributable
  }
}

export function useDashboardCrossFocus(ctx: {
  subsidies: ComputedRef<CrossFocusSubsidyRef[]>
  risks: ComputedRef<CrossFocusRiskRef[]>
}) {
  const hoveredSubsidyId = ref<number | null>(null)
  const selectedSubsidyId = ref<number | null>(null)
  const hoveredStage = ref<FocusStage | null>(null)
  const hoveredMethod = ref<string | null>(null)
  const hoveredMonth = ref<number | null>(null)
  const hoveredRisk = ref<string | null>(null)

  const activeRisk = computed<CrossFocusRiskRef | null>(() => {
    if (!hoveredRisk.value) return null
    return ctx.risks.value.find(r => r.key === hoveredRisk.value) ?? null
  })

  const activeSubsidyId = computed<number | null>(() =>
    hoveredSubsidyId.value ?? activeRisk.value?.subsidyId ?? selectedSubsidyId.value
  )

  const activeSubsidy = computed<CrossFocusSubsidyRef | null>(() => {
    const id = activeSubsidyId.value
    if (id == null) return null
    return ctx.subsidies.value.find(s => s.id === id) ?? null
  })

  const activeStage = computed<FocusStage | null>(() =>
    hoveredStage.value ?? activeRisk.value?.stage ?? null
  )

  const hasAnyFocus = computed(() =>
    hoveredSubsidyId.value !== null ||
    selectedSubsidyId.value !== null ||
    hoveredStage.value !== null ||
    hoveredMethod.value !== null ||
    hoveredMonth.value !== null ||
    hoveredRisk.value !== null
  )

  function isFocusedSubsidy(id: number): boolean {
    if (activeSubsidyId.value !== null) return id === activeSubsidyId.value
    const sub = ctx.subsidies.value.find(s => s.id === id)
    if (!sub) return false
    if (hoveredMethod.value) return sub.methodsSet.has(hoveredMethod.value)
    if (hoveredMonth.value !== null) return sub.monthsSet.has(hoveredMonth.value)
    if (activeStage.value) return stageValueForSubsidy(sub, activeStage.value) > 0
    return false
  }

  function isDimmedSubsidy(id: number): boolean {
    if (!hasAnyFocus.value) return false
    return !isFocusedSubsidy(id)
  }

  function isFocusedStage(stage: FocusStage): boolean {
    if (activeStage.value) return activeStage.value === stage
    if (activeSubsidy.value) return stageValueForSubsidy(activeSubsidy.value, stage) > 0
    return false
  }

  function isDimmedStage(stage: FocusStage): boolean {
    if (activeStage.value) return activeStage.value !== stage
    if (activeSubsidy.value) return stageValueForSubsidy(activeSubsidy.value, stage) <= 0
    return false
  }

  function isFocusedMethod(method: string): boolean {
    if (hoveredMethod.value) return hoveredMethod.value === method
    if (activeSubsidy.value) return activeSubsidy.value.methodsSet.has(method)
    return false
  }

  function isDimmedMethod(method: string): boolean {
    if (hoveredMethod.value) return hoveredMethod.value !== method
    if (activeSubsidy.value) return !activeSubsidy.value.methodsSet.has(method)
    return false
  }

  function isFocusedMonth(month: number): boolean {
    if (hoveredMonth.value !== null) return hoveredMonth.value === month
    if (activeSubsidy.value) return activeSubsidy.value.monthsSet.has(month)
    return false
  }

  function isDimmedMonth(month: number): boolean {
    if (hoveredMonth.value !== null) return hoveredMonth.value !== month
    if (activeSubsidy.value) return !activeSubsidy.value.monthsSet.has(month)
    return false
  }

  function isDimmedRisk(riskKey: string, subsidyId?: number): boolean {
    if (hoveredRisk.value) return hoveredRisk.value !== riskKey
    if (activeSubsidyId.value !== null && subsidyId !== undefined) return subsidyId !== activeSubsidyId.value
    if (hoveredMethod.value && subsidyId !== undefined) {
      const sub = ctx.subsidies.value.find(s => s.id === subsidyId)
      return sub ? !sub.methodsSet.has(hoveredMethod.value) : false
    }
    if (hoveredMonth.value !== null && subsidyId !== undefined) {
      const sub = ctx.subsidies.value.find(s => s.id === subsidyId)
      return sub ? !sub.monthsSet.has(hoveredMonth.value) : false
    }
    return false
  }

  function toggleSelectSubsidy(id: number) {
    selectedSubsidyId.value = selectedSubsidyId.value === id ? null : id
  }

  function clearFocus() {
    hoveredSubsidyId.value = null
    selectedSubsidyId.value = null
    hoveredStage.value = null
    hoveredMethod.value = null
    hoveredMonth.value = null
    hoveredRisk.value = null
  }

  return {
    hoveredSubsidyId, selectedSubsidyId, hoveredStage, hoveredMethod, hoveredMonth, hoveredRisk,
    activeSubsidyId, activeStage, hasAnyFocus,
    isDimmedSubsidy, isFocusedSubsidy, isDimmedStage, isFocusedStage,
    isDimmedMethod, isFocusedMethod, isDimmedMonth, isFocusedMonth,
    isDimmedRisk, toggleSelectSubsidy, clearFocus,
  }
}

export type DashboardCrossFocus = ReturnType<typeof useDashboardCrossFocus>
