import { purchaseMethodLabel } from '@/constants/purchaseStatus'
import { formatMoney } from '@/utils/formatMoney'
import type { EconomyByMethodRow } from './useEconomyByMethod'
import type { FocusStage } from './useDashboardCrossFocus'

export const MONTH_LABELS_SHORT = ['Янв', 'Фев', 'Мар', 'Апр', 'Май', 'Июн', 'Июл', 'Авг', 'Сен', 'Окт', 'Ноя', 'Дек']

export interface SubsidyMethodBreakdown {
  method: string
  label: string
  count: number
  plan: number
  fact: number
  economy: number | null
}

export interface SubsidyMonthlyPoint {
  month: number
  label: string
  ordered: number
  paid: number
}

export interface SubsidyMetricItem {
  id: number
  name: string
  shortName: string
  year: number
  budget: number
  planSchedule: number
  feoPlanned: number
  ordered: number
  contracted: number
  delivered: number
  paid: number
  paidConfirmed: number
  paidDeclared: number
  remaining: number
  deliveredUnpaid: number
  redistributable: number
  economy: number | null
  discrepancy: number
  paidOverDelivered: number
  ceilingExceeded: boolean
  ceilingNearWarning: boolean
  ceilingPct: number
  feoEntered: boolean
  usagePct: number
  orderedPct: number
  purchasesCount: number
  goodsSharePct: number | null
  overdueCount: number
  mismatchCount: number
  riskLevel: 'danger' | 'warning' | 'normal'
  towerGroup: 'attention' | 'progress' | 'normal'
  statusTag: string
  statusNote: string
  methods: SubsidyMethodBreakdown[]
  methodsSet: Set<string>
  monthly12: SubsidyMonthlyPoint[]
  monthsSet: Set<number>
}

export interface DashboardRiskItem {
  key: string
  subsidyId: number
  subsidyName: string
  severity: 'danger' | 'warning' | 'info'
  stage: FocusStage
  title: string
  metricText: string
  desc: string
  route: string
}

export interface MethodAggregateItem {
  method: string
  label: string
  purchases: number
  plan: number | null
  fact: number | null
  economy: number | null
  economyPct: number | null
}

export interface MonthlyAggregatePoint {
  month: number
  label: string
  plan: number
  committed: number
  ordered: number
  paid: number
  overdue: number
  cumPlan: number
  cumOrdered: number
  cumPaid: number
}

export function parseMonthForYear(iso: string | null | undefined, year: number): number | null {
  if (!iso || typeof iso !== 'string') return null
  const m = iso.match(/^(\d{4})-(\d{2})/)
  if (!m) return null
  const y = Number(m[1])
  const mo = Number(m[2])
  if (y !== year || mo < 1 || mo > 12) return null
  return mo
}

export function buildRiskItems(subs: SubsidyMetricItem[]): DashboardRiskItem[] {
  const items: DashboardRiskItem[] = []
  for (const s of subs) {
    if (s.paidOverDelivered > 0.5) {
      items.push({
        key: `pod-${s.id}`,
        subsidyId: s.id,
        subsidyName: s.name,
        severity: 'danger',
        stage: 'paid',
        title: `${s.shortName}: оплачено > поставлено`,
        metricText: `+${formatMoney(s.paidOverDelivered)}`,
        desc: 'Кассовые оплаты опережают подтверждённые поставки по актам.',
        route: `/orders?subsidy_id=${s.id}`,
      })
    }
    if (s.ceilingExceeded || s.ceilingNearWarning) {
      items.push({
        key: `ceil-${s.id}`,
        subsidyId: s.id,
        subsidyName: s.name,
        severity: s.ceilingExceeded ? 'danger' : 'warning',
        stage: 'ordered',
        title: `${s.shortName}: ${s.ceilingExceeded ? 'потолок ФЭО превышен' : 'у потолка ФЭО'}`,
        metricText: `${s.ceilingPct}%`,
        desc: 'Сумма заказанного с графиком приблизилась или превысила лимит субсидии.',
        route: `/subsidies?sid=${s.id}`,
      })
    }
    if (s.overdueCount > 0) {
      items.push({
        key: `over-${s.id}`,
        subsidyId: s.id,
        subsidyName: s.name,
        severity: 'danger',
        stage: 'ordered',
        title: `${s.shortName}: просроченные закупки`,
        metricText: `${s.overdueCount} зак.`,
        desc: 'Истёк срок исполнения по незавершённым процедурам.',
        route: `/orders?subsidy_id=${s.id}&overdue=1`,
      })
    }
    if (s.deliveredUnpaid > 0) {
      items.push({
        key: `unpaid-${s.id}`,
        subsidyId: s.id,
        subsidyName: s.name,
        severity: s.deliveredUnpaid > 1_000_000 ? 'warning' : 'info',
        stage: 'unpaid',
        title: `${s.shortName}: поставлено, не оплачено`,
        metricText: formatMoney(s.deliveredUnpaid),
        desc: 'Принятые поставки ожидают проведения платежа.',
        route: `/orders?subsidy_id=${s.id}&status=delivered`,
      })
    }
    if (Math.abs(s.discrepancy) > 0.01) {
      items.push({
        key: `disc-${s.id}`,
        subsidyId: s.id,
        subsidyName: s.name,
        severity: 'warning',
        stage: 'plan',
        title: `${s.shortName}: расхождение ФЭО`,
        metricText: `Δ ${formatMoney(s.discrepancy)}`,
        desc: 'Расхождение между разбивкой ФЭО и плановой суммой субсидии.',
        route: `/subsidies?sid=${s.id}`,
      })
    }
    if (s.economy != null && s.economy < 0) {
      items.push({
        key: `econ-${s.id}`,
        subsidyId: s.id,
        subsidyName: s.name,
        severity: 'danger',
        stage: 'economy',
        title: `${s.shortName}: переплата к плану`,
        metricText: formatMoney(s.economy),
        desc: 'Сумма договоров превышает плановую оценку по позициям.',
        route: `/orders?subsidy_id=${s.id}`,
      })
    }
  }
  const order = { danger: 0, warning: 1, info: 2 }
  return items.sort((a, b) => order[a.severity] - order[b.severity]).slice(0, 12)
}

