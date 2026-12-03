<template>
  <div class="subsidy-purchases-panel">
    <div class="d-flex align-center flex-wrap mb-3" style="gap: 8px">
      <v-text-field
        v-model="searchQuery"
        density="compact"
        variant="outlined"
        hide-details
        clearable
        prepend-inner-icon="mdi-magnify"
        placeholder="Поиск по закупкам, контрагентам, позициям и категориям…"
        style="max-width: 420px; min-width: 240px; flex: 1 1 260px"
      />
      <v-btn
        size="small"
        variant="tonal"
        color="teal"
        prepend-icon="mdi-arrow-expand-vertical"
        @click="expandAll"
      >
        Развернуть всё
      </v-btn>
      <v-btn
        size="small"
        variant="text"
        color="grey-darken-1"
        prepend-icon="mdi-arrow-collapse-vertical"
        @click="collapseAll"
      >
        Свернуть всё
      </v-btn>
      <v-spacer />
      <span class="text-caption text-medium-emphasis">
        Закупок: {{ filteredPurchases.length }} · Вне закупок: {{ filteredNotStartedItems.length }} поз.
      </span>
    </div>

    <div v-if="loading && !purchases.length" class="d-flex align-center py-6 justify-center">
      <v-progress-circular indeterminate size="20" width="2" color="teal" class="mr-2" />
      <span class="text-body-2 text-medium-emphasis">Загрузка закупок субсидии…</span>
    </div>

    <v-alert v-else-if="loadError" type="error" variant="tonal" density="compact" class="mb-3">
      {{ loadError }}
      <template #append>
        <v-btn size="small" variant="text" color="error" @click="loadPurchases(subsidyId)">Повторить</v-btn>
      </template>
    </v-alert>

    <SubsidyPurchasesUnpurchasedGroup
      v-model:expanded="unpurchasedExpanded"
      :items="notStartedItems"
      :filtered-items="filteredNotStartedItems"
    />

    <div v-if="!loading && !filteredPurchases.length" class="text-body-2 text-medium-emphasis py-6 text-center">
      {{ purchases.length === 0 ? 'В этой субсидии пока нет закупок' : 'По фильтру закупок не найдено' }}
    </div>

    <div v-else class="spp-purchases-list">
      <div v-for="p in filteredPurchases" :key="p.id" class="spp-purchase-card">
        <div class="spp-purchase-hdr" @click="togglePurchase(p.id)">
          <v-btn
            :icon="expandedPurchaseIds.has(p.id) ? 'mdi-chevron-down' : 'mdi-chevron-right'"
            size="x-small"
            variant="text"
            color="teal"
            @click.stop="togglePurchase(p.id)"
          />
          <div class="spp-purchase-hdr__main">
            <div class="d-flex align-center flex-wrap" style="gap: 6px">
              <span class="text-caption font-weight-bold text-teal-darken-2">{{ p.numberLabel }}</span>
              <span class="font-weight-medium text-body-2">{{ p.subject }}</span>
              <v-chip size="x-small" variant="flat" :color="purchaseStatusColor(p.status)">
                {{ p.status === 'planned' ? 'Запланирована' : (purchaseStatusLabel(p.status) || p.status) }}
              </v-chip>
            </div>
            <div class="text-caption text-medium-emphasis">
              {{ p.contractorName || 'Контрагент не указан' }}
              <template v-if="p.feoCategoryName"> · {{ p.feoCategoryName }}</template>
            </div>
          </div>
          <div class="spp-purchase-hdr__meta">
            <div class="font-weight-bold text-body-2">{{ formatCurrency(p.amount) }}</div>
            <div class="text-caption text-medium-emphasis">{{ p.itemsCount }} поз.</div>
          </div>
          <v-btn
            size="x-small"
            variant="tonal"
            color="primary"
            prepend-icon="mdi-open-in-new"
            @click.stop="openPurchase(p.id)"
          >
            Открыть закупку
          </v-btn>
        </div>

        <div v-if="expandedPurchaseIds.has(p.id)" class="spp-purchase-body">
          <div v-if="!p.categoryGroups.length" class="text-caption text-medium-emphasis pa-3">
            Позиции в закупке не заполнены
          </div>
          <table v-else class="spp-table">
            <tbody>
              <template v-for="cg in p.categoryGroups" :key="`${p.id}-${cg.category}`">
                <tr class="spp-cat-row">
                  <td colspan="3">
                    <v-icon icon="mdi-folder-outline" size="14" color="teal" class="mr-1" />
                    <span class="font-weight-medium">{{ cg.category }}</span>
                    <span class="text-caption text-medium-emphasis ml-2">
                      · {{ cg.items.length }} поз. · {{ formatCurrency(cg.sum) }}
                    </span>
                  </td>
                </tr>
                <tr v-for="it in cg.items" :key="it.id" class="spp-item-row">
                  <td style="padding-left: 28px">{{ it.name }}</td>
                  <td class="text-right text-medium-emphasis" style="width: 120px">
                    <template v-if="it.quantity != null">{{ it.quantity }} {{ it.unit || '' }}</template>
                    <template v-else>—</template>
                  </td>
                  <td class="text-right font-weight-medium" style="width: 130px">
                    {{ formatCurrency(it.amount) }}
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { apiFetch } from '@/api'
import { useLatestRequest } from '@/composables/useLatestRequest'
import { formatCurrency } from '@/composables/subsidies/format'
import { useSubsidyDetailCtx } from '@/composables/subsidies/useSubsidyDetail'
import { useNotStartedPlan } from '@/composables/subsidies/useNotStartedPlan'
import { onFeoPlanChanged } from '@/composables/subsidies/feoPlanChangeBus'
import { purchaseStatusColor, purchaseStatusLabel } from '@/constants/purchaseStatus'
import { describeApiError } from '@/utils/apiErrorMessage'
import { matchesItemTypeFilter } from '@/utils/itemTypeKind'
import { matchesAllWords, searchWords } from '@/utils/textSearch'
import SubsidyPurchasesUnpurchasedGroup from '@/components/subsidies/SubsidyPurchasesUnpurchasedGroup.vue'

