import { apiFetch } from '@/api'

export type ForecastSourceType = 'fadm_excel' | 'crm_excel' | 'subsidy'
export type ForecastItemType = 'goods' | 'services' | 'payroll' | 'other'
export type ForecastItemMode = 'history' | 'uniform' | 'event' | 'manual'

export interface ForecastSummary {
  id: number
  name: string
  target_year: number
  source_type: ForecastSourceType
  target_subsidy_id: number | null
  source_subsidy_ids: number[]
  year_weights: Record<string, number> | null
  total_annual_plan: number
  total_contracting: number
  total_payment: number
  items_count: number
  created_at: string
  updated_at: string
  exclude_payroll?: boolean
}

export interface ForecastPreviewUploadResponse {
  detected_years: number[]
  target_year: number
  unit_multiplier: number
  sheets_used: string[]
  items_count: number
  total_amount: number
  preview_items: any[]
}

export interface ForecastItem {
  id: number
  parent_id: number | null
  code: string | null
  name: string
  level: number
  is_group: boolean
  item_type: ForecastItemType
  annual_plan: number
  mode: ForecastItemMode
  matched_category_ids: number[]
  matched_category_names: string[]
  match_confidence: number | null
  match_reason: string | null
  contracting_months: number[]
  contracting_quarters: number[]
  contracting_total: number
  payment_months: number[]
  payment_quarters: number[]
  payment_total: number
  balance_warning: string | null
  timing_warning: string | null
}

export interface ForecastTypeBreakdown {
  annual_plan: number
  contracting_quarters: number[]
  payment_quarters: number[]
  contracting_total: number
  payment_total: number
}

export interface ForecastSummaryBlock {
  contracting_months: number[]
  contracting_quarters: number[]
  contracting_total: number
  payment_months: number[]
  payment_quarters: number[]
  payment_total: number
  by_type: Record<string, ForecastTypeBreakdown>
}

export interface ForecastPeriodItem {
  item_id: number
  code: string | null
  name: string
  parent_name: string | null
  item_type: ForecastItemType
  contracting: number
  payment: number
  mode: ForecastItemMode
  match_reason: string | null
}

export interface ForecastPeriodMonth {
  month: number
  label: string
  contracting: number
  payment: number
  cumulative_gap: number
  items: ForecastPeriodItem[]
}

export interface ForecastPeriodQuarter {
  quarter: number
  label: string
  contracting: number
  payment: number
  cumulative_gap: number
  months: ForecastPeriodMonth[]
}

export interface BaseYearMeta {
  subsidy_id: number
  name: string
  year: number
  weight: number
  total_base: number
  goods_base: number
  services_base: number
  base_source: 'budget' | 'fact'
}

export interface BasePeriodComparisonRow {
  key: string            // 'Q1'..'Q4' | 'M1'..'M12'
  label: string          // 'Q1 (1 квартал)' | 'Январь' ...
  quarter: number        // 1..4
  month: number | null   // 1..12 or null
  is_quarter: boolean
  forecast_contracting: number
  forecast_contracting_pct: number
  base_avg_contracting_pct: number
  base_by_year_contracting_pct: Record<string, number>
  forecast_payment: number
  forecast_payment_pct: number
  base_avg_payment_pct: number
  base_by_year_payment_pct: Record<string, number>
  explanation: string
}

export interface BaseTypeQuarterRow {
  item_type: 'goods' | 'services' | 'total'
  item_type_label: string
  quarter: number
  period_label: string
  annual_plan: number
  forecast_contracting: number
  forecast_contracting_pct: number
  base_avg_contracting_pct: number
  base_by_year_contracting_pct: Record<string, number>
  forecast_payment: number
  forecast_payment_pct: number
  base_avg_payment_pct: number
  base_by_year_payment_pct: Record<string, number>
  explanation: string
}

export interface BaseItemComparison {
  item_id: number
  base_annual_amount: number
  forecast_q_contracting_pct: number[] // [Q1, Q2, Q3, Q4]
  forecast_q_payment_pct: number[]
  base_q_contracting_pct: number[]
  base_q_payment_pct: number[]
  explanation: string
}

export interface BaseComparisonOut {
  annual_plan: number
  years: BaseYearMeta[]
  periods_cumulative: BasePeriodComparisonRow[]
  by_type_cumulative: BaseTypeQuarterRow[]
  by_item: Record<string, BaseItemComparison>
}

