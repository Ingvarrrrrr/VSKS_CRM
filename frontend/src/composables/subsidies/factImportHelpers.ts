// factImportHelpers.ts — типы, целевые поля маппинга и утилиты для мастера «Импорт факта».
// Вынесено из useFactImport.ts для соблюдения Правила №5 (< 500 строк).

import type { ImportMappingTargetField } from '@/components/common/ImportMappingGrid.vue'

export type FactImportMappingField =
  | 'path_l2' | 'path_l3' | 'path_l4' | 'path_l5' | 'plan_item_name' | 'item_type' | 'unit'
  | 'plan_qty' | 'plan_price' | 'plan_amount'
  | 'fact_qty' | 'fact_price' | 'fact_amount'
  | 'paid' | 'advance' | 'contracted' | 'status' | 'status_raw'
  | 'purchase_no' | 'supplier' | 'comment'
  | 'stage_purchase_done' | 'stage_contracted' | 'stage_ordered' | 'stage_delivered' | 'stage_paid'
  | 'contract_kind' | 'order_no' | 'inn' | 'contract_number' | 'contract_date'
  | 'responsible_person' | 'event_name' | 'subject' | 'delivery_date'
  | 'payment_doc_number' | 'payment_doc_date' | 'payment_purpose'

export const FACT_IMPORT_TARGET_FIELDS: ImportMappingTargetField[] = [
  { key: 'path_l2', label: 'Уровень 2' },
  { key: 'path_l3', label: 'Уровень 3' },
  { key: 'path_l4', label: 'Уровень 4' },
  { key: 'path_l5', label: 'Уровень 5' },
  { key: 'plan_item_name', label: 'Наименование позиции', required: true },
  { key: 'item_type', label: 'Тип позиции (Товар/Услуга)' },
  { key: 'unit', label: 'Ед. изм.' },
  { key: 'plan_qty', label: 'Плановое количество' },
  { key: 'plan_price', label: 'Плановая цена за ед.' },
  { key: 'plan_amount', label: 'Плановая сумма' },
  { key: 'fact_qty', label: 'Фактическое количество' },
  { key: 'fact_price', label: 'Фактическая цена за ед.' },
  { key: 'fact_amount', label: 'Фактическая сумма', hint: 'Это сумма договора' },
  { key: 'paid', label: 'Оплачено в деньгах' },
  { key: 'advance', label: 'Аванс (да/нет)' },
  { key: 'contracted', label: 'Законтрактовано' },
  { key: 'status_raw', label: 'Правильный статус' },
  { key: 'status', label: 'Статус' },
  { key: 'purchase_no', label: '№ закупки' },
  { key: 'supplier', label: 'Контрагент' },
  { key: 'comment', label: 'Комментарий' },
  { key: 'responsible_person', label: 'Ответственный' },
  { key: 'event_name', label: 'Мероприятие' },
  { key: 'subject', label: 'Предмет договора' },
  { key: 'delivery_date', label: 'Дата поставки' },
  { key: 'payment_doc_number', label: 'Номер платёжного документа' },
  { key: 'payment_doc_date', label: 'Дата платежа' },
  { key: 'payment_purpose', label: 'Назначение платежа' },
  { key: 'stage_purchase_done', label: 'Стадия: закупка проведена' },
  { key: 'stage_contracted', label: 'Стадия: договор заключён' },
  { key: 'stage_ordered', label: 'Стадия: товар заказан' },
  { key: 'stage_delivered', label: 'Стадия: товар поставлен' },
  { key: 'stage_paid', label: 'Стадия: оплачено' },
  { key: 'contract_kind', label: 'Тип договора' },
  { key: 'order_no', label: '№ заявки / заказа' },
  { key: 'inn', label: 'ИНН' },
  { key: 'contract_number', label: 'Номер договора' },
  { key: 'contract_date', label: 'Дата договора' },
]

export interface FactStatementAuditSuggestedPayment {
  id: number
  payment_number: string
  payment_date?: string | null
  amount: number | string
  purpose_text?: string | null
  basis_label?: string | null
}

export interface FactStatementAuditIssue {
  row: number
  group_key?: string | null
  kind: 'sheet_payment_duplicate' | 'sheet_payment_period_mismatch' | 'statement_not_found' | 'statement_already_used' | string
  message: string
  sheet_doc_number?: string | null
  sheet_doc_date?: string | null
  sheet_purpose?: string | null
  sheet_basis?: string | null
  suggested_bank_payment?: FactStatementAuditSuggestedPayment | null
}

export interface FactStatementAuditSummary {
  checked_count: number
  verified_count: number
  suspect_count: number
  issues: FactStatementAuditIssue[]
}