interface RawPurchaseItem {
  id?: number
  item_name?: string | null
  product_name?: string | null
  item_type?: string | null
  quantity?: number | string | null
  unit?: string | null
  total_price?: number | string | null
  final_total?: number | string | null
  planned_total?: number | string | null
  feo_category_id?: number | null
}

interface PurchaseCategoryGroup {
  category: string
  sum: number
  items: { id: number; name: string; quantity: number | null; unit: string | null; amount: number }[]
}

interface PurchaseView {
  id: number
  numberLabel: string
  subject: string
  contractorName: string
  feoCategoryName: string
  status: string
  amount: number
  itemsCount: number
  categoryGroups: PurchaseCategoryGroup[]
  searchText: string
}

const props = defineProps<{ subsidyId: number | null }>()

const ctx = useSubsidyDetailCtx()
const notStarted = useNotStartedPlan()
const reqGuard = useLatestRequest()

const rawPurchases = ref<any[]>([])
const loading = ref(false)
const loadError = ref<string | null>(null)
const searchQuery = ref('')
const expandedPurchaseIds = ref<Set<number>>(new Set())
const unpurchasedExpanded = ref(true)

const feoCatNameById = computed(() => {
  const m = new Map<number, string>()
  for (const c of ctx.feoCategories.value) m.set(c.id, c.name)
  return m
})

async function loadPurchases(sid: number | null | undefined) {
  if (!sid) {
    rawPurchases.value = []
    return
  }
  const token = reqGuard.next()
  loading.value = true
  loadError.value = null
  try {
    const res = await apiFetch<any[]>(`/purchases/?subsidy_id=${sid}&limit=500`, {
      suppressErrorDialog: true,
    })
    if (!reqGuard.isCurrent(token) || props.subsidyId !== sid) return
    rawPurchases.value = Array.isArray(res) ? res : []
  } catch (e: any) {
    if (!reqGuard.isCurrent(token)) return
    rawPurchases.value = []
    loadError.value = describeApiError(e, { fallback: 'Не удалось загрузить закупки субсидии' })
  } finally {
    if (reqGuard.isCurrent(token)) loading.value = false
  }
}

watch(() => props.subsidyId, (sid) => {
  expandedPurchaseIds.value = new Set()
  void loadPurchases(sid)
  void notStarted.load(sid)
}, { immediate: true })

let busTimer: ReturnType<typeof setTimeout> | null = null
const unsubBus = onFeoPlanChanged(() => {
  if (!props.subsidyId) return
  if (busTimer) clearTimeout(busTimer)
  busTimer = setTimeout(() => {
    busTimer = null
    if (props.subsidyId) void loadPurchases(props.subsidyId)
  }, 120)
})
onBeforeUnmount(() => {
  unsubBus()
  if (busTimer) clearTimeout(busTimer)
})

const notStartedItems = computed(() => notStarted.data.value?.planned_items ?? [])
const words = computed(() => searchWords(searchQuery.value))