export interface ForecastDetail extends ForecastSummary {
  exclude_payroll: boolean
  warnings: string[]
  items: ForecastItem[]
  summary: ForecastSummaryBlock
  by_period: ForecastPeriodQuarter[]
  base_comparison?: BaseComparisonOut | null
}

export type BudgetForecastDetail = ForecastDetail

export interface CreateForecastPayload {
  name: string
  target_year: number
  source_type: ForecastSourceType
  target_subsidy_id?: number | null
  source_subsidy_ids: number[]
  year_weights?: Record<string, number> | null
  exclude_payroll: boolean
  items?: any[]
}

export interface PatchForecastItemPayload {
  mode?: ForecastItemMode
  contracting_months?: number[]
  payment_months?: number[]
}

export interface RecalculateForecastPayload {
  source_subsidy_ids?: number[]
  year_weights?: Record<string, number> | null
  exclude_payroll?: boolean
  use_semantic?: boolean
}

export interface SubsidyOption {
  id: number
  name: string
  year: number
  budget?: number | null
  calculated_budget?: number
  feo_budget_total?: number
  feo_filled?: boolean
}

export async function listForecasts(): Promise<ForecastSummary[]> {
  return apiFetch<ForecastSummary[]>('/forecasts')
}

export async function previewUploadForecast(
  file: File,
  sourceType: 'fadm_excel' | 'crm_excel',
  targetYear: number,
): Promise<ForecastPreviewUploadResponse> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('source_type', sourceType)
  formData.append('target_year', String(targetYear))
  return apiFetch<ForecastPreviewUploadResponse>('/forecasts/preview-upload', {
    method: 'POST',
    body: formData,
    retryOnNetworkError: true,
    timeoutMs: 120_000,
  })
}

export async function createForecast(payload: CreateForecastPayload): Promise<ForecastDetail> {
  return apiFetch<ForecastDetail>('/forecasts', {
    method: 'POST',
    body: payload as any,
    timeoutMs: 120_000,
  })
}

export async function getForecast(id: number): Promise<ForecastDetail> {
  return apiFetch<ForecastDetail>(`/forecasts/${id}`)
}

export async function patchForecastItem(
  forecastId: number,
  itemId: number,
  payload: PatchForecastItemPayload,
): Promise<ForecastDetail> {
  return apiFetch<ForecastDetail>(`/forecasts/${forecastId}/items/${itemId}`, {
    method: 'PATCH',
    body: payload as any,
  })
}

export async function recalculateForecast(
  id: number,
  payload: RecalculateForecastPayload,
): Promise<ForecastDetail> {
  return apiFetch<ForecastDetail>(`/forecasts/${id}/recalculate`, {
    method: 'POST',
    body: payload as any,
    timeoutMs: 120_000,
  })
}

export async function deleteForecast(id: number): Promise<{ ok: boolean }> {
  return apiFetch<{ ok: boolean }>(`/forecasts/${id}`, {
    method: 'DELETE',
  })
}

function triggerBlobDownload(blob: Blob, defaultName: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  const safeName = defaultName.replace(/[\\/:*?"<>|]+/g, '_')
  a.href = url
  a.download = safeName.endsWith('.xlsx') ? safeName : `${safeName}.xlsx`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

export async function exportForecastXlsx(id: number, forecastName?: string): Promise<void> {
  const blob = await apiFetch<Blob>(`/forecasts/${id}/export.xlsx`, {
    responseType: 'blob',
    timeoutMs: 120_000,
  })
  triggerBlobDownload(blob, forecastName || `forecast_${id}`)
}

export async function exportSubsidyCumulativeXlsx(subsidyId: number, filename?: string): Promise<void> {
  const blob = await apiFetch<Blob>(`/forecasts/subsidies/${subsidyId}/cumulative-export.xlsx`, {
    responseType: 'blob',
    timeoutMs: 120_000,
  })
  triggerBlobDownload(blob, filename || `Нарастающие_субсидия_${subsidyId}`)
}

export async function listSubsidiesForForecast(): Promise<SubsidyOption[]> {
  return apiFetch<SubsidyOption[]>('/subsidies/')
}
