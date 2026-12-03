<template>
  <v-dialog
    :model-value="modelValue"
    max-width="980"
    :fullscreen="mobile"
    scrollable
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
  >
    <v-card>
      <v-card-title class="d-flex align-center text-subtitle-1 font-weight-bold px-4 pt-4">
        <v-icon icon="mdi-clock-alert-outline" color="warning" class="mr-2" />
        <span>Запланировано, но работа не начата</span>
        <v-chip v-if="data" size="small" color="warning" variant="tonal" class="ml-3">
          {{ formatCurrency(data.total_amount) }} · {{ data.items_count }} поз.
        </v-chip>
        <v-spacer />
        <v-btn icon="mdi-close" variant="text" size="small" @click="emit('update:modelValue', false)" />
      </v-card-title>

      <div class="px-4 pb-2">
        <v-text-field
          v-model="searchQuery"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          prepend-inner-icon="mdi-magnify"
          label="Поиск по позициям, направлениям ФЭО и закупкам…"
          style="max-width: 420px"
        />
      </div>

      <v-card-text class="px-4 pb-4" style="max-height: 74vh">
        <div v-if="notStarted.loading.value && !data" class="d-flex align-center justify-center py-8">
          <v-progress-circular indeterminate color="warning" class="mr-2" />
          <span class="text-body-2 text-medium-emphasis">Загрузка списка…</span>
        </div>

        <v-alert v-else-if="notStarted.error.value" type="error" variant="tonal" density="compact" class="mb-3">
          {{ notStarted.error.value }}
          <template #append>
            <v-btn size="small" variant="text" color="error" @click="notStarted.reload()">Повторить</v-btn>
          </template>
        </v-alert>

        <div
          v-else-if="!plannedItems.length && !notStartedPurchases.length"
          class="text-body-2 text-medium-emphasis py-6 text-center"
        >
          Все запланированные позиции уже в работе.
        </div>

        <template v-else>
          <!-- Секция 1: Плановые позиции вне закупок -->
          <div v-if="plannedItems.length" class="mb-5">
            <div class="d-flex align-center flex-wrap mb-2" style="gap: 8px">
              <div class="text-subtitle-2 font-weight-bold">
                Плановые позиции вне закупок ({{ filteredPlannedItems.length }})
              </div>
              <v-spacer />
              <v-btn
                v-if="selectedCount > 0"
                size="small"
                color="teal"
                variant="flat"
                prepend-icon="mdi-cart-arrow-down"
                @click="addSelectedToPurchase"
              >
                Добавить в закупку… ({{ selectedCount }})
              </v-btn>
            </div>

            <div class="nsp-table-wrap">
              <table class="nsp-table">
                <thead>
                  <tr>
                    <th style="width: 36px">
                      <v-checkbox-btn
                        v-if="filteredPlannedItems.length"
                        density="compact"
                        color="teal"
                        :model-value="allFilteredSelected"
                        :indeterminate="!allFilteredSelected && someFilteredSelected"
                        title="Выбрать все показанные позиции"
                        @update:model-value="toggleSelectAll"
                      />
                    </th>
                    <th>Позиция</th>
                    <th>Направление ФЭО</th>
                    <th class="text-right">Остаток</th>
                    <th class="text-right" style="width: 210px">Действия</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in filteredPlannedItems" :key="row.feo_planned_item_id">
                    <td>
                      <v-checkbox-btn
                        density="compact"
                        color="teal"
                        :model-value="selectedIds.has(row.feo_planned_item_id)"
                        @update:model-value="toggleRow(row.feo_planned_item_id)"
                      />
                    </td>
                    <td>
                      <div class="font-weight-medium">{{ row.name }}</div>
                      <div v-if="row.unit_price != null" class="text-caption text-medium-emphasis">
                        {{ formatCurrency(row.unit_price) }}{{ row.unit ? ` / ${row.unit}` : '' }}
                      </div>
                    </td>
                    <td class="text-medium-emphasis" :title="row.path">
                      {{ row.path || row.feo_category_name || '—' }}
                    </td>
                    <td class="text-right">
                      <div class="font-weight-medium">{{ formatCurrency(row.residual_amount) }}</div>
                      <div v-if="row.residual_quantity != null" class="text-caption text-medium-emphasis">
                        {{ row.residual_quantity }} {{ row.unit || '' }}
                      </div>
                    </td>
                    <td class="text-right">
                      <div class="d-inline-flex align-center" style="gap: 4px">
                        <v-btn
                          icon="mdi-crosshairs-gps"
                          size="x-small"
                          variant="text"
                          color="primary"
                          title="Перейти к позиции в дереве ФЭО"
                          @click="goToTree(row)"
                        />
                        <v-btn
                          size="x-small"
                          variant="tonal"
                          color="teal"
                          prepend-icon="mdi-cart-arrow-down"
                          @click="addOneToPurchase(row)"
                        >
                          Добавить в закупку…
                        </v-btn>
                      </div>
                    </td>
                  </tr>
                  <tr v-if="!filteredPlannedItems.length">
                    <td colspan="5" class="text-center text-medium-emphasis py-4">
                      По фильтру ничего не найдено
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <!-- Секция 2: Закупки в плане (работа не начата) -->
          <div v-if="notStartedPurchases.length">
            <div class="text-subtitle-2 font-weight-bold mb-2">
              Закупки в плане (работа не начата) ({{ filteredPurchases.length }})
            </div>
            <div class="nsp-table-wrap">
              <table class="nsp-table">
                <thead>
                  <tr>
                    <th>Название</th>
                    <th>Статья ФЭО</th>
                    <th class="text-right">Сумма</th>
                    <th class="text-right" style="width: 155px">Действие</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="p in filteredPurchases" :key="p.id">
                    <td>
                      <div class="font-weight-medium">{{ p.subject }}</div>
                      <div class="d-flex align-center flex-wrap mt-1" style="gap: 6px">
                        <span v-if="p.registry_number || p.purchase_number" class="text-caption text-medium-emphasis">
                          {{ p.registry_number || `№ ${p.purchase_number}` }}
                        </span>
                        <v-chip
                          v-if="p.status"
                          size="x-small"
                          variant="flat"
                          :color="purchaseStatusColor(p.status)"
                        >
                          {{ p.status_label || (p.status === 'planned' ? 'Запланирована' : purchaseStatusLabel(p.status)) || p.status }}
                        </v-chip>
                      </div>
                    </td>
                    <td class="text-medium-emphasis" :title="p.path">
                      {{ p.feo_category_name || p.path || '—' }}
                    </td>
                    <td class="text-right font-weight-medium">
                      {{ formatCurrency(p.amount) }}
                    </td>
                    <td class="text-right">
                      <v-btn
                        size="x-small"
                        variant="tonal"
                        color="primary"
                        prepend-icon="mdi-open-in-new"
                        @click="openPurchase(p.id)"
                      >
                        Открыть закупку
                      </v-btn>
                    </td>
                  </tr>
                  <tr v-if="!filteredPurchases.length">
                    <td colspan="4" class="text-center text-medium-emphasis py-4">
                      По фильтру ничего не найдено
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </template>
      </v-card-text>

      <v-card-actions class="px-4 pb-4">
        <v-spacer />
        <v-btn variant="text" @click="emit('update:modelValue', false)">Закрыть</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useDisplay } from 'vuetify'
