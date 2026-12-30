import { PURCHASE_STATUS_ORDER } from '@/constants/purchaseStatus'
import { formatMoney } from '@/utils/formatMoney'
import {
  statusLabelFor,
  feoExcessChip,
  ceilingBlockedChip,
  stoppedPurchaseLine,
} from '@/composables/orders/ordersLabels'
import type { Purchase } from '@/composables/orders/ordersTypes'

const ADVANCE_STAGE_KEYS = ['wishes', 'delivered', 'paid']

export interface EditorialStageSegment {
  key: string
  label: string
}

export interface EditorialStageMeta {
  segments: EditorialStageSegment[]
  currentIdx: number
  hasCritical: boolean
  stepText: string
}

export interface EditorialControlProblem {
  key: string
  text: string
  tooltip: string
  clickable?: boolean
  onClick?: () => void
}

export function plannedArticleText(item: Purchase): string {
  return (
    item.feo_category_name ||
    item.statement_article_mismatch?.plan_feo_name ||
    item.statement_article_mismatch?.plan_code ||
    ''
  )
}

export function buildEditorialStageMeta(
  item: Purchase,
  ceilingBadges: Map<number, number>
): EditorialStageMeta {
  const keys =
    item.purchase_method === 'advance' && ADVANCE_STAGE_KEYS.includes(item.status)
      ? ADVANCE_STAGE_KEYS
      : PURCHASE_STATUS_ORDER
  const segments = keys.map(k => ({ key: k, label: statusLabelFor(item, k) }))
  const rawIdx = keys.indexOf(item.status)
  const currentIdx = rawIdx >= 0 ? rawIdx : 0
  const hasCritical = Boolean(
    item.statement_article_mismatch ||
      item.ceiling_blocked ||
      ceilingBadges.has(item.id) ||
      item.stopped_at
  )
  return {
    segments,
    currentIdx,
    hasCritical,
    stepText: `${currentIdx + 1}/${segments.length}`,
  }
}

export function buildEditorialProblems(
  item: Purchase,
  ceilingBadges: Map<number, number>,
  onOpenCeiling: (item: Purchase) => void
): EditorialControlProblem[] {
  const out: EditorialControlProblem[] = []
  if (item.stopped_at) {
    out.push({
      key: 'stopped',
      text: 'Остановлена',
      tooltip: `Закупка остановлена: ${stoppedPurchaseLine(item)}`,
    })
  }
  const overAmt =
    ceilingBadges.get(item.id) ?? (item.ceiling_blocked ? item.ceiling_over_amount : undefined)
  if (ceilingBadges.has(item.id) || item.ceiling_blocked) {
    const chip = ceilingBlockedChip(overAmt)
    out.push({
      key: 'ceiling',
      text: overAmt != null ? `Потолок +${formatMoney(overAmt)}` : 'Потолок ФЭО',
      tooltip: chip.title,
      clickable: Boolean(item.subsidy_id),
      onClick: () => onOpenCeiling(item),
    })
  }
  if (item.statement_article_mismatch) {
    const m = item.statement_article_mismatch
    const cnt = (m.mismatch_count ?? 0) > 1 ? ` (${m.mismatch_count})` : ''
    out.push({
      key: 'article',
      text: `Не та статья${cnt}`,
      tooltip: m.message,
    })
  }
  if (item.feo_mismatch) {
    const msgs = (item.feo_mismatch_items || [])
      .map(mi => mi.message)
      .filter(Boolean)
      .join('; ')
    out.push({
      key: 'feo_mismatch',
      text: 'Расхождение ФЭО',
      tooltip: msgs || 'Категория ФЭО в шапке не совпадает с позициями',
    })
  }
  if (item.feo_excess && item.feo_excess_state !== 'approved') {
    const chip = feoExcessChip(item)
    out.push({
      key: 'feo_excess',
      text: item.feo_excess_state === 'pending' ? 'ФЭО на согласовании' : 'Превышение ФЭО',
      tooltip: chip.title,
    })
  }
  return out
}
