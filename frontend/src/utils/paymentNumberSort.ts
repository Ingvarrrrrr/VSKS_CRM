import type { FilterValue } from '@/composables/useColumnConfig'
import type { StatementRow } from '@/composables/subsidies/useSubsidyStatement'

/**
 * Натуральная числовая сортировка номеров платежей (1, 2, 3, ..., 10).
 * Пустые значения помещаются в конец при сортировке по возрастанию.
 */
export function comparePaymentNumbers(
  a: string | null | undefined,
  b: string | null | undefined,
): number {
  const sa = (a ?? '').trim()
  const sb = (b ?? '').trim()
  if (!sa && !sb) return 0
  if (!sa) return 1
  if (!sb) return -1

  const pa = sa.split(/(\d+)/).filter(Boolean)
  const pb = sb.split(/(\d+)/).filter(Boolean)
  const len = Math.min(pa.length, pb.length)
  for (let i = 0; i < len; i++) {
    const ca = pa[i]
    const cb = pb[i]
    const na = /^\d+$/.test(ca)
    const nb = /^\d+$/.test(cb)
    if (na && nb) {
      const diff = Number(ca) - Number(cb)
      if (diff !== 0) return diff
    } else if (na !== nb) {
      return na ? -1 : 1
    } else {
      const cmp = ca.localeCompare(cb, 'ru', { sensitivity: 'base' })
      if (cmp !== 0) return cmp
    }
  }
  if (pa.length !== pb.length) return pa.length - pb.length
  return sa.localeCompare(sb, 'ru', { sensitivity: 'base' })
}

export function expectedKindFromCode(code: string | null | undefined): 'goods' | 'services' | null {
  const raw = (code ?? '').trim().replace(/\.0+$/, '')
  if (!raw) return null
  const stripped = raw.replace(/^0+/, '') || '0'
  if (stripped.startsWith('2')) return 'services'
  if (stripped.startsWith('3')) return 'goods'
  return null
}

export function kindLabel(kind: string | null | undefined): string {
  if (kind === 'goods') return 'Товар'
  if (kind === 'services') return 'Услуга'
  if (kind === 'mixed') return 'Товар + Услуга'
  return '—'
}

export function codeCheckMeta(status: string | null | undefined): {
  color: string
  icon: string
  label: string
} {
  if (status === 'ok') {
    return { color: 'success', icon: 'mdi-check-circle', label: 'Код / тип совпадают' }
  }
  if (status === 'kind_mismatch') {
    return { color: 'error', icon: 'mdi-alert-circle', label: 'Несоответствие 200/300' }
  }
  if (status === 'code_mismatch') {
    return { color: 'warning', icon: 'mdi-alert', label: 'Код не совпадает' }
  }
  if (status === 'plan_code_missing') {
    return { color: 'amber-darken-2', icon: 'mdi-help-circle-outline', label: 'Без кода в плане' }
  }
  if (status === 'suspect_non_reconciled') {
    return { color: 'error', icon: 'mdi-alert-octagram', label: 'Несверяемая статья!' }
  }
  if (status === 'missing_in_statement') {
    return { color: 'info', icon: 'mdi-file-question-outline', label: 'Нет в выписке' }
  }
  return { color: 'grey', icon: 'mdi-link-off', label: 'Не привязано к плану' }
}

export function fmtControlDate(d: string | null | undefined): string {
  if (!d) return '—'
  return new Date(d).toLocaleDateString('ru-RU')
}

export function resolveStatementRowKind(r: StatementRow): 'goods' | 'services' | null {
  if (!r.attached || !r.attached.length) return null
  if (r.matched_kind === 'goods' || r.matched_kind === 'services') return r.matched_kind
  for (const a of r.attached) {
    const it = (a.item_type || '').toLowerCase().trim()
    if (it === 'товар' || it === 'товары' || it === 'goods') return 'goods'
    if (it === 'услуга' || it === 'услуги' || it === 'работа' || it === 'services') return 'services'
  }
  return expectedKindFromCode(r.expense_code || r.expense_code_short) ?? 'services'
}

export function statementStatusLabel(s: string | null | undefined): string {
  const low = (s || '').toLowerCase().trim()
  if (low === 'executed' || low === 'исполнен') return 'исполнен'
  return s || '—'
}

export function getStatementRowValue(r: StatementRow, key: string): any {
  if (key === 'basis_doc_display') {
    return r.basis_doc_text || (
      r.basis_doc_number
        ? `№ ${r.basis_doc_number}${r.basis_doc_date ? ' от ' + fmtControlDate(r.basis_doc_date) : ''}`
        : null
    )
  }
  if (key === 'expense_code_short') {
    return r.expense_code_short || (r.expense_code ? r.expense_code.slice(0, 4) : null)
  }
  if (key === 'attached') {
    return (r.attached && r.attached.length > 0) ? 'Привязан' : 'Не привязан'
  }
  if (key === 'status') {
    return statementStatusLabel(r.status)
  }
  return (r as any)[key] ?? null
}

export function matchesStatementColumnFilters(
  r: StatementRow,
  colFilters: Record<string, FilterValue>,
): boolean {
  for (const [key, f] of Object.entries(colFilters)) {
    const v = getStatementRowValue(r, key)
    if (f.type === 'text') {
      const rawQ = String(f.q ?? '').trim()
      if (!rawQ) continue
      const tokens = rawQ.split(/[,;\s|]+/).map(t => t.trim().toLowerCase()).filter(Boolean)
      const valStr = String(v ?? '').toLowerCase()
      if (tokens.length > 1 && !tokens.some(t => valStr.includes(t))) return false
      if (tokens.length === 1 && !valStr.includes(tokens[0])) return false
    } else if (f.type === 'enum') {
      if (!f.values || f.values.length === 0) continue
      const strValues = f.values.map((x: any) => (x === null || x === undefined ? '' : String(x)))
      const valStr = v === null || v === undefined ? '' : String(v)
      if (!f.values.includes(v) && !strValues.includes(valStr)) return false
    } else if (f.type === 'number') {
      const n = typeof v === 'number' ? v : parseFloat(v)
      if (f.min != null && !(n >= f.min)) return false
      if (f.max != null && !(n <= f.max)) return false
    } else if (f.type === 'date') {
      if (!v) { if (f.from || f.to) return false; continue }
      const d = String(v).slice(0, 10)
      if (f.from && d < f.from) return false
      if (f.to && d > f.to) return false
    }
  }
  return true
}
