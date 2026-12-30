import type { ControlSheetData } from '@/composables/subsidies/controlSheetTypes'

export interface PaymentControlTotals {
  executed_total: number
  executed_count: number
  reconciled_total: number
  found_in_purchases: number
  difference: number
  not_reconciled_total: number
  not_executed_count: number
  not_executed_total: number
  unknown_code_total: number
  from_payment_unrefined_count: number
  statement_count?: number
  attached_count?: number
  unattached_count?: number
  unattached_total?: number
  unattached_numbers?: string[]
  in_other_subsidies_count?: number
  in_other_subsidies_total?: number
}

export interface PaymentControlOtherSubsidy {
  id: number
  name: string
  count: number
  total: number
}

export interface PaymentControlCounts {
  match: number
  amount_mismatch: number
  registry_only: number
  purchases_only: number
  duplicate: number
  not_reconciled: number
  declared_unconfirmed: number
}

export type PaymentControlArticleKind =
  | 'товар' | 'услуга' | 'работа' | 'персонал' | 'налог' | 'накладные' | 'аванс' | 'командировка' | 'прочее' | string

export interface PaymentControlArticle {
  code: string
  name: string
  kind: PaymentControlArticleKind
  is_procurement: boolean
  search_purchase: boolean
  unknown: boolean
  statement_total: number
  statement_count: number
  matched_total: number
  difference: number
  mismatch_count?: number
  mismatch_total?: number
}

export type PaymentControlRowStatus =
  | 'match' | 'amount_mismatch' | 'registry_only' | 'purchases_only'
  | 'duplicate' | 'not_reconciled' | 'declared_unconfirmed' | 'in_other_subsidy'

export type PaymentControlRowCodeCheckStatus =
  | 'ok' | 'code_mismatch' | 'kind_mismatch' | 'plan_code_missing' | 'suspect_non_reconciled' | 'unlinked'

export interface PaymentControlRowOtherSubsidy {
  id: number
  name: string
}

export interface PaymentControlRowPurchase {
  id: number
  registry_number: string | null
  subject: string | null
  item_type?: string | null
  amount: number
  sheet_ref?: string | null
}

export interface PaymentControlSuspectPurchase {
  id: number
  registry_number?: string | null
  subject?: string | null
  plan_code?: string | null
  plan_feo_name?: string | null
}

export type PaymentControlNearMissReason = 'amount_close' | 'same_act' | 'orders_sum' | string

export interface PaymentControlNearMiss {
  purchase_id: number
  purchase_ids?: number[]
  registry_number: string | null
  subject: string | null
  contractor_name: string | null
  amount: number
  delta: number
  reason: PaymentControlNearMissReason
  probability?: 'high' | 'medium' | 'low'
  probability_label?: string
  coherence_reason?: string
  can_fix_amount: boolean
  can_merge?: boolean
}

export interface PaymentControlRow {
  key: string
  bank_payment_ids: number[]
  payment_number: string | null
  payment_date: string | null
  payee_name: string | null
  payee_inn: string | null
  amount: number
  purpose_text: string | null
  expense_code: string | null
  expense_name: string | null
  status: PaymentControlRowStatus
  purchases: PaymentControlRowPurchase[]
  amount_diff: number
  unknown_code: boolean
  duplicate_with: string[]
  near_miss?: PaymentControlNearMiss[]
  other_subsidy?: PaymentControlRowOtherSubsidy | null
  matched_kind?: 'goods' | 'services' | null
  code_check_status?: PaymentControlRowCodeCheckStatus | null
  code_check_message?: string | null
  plan_code?: string | null
  plan_feo_name?: string | null
  suspect_purchase?: PaymentControlSuspectPurchase | null
}

export interface ArticleMismatchFlow {
  plan_code: string | null
  plan_feo_name: string | null
  statement_code: string | null
  statement_expense_name: string | null
  status: 'code_mismatch' | 'kind_mismatch' | 'suspect_non_reconciled'
  count: number
  total: number
}

export interface ArticleMismatchesSummary {
  mismatch_count: number
  mismatch_total: number
  plan_code_missing_count: number
  plan_code_missing_total: number
  suspect_not_reconciled_count: number
  suspect_not_reconciled_total: number
  flows: ArticleMismatchFlow[]
}

export interface PaymentControlNotExecuted {
  id: number
  payment_number: string | null
  payment_date: string | null
  status: string
  payee_name: string | null
  amount: number
  purpose_text?: string | null
}

