import { ref, computed, type Ref } from 'vue'
import { apiFetch } from '@/api'
import { OTHER_REGIONS_KEY, type RegionRow } from '@/composables/fleet/dashboard/useFleetDashRegions'

export interface FleetDashKpiData {
  total: number
  working: number
  in_repair: number
  broken: number
  working_delta: number
}

const STATE_FILTER_MAP: Record<string, string[]> = {
  in_repair: ['in_repair', 'broken', 'needs_repair'],
  broken: ['broken', 'destroyed', 'utilized', 'not_running'],
  working: ['working'],
}

const STATE_RANK: Record<string, number> = {
  broken: 4, destroyed: 4, utilized: 4, needs_repair: 3, in_repair: 3,
  working: 1, unknown: 0, '': 0,
}

const FILTER_LABELS: Record<string, string> = {
  all: 'Все ТС',
  working: 'В рабочем',
  in_repair: 'В ремонте',
  broken: 'Не на ходу',
  docs_expiring: 'Документы истекают',
  docs_expired: 'Срок действия документов истёк',
  unspecified: 'Состояние не указано',
}

function dedupVehicles(allVehicles: any[]): any[] {
  const rank = (s: any) => STATE_RANK[s || ''] ?? 2
  const norm = (s?: string | null) => (s || '').toString().toUpperCase().replace(/\s+/g, '').trim()
  const dedup = new Map<string, any>()
  for (const v of allVehicles) {
    let k = ''
    if (v.vin && String(v.vin).trim()) k = 'vin:' + norm(v.vin)
    else if (v.plate && String(v.plate).trim()) k = 'plate:' + norm(v.plate)
    else k = `__id_${v.id}`
    const prev = dedup.get(k)
    if (!prev) {
      dedup.set(k, v)
      continue
    }
    const curR = rank(v.state)
    const prevR = rank(prev.state)
    const curHasLocation = !!(v.location_city && String(v.location_city).trim())
    const prevHasLocation = !!(prev.location_city && String(prev.location_city).trim())
    if (curR > prevR || (curR === prevR && curHasLocation && !prevHasLocation)) {
      dedup.set(k, v)
    }
  }
  return Array.from(dedup.values())
}

export function useFleetDashData(opts: {
  regions: Ref<RegionRow[]>
  selectedFilter: Ref<string>
  selectedRegion: Ref<string>
  otherRegions: Ref<RegionRow[]>
  docsExpiringIds: Ref<Set<number>>
  docsExpiredIds: Ref<Set<number>>
  docsHorizon: Ref<number>
  loadDocsSummary: (horizon?: number) => Promise<void>
}) {
  const kpiLoading = ref(true)
  const regionLoading = ref(true)
  const cardsLoading = ref(true)

  const kpi = ref<FleetDashKpiData>({ total: 0, working: 0, in_repair: 0, broken: 0, working_delta: 0 })
  const cards = ref<any[]>([])

  const workingPct = computed(() => kpi.value.total > 0 ? Math.round((kpi.value.working / kpi.value.total) * 100) : 0)
  const repairPct = computed(() => kpi.value.total > 0 ? Math.round((kpi.value.in_repair / kpi.value.total) * 100) : 0)
  const brokenPct = computed(() => kpi.value.total > 0 ? Math.round((kpi.value.broken / kpi.value.total) * 100) : 0)
  const kpiUnspecified = computed(() => Math.max(0, kpi.value.total - kpi.value.working - kpi.value.in_repair - kpi.value.broken))

  const filterLabel = computed(() => FILTER_LABELS[opts.selectedFilter.value] ?? opts.selectedFilter.value)

  const visibleCards = computed(() => {
    let list = cards.value as any[]

    if (opts.selectedRegion.value) {
      if (opts.selectedRegion.value === OTHER_REGIONS_KEY) {
        const names = new Set(opts.otherRegions.value.map(r => r.region.trim().toLowerCase()))
        list = list.filter((v: any) => {
          const loc = (v.location_city || '').trim()
          return names.has((loc || 'Место не указано').toLowerCase())
        })
      } else if (opts.selectedRegion.value === 'Место не указано') {
        list = list.filter((v: any) => !(v.location_city || '').trim())
      } else {
        const reg = opts.selectedRegion.value.trim().toLowerCase()
        list = list.filter((v: any) => (v.location_city || '').trim().toLowerCase() === reg)
      }
    }

    const isDrillActive = !!opts.selectedRegion.value || !!opts.selectedFilter.value
    const previewLimit = isDrillActive ? Infinity : 9
    const f = opts.selectedFilter.value

    if (!f || f === 'all') {
      return previewLimit === Infinity ? list : list.slice(0, previewLimit as number)
    }
    if (f === 'docs_expiring') {
      return list.filter((v: any) => opts.docsExpiringIds.value.has(v.id ?? v.vehicle_id))
    }
    if (f === 'docs_expired') {
      return list.filter((v: any) => opts.docsExpiredIds.value.has(v.id ?? v.vehicle_id))
    }
    if (f === 'unspecified') {
      return list.filter((v: any) => !v.state)
    }
    const allowed = STATE_FILTER_MAP[f] || [f]
    return list.filter((v: any) => allowed.includes(v.state))
  })

  async function loadKpi() {
    kpiLoading.value = true
    try {
      const [kpiData, counts] = await Promise.all([
        apiFetch<any>('/vehicles-dashboard/kpi').catch(() => ({})),
        apiFetch<any>('/vehicles-dashboard/filter-counts').catch(() => ({})),
        opts.loadDocsSummary(opts.docsHorizon.value),
      ])
      kpi.value = {
        total: counts.all || kpiData.total_vehicles || 0,
        working: counts.working || 0,
        in_repair: counts.in_repair || 0,
        broken: counts.not_running || 0,
        working_delta: 0,
      }
    } catch (e) {
      console.error('[FleetDash] KPI', e)
    } finally {
      kpiLoading.value = false
    }
  }

  async function loadRegions() {
    regionLoading.value = true
    try {
      const resp = await apiFetch<{ items: RegionRow[] } | RegionRow[]>('/vehicles-dashboard/by-region')
      opts.regions.value = Array.isArray(resp) ? resp : (resp?.items || [])
    } catch (e) {
      console.error('[FleetDash] Regions', e)
      opts.regions.value = []
    } finally {
      regionLoading.value = false
    }
  }

  async function loadCards() {
    cardsLoading.value = true
    try {
      const resp = await apiFetch<{ items: any[]; total: number } | any[]>('/vehicles?limit=500')
      const allVehicles: any[] = Array.isArray(resp) ? resp : ((resp as any)?.items || [])
      cards.value = dedupVehicles(allVehicles)
    } catch (e) {
      console.error('[FleetDash] Cards', e)
      cards.value = []
    } finally {
      cardsLoading.value = false
    }
  }

  return {
    kpiLoading, regionLoading, cardsLoading,
    kpi, cards,
    workingPct, repairPct, brokenPct, kpiUnspecified,
    filterLabel, visibleCards,
    loadKpi, loadRegions, loadCards,
  }
}
