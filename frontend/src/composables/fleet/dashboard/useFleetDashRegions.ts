import { computed, ref, type Ref } from 'vue'

export interface RegionRow {
  region: string
  count: number
  shtab_label?: string
  by_state: {
    working?: number
    in_repair?: number
    broken?: number
    needs_repair?: number
    destroyed?: number
    utilized?: number
    unknown?: number
  }
}

export const OTHER_REGIONS_KEY = '__OTHER_REGIONS__'
const REG_TOP_LIMIT = 5
const STATE_KEYS = ['working', 'in_repair', 'broken', 'needs_repair', 'destroyed', 'utilized', 'unknown'] as const

function sumStates(rows: RegionRow[]): Record<string, number> {
  const acc: Record<string, number> = {}
  for (const k of STATE_KEYS) acc[k] = 0
  for (const r of rows) {
    for (const k of STATE_KEYS) acc[k] += (r.by_state as any)[k] || 0
  }
  return acc
}

export function useFleetDashRegions(regions: Ref<RegionRow[]>, selectedRegion: Ref<string>) {
  const showOtherRegions = ref(false)

  const regionRowsSorted = computed(() =>
    [...regions.value]
      .filter(r => r.region && r.region.trim().length > 0)
      .sort((a, b) => b.count - a.count)
  )

  const regionRows = computed(() => regionRowsSorted.value.slice(0, REG_TOP_LIMIT))
  const otherRegions = computed(() => regionRowsSorted.value.slice(REG_TOP_LIMIT))
  const otherRegionsTotalCount = computed(() => otherRegions.value.reduce((sum, r) => sum + r.count, 0))
  const allRegionsTotalCount = computed(() => regions.value.reduce((sum, r) => sum + r.count, 0))

  const allRegionsBy = computed(() => sumStates(regions.value))
  const otherRegionsBy = computed(() => sumStates(otherRegions.value))

  const regionMax = computed(() =>
    regionRowsSorted.value.length > 0 ? regionRowsSorted.value[0].count : 1
  )

  const regionBadgeLabel = computed(() =>
    selectedRegion.value === OTHER_REGIONS_KEY
      ? `Прочее (${otherRegions.value.length})`
      : selectedRegion.value
  )

  return {
    showOtherRegions,
    regionRows,
    otherRegions,
    otherRegionsTotalCount,
    allRegionsTotalCount,
    allRegionsBy,
    otherRegionsBy,
    regionMax,
    regionBadgeLabel,
  }
}
