import { ref, computed } from 'vue'
import { apiFetch } from '@/api'

export interface VehicleDocItem {
  type: string
  label: string
  number?: string | null
  expires_at: string
  days_left: number
  days_overdue: number
  status: 'expiring' | 'expired'
  source: string
}

export interface VehicleDocsEntry {
  id: number
  vehicle_id: number
  plate: string
  vin: string
  brand: string
  model: string
  brand_model: string
  state: string
  type?: string | null
  body_type?: string | null
  model_image_id?: string | null
  model_image_url?: string | null
  owner_org_name?: string
  location_city?: string
  docs: VehicleDocItem[]
  docs_count: number
  min_days_left: number
  max_days_overdue: number
}

export interface VehicleDocsSummary {
  horizon_days: number
  horizon_date: string
  expiring_vehicles_count: number
  expiring_docs_count: number
  expired_vehicles_count: number
  expired_docs_count: number
}

export type DocsDrillMode = 'expiring' | 'expired' | null

export function useFleetDashboardDocs() {
  const docsSummary = ref<VehicleDocsSummary>({
    horizon_days: 30,
    horizon_date: '',
    expiring_vehicles_count: 0,
    expiring_docs_count: 0,
    expired_vehicles_count: 0,
    expired_docs_count: 0,
  })
  const docsDrillMode = ref<DocsDrillMode>(null)
  const docsDrillLoading = ref(false)
  const docsDrillVehicles = ref<VehicleDocsEntry[]>([])
  const docsHorizon = ref(30)

  const docsExpiringIds = ref<Set<number>>(new Set())
  const docsExpiredIds = ref<Set<number>>(new Set())

  const docsDrillTotalDocs = computed(() =>
    docsDrillVehicles.value.reduce((acc, v) => acc + (v.docs?.length || 0), 0)
  )

  async function loadDocsSummary(horizon = docsHorizon.value) {
    try {
      const data = await apiFetch<VehicleDocsSummary>(`/vehicles-dashboard/docs-summary?days=${horizon}`)
      if (data) docsSummary.value = data
    } catch (e) {
      console.error('[FleetDash] docs-summary', e)
    }
  }

  async function openDocsDrill(mode: 'expiring' | 'expired', horizon = docsHorizon.value) {
    docsDrillMode.value = mode
    docsDrillLoading.value = true
    try {
      const res = await apiFetch<{
        status: string
        vehicles: VehicleDocsEntry[]
        summary?: VehicleDocsSummary
      }>(`/vehicles-dashboard/docs-drill?status=${mode}&days=${horizon}`)

      const list = Array.isArray(res?.vehicles) ? res.vehicles : []
      docsDrillVehicles.value = list
      if (res?.summary) docsSummary.value = res.summary

      const idSet = new Set(list.map(v => v.vehicle_id || v.id).filter(Boolean))
      if (mode === 'expiring') {
        docsExpiringIds.value = idSet
      } else {
        docsExpiredIds.value = idSet
      }
    } catch (e) {
      console.error('[FleetDash] docs-drill', e)
      docsDrillVehicles.value = []
    } finally {
      docsDrillLoading.value = false
    }
  }

  function closeDocsDrill() {
    docsDrillMode.value = null
    docsDrillVehicles.value = []
  }

  return {
    docsSummary,
    docsDrillMode,
    docsDrillLoading,
    docsDrillVehicles,
    docsDrillTotalDocs,
    docsHorizon,
    docsExpiringIds,
    docsExpiredIds,
    loadDocsSummary,
    openDocsDrill,
    closeDocsDrill,
  }
}
