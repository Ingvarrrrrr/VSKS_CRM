export interface ReceiptFileMeta {
  filename: string
  receipt_seller_name?: string | null
  receipt_total_sum?: number | null
  receipt_date?: string | null
}

export function hasReceiptMeta(f: ReceiptFileMeta): boolean {
  return !!(f.receipt_seller_name || f.receipt_total_sum != null || f.receipt_date)
}

export function formatReceiptSum(val: number): string {
  return Number(val).toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' ₽'
}

export function formatReceiptDate(iso: string): string {
  const m = iso.match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (m) return `${m[3]}.${m[2]}.${m[1]}`
  return new Date(iso).toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' })
}
