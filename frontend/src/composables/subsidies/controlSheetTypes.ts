export type ControlSheetRowStatus =
  | 'matched_ok'
  | 'matched_warn'
  | 'missing_in_plan'
  | 'missing_in_statement'

export type CodeCheckStatus =
  | 'ok'
  | 'code_mismatch'
  | 'kind_mismatch'
  | 'plan_code_missing'
  | 'suspect_non_reconciled'
  | 'unlinked'
  | 'missing_in_statement'

export interface ControlSheetStatementSide {
  bank_payment_id: number
  payment_number: string | null
  payment_date: string | null
  payee_name: string | null
  payee_inn: string | null
  amount: number
  purpose_text: string | null
  expense_code: string | null
  expense_code_short: string | null
  expense_name: string | null
  expected_kind: 'goods' | 'services' | null
  expected_kind_label: string | null
}

export interface ControlSheetPlanPurchase {
  id: number
  registry_number: string | null
  sheet_ref: string | null
  subject: string | null
}

export interface ControlSheetPlanSide {
  purchase_id: number
  registry_number: string | null
  sheet_ref: string | null
  subject: string | null
  contractor_name: string | null
  contractor_inn: string | null
  amount: number
  code: string | null
  feo_name?: string | null
  kind: 'goods' | 'services' | 'mixed' | null
  kind_label: string | null
  purchases: ControlSheetPlanPurchase[]
}

export interface ControlSheetRow {
  key: string
  status: ControlSheetRowStatus
  payment_number: string | null
  payment_date: string | null
  bank_payment_id: number | null
  statement: ControlSheetStatementSide | null
  plan: ControlSheetPlanSide | null
  diff_amount: number
  code_check_status: CodeCheckStatus
  code_check_message: string
  issues: string[]
}

export interface ControlSheetSummary {
  statement_count: number
  plan_count: number
  matched_ok_count: number
  matched_warn_count: number
  code_mismatch_count: number
  plan_code_missing_count?: number
  missing_in_plan_count: number
  missing_in_statement_count: number
  statement_total: number
  plan_total: number
}

export interface ControlSheetData {
  summary: ControlSheetSummary
  rows: ControlSheetRow[]
}
