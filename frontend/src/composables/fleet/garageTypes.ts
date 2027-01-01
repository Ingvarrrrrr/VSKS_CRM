import type { PaintFinish } from './garagePaint'

export interface Vehicle3DModel {
  id: string
  label: string
  category: string
  url: string
}

export interface VehicleGarageSummary {
  id: number
  brand: string | null
  model: string | null
  plate: string | null
  vin: string | null
  year_of_manufacture: number | null
  color: string | null
  type: string | null
  body_type: string | null
  state: string | null
  current_odometer_km: number | null
  next_to_km: number | null
  last_to_mileage_km: number | null
  last_to_date: string | null
  tech_inspection_until: string | null
  engine_power_hp: number | null
  engine_volume_l: number | null
  fuel_type: string | null
  owner_org_name: string | null
  assigned_org_name: string | null
  model_image_url: string | null
  model_3d_id: string
  model_3d_url: string
  model_3d_label: string
  model_3d_category: string
  model_3d_is_override: boolean
  custom_scan_id?: number | null
  custom_scan_title?: string | null
  paint_color: string | null
  paint_finish: PaintFinish
}

export interface GarageRepairAttachment {
  id: number
  kind: string
  filename: string
  mime_type: string | null
  file_size: number | null
  created_at: string | null
  download_url: string
}

export interface GarageRepair {
  id: number
  vehicle_id: number
  date: string
  description: string | null
  cost_amount: number | null
  performed_by_name: string | null
  mileage_at_repair: number | null
  status: string
  purchase_id: number | null
  attachments_count: number
  attachments?: GarageRepairAttachment[]
  created_at: string
}

export interface GaragePart {
  item_id: number
  purchase_id: number
  purchase_number: string | null
  purchase_date: string | null
  purchase_status: string | null
  purchase_subject: string | null
  repair_id: number | null
  product_id: number | null
  item_name: string
  quantity: number | null
  unit: string | null
  unit_price: number | null
  total_price: number | null
  product_photo_url: string | null
  category: string | null
  item_vehicle_id?: number | null
}

export interface GarageLinkablePurchase {
  id: number
  purchase_number: string | null
  subject: string | null
  purchase_date: string | null
  status: string | null
  total_amount: number | null
  items_count: number
  vehicle_id: number | null
  vehicle_plate: string | null
}

export interface GarageLinkPurchasePayload {
  purchase_id: number
  repair_id?: number | null
  create_repair?: boolean
  repair_date?: string | null
  repair_description?: string | null
  mileage_at_repair?: number | null
  performed_by_name?: string | null
}

export type DefectSeverity = 'low' | 'medium' | 'high' | 'critical'
export type DefectStatus = 'open' | 'in_progress' | 'resolved'

export interface GarageDefect {
  id: number
  vehicle_id: number
  title: string
  comment: string | null
  zone: string | null
  severity: DefectSeverity
  status: DefectStatus
  pos_x: number
  pos_y: number
  pos_z: number
  normal_x: number | null
  normal_y: number | null
  normal_z: number | null
  linked_repair_id: number | null
  linked_purchase_item_id: number | null
  created_by_id: number | null
  created_by_name: string | null
  created_at: string
  updated_at: string
}

export interface GarageSummaryMetrics {
  repairs_count: number
  repairs_total_cost: number
  parts_count: number
  parts_total_cost: number
  defects_open_count: number
  defects_total_count: number
  km_to_next_to: number | null
}

export interface VehicleGarageResponse {
  vehicle: VehicleGarageSummary
  catalog_3d: Vehicle3DModel[]
  repairs: GarageRepair[]
  parts: GaragePart[]
  defects: GarageDefect[]
  summary: GarageSummaryMetrics
}

export interface GarageDefectCreatePayload {
  title: string
  comment?: string | null
  zone?: string | null
  severity: DefectSeverity
  status: DefectStatus
  pos_x: number
  pos_y: number
  pos_z: number
  normal_x?: number | null
  normal_y?: number | null
  normal_z?: number | null
  linked_repair_id?: number | null
  linked_purchase_item_id?: number | null
}

export interface GarageDefectPatchPayload {
  title?: string
  comment?: string | null
  zone?: string | null
  severity?: DefectSeverity
  status?: DefectStatus
  pos_x?: number
  pos_y?: number
  pos_z?: number
  normal_x?: number | null
  normal_y?: number | null
  normal_z?: number | null
  linked_repair_id?: number | null
  linked_purchase_item_id?: number | null
}

export interface GarageModelUpdateResponse {
  model_3d_id: string
  model_3d_url: string
  model_3d_label: string
  model_3d_category: string
  model_3d_is_override: boolean
}

export interface GaragePaintUpdateResponse {
  paint_color: string | null
  paint_finish: PaintFinish
}

export type GarageHoverEntity = { type: 'defect' | 'repair' | 'part'; id: number } | null

export const ATTACHMENT_KIND_LABEL: Record<string, string> = {
  act: 'Акт',
  order_form: 'Заказ-наряд',
  invoice: 'Счёт',
  photo: 'Фото',
  other: 'Файл',
}

