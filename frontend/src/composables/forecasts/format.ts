import type { BaseYearMeta, ForecastItemMode, ForecastItemType, ForecastSourceType } from '@/api/forecasts'

export const MONTH_SHORT_NAMES = [
  'Янв', 'Фев', 'Мар', 'Апр', 'Май', 'Июн',
  'Июл', 'Авг', 'Сен', 'Окт', 'Ноя', 'Дек',
] as const

export const QUARTER_LABELS = ['Q1', 'Q2', 'Q3', 'Q4'] as const

export const QUARTER_MONTH_INDICES: ReadonlyArray<readonly [number, number, number]> = [
  [0, 1, 2],
  [3, 4, 5],
  [6, 7, 8],
  [9, 10, 11],
]

export const MODE_OPTIONS: Array<{ value: ForecastItemMode; title: string; color: string }> = [
  { value: 'history', title: 'По статистике', color: 'primary' },
  { value: 'uniform', title: 'Равномерно', color: 'teal' },
  { value: 'event', title: 'Событие', color: 'deep-purple' },
  { value: 'manual', title: 'Вручную', color: 'amber-darken-2' },
]

export const MODE_LABELS: Record<ForecastItemMode, string> = {
  history: 'По статистике',
  uniform: 'Равномерно',
  event: 'Событие',
  manual: 'Вручную',
}

export const ITEM_TYPE_LABELS: Record<ForecastItemType, string> = {
  goods: 'Товар',
  services: 'Услуга',
  payroll: 'ФОТ',
  other: 'Прочее',
}

export const ITEM_TYPE_COLORS: Record<ForecastItemType, string> = {
  goods: 'blue',
  services: 'teal',
  payroll: 'deep-purple',
  other: 'blue-grey',
}

export const SOURCE_TYPE_LABELS: Record<ForecastSourceType, string> = {
  fadm_excel: 'Excel ФАДМ',
  crm_excel: 'Excel CRM',
  subsidy: 'Субсидия CRM',
}

/**
 * Форматирует сумму в рублях без копеек: `1 234 567 ₽`
 */
export function formatRub(v: number | string | null | undefined): string {
  if (v === null || v === undefined || v === '') return '—'
  const num = typeof v === 'string' ? parseFloat(v) : Number(v)
  if (Number.isNaN(num)) return '—'
  return Math.round(num).toLocaleString('ru-RU', { maximumFractionDigits: 0 }) + ' ₽'
}

export function formatRubCompact(v: number | null | undefined): string {
  const num = Number(v) || 0
  if (Math.abs(num) >= 1_000_000_000) return `${(num / 1_000_000_000).toFixed(1)} млрд ₽`
  if (Math.abs(num) >= 1_000_000) return `${(num / 1_000_000).toFixed(1)} млн ₽`
  if (Math.abs(num) >= 1_000) return `${Math.round(num / 1_000)} тыс ₽`
  return formatRub(num)
}

export function formatPercent(part: number, total: number): string {
  if (!total || total <= 0) return '0%'
  return `${Math.round((part / total) * 100)}%`
}

export function formatPctValue(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—'
  const num = Number(v)
  if (Number.isNaN(num)) return '—'
  const rounded = Math.round(num * 10) / 10
  return `${rounded.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%`
}

export function formatBaseSourceLabel(source: 'budget' | 'fact' | string): string {
  return source === 'fact' ? 'факт' : 'план'
}

export function formatBaseYearsBreakdown(
  byYear: Record<string, number> | null | undefined,
  years: BaseYearMeta[] | undefined,
): string {
  if (!byYear) return ''
  const orderedYears = years && years.length > 0
    ? [...years].sort((a, b) => a.year - b.year).map(y => String(y.year))
    : Object.keys(byYear).sort()
  const parts: string[] = []
  for (const yr of orderedYears) {
    if (yr in byYear) {
      parts.push(`${yr}: ${formatPctValue(byYear[yr])}`)
    }
  }
  return parts.join(' · ')
}
