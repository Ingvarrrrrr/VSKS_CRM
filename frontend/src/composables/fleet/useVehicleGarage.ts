import { computed, ref } from 'vue'
import { apiFetch } from '@/api'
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
  paint_color: string | null
  paint_finish: PaintFinish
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

export function useVehicleGarage() {
  const garage = ref<VehicleGarageResponse | null>(null)
  const loading = ref(false)
  const savingModel = ref(false)
  const savingPaint = ref(false)
  const savingDefect = ref(false)
  const error = ref<string | null>(null)
  const hoveredEntity = ref<GarageHoverEntity>(null)

  const hasActiveFocus = computed(() => hoveredEntity.value !== null)

  function setHover(entity: GarageHoverEntity) {
    hoveredEntity.value = entity
  }

  function clearHover() {
    hoveredEntity.value = null
  }

  function _recomputeDefectCounts() {
    if (!garage.value) return
    const list = garage.value.defects
    garage.value.summary.defects_total_count = list.length
    garage.value.summary.defects_open_count = list.filter(d => d.status !== 'resolved').length
  }

  const _focusedSets = computed(() => {
    const defectIds = new Set<number>()
    const repairIds = new Set<number>()
    const partIds = new Set<number>()
    const h = hoveredEntity.value
    const g = garage.value
    if (!h || !g) return { defectIds, repairIds, partIds }

    if (h.type === 'defect') {
      defectIds.add(h.id)
      const d = g.defects.find(x => x.id === h.id)
      if (d) {
        if (d.linked_repair_id != null) {
          repairIds.add(d.linked_repair_id)
          for (const p of g.parts) {
            if (p.repair_id === d.linked_repair_id) partIds.add(p.item_id)
          }
        }
        if (d.linked_purchase_item_id != null) {
          partIds.add(d.linked_purchase_item_id)
          const p = g.parts.find(x => x.item_id === d.linked_purchase_item_id)
          if (p?.repair_id != null) repairIds.add(p.repair_id)
        }
      }
    } else if (h.type === 'repair') {
      repairIds.add(h.id)
      for (const d of g.defects) {
        if (d.linked_repair_id === h.id) defectIds.add(d.id)
      }
      for (const p of g.parts) {
        if (p.repair_id === h.id) partIds.add(p.item_id)
      }
    } else if (h.type === 'part') {
      partIds.add(h.id)
      const p = g.parts.find(x => x.item_id === h.id)
      if (p?.repair_id != null) repairIds.add(p.repair_id)
      for (const d of g.defects) {
        if (
          d.linked_purchase_item_id === h.id ||
          (p?.repair_id != null && d.linked_repair_id === p.repair_id)
        ) {
          defectIds.add(d.id)
        }
      }
    }
    return { defectIds, repairIds, partIds }
  })

  function isDefectFocused(defectId: number): boolean {
    if (!hoveredEntity.value) return true
    return _focusedSets.value.defectIds.has(defectId)
  }

  function isRepairFocused(repairId: number): boolean {
    if (!hoveredEntity.value) return true
    return _focusedSets.value.repairIds.has(repairId)
  }

  function isPartFocused(itemId: number): boolean {
    if (!hoveredEntity.value) return true
    return _focusedSets.value.partIds.has(itemId)
  }

  async function loadGarage(vehicleId: number) {
    loading.value = true
    error.value = null
    try {
      garage.value = await apiFetch<VehicleGarageResponse>(`/vehicles/${vehicleId}/garage`)
    } catch (e: any) {
      error.value = e?.detail || e?.message || 'Не удалось загрузить 3D-гараж'
    } finally {
      loading.value = false
    }
  }

  async function updateModel3D(vehicleId: number, model3dId: string | null) {
    savingModel.value = true
    try {
      const updated = await apiFetch<GarageModelUpdateResponse>(
        `/vehicles/${vehicleId}/garage/model`,
        {
          method: 'PATCH',
          body: JSON.stringify({ model_3d_id: model3dId }),
        },
      )
      if (garage.value) {
        garage.value.vehicle = {
          ...garage.value.vehicle,
          ...updated,
        }
      }
      return updated
    } finally {
      savingModel.value = false
    }
  }

  async function updatePaint(
    vehicleId: number,
    paintColor: string | null,
    paintFinish: PaintFinish,
  ) {
    savingPaint.value = true
    try {
      const updated = await apiFetch<GaragePaintUpdateResponse>(
        `/vehicles/${vehicleId}/garage/paint`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            paint_color: paintColor,
            paint_finish: paintFinish,
          }),
        },
      )
      if (garage.value) {
        garage.value.vehicle = {
          ...garage.value.vehicle,
          paint_color: updated.paint_color,
          paint_finish: updated.paint_finish,
        }
      }
      return updated
    } finally {
      savingPaint.value = false
    }
  }

  async function createDefect(vehicleId: number, payload: GarageDefectCreatePayload) {
    savingDefect.value = true
    try {
      const created = await apiFetch<GarageDefect>(`/vehicles/${vehicleId}/garage/defects`, {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      if (garage.value) {
        garage.value.defects = [created, ...garage.value.defects]
        _recomputeDefectCounts()
      }
      return created
    } finally {
      savingDefect.value = false
    }
  }

  async function updateDefect(
    vehicleId: number,
    defectId: number,
    payload: GarageDefectPatchPayload,
  ) {
    savingDefect.value = true
    try {
      const updated = await apiFetch<GarageDefect>(
        `/vehicles/${vehicleId}/garage/defects/${defectId}`,
        {
          method: 'PATCH',
          body: JSON.stringify(payload),
        },
      )
      if (garage.value) {
        garage.value.defects = garage.value.defects.map(d => (d.id === defectId ? updated : d))
        _recomputeDefectCounts()
      }
      return updated
    } finally {
      savingDefect.value = false
    }
  }

  async function deleteDefect(vehicleId: number, defectId: number) {
    savingDefect.value = true
    try {
      await apiFetch<void>(`/vehicles/${vehicleId}/garage/defects/${defectId}`, {
        method: 'DELETE',
      })
      if (garage.value) {
        garage.value.defects = garage.value.defects.filter(d => d.id !== defectId)
        _recomputeDefectCounts()
      }
    } finally {
      savingDefect.value = false
    }
  }

  return {
    garage,
    loading,
    savingModel,
    savingPaint,
    savingDefect,
    error,
    hoveredEntity,
    hasActiveFocus,
    setHover,
    clearHover,
    isDefectFocused,
    isRepairFocused,
    isPartFocused,
    loadGarage,
    updateModel3D,
    updatePaint,
    createDefect,
    updateDefect,
    deleteDefect,
  }
}
