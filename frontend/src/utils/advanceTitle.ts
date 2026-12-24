/**
 * Единый SSOT-хелпер формирования названия авансового отчёта (CL-54).
 *
 * Строгий порядок компонентов:
 *   1) Субсидия -> 2) Имя (кому возмещается) -> 3) Сумма -> 4) Предмет авансового -> 5) Короткий номер (№...)
 */

export interface AdvanceTitleParts {
  subsidyName?: string | null
  recipientName?: string | null
  amount?: number | string | null
  subject?: string | null
  number?: string | number | null
}

function cleanTextPart(value?: string | null): string {
  if (!value) return ''
  return String(value).trim().replace(/\s+/g, ' ')
}

export function extractShortAdvanceNumber(
  ...values: Array<string | number | null | undefined>
): string {
  for (const candidate of values) {
    if (candidate === null || candidate === undefined || typeof candidate === 'boolean') continue
    const raw = cleanTextPart(String(candidate))
    if (!raw) continue
    const digitGroups = raw.match(/\d+/g)
    if (digitGroups && digitGroups.length > 0) {
      return `№${digitGroups[digitGroups.length - 1]}`
    }
    const stripped = raw.replace(/^№+/, '').trim()
    if (stripped) {
      return `№${stripped}`
    }
  }
  return ''
}

export function formatAdvanceAmount(amount?: number | string | null): string {
  if (amount === null || amount === undefined || amount === '') return ''
  const num = typeof amount === 'number'
    ? amount
    : Number(String(amount).trim().replace(/[\s\u00A0\u202F]+/g, '').replace(',', '.'))
  if (!Number.isFinite(num) || num <= 0) return ''
  return (
    new Intl.NumberFormat('ru-RU', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })
      .format(num)
      .replace(/[\u00A0\u202F]/g, ' ') + ' ₽'
  )
}

export function formatAdvanceTitle(parts: AdvanceTitleParts): string {
  const ordered = [
    cleanTextPart(parts.subsidyName),
    cleanTextPart(parts.recipientName),
    formatAdvanceAmount(parts.amount),
    cleanTextPart(parts.subject),
    extractShortAdvanceNumber(parts.number),
  ]
  return ordered.filter(Boolean).join(' — ')
}
