import { ref, watch } from 'vue'

export type SubsidyStageKey =
  | 'budget'
  | 'planned'
  | 'ordered'
  | 'paid'
  | 'free'
  | 'work'
  | 'contracts'
  | 'delivered'
  | 'delivered_unpaid'
  | 'redistributable'
  | 'economy'
  | 'balance'

export type SubsidyKindKey = 'goods' | 'services' | 'payroll' | 'unspecified'

const KPI_STAGE_SET = new Set<SubsidyStageKey>([
  'budget',
  'planned',
  'ordered',
  'paid',
  'free',
  'work',
  'contracts',
  'delivered',
  'delivered_unpaid',
  'redistributable',
  'economy',
  'balance',
])

const KPI_CLASS_TO_STAGE: Array<[string, SubsidyStageKey]> = [
  ['kpi-budget', 'budget'],
  ['kpi-plan_schedule', 'planned'],
  ['kpi-work', 'work'],
  ['kpi-ordered', 'ordered'],
  ['kpi-contracts', 'contracts'],
  ['kpi-delivered_unpaid', 'delivered_unpaid'],
  ['kpi-delivered', 'delivered'],
  ['kpi-paid', 'paid'],
  ['kpi-free', 'free'],
  ['kpi-redistributable', 'redistributable'],
  ['kpi-economy', 'economy'],
  ['kpi-balance', 'balance'],
]

const KIND_CLASSES: SubsidyKindKey[] = ['goods', 'services', 'payroll', 'unspecified']

// Цвета статусов из constants/purchaseStatus.ts в нормализованном rgb() браузера
const FEO_RGB_TO_STAGE: Record<string, SubsidyStageKey> = {
  'rgb(245, 158, 11)': 'planned',
  'rgb(20, 184, 166)': 'work',
  'rgb(99, 102, 241)': 'contracts',
  'rgb(14, 165, 233)': 'ordered',
  'rgb(139, 92, 246)': 'delivered',
  'rgb(34, 197, 94)': 'paid',
}

const STAGE_TO_FEO_RGB: Partial<Record<SubsidyStageKey, string>> = {
  planned: 'rgb(245, 158, 11)',
  work: 'rgb(20, 184, 166)',
  contracts: 'rgb(99, 102, 241)',
  ordered: 'rgb(14, 165, 233)',
  delivered: 'rgb(139, 92, 246)',
  paid: 'rgb(34, 197, 94)',
}

const hoveredStage = ref<SubsidyStageKey | null>(null)
const hoveredKind = ref<SubsidyKindKey | null>(null)
const hoveredFeoColor = ref<string | null>(null)

export function setHoveredStage(stage: SubsidyStageKey | null) {
  hoveredStage.value = stage
}

export function clearHoveredStage(stage?: SubsidyStageKey) {
  if (!stage || hoveredStage.value === stage) {
    hoveredStage.value = null
  }
}

export function setHoveredKind(kind: SubsidyKindKey | null) {
  hoveredKind.value = kind
}

export function clearHoveredKind(kind?: SubsidyKindKey) {
  if (!kind || hoveredKind.value === kind) {
    hoveredKind.value = null
  }
}

export function stageHighlightClass(stage: SubsidyStageKey, scopeStages: readonly SubsidyStageKey[]): string {
  if (hoveredKind.value) return ''
  const active = hoveredStage.value
  if (!active || !scopeStages.includes(active)) return ''
  return active === stage ? 'sub-hl-active' : 'sub-hl-dim'
}

export function useSubsidyCrossHighlight() {
  return {
    hoveredStage,
    hoveredKind,
    hoveredFeoColor,
    setHoveredStage,
    clearHoveredStage,
    setHoveredKind,
    clearHoveredKind,
    stageHighlightClass,
  }
}

function readKpiStage(el: Element): SubsidyStageKey | null {
  for (const [cls, stage] of KPI_CLASS_TO_STAGE) {
    if (el.classList.contains(cls)) return stage
  }
  return null
}

function readKindFromRow(el: Element): SubsidyKindKey | null {
  for (const kind of KIND_CLASSES) {
    if (el.querySelector(`.kpi-split-dot-${kind}`)) return kind
  }
  return null
}

function readBudgetSegStage(el: Element): SubsidyStageKey | null {
  if (el.classList.contains('bb-seg-paid')) return 'paid'
  if (el.classList.contains('bb-seg-ordered')) return 'ordered'
  if (el.classList.contains('bb-seg-planned')) return 'planned'
  if (el.classList.contains('bb-seg-free')) return 'free'
  return null
}

function readFeoStageColor(el: Element): string | null {
  if (el.classList.contains('feo-stage-bar__seg')) {
    return getComputedStyle(el).backgroundColor || null
  }
  const dot = el.querySelector('.feo-stage-legend__dot, .feo-stage-bar__sum-dot')
  return dot ? (getComputedStyle(dot).backgroundColor || null) : null
}