export interface TableAuditDiscrepancy {
  purchase_id: number
  registry_number?: string | null
  purchase_subject?: string | null
  contractor_name?: string | null
  amount: number | string
  kind: 'duplicate_basis' | 'missing_in_statement' | 'unconfirmed_has_match' | string
  message: string
  table_doc_number?: string | null
  table_doc_date?: string | null
  table_purpose?: string | null
  table_basis_label?: string | null
  suggested_bank_payment?: {
    id: number
    payment_number: string
    payment_date?: string | null
    amount: number | string
    purpose_text?: string | null
    basis_label?: string | null
  } | null
}

export interface StatementTableAudit {
  issues_count: number
  items: TableAuditDiscrepancy[]
}

export interface PaymentControlData {
  as_of: string | null
  alarm: boolean
  totals: PaymentControlTotals
  counts: PaymentControlCounts
  articles: PaymentControlArticle[]
  rows: PaymentControlRow[]
  not_executed: PaymentControlNotExecuted[]
  other_subsidies?: PaymentControlOtherSubsidy[]
  table_audit?: StatementTableAudit | null
  control_sheet?: ControlSheetData | null
  article_mismatches?: ArticleMismatchesSummary | null
}

export interface PaymentControlDirectoryEntry {
  code: string
  name: string
  kind: PaymentControlArticleKind
  is_procurement: boolean
}

export interface PaymentControlCodesResponse {
  codes: string[]
  is_default: boolean
  directory: PaymentControlDirectoryEntry[]
}

export interface PaymentControlCandidate {
  purchase_id: number
  registry_number: string | null
  sheet_ref?: string | null
  subject: string | null
  feo_category_path?: string | null
  is_temp_plan?: boolean
  contractor_name: string | null
  contract_price: number | null
  paid_by_statement: number | null
  reason: string | null
  match_score?: number
  is_larger_parent?: boolean
}

export interface PaymentControlComboItem {
  purchase_id: number
  is_temp_plan?: boolean
  registry_number: string | null
  subject: string | null
  amount: number
  contractor_id: number | null
  contractor_name: string | null
  feo_category_name: string | null
  product_category: string | null
  semantic_cluster: string | null
  sheet_ref: string | null
}

export interface PaymentControlComboSuggestion {
  purchase_ids: number[]
  items: PaymentControlComboItem[]
  total_amount: number
  delta: number
  count: number
  score: number
  probability: 'high' | 'medium' | 'needs_approval' | 'low'
  probability_label: string
  coherence_reason: string
  needs_amount_approval?: boolean
  can_merge: boolean
}

export interface PaymentControlSignErrorHint {
  purchase_id: number
  registry_number: string | null
  subject: string | null
  amount: number
  discrepancy_explained: number
  contractor_name: string | null
  feo_category_name: string | null
  sheet_ref: string | null
  reason: string
}

export interface PaymentControlCurrentlyAttachedItem {
  purchase_id: number
  registry_number: string | null
  sheet_ref: string | null
  subject: string | null
  item_type?: string | null
  amount: number
}

export interface PaymentControlCandidatesBankPaymentInfo {
  id: number
  payment_number: string | null
  payment_date: string | null
  amount: number
  payee_name: string | null
  payee_inn: string | null
  expense_direction: string | null
  purpose_text: string | null
  currently_attached?: PaymentControlCurrentlyAttachedItem[]
}

export interface PaymentControlCandidatesResponse {
  bank_payment?: PaymentControlCandidatesBankPaymentInfo
  items: PaymentControlCandidate[]
  combo_suggestions?: PaymentControlComboSuggestion[]
  sign_error_hints?: PaymentControlSignErrorHint[]
  all_unpaid_purchases?: PaymentControlCandidate[]
}

export interface PaymentControlDiscrepancyResponse {
  target_amount: number
  combo_suggestions: PaymentControlComboSuggestion[]
  sign_error_hints: PaymentControlSignErrorHint[]
}

export interface PaymentControlBatchComboMatch {
  bank_payment_id: number
  payment_number: string | null
  payment_date: string | null
  amount: number
  payee_name: string | null
  payee_inn: string | null
  expense_direction?: string | null
  purpose_text: string | null
  combo: PaymentControlComboSuggestion
  alternatives?: PaymentControlComboSuggestion[]
}

export interface PaymentControlBatchCombosResponse {
  unattached_payments_count: number
  matches_count: number
  matches: PaymentControlBatchComboMatch[]
}
