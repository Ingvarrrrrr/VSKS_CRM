import { computed, ref } from 'vue'
import { apiFetch } from '@/api'
import type { PaintFinish } from './garagePaint'
import type {
  GarageDefect,
  GarageDefectCreatePayload,
  GarageDefectPatchPayload,
  GarageHoverEntity,
  GarageLinkPurchasePayload,
  GarageLinkablePurchase,
  GarageModelUpdateResponse,
  GaragePaintUpdateResponse,
  GarageRepairAttachment,
  VehicleGarageResponse,
} from './garageTypes'

export * from './garageTypes'

export function useVehicleGarage() {
  const garage = ref<VehicleGarageResponse | null>(null)
  const loading = ref(false)
  const savingModel = ref(false)
  const savingPaint = ref(false)
  const savingDefect = ref(false)
  const linkingPurchase = ref(false)
  const uploadingRepairId = ref<number | null>(null)
  const downloadingAttId = ref<number | null>(null)
  const applyingScanId = ref<number | null>(null)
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

  async function searchLinkablePurchases(vehicleId: number, q = '', limit = 30) {
    return await apiFetch<GarageLinkablePurchase[]>(
      `/vehicles/${vehicleId}/garage/linkable-purchases?q=${encodeURIComponent(q)}&limit=${limit}`,
    )
  }

  async function linkPurchase(vehicleId: number, payload: GarageLinkPurchasePayload) {
    linkingPurchase.value = true
    try {
      const res = await apiFetch<{ ok: boolean; purchase_id: number; repair_id: number | null }>(
        `/vehicles/${vehicleId}/garage/link-purchase`,
        {
          method: 'POST',
          body: JSON.stringify(payload),
        },
      )
      await loadGarage(vehicleId)
      return res
    } finally {
      linkingPurchase.value = false
    }
  }

  async function unlinkPurchase(vehicleId: number, purchaseId: number) {
    linkingPurchase.value = true
    try {
      const res = await apiFetch<{ ok: boolean }>(
        `/vehicles/${vehicleId}/garage/unlink-purchase/${purchaseId}`,
        { method: 'DELETE' },
      )
      await loadGarage(vehicleId)
      return res
    } finally {
      linkingPurchase.value = false
    }
  }

  async function uploadRepairAttachment(
    vehicleId: number,
    repairId: number,
    kind: string,
    file: File,
  ) {
    uploadingRepairId.value = repairId
    try {
      const fd = new FormData()
      fd.append('repair_id', String(repairId))
      fd.append('kind', kind)
      fd.append('name', file.name)
      fd.append('file', file)
      const att = await apiFetch<any>('/repair-attachments/upload', {
        method: 'POST',
        body: fd,
      })
      await loadGarage(vehicleId)
      return att
    } finally {
      uploadingRepairId.value = null
    }
  }

  async function downloadRepairAttachment(att: GarageRepairAttachment) {
    downloadingAttId.value = att.id
    try {
      const urlPath = att.download_url || `/api/repair-attachments/${att.id}/download`
      const res = await fetch(urlPath, { credentials: 'include' })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const blob = await res.blob()
      const objectUrl = URL.createObjectURL(blob)
      const canPreview = Boolean(
        att.mime_type && (att.mime_type.startsWith('image/') || att.mime_type === 'application/pdf'),
      )
      if (canPreview) {
        const opened = window.open(objectUrl, '_blank', 'noopener')
        if (!opened) {
          const a = document.createElement('a')
          a.href = objectUrl
          a.download = att.filename
          document.body.appendChild(a)
          a.click()
          a.remove()
        }
      } else {
        const a = document.createElement('a')
        a.href = objectUrl
        a.download = att.filename
        document.body.appendChild(a)
        a.click()
        a.remove()
      }
      setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000)
    } finally {
      downloadingAttId.value = null
    }
  }

  async function applyScan(vehicleId: number, scanId: number | null) {
    applyingScanId.value = scanId === null ? -1 : scanId
    try {
      await apiFetch<any>(`/vehicles/${vehicleId}/garage/apply-scan`, {
        method: 'POST',
        body: JSON.stringify({ scan_id: scanId }),
      })
      await loadGarage(vehicleId)
      return garage.value?.vehicle.model_3d_url ?? null
    } finally {
      applyingScanId.value = null
    }
  }

  return {
    garage,
    loading,
    savingModel,
    savingPaint,
    savingDefect,
    linkingPurchase,
    uploadingRepairId,
    downloadingAttId,
    applyingScanId,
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
    searchLinkablePurchases,
    linkPurchase,
    unlinkPurchase,
    uploadRepairAttachment,
    downloadRepairAttachment,
    applyScan,
  }
}