function syncKindDomClasses(rootEl: HTMLElement, kind: SubsidyKindKey | null) {
  const rows = rootEl.querySelectorAll('.detail-kpis .kpi-split-row, .detail-kpis .kpi-paid-dual-chip')
  rows.forEach((row) => {
    row.classList.remove('sub-kind-active', 'sub-kind-dim')
    if (!kind) return
    const rowKind = readKindFromRow(row)
    if (!rowKind) return
    row.classList.add(rowKind === kind ? 'sub-kind-active' : 'sub-kind-dim')
  })
}

function syncFeoStageDomClasses(rootEl: HTMLElement, targetColor: string | null) {
  const items = rootEl.querySelectorAll(
    '.feo-stage-legend__item, .feo-stage-bar__seg, .feo-stage-bar__sum-chip',
  )
  items.forEach((item) => {
    item.classList.remove('sub-feo-hl--active', 'sub-feo-hl--dim')
    if (!targetColor) return
    const c = readFeoStageColor(item)
    if (!c) return
    item.classList.add(c === targetColor ? 'sub-feo-hl--active' : 'sub-feo-hl--dim')
  })
}

function syncPageStageClasses(rootEl: HTMLElement, stage: SubsidyStageKey | null, kind: SubsidyKindKey | null) {
  for (const s of KPI_STAGE_SET) {
    rootEl.classList.remove(`sub-hl-page--stage-${s}`)
  }
  rootEl.classList.remove('sub-hl-page--kpi-scope')
  if (!kind && stage) {
    rootEl.classList.add(`sub-hl-page--stage-${stage}`)
    if (KPI_STAGE_SET.has(stage)) {
      rootEl.classList.add('sub-hl-page--kpi-scope')
    }
  }
}

export function attachSubsidiesDomCrossHighlight(rootEl: HTMLElement): () => void {
  const stopStageWatch = watch(
    [hoveredStage, hoveredKind, hoveredFeoColor],
    ([stage, kind, feoColor]) => {
      syncPageStageClasses(rootEl, stage, kind)
      syncKindDomClasses(rootEl, kind)
      const effectiveFeoColor = feoColor ?? (stage ? (STAGE_TO_FEO_RGB[stage] ?? null) : null)
      syncFeoStageDomClasses(rootEl, kind ? null : effectiveFeoColor)
    },
    { immediate: true },
  )

  const onMouseOver = (ev: MouseEvent) => {
    const target = ev.target as Element | null
    if (!target) return

    const kindRow = target.closest('.detail-kpis .kpi-split-row, .detail-kpis .kpi-paid-dual-chip')
    const nextKind = kindRow ? readKindFromRow(kindRow) : null
    if (hoveredKind.value !== nextKind) hoveredKind.value = nextKind

    const feoItem = target.closest('.feo-stage-legend__item, .feo-stage-bar__seg, .feo-stage-bar__sum-chip')
    const nextFeoColor = feoItem ? readFeoStageColor(feoItem) : null
    if (hoveredFeoColor.value !== nextFeoColor) hoveredFeoColor.value = nextFeoColor

    const segEl = target.closest('.bb-seg-paid, .bb-seg-ordered, .bb-seg-planned, .bb-seg-free')
    if (segEl) {
      const segStage = readBudgetSegStage(segEl)
      if (segStage && hoveredStage.value !== segStage) hoveredStage.value = segStage
      return
    }

    const attrEl = target.closest('[data-sub-stage]')
    if (attrEl) {
      const attrStage = attrEl.getAttribute('data-sub-stage') as SubsidyStageKey | null
      if (attrStage && hoveredStage.value !== attrStage) hoveredStage.value = attrStage
      return
    }

    const kpiEl = target.closest('.detail-kpis .kpi-card')
    if (kpiEl) {
      const kpiStage = readKpiStage(kpiEl)
      if (kpiStage && hoveredStage.value !== kpiStage) hoveredStage.value = kpiStage
      return
    }

    if (nextFeoColor) {
      const mapped = FEO_RGB_TO_STAGE[nextFeoColor] ?? null
      if (hoveredStage.value !== mapped) hoveredStage.value = mapped
      return
    }

    if (hoveredStage.value !== null) hoveredStage.value = null
  }

  const onMouseLeave = () => {
    hoveredStage.value = null
    hoveredKind.value = null
    hoveredFeoColor.value = null
  }

  rootEl.addEventListener('mouseover', onMouseOver, { passive: true })
  rootEl.addEventListener('mouseleave', onMouseLeave, { passive: true })

  return () => {
    stopStageWatch()
    rootEl.removeEventListener('mouseover', onMouseOver)
    rootEl.removeEventListener('mouseleave', onMouseLeave)
    syncPageStageClasses(rootEl, null, null)
    syncKindDomClasses(rootEl, null)
    syncFeoStageDomClasses(rootEl, null)
  }
}
