import { computed, ref, watch, type Ref } from 'vue'
import type { ForecastItem } from '@/api/forecasts'

export function useFeoForecastTree(items: Ref<ForecastItem[]>, searchQuery: Ref<string>) {
  const expandedGroups = ref<Set<number>>(new Set())

  watch(
    items,
    (list) => {
      if (list.length > 0 && expandedGroups.value.size === 0) {
        expandedGroups.value = new Set(list.filter(i => i.is_group).map(i => i.id))
      }
    },
    { immediate: true },
  )

  function toggleGroup(id: number) {
    const next = new Set(expandedGroups.value)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    expandedGroups.value = next
  }

  function expandAllGroups() {
    expandedGroups.value = new Set(items.value.filter(i => i.is_group).map(i => i.id))
  }

  function collapseAllGroups() {
    expandedGroups.value = new Set()
  }

  const visibleItems = computed<ForecastItem[]>(() => {
    const list = items.value
    const byId = new Map<number, ForecastItem>()
    const childrenMap = new Map<number | null, ForecastItem[]>()
    for (const item of list) {
      byId.set(item.id, item)
    }
    for (const item of list) {
      const pid = item.parent_id != null && byId.has(item.parent_id) ? item.parent_id : null
      const arr = childrenMap.get(pid) || []
      arr.push(item)
      childrenMap.set(pid, arr)
    }

    const q = (searchQuery.value || '').trim().toLowerCase()
    const matchSet = new Set<number>()
    if (q) {
      for (const item of list) {
        const hay = `${item.code || ''} ${item.name}`.toLowerCase()
        if (hay.includes(q)) {
          let cur: ForecastItem | undefined = item
          while (cur) {
            matchSet.add(cur.id)
            cur = cur.parent_id != null ? byId.get(cur.parent_id) : undefined
          }
        }
      }
    }

    const out: ForecastItem[] = []
    function walk(parentId: number | null) {
      const nodes = childrenMap.get(parentId) || []
      for (const node of nodes) {
        if (q && !matchSet.has(node.id)) continue
        out.push(node)
        if (node.is_group && (q || expandedGroups.value.has(node.id))) {
          walk(node.id)
        }
      }
    }
    walk(null)
    return out
  })

  return {
    expandedGroups,
    toggleGroup,
    expandAllGroups,
    collapseAllGroups,
    visibleItems,
  }
}