const filteredNotStartedItems = computed(() => {
  if (!words.value.length) return notStartedItems.value
  return notStartedItems.value.filter(it =>
    matchesAllWords(`${it.name} ${it.feo_category_name} ${it.path}`, words.value),
  )
})

const purchases = computed<PurchaseView[]>(() => {
  const typeFilter = ctx.feoItemTypeFilter.value
  return rawPurchases.value.map((p): PurchaseView => {
    const rawItems: RawPurchaseItem[] = Array.isArray(p.items) ? p.items : []
    const visibleItems = rawItems.filter(it => matchesItemTypeFilter(it.item_type, typeFilter))
    const byCat = new Map<string, PurchaseCategoryGroup>()
    const searchParts: string[] = [
      p.registry_number, p.purchase_number, `#${p.id}`,
      p.subject, p.item_name, p.contractor_name, p.feo_category_name,
      purchaseStatusLabel(p.status),
    ].filter(Boolean).map(String)

    for (let idx = 0; idx < visibleItems.length; idx++) {
      const it = visibleItems[idx]!
      const name = String(it.item_name || it.product_name || '').trim() || `Позиция #${idx + 1}`
      const cat = (it.feo_category_id != null ? feoCatNameById.value.get(it.feo_category_id) : null)
        || (p.feo_category_name ? String(p.feo_category_name) : '')
        || 'Без категории'
      const qty = it.quantity != null && it.quantity !== '' ? Number(it.quantity) : null
      const amt = Number(it.final_total ?? it.total_price ?? it.planned_total ?? 0)
      const amount = Number.isFinite(amt) ? amt : 0
      const grp = byCat.get(cat) ?? { category: cat, sum: 0, items: [] }
      grp.items.push({ id: Number(it.id ?? idx), name, quantity: qty, unit: it.unit ?? null, amount })
      grp.sum += amount
      byCat.set(cat, grp)
      searchParts.push(name, cat)
    }

    const categoryGroups = [...byCat.values()].sort((a, b) => a.category.localeCompare(b.category, 'ru'))
    const pAmount = Number(p.amounts?.effective ?? p.contract_price ?? p.planned_total_price ?? 0)
    return {
      id: Number(p.id),
      numberLabel: p.registry_number || (p.purchase_number != null ? `№ ${p.purchase_number}` : `#${p.id}`),
      subject: String(p.subject || p.item_name || '').trim() || `Закупка #${p.id}`,
      contractorName: String(p.contractor_name || '').trim(),
      feoCategoryName: String(p.feo_category_name || '').trim(),
      status: String(p.status || ''),
      amount: Number.isFinite(pAmount) ? pAmount : 0,
      itemsCount: visibleItems.length,
      categoryGroups,
      searchText: searchParts.join(' '),
    }
  })
})

const filteredPurchases = computed(() => {
  if (!words.value.length) return purchases.value
  return purchases.value.filter(p => matchesAllWords(p.searchText, words.value))
})

function togglePurchase(id: number) {
  const next = new Set(expandedPurchaseIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expandedPurchaseIds.value = next
}

function expandAll() {
  unpurchasedExpanded.value = true
  expandedPurchaseIds.value = new Set(filteredPurchases.value.map(p => p.id))
}

function collapseAll() {
  unpurchasedExpanded.value = false
  expandedPurchaseIds.value = new Set()
}

function openPurchase(id: number) {
  ctx.router.push(`/orders/${id}`)
}
</script>

<style scoped>
.subsidy-purchases-panel {
  padding: 4px 0 12px;
}
.spp-purchases-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.spp-purchase-card {
  border: 1px solid rgba(0, 0, 0, 0.12);
  border-radius: 8px;
  overflow: hidden;
  background: #fff;
}
.spp-purchase-hdr {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  background: #f8fafc;
  cursor: pointer;
}
.spp-purchase-hdr:hover {
  background: #f1f5f9;
}
.spp-purchase-hdr__main {
  flex: 1 1 auto;
  min-width: 0;
}
.spp-purchase-hdr__meta {
  text-align: right;
  flex-shrink: 0;
}
.spp-purchase-body {
  border-top: 1px solid rgba(0, 0, 0, 0.08);
  overflow-x: auto;
}
.spp-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.spp-cat-row td {
  padding: 5px 12px;
  background: rgba(20, 184, 166, 0.06);
  border-bottom: 1px solid rgba(0, 0, 0, 0.06);
}
.spp-item-row td {
  padding: 5px 12px;
  border-bottom: 1px solid rgba(0, 0, 0, 0.05);
  vertical-align: middle;
}
.spp-item-row:last-child td {
  border-bottom: none;
}
</style>