import { formatCurrency } from '@/composables/subsidies/format'
import { useSubsidyDetailCtx } from '@/composables/subsidies/useSubsidyDetail'
import {
  useNotStartedPlan,
  type NotStartedPlannedItem,
} from '@/composables/subsidies/useNotStartedPlan'
import {
  useAppendToPurchaseDialog,
  type AppendPlanItemInput,
} from '@/composables/subsidies/useAppendToPurchaseDialog'
import { purchaseStatusColor, purchaseStatusLabel } from '@/constants/purchaseStatus'
import { matchesAllWords, searchWords } from '@/utils/textSearch'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()

const { mobile } = useDisplay()
const ctx = useSubsidyDetailCtx()
const notStarted = useNotStartedPlan()
const appendDlg = useAppendToPurchaseDialog()

const searchQuery = ref('')
const selectedIds = ref<Set<number>>(new Set())

const data = computed(() => notStarted.data.value)
const plannedItems = computed(() => data.value?.planned_items ?? [])
const notStartedPurchases = computed(() => data.value?.not_started_purchases ?? [])
const words = computed(() => searchWords(searchQuery.value))

const filteredPlannedItems = computed(() => {
  if (!words.value.length) return plannedItems.value
  return plannedItems.value.filter(r =>
    matchesAllWords(`${r.name} ${r.path} ${r.feo_category_name}`, words.value),
  )
})

