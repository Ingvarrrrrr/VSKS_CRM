export type ForecastHoverMetric =
  | 'contracting'
  | 'payment'
  | 'base_contracting'
  | 'base_payment'

export function getColHighlightClass(
  colKey: string,
  colMetric: ForecastHoverMetric | null,
  localHoveredCol: string | null,
  externalMetric: ForecastHoverMetric | null | undefined,
): Record<string, boolean> {
  const isActive =
    localHoveredCol !== null
      ? localHoveredCol === colKey
      : externalMetric != null && colMetric === externalMetric

  const isDimmed =
    localHoveredCol !== null
      ? localHoveredCol !== colKey
      : externalMetric != null && colMetric !== externalMetric

  return {
    'col-hl-active': isActive,
    'col-hl-active--c': isActive && colMetric === 'contracting',
    'col-hl-active--p': isActive && colMetric === 'payment',
    'col-hl-active--base': isActive && (colMetric === 'base_contracting' || colMetric === 'base_payment'),
    'col-hl-dimmed': isDimmed,
  }
}

export function getQuarterRowHighlightClass(
  rowQuarter: number,
  rowKey: string,
  localHoveredRowKey: string | null,
  hoveredQuarter: number | null | undefined,
): Record<string, boolean> {
  if (hoveredQuarter == null) return {}
  const isSameQuarter = rowQuarter === hoveredQuarter
  const isExactRow = localHoveredRowKey !== null && localHoveredRowKey === rowKey
  return {
    'row-hl-focus': isExactRow,
    'row-hl-active': isSameQuarter && !isExactRow,
    'row-hl-dimmed': !isSameQuarter,
  }
}
