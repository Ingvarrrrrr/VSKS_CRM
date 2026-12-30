import { computed, type Ref } from 'vue'
import { purchaseMethodLabel } from '@/constants/purchaseStatus'
import { formatMoney } from '@/utils/formatMoney'
import { formatCurrencyShort, purchaseEffectivePrice } from './dashboardFormat'
import type { SubsidyRow, CeilingWarningRow, WidgetsData } from './useDashboardData'
import type { EconomyByMethodRow } from './useEconomyByMethod'
import {
  MONTH_LABELS_SHORT,
  parseMonthForYear,
  buildRiskItems,
  aggregateMethodTotals,
  buildMonthlySeries,
  type SubsidyMethodBreakdown,
  type SubsidyMonthlyPoint,
  type SubsidyMetricItem,
  type DashboardRiskItem,
  type MethodAggregateItem,
  type MonthlyAggregatePoint,
} from './dashboardLayoutBuilders'

export {
  MONTH_LABELS_SHORT,
  type SubsidyMethodBreakdown,
  type SubsidyMonthlyPoint,
  type SubsidyMetricItem,
  type DashboardRiskItem,
  type MethodAggregateItem,
  type MonthlyAggregatePoint,
}

export function useDashboardLayoutMetrics(params: {
  filteredSubsidies: Ref<SubsidyRow[]>
  allPurchases: Ref<any[]>
  subsidiesNearCeiling: Ref<CeilingWarningRow[]>
  effectiveWidgets: Ref<WidgetsData | null>
  finplanData: Ref<any>
  economyByMethodRows: Ref<EconomyByMethodRow[]>
  selectedSubsidyIds: Ref<number[]>
  selectedYear: Ref<number>
  paidOverDeliveredSummary: Ref<{ amount: number; prepaymentAmount: number }>
}) {
  const todayIso = new Date().toISOString().slice(0, 10)

  const ceilingBySubId = computed(() => {
    const map = new Map<number, CeilingWarningRow>()
    for (const c of params.subsidiesNearCeiling.value) map.set(c.subsidy_id, c)
    return map
  })

  const purchasesBySubId = computed(() => {
    const map = new Map<number, any[]>()
    for (const p of params.allPurchases.value) {
      const sid = Number(p.subsidy_id)
      if (!sid) continue
      const arr = map.get(sid)
      if (arr) arr.push(p)
      else map.set(sid, [p])
    }
    return map
  })

  const subsidyMetrics = computed<SubsidyMetricItem[]>(() => {
    const year = params.selectedYear.value
    return params.filteredSubsidies.value.map((s) => {
      const list = purchasesBySubId.value.get(s.id) || []
      const ceil = ceilingBySubId.value.get(s.id)
      const budget = s.budget || 0
      const planSchedule = s.plan_schedule || 0
      const ordered = s.ordered || 0
      const contracted = s.contracted || 0
      const paid = s.paid || 0
      const delivered = s.widget?.delivered?.amount ?? 0
      const deliveredUnpaid = s.widget?.delivered_unpaid?.amount ?? 0
      const remaining = s.remaining ?? (budget - paid)
      const discrepancy = s.budget_discrepancy ?? 0
      const economy = s.economy_total ?? null
      const paidOverDelivered = s.paid_over_delivered ?? 0
      const ceilingExceeded = Boolean(ceil?.ceiling_exceeded)
      const ceilingNearWarning = Boolean(ceil && !ceil.ceiling_exceeded)
      const ceilingPct = ceil?.ceiling_committed_percent ?? 0

      let overdueCount = 0
      let mismatchCount = 0
      let goodsCount = 0
      let typedCount = 0

      const methodMap = new Map<string, SubsidyMethodBreakdown>()
      const monthly12: SubsidyMonthlyPoint[] = MONTH_LABELS_SHORT.map((label, idx) => ({
        month: idx + 1, label, ordered: 0, paid: 0,
      }))
      const monthsSet = new Set<number>()

      for (const p of list) {
        if (p.stopped_at) continue
        const eff = purchaseEffectivePrice(p)
        const planVal = Number(p.planned_total_price ?? p.total_nmck ?? eff) || eff
        const methodKey = p.purchase_method || 'unknown'
        const label = methodKey === 'unknown' ? 'Не указано' : (purchaseMethodLabel(methodKey) || methodKey)
        const existing = methodMap.get(methodKey) || {
          method: methodKey, label, count: 0, plan: 0, fact: 0, economy: null,
        }
        existing.count += 1
        existing.plan += planVal
        existing.fact += eff
        if (p.economy != null) existing.economy = (existing.economy ?? 0) + Number(p.economy)
        methodMap.set(methodKey, existing)

        if (p.execution_term && p.execution_term < todayIso && p.status !== 'paid') overdueCount += 1
        if (p.statement_article_mismatch || p.feo_mismatch) mismatchCount += 1
        if (Array.isArray(p.items)) {
          for (const it of p.items) {
            if (it.item_type === 'goods') { goodsCount += 1; typedCount += 1 }
            else if (it.item_type === 'services') { typedCount += 1 }
          }
        }
        const ordMonth = parseMonthForYear(p.contract_date || p.order_date || p.execution_term, year)
        if (ordMonth && ['contracted', 'ordered', 'delivered', 'paid'].includes(p.status)) {
          monthly12[ordMonth - 1]!.ordered += eff
          monthsSet.add(ordMonth)
        }
        const paidMonth = parseMonthForYear(p.payment_doc_date || p.delivery_date || p.contract_date, year)
        if (paidMonth && p.status === 'paid') {
          monthly12[paidMonth - 1]!.paid += Number(p.payment_amount ?? eff) || eff
          monthsSet.add(paidMonth)
        }
      }

      const overrun = budget > 0 && (s.planned > budget || contracted > budget)
      const riskLevel: 'danger' | 'warning' | 'normal' =
        overrun || ceilingExceeded || paidOverDelivered > 0.5 || (economy != null && economy < 0)
          ? 'danger'
          : ceilingNearWarning || deliveredUnpaid > 0 || Math.abs(discrepancy) > 0.01 || overdueCount > 0 || mismatchCount > 0
            ? 'warning'
            : 'normal'
      const towerGroup: 'attention' | 'progress' | 'normal' =
        riskLevel === 'danger' || overdueCount > 0 || mismatchCount > 0
          ? 'attention'
          : riskLevel === 'warning' || ordered > paid ? 'progress' : 'normal'

      const notes: string[] = []
      if (overrun) notes.push(`Перерасход над бюджетом ${formatCurrencyShort(Math.max(s.planned, contracted) - budget)}`)
      if (ceilingExceeded) notes.push(`Потолок ФЭО превышен (${ceilingPct}%)`)
      if (paidOverDelivered > 0.5) notes.push(`Оплачено больше поставленного: ${formatCurrencyShort(paidOverDelivered)}`)
      if (deliveredUnpaid > 0) notes.push(`Пост., не опл.: ${formatCurrencyShort(deliveredUnpaid)}`)
      if (overdueCount > 0) notes.push(`Просрочено: ${overdueCount} зак.`)
      if (mismatchCount > 0) notes.push(`Расхождений статей: ${mismatchCount}`)
      if (Math.abs(discrepancy) > 0.01) notes.push(`Δ ФЭО: ${formatCurrencyShort(discrepancy)}`)
      if (!notes.length && economy != null && economy > 0) notes.push(`Экономия +${formatCurrencyShort(economy)}`)
      if (!notes.length) notes.push(`${list.length} закупок в работе`)

      const statusTag =
        overrun ? 'Перерасход бюджета'
          : ceilingExceeded ? `Потолок ${ceilingPct}%`
            : paidOverDelivered > 0.5 ? 'Оплата > поставки'
              : overdueCount > 0 ? `Просрочка (${overdueCount})`
                : deliveredUnpaid > 0 ? 'Ждёт оплаты'
                  : economy != null && economy > 0 ? 'Экономия'
                    : 'В графике'

      const methods = Array.from(methodMap.values()).sort((a, b) => b.fact - a.fact)
      return {
        id: s.id, name: s.name, shortName: s.shortName || s.name, year: s.year,
        budget, planSchedule, feoPlanned: s.total_feo_planned ?? 0,
        ordered, contracted, delivered, paid,
        paidConfirmed: s.paid_confirmed ?? 0, paidDeclared: s.paid_declared ?? paid,
        remaining, deliveredUnpaid, redistributable: s.redistributable ?? 0,
        economy, discrepancy, paidOverDelivered, ceilingExceeded, ceilingNearWarning, ceilingPct,
        feoEntered: s.feo_entered !== false,
        usagePct: budget > 0 ? Math.round((paid / budget) * 1000) / 10 : 0,
        orderedPct: budget > 0 ? Math.min(100, Math.round((ordered / budget) * 1000) / 10) : 0,
        purchasesCount: list.length,
        goodsSharePct: typedCount > 0 ? Math.round((goodsCount / typedCount) * 100) : null,
        overdueCount, mismatchCount, riskLevel, towerGroup, statusTag,
        statusNote: notes.slice(0, 2).join(' · '),
        methods, methodsSet: new Set(methods.map(m => m.method)), monthly12, monthsSet,
      }
    })
  })

  const riskItems = computed(() => buildRiskItems(subsidyMetrics.value))

  const totals = computed(() => {
    const subs = subsidyMetrics.value
    const sum = (fn: (s: SubsidyMetricItem) => number) => subs.reduce((a, r) => a + fn(r), 0)
    const budget = sum(r => r.budget)
    const paid = sum(r => r.paid)
    const hasEcon = subs.some(s => s.economy != null)
    return {
      budget,
      planSchedule: sum(r => r.planSchedule),
      feoPlanned: sum(r => r.feoPlanned),
      ordered: sum(r => r.ordered),
      contracted: sum(r => r.contracted),
      delivered: params.effectiveWidgets.value?.delivered?.amount ?? sum(r => r.delivered),
      deliveredUnpaid: params.effectiveWidgets.value?.delivered_unpaid?.amount ?? sum(r => r.deliveredUnpaid),
      paid,
      paidConfirmed: sum(r => r.paidConfirmed),
      paidDeclared: sum(r => r.paidDeclared),
      remaining: sum(r => r.remaining),
      redistributable: sum(r => r.redistributable),
      economy: hasEcon ? sum(r => r.economy ?? 0) : null,
      discrepancy: sum(r => r.discrepancy),
      paidOverDelivered: params.paidOverDeliveredSummary.value.amount,
      purchasesCount: sum(r => r.purchasesCount),
      usagePct: budget > 0 ? Math.round((paid / budget) * 1000) / 10 : 0,
    }
  })

  const methodTotals = computed(() =>
    aggregateMethodTotals(params.selectedSubsidyIds.value, params.economyByMethodRows.value, subsidyMetrics.value)
  )

  const monthlySeries = computed(() =>
    buildMonthlySeries(subsidyMetrics.value, params.finplanData.value, params.selectedYear.value)
  )

  return {
    subsidyMetrics,
    riskItems,
    totals,
    methodTotals,
    monthlySeries,
    fmtExact: formatMoney,
    fmtShort: formatCurrencyShort,
  }
}