const filteredPurchases = computed(() => {
  if (!words.value.length) return notStartedPurchases.value
  return notStartedPurchases.value.filter(p =>
    matchesAllWords(
      `${p.subject} ${p.registry_number || ''} ${p.purchase_number || ''} ${p.feo_category_name} ${p.path}`,
      words.value,
    ),
  )
})

watch(() => props.modelValue, (open) => {
  if (open) {
    searchQuery.value = ''
    selectedIds.value = new Set()
  }
})

watch(plannedItems, (list) => {
  const valid = new Set(list.map(x => x.feo_planned_item_id))
  const next = new Set<number>()
  for (const id of selectedIds.value) {
    if (valid.has(id)) next.add(id)
  }
  selectedIds.value = next
})

const selectedCount = computed(() => selectedIds.value.size)

const allFilteredSelected = computed(() =>
  filteredPlannedItems.value.length > 0
  && filteredPlannedItems.value.every(r => selectedIds.value.has(r.feo_planned_item_id)),
)

const someFilteredSelected = computed(() =>
  filteredPlannedItems.value.some(r => selectedIds.value.has(r.feo_planned_item_id)),
)

function toggleRow(id: number) {
  const s = new Set(selectedIds.value)
  if (s.has(id)) s.delete(id)
  else s.add(id)
  selectedIds.value = s
}

function toggleSelectAll() {
  const next = new Set(selectedIds.value)
  const selectAll = !allFilteredSelected.value
  for (const r of filteredPlannedItems.value) {
    if (selectAll) next.add(r.feo_planned_item_id)
    else next.delete(r.feo_planned_item_id)
  }
  selectedIds.value = next
}

function toAppendInput(row: NotStartedPlannedItem): AppendPlanItemInput {
  return {
    feo_planned_item_id: row.feo_planned_item_id,
    name: row.name,
    residual_quantity: row.residual_quantity,
    unit: row.unit,
    unit_price: row.unit_price,
  }
}

function addOneToPurchase(row: NotStartedPlannedItem) {
  appendDlg.openWithItems([toAppendInput(row)])
}

function addSelectedToPurchase() {
  const list = plannedItems.value
    .filter(r => selectedIds.value.has(r.feo_planned_item_id))
    .map(toAppendInput)
  appendDlg.openWithItems(list)
}

async function goToTree(row: NotStartedPlannedItem) {
  if (ctx.feoItemsGroupBy.value === 'category_subsidy' || ctx.feoItemsGroupBy.value === 'by_purchases') {
    ctx.feoItemsGroupBy.value = 'none'
  }
  emit('update:modelValue', false)
  await ctx.goToFeoSearchResult({
    key: `p-${row.feo_planned_item_id}`,
    kind: 'planned_item',
    id: row.feo_planned_item_id,
    name: row.name,
    path: row.path || row.feo_category_name || '',
    categoryId: row.feo_category_id,
  })
}

function openPurchase(id: number) {
  emit('update:modelValue', false)
  ctx.router.push(`/orders/${id}`)
}
</script>

<style scoped>
.nsp-table-wrap {
  overflow-x: auto;
  border: 1px solid rgba(0, 0, 0, 0.1);
  border-radius: 6px;
}
.nsp-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.nsp-table th {
  text-align: left;
  font-weight: 600;
  color: rgba(0, 0, 0, 0.65);
  background: rgba(0, 0, 0, 0.025);
  border-bottom: 1px solid rgba(0, 0, 0, 0.12);
  padding: 6px 8px;
  white-space: nowrap;
}
.nsp-table td {
  padding: 6px 8px;
  border-bottom: 1px solid rgba(0, 0, 0, 0.06);
  vertical-align: middle;
}
.nsp-table tr:last-child td {
  border-bottom: none;
}
</style>