export function formatGarageRub(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '—'
  return `${val.toLocaleString('ru-RU', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ₽`
}

export function formatGarageDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString('ru-RU')
}

export interface VehicleLibraryModelSummary {
  id: number
  brand: string
  model: string
  generation: string | null
  body_type: string | null
  manuals_count: number
  scans_count: number
  guides_count?: number
  created_by_org_name: string | null
  created_at: string
}

export interface VehicleManualItem {
  id: number
  library_model_id: number
  title: string
  manual_type: string
  file_name: string
  file_size: number
  page_count: number | null
  uploaded_by_org_name: string | null
  created_at: string
}

export interface VehicleScanItem {
  id: number
  library_model_id: number
  title: string
  scan_scope: string
  source_app: string | null
  file_name: string
  original_size: number
  compressed_size: number | null
  is_draco: boolean
  uploaded_by_org_name: string | null
  created_at: string
}

export interface RepairGuidePart {
  name: string
  part_number?: string | null
  qty: number
  unit?: string | null
  note?: string | null
}

export interface RepairGuideStep {
  step_no: number
  title: string
  instruction: string
  zone_id: string
  part_label: string
  focus_point: [number, number, number]
  camera_offset?: [number, number, number] | null
  tools?: string[]
  torque_nm?: string | null
  warning?: string | null
  hide_body?: boolean
}

export interface RepairGuideItem {
  id: number
  library_model_id: number
  slug: string
  title: string
  category: string
  difficulty: string
  estimated_minutes: number
  summary: string
  source_label: string
  tools: string[]
  parts: RepairGuidePart[]
  steps: RepairGuideStep[]
  created_by_org_name?: string | null
  created_at: string
}

export interface RepairGuideCreatePayload {
  slug?: string
  title: string
  category: string
  difficulty: string
  estimated_minutes: number
  summary: string
  source_label?: string
  tools: string[]
  parts: RepairGuidePart[]
  steps: RepairGuideStep[]
}

export interface VehicleLibraryModelDetail {
  id: number
  brand: string
  model: string
  generation: string | null
  body_type: string | null
  created_by_org_name: string | null
  created_at: string
  manuals: VehicleManualItem[]
  scans: VehicleScanItem[]
  guides?: RepairGuideItem[]
}

export interface DemoMazdaResponse {
  model: VehicleLibraryModelDetail
  guides: RepairGuideItem[]
  preview_3d_url: string
  preview_3d_label: string
}

export const GUIDE_CATEGORY_LABEL: Record<string, string> = {
  fluids: 'Жидкости',
  engine: 'Двигатель',
  brakes: 'Тормоза',
  electrical: 'Электрика',
  suspension: 'Подвеска',
  body: 'Кузов',
  transmission: 'Трансмиссия',
  maintenance: 'ТО',
  interior: 'Салон',
  other: 'Прочее',
}

export const GUIDE_DIFFICULTY_LABEL: Record<string, string> = {
  easy: 'Лёгкий',
  beginner: 'Лёгкий',
  medium: 'Средний',
  intermediate: 'Средний',
  hard: 'Сложный',
  advanced: 'Сложный',
}

export interface VehicleLibraryForVehicleResponse {
  vehicle_brand: string | null
  vehicle_model: string | null
  matched_model: VehicleLibraryModelDetail | null
  suggestions: VehicleLibraryModelSummary[]
  all_models_count: number
}

export interface VehicleManualSearchHit {
  manual_id: number
  manual_title: string
  page_number: number
  snippet: string
}

export interface VehicleLibraryModelCreatePayload {
  brand: string
  model: string
  generation?: string | null
  body_type?: string | null
}

export const MANUAL_TYPE_OPTIONS: Array<{ value: string; title: string }> = [
  { value: 'owner', title: 'Эксплуатация' },
  { value: 'repair', title: 'Ремонт' },
  { value: 'wiring', title: 'Электросхемы' },
  { value: 'parts', title: 'Каталог деталей' },
  { value: 'other', title: 'Прочее' },
]

export const MANUAL_TYPE_LABEL: Record<string, string> = Object.fromEntries(
  MANUAL_TYPE_OPTIONS.map(o => [o.value, o.title]),
)

export const SCAN_SCOPE_OPTIONS: Array<{ value: string; title: string }> = [
  { value: 'exterior', title: 'Кузов' },
  { value: 'engine_bay', title: 'Подкапотное' },
  { value: 'underbody', title: 'Днище' },
  { value: 'interior', title: 'Салон' },
  { value: 'part', title: 'Узел' },
]

export const SCAN_SCOPE_LABEL: Record<string, string> = Object.fromEntries(
  SCAN_SCOPE_OPTIONS.map(o => [o.value, o.title]),
)

export function formatLibraryFileSize(bytes: number | null | undefined): string {
  if (bytes == null || bytes < 0 || Number.isNaN(bytes)) return '—'
  if (bytes < 1024) return `${bytes} Б`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} КБ`
  return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`
}