export function aggregateMethodTotals(
  selectedSubsidyIds: number[],
  economyByMethodRows: EconomyByMethodRow[],
  subs: SubsidyMetricItem[],
): MethodAggregateItem[] {
  if (selectedSubsidyIds.length === 0 && economyByMethodRows.length > 0) {
    const grouped = new Map<string, MethodAggregateItem>()
    for (const r of economyByMethodRows) {
      if (r.is_total) continue
      const key = r.method || 'unknown'
      const cur = grouped.get(key)
      if (!cur) {
        grouped.set(key, {
          method: key,
          label: key === 'unknown' ? 'Не указано' : (purchaseMethodLabel(key) || r.label),
          purchases: r.purchases,
          plan: r.plan,
          fact: r.fact,
          economy: r.economy,
          economyPct: r.economy_pct,
        })
      } else {
        cur.purchases += r.purchases
        if (r.plan != null) cur.plan = (cur.plan ?? 0) + r.plan
        if (r.fact != null) cur.fact = (cur.fact ?? 0) + r.fact
        if (r.economy != null) cur.economy = (cur.economy ?? 0) + r.economy
        cur.economyPct = cur.plan && cur.economy != null ? (cur.economy / cur.plan) * 100 : cur.economyPct
      }
    }
    return Array.from(grouped.values()).sort((a, b) => (b.plan ?? b.fact ?? 0) - (a.plan ?? a.fact ?? 0))
  }
  const map = new Map<string, MethodAggregateItem>()
  for (const s of subs) {
    for (const m of s.methods) {
      const cur = map.get(m.method) || {
        method: m.method, label: m.label, purchases: 0, plan: 0, fact: 0, economy: null, economyPct: null,
      }
      cur.purchases += m.count
      cur.plan = (cur.plan ?? 0) + m.plan
      cur.fact = (cur.fact ?? 0) + m.fact
      if (m.economy != null) cur.economy = (cur.economy ?? 0) + m.economy
      cur.economyPct = cur.plan && cur.economy != null ? (cur.economy / cur.plan) * 100 : null
      map.set(m.method, cur)
    }
  }
  return Array.from(map.values()).sort((a, b) => (b.fact ?? 0) - (a.fact ?? 0))
}

export function buildMonthlySeries(subs: SubsidyMetricItem[], finplanData: any, year: number): MonthlyAggregatePoint[] {
  const fp = finplanData?.by_month
  const fpPlanMap = new Map<number, number>()
  const fpCommMap = new Map<number, number>()
  const fpOverMap = new Map<number, number>()
  for (const row of fp?.feo_plan || []) {
    const m = parseMonthForYear(row.period, year)
    if (m) fpPlanMap.set(m, (fpPlanMap.get(m) ?? 0) + Number(row.amount || 0))
  }
  for (const row of fp?.committed || []) {
    const m = parseMonthForYear(row.period, year)
    if (m) fpCommMap.set(m, (fpCommMap.get(m) ?? 0) + Number(row.amount || 0))
  }
  for (const row of fp?.overdue || []) {
    const m = parseMonthForYear(row.period, year)
    if (m) fpOverMap.set(m, Number(row.accumulated ?? row.amount ?? 0))
  }
  let cPlan = 0, cOrd = 0, cPaid = 0
  return MONTH_LABELS_SHORT.map((label, idx) => {
    const month = idx + 1
    let ordered = 0, paid = 0
    for (const s of subs) {
      ordered += s.monthly12[idx]?.ordered ?? 0
      paid += s.monthly12[idx]?.paid ?? 0
    }
    const plan = fpPlanMap.get(month) ?? 0
    const committed = fpCommMap.get(month) ?? 0
    cPlan += plan
    cOrd += Math.max(ordered, committed)
    cPaid += paid
    return {
      month, label, plan, committed, ordered, paid,
      overdue: fpOverMap.get(month) ?? 0,
      cumPlan: cPlan, cumOrdered: cOrd, cumPaid: cPaid,
    }
  })
}
