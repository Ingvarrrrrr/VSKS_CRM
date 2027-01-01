import { ref } from 'vue'
import { apiFetch } from '@/api'
import type {
  DemoMazdaResponse,
  RepairGuideCreatePayload,
  RepairGuideItem,
  VehicleLibraryForVehicleResponse,
  VehicleLibraryModelCreatePayload,
  VehicleLibraryModelDetail,
  VehicleLibraryModelSummary,
  VehicleManualItem,
  VehicleManualSearchHit,
  VehicleScanItem,
} from './garageTypes'

export function useVehicleLibrary() {
  const forVehicle = ref<VehicleLibraryForVehicleResponse | null>(null)
  const allModels = ref<VehicleLibraryModelSummary[]>([])
  const activeModel = ref<VehicleLibraryModelDetail | null>(null)
  const searchHits = ref<VehicleManualSearchHit[]>([])
  const guides = ref<RepairGuideItem[]>([])

  const loadingLibrary = ref(false)
  const loadingModelDetail = ref(false)
  const loadingGuides = ref(false)
  const loadingDemo = ref(false)
  const creatingModel = ref(false)
  const creatingGuide = ref(false)
  const uploadingManual = ref(false)
  const uploadingScan = ref(false)
  const searchingManuals = ref(false)
  const downloadingManualId = ref<number | null>(null)
  const deletingManualId = ref<number | null>(null)
  const deletingScanId = ref<number | null>(null)
  const deletingGuideId = ref<number | null>(null)
  const libraryError = ref<string | null>(null)

  async function searchModels(q = '') {
    const res = await apiFetch<{ items: VehicleLibraryModelSummary[] }>(
      `/vehicle-library/models?q=${encodeURIComponent(q)}`,
    )
    allModels.value = res?.items ?? []
    return allModels.value
  }

  async function loadGuides(libraryModelId: number) {
    loadingGuides.value = true
    try {
      const res = await apiFetch<{ items: RepairGuideItem[] }>(
        `/vehicle-library/models/${libraryModelId}/guides`,
      )
      guides.value = res?.items ?? []
      if (activeModel.value && activeModel.value.id === libraryModelId) {
        activeModel.value = { ...activeModel.value, guides: guides.value }
      }
      return guides.value
    } finally {
      loadingGuides.value = false
    }
  }

  async function loadDemoMazda() {
    loadingDemo.value = true
    libraryError.value = null
    try {
      const res = await apiFetch<DemoMazdaResponse>('/vehicle-library/demo-mazda')
      const normalizedModel: VehicleLibraryModelDetail = {
        ...res.model,
        manuals: res.model.manuals ?? [],
        scans: res.model.scans ?? [],
        guides: res.guides ?? [],
      }
      activeModel.value = normalizedModel
      guides.value = res.guides ?? []
      return res
    } catch (e: any) {
      libraryError.value = e?.detail || e?.message || 'Не удалось загрузить демо Mazda MX-5'
      throw e
    } finally {
      loadingDemo.value = false
    }
  }

  async function createGuide(libraryModelId: number, payload: RepairGuideCreatePayload) {
    creatingGuide.value = true
    try {
      const created = await apiFetch<RepairGuideItem>(
        `/vehicle-library/models/${libraryModelId}/guides`,
        {
          method: 'POST',
          body: JSON.stringify(payload),
        },
      )
      guides.value = [created, ...guides.value]
      if (activeModel.value && activeModel.value.id === libraryModelId) {
        activeModel.value = { ...activeModel.value, guides: guides.value }
        _upsertSummaryFromDetail(activeModel.value)
      }
      return created
    } finally {
      creatingGuide.value = false
    }
  }

  async function deleteGuide(guideId: number) {
    deletingGuideId.value = guideId
    try {
      await apiFetch<{ ok: boolean }>(`/vehicle-library/guides/${guideId}`, { method: 'DELETE' })
      guides.value = guides.value.filter(g => g.id !== guideId)
      if (activeModel.value) {
        activeModel.value = { ...activeModel.value, guides: guides.value }
        _upsertSummaryFromDetail(activeModel.value)
      }
    } finally {
      deletingGuideId.value = null
    }
  }

  async function loadForVehicle(vehicleId: number) {
    loadingLibrary.value = true
    libraryError.value = null
    searchHits.value = []
    guides.value = []
    try {
      const [fv, models] = await Promise.all([
        apiFetch<VehicleLibraryForVehicleResponse>(`/vehicle-library/for-vehicle/${vehicleId}`),
        searchModels('').catch(() => [] as VehicleLibraryModelSummary[]),
      ])
      forVehicle.value = fv
      activeModel.value = fv.matched_model ?? null
      if (fv.matched_model) {
        if (fv.matched_model.guides) {
          guides.value = fv.matched_model.guides
        } else {
          await loadGuides(fv.matched_model.id).catch(() => [])
        }
      }
      if (!models.length && fv.suggestions?.length) {
        allModels.value = fv.suggestions
      }
    } catch (e: any) {
      libraryError.value = e?.detail || e?.message || 'Не удалось загрузить библиотеку'
    } finally {
      loadingLibrary.value = false
    }
  }

  async function selectModel(modelId: number | null) {
    searchHits.value = []
    if (modelId == null) {
      activeModel.value = null
      guides.value = []
      return
    }
    if (forVehicle.value?.matched_model?.id === modelId) {
      activeModel.value = forVehicle.value.matched_model
      if (forVehicle.value.matched_model.guides) {
        guides.value = forVehicle.value.matched_model.guides
      } else {
        await loadGuides(modelId).catch(() => [])
      }
      return
    }
    loadingModelDetail.value = true
    try {
      const detail = await apiFetch<VehicleLibraryModelDetail>(
        `/vehicle-library/models/${modelId}`,
        { suppressErrorDialog: true },
      )
      activeModel.value = detail
      if (detail.guides) {
        guides.value = detail.guides
      } else {
        await loadGuides(modelId).catch(() => [])
      }
    } catch {
      const summary =
        allModels.value.find(m => m.id === modelId) ||
        forVehicle.value?.suggestions.find(m => m.id === modelId)
      if (summary) {
        activeModel.value = {
          id: summary.id,
          brand: summary.brand,
          model: summary.model,
          generation: summary.generation,
          body_type: summary.body_type,
          created_by_org_name: summary.created_by_org_name,
          created_at: summary.created_at,
          manuals: [],
          scans: [],
        }
      }
      await loadGuides(modelId).catch(() => [])
    } finally {
      loadingModelDetail.value = false
    }
  }

  function _upsertSummaryFromDetail(detail: VehicleLibraryModelDetail) {
    const summary: VehicleLibraryModelSummary = {
      id: detail.id,
      brand: detail.brand,
      model: detail.model,
      generation: detail.generation,
      body_type: detail.body_type,
      manuals_count: detail.manuals.length,
      scans_count: detail.scans.length,
      created_by_org_name: detail.created_by_org_name,
      created_at: detail.created_at,
    }
    allModels.value = [summary, ...allModels.value.filter(m => m.id !== detail.id)]
    if (forVehicle.value) {
      forVehicle.value = {
        ...forVehicle.value,
        all_models_count: Math.max(forVehicle.value.all_models_count, allModels.value.length),
        suggestions: [summary, ...forVehicle.value.suggestions.filter(m => m.id !== detail.id)],
      }
    }
  }

  async function createModel(payload: VehicleLibraryModelCreatePayload) {
    creatingModel.value = true
    try {
      const created = await apiFetch<VehicleLibraryModelDetail>('/vehicle-library/models', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      const normalized: VehicleLibraryModelDetail = {
        ...created,
        manuals: created.manuals ?? [],
        scans: created.scans ?? [],
      }
      activeModel.value = normalized
      _upsertSummaryFromDetail(normalized)
      return normalized
    } finally {
      creatingModel.value = false
    }
  }

  async function uploadManual(
    libraryModelId: number,
    payload: { title: string; manual_type: string; file: File },
  ) {
    uploadingManual.value = true
    try {
      const fd = new FormData()
      fd.append('title', payload.title)
      fd.append('manual_type', payload.manual_type)
      fd.append('file', payload.file)
      const created = await apiFetch<VehicleManualItem>(
        `/vehicle-library/models/${libraryModelId}/manuals`,
        { method: 'POST', body: fd },
      )
      if (activeModel.value && activeModel.value.id === libraryModelId) {
        activeModel.value = {
          ...activeModel.value,
          manuals: [created, ...activeModel.value.manuals],
        }
        _upsertSummaryFromDetail(activeModel.value)
      }
      return created
    } finally {
      uploadingManual.value = false
    }
  }

  async function openManualPdf(
    manual: VehicleManualItem,
    forceDownload = false,
    pageNumber?: number,
  ) {
    downloadingManualId.value = manual.id
    try {
      const dl = forceDownload ? 1 : 0
      const res = await fetch(
        `/api/vehicle-library/manuals/${manual.id}/download?download=${dl}`,
        { credentials: 'include' },
      )
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const blob = await res.blob()
      const objectUrl = URL.createObjectURL(blob)
      if (!forceDownload) {
        const targetUrl = pageNumber ? `${objectUrl}#page=${pageNumber}` : objectUrl
        const opened = window.open(targetUrl, '_blank', 'noopener')
        if (!opened) {
          const a = document.createElement('a')
          a.href = objectUrl
          a.download = manual.file_name
          document.body.appendChild(a)
          a.click()
          a.remove()
        }
      } else {
        const a = document.createElement('a')
        a.href = objectUrl
        a.download = manual.file_name
        document.body.appendChild(a)
        a.click()
        a.remove()
      }
      setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000)
    } finally {
      downloadingManualId.value = null
    }
  }

  async function searchManuals(libraryModelId: number | null, q: string) {
    const trimmed = q.trim()
    if (!trimmed) {
      searchHits.value = []
      return []
    }
    searchingManuals.value = true
    try {
      const params = new URLSearchParams()
      if (libraryModelId != null) params.set('library_model_id', String(libraryModelId))
      params.set('q', trimmed)
      const res = await apiFetch<{ items: VehicleManualSearchHit[] }>(
        `/vehicle-library/manuals/search?${params.toString()}`,
      )
      searchHits.value = res?.items ?? []
      return searchHits.value
    } finally {
      searchingManuals.value = false
    }
  }

  async function deleteManual(manualId: number) {
    deletingManualId.value = manualId
    try {
      await apiFetch<void>(`/vehicle-library/manuals/${manualId}`, { method: 'DELETE' })
      if (activeModel.value) {
        activeModel.value = {
          ...activeModel.value,
          manuals: activeModel.value.manuals.filter(m => m.id !== manualId),
        }
        _upsertSummaryFromDetail(activeModel.value)
      }
    } finally {
      deletingManualId.value = null
    }
  }

  async function uploadScan(
    libraryModelId: number,
    payload: { title: string; scan_scope: string; source_app: string; file: File },
  ) {
    uploadingScan.value = true
    try {
      const fd = new FormData()
      fd.append('title', payload.title)
      fd.append('scan_scope', payload.scan_scope)
      fd.append('source_app', payload.source_app)
      fd.append('file', payload.file)
      const created = await apiFetch<VehicleScanItem>(
        `/vehicle-library/models/${libraryModelId}/scans`,
        { method: 'POST', body: fd },
      )
      if (activeModel.value && activeModel.value.id === libraryModelId) {
        activeModel.value = {
          ...activeModel.value,
          scans: [created, ...activeModel.value.scans],
        }
        _upsertSummaryFromDetail(activeModel.value)
      }
      return created
    } finally {
      uploadingScan.value = false
    }
  }

  async function deleteScan(scanId: number) {
    deletingScanId.value = scanId
    try {
      await apiFetch<void>(`/vehicle-library/scans/${scanId}`, { method: 'DELETE' })
      if (activeModel.value) {
        activeModel.value = {
          ...activeModel.value,
          scans: activeModel.value.scans.filter(s => s.id !== scanId),
        }
        _upsertSummaryFromDetail(activeModel.value)
      }
    } finally {
      deletingScanId.value = null
    }
  }

  async function applyScan(vehicleId: number, scanId: number | null) {
    return await apiFetch<any>(`/vehicles/${vehicleId}/garage/apply-scan`, {
      method: 'POST',
      body: JSON.stringify({ scan_id: scanId }),
    })
  }

  return {
    forVehicle,
    allModels,
    activeModel,
    searchHits,
    guides,
    loadingLibrary,
    loadingModelDetail,
    loadingGuides,
    loadingDemo,
    creatingModel,
    creatingGuide,
    uploadingManual,
    uploadingScan,
    searchingManuals,
    downloadingManualId,
    deletingManualId,
    deletingScanId,
    deletingGuideId,
    libraryError,
    loadForVehicle,
    searchModels,
    selectModel,
    createModel,
    loadGuides,
    loadDemoMazda,
    createGuide,
    deleteGuide,
    uploadManual,
    openManualPdf,
    searchManuals,
    deleteManual,
    uploadScan,
    deleteScan,
    applyScan,
  }
}
