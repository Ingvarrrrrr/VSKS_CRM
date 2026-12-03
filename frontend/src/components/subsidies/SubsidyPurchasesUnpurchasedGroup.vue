<template>
  <div v-if="items.length > 0" class="spp-unpurchased mb-4">
    <div class="spp-unpurchased__hdr" @click="emit('update:expanded', !expanded)">
      <v-btn
        :icon="expanded ? 'mdi-chevron-down' : 'mdi-chevron-right'"
        size="x-small"
        variant="text"
        color="orange-darken-2"
        @click.stop="emit('update:expanded', !expanded)"
      />
      <v-tooltip location="top" :disabled="selectableItems.length > 0">
        <template #activator="{ props: selectAllTip }">
          <span v-bind="selectAllTip" style="display:inline-flex" @click.stop>
            <v-checkbox-btn
              v-if="filteredItems.length"
              density="compact"
              color="teal"
              :model-value="allSelected"
              :indeterminate="!allSelected && someSelected"
              :disabled="selectableItems.length === 0"
              title="Выбрать все доступные для закупки позиции"
              @click.stop
              @update:model-value="toggleSelectAll"
            />
          </span>
        </template>
        <span>{{ APPEND_BLOCKED_TOOLTIP }}</span>
      </v-tooltip>
      <v-icon icon="mdi-clock-alert-outline" size="18" color="orange-darken-2" />
      <span class="font-weight-bold text-body-2" style="color: #9a3412">
        Вне закупок (остаток плана)
      </span>
      <v-chip size="x-small" color="orange-darken-2" variant="tonal">
        {{ filteredItems.length }} поз. · {{ formatCurrency(filteredSum) }}
      </v-chip>
      <v-spacer />
      <v-btn
        size="x-small"
        color="teal"
        variant="flat"
        prepend-icon="mdi-cart-arrow-down"
        :disabled="selectedIds.size === 0"
        @click.stop="openAppendSelected"
      >
        Перенести выбранные в закупку…<template v-if="selectedIds.size > 0"> ({{ selectedIds.size }})</template>
      </v-btn>
    </div>

    <div v-if="expanded" class="spp-unpurchased__body">
      <div v-if="!filteredItems.length" class="text-caption text-medium-emphasis pa-3">
        По фильтру ничего не найдено
      </div>
      <table v-else class="spp-table">
        <tbody>
          <template v-for="grp in groups" :key="grp.category">
            <tr class="spp-cat-row">
              <td colspan="5">
                <v-icon icon="mdi-folder-outline" size="14" color="orange-darken-2" class="mr-1" />
                <span class="font-weight-medium">{{ grp.category }}</span>
                <span class="text-caption text-medium-emphasis ml-2">
                  · {{ grp.items.length }} поз. · {{ formatCurrency(grp.sum) }}
                </span>
              </td>
            </tr>
            <tr v-for="it in grp.items" :key="`ns-${it.feo_planned_item_id}`" class="spp-item-row">
              <td style="width: 36px">
                <v-tooltip location="top" :disabled="canAppendNotStartedItem(it)">
                  <template #activator="{ props: cbTip }">
                    <span v-bind="cbTip" style="display:inline-flex">
                      <v-checkbox-btn
                        density="compact"
                        color="teal"
                        :model-value="canAppendNotStartedItem(it) && selectedIds.has(it.feo_planned_item_id)"
                        :disabled="!canAppendNotStartedItem(it)"
                        @update:model-value="toggleItemSelected(it.feo_planned_item_id)"
                      />
                    </span>
                  </template>
                  <span>{{ APPEND_BLOCKED_TOOLTIP }}</span>
                </v-tooltip>
              </td>
              <td>
                <div class="font-weight-medium">{{ it.name }}</div>
                <div v-if="it.unit_price != null" class="text-caption text-medium-emphasis">
                  {{ formatCurrency(it.unit_price) }}{{ it.unit ? ` / ${it.unit}` : '' }}
                </div>
              </td>
              <td class="text-right text-medium-emphasis" style="width: 110px">
                <template v-if="it.residual_quantity != null && Number(it.residual_quantity) > 0">{{ it.residual_quantity }} {{ it.unit || 'шт' }}</template>
                <template v-else-if="Number(it.residual_amount) > 0">по сумме</template>
                <template v-else>—</template>
              </td>
              <td class="text-right font-weight-medium" style="width: 120px">
                {{ formatCurrency(it.residual_amount) }}
              </td>
              <td class="text-right" style="width: 140px">
                <v-tooltip location="top" :disabled="canAppendNotStartedItem(it)">
                  <template #activator="{ props: btnTip }">
                    <span v-bind="btnTip" style="display:inline-flex">
                      <v-btn
                        size="x-small"
                        variant="tonal"
                        color="teal"
                        prepend-icon="mdi-cart-arrow-down"
                        :disabled="!canAppendNotStartedItem(it)"
                        :title="canAppendNotStartedItem(it) ? (selectedIds.size > 1 && selectedIds.has(it.feo_planned_item_id) ? `Перенести выбранные (${selectedIds.size} поз.) в закупку` : 'Перенести позицию в закупку') : undefined"
                        @click="openAppendOne(it)"
                      >
                        В закупку…
                      </v-btn>
                    </span>
                  </template>
                  <span>{{ APPEND_BLOCKED_TOOLTIP }}</span>
                </v-tooltip>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { formatCurrency } from '@/composables/subsidies/format'
import type { NotStartedPlannedItem } from '@/composables/subsidies/useNotStartedPlan'
import {
  APPEND_BLOCKED_TOOLTIP,
  canAppendNotStartedItem,
  useAppendToPurchaseDialog,
  type AppendPlanItemInput,
} from '@/composables/subsidies/useAppendToPurchaseDialog'

const props = defineProps<{
  items: NotStartedPlannedItem[]
  filteredItems: NotStartedPlannedItem[]
  expanded: boolean
}>()

const emit = defineEmits<{ (e: 'update:expanded', v: boolean): void }>()

const appendDlg = useAppendToPurchaseDialog()
const selectedIds = ref<Set<number>>(new Set())

watch(() => props.items, (list) => {
  const valid = new Set(list.filter(canAppendNotStartedItem).map(x => x.feo_planned_item_id))
  const next = new Set<number>()
  for (const id of selectedIds.value) if (valid.has(id)) next.add(id)
  selectedIds.value = next
})

const filteredSum = computed(() =>
  props.filteredItems.reduce((s, it) => s + Number(it.residual_amount || 0), 0),
)

const groups = computed(() => {
  const byCat = new Map<string, { category: string; sum: number; items: NotStartedPlannedItem[] }>()
  for (const it of props.filteredItems) {
    const cat = it.feo_category_name || it.path || 'Без категории ФЭО'
    const entry = byCat.get(cat) ?? { category: cat, sum: 0, items: [] }
    entry.items.push(it)
    entry.sum += Number(it.residual_amount || 0)
    byCat.set(cat, entry)
  }
  return [...byCat.values()].sort((a, b) => a.category.localeCompare(b.category, 'ru'))
})

const selectableItems = computed(() =>
  props.filteredItems.filter(canAppendNotStartedItem),
)

const allSelected = computed(() =>
  selectableItems.value.length > 0
  && selectableItems.value.every(it => selectedIds.value.has(it.feo_planned_item_id)),
)
const someSelected = computed(() =>
  selectableItems.value.some(it => selectedIds.value.has(it.feo_planned_item_id)),
)

function toggleItemSelected(id: number) {
  const next = new Set(selectedIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedIds.value = next
}

function toggleSelectAll() {
  const next = new Set(selectedIds.value)
  const selectAll = !allSelected.value
  for (const it of selectableItems.value) {
    if (selectAll) next.add(it.feo_planned_item_id)
    else next.delete(it.feo_planned_item_id)
  }
  selectedIds.value = next
}

function toAppendInput(it: NotStartedPlannedItem): AppendPlanItemInput {
  return {
    feo_planned_item_id: it.feo_planned_item_id,
    name: it.name,
    residual_quantity: Number(it.residual_quantity),
    residual_amount: Number(it.residual_amount) > 0 ? Number(it.residual_amount) : null,
    unit: it.unit,
    unit_price: Number(it.unit_price),
  }
}

function openAppendOne(it: NotStartedPlannedItem) {
  if (!canAppendNotStartedItem(it)) return
  if (selectedIds.value.size > 1 && selectedIds.value.has(it.feo_planned_item_id)) {
    openAppendSelected()
    return
  }
  appendDlg.openWithItems([toAppendInput(it)])
}

function openAppendSelected() {
  const list = props.items
    .filter(it => selectedIds.value.has(it.feo_planned_item_id) && canAppendNotStartedItem(it))
    .map(toAppendInput)
  appendDlg.openWithItems(list)
}
</script>

<style scoped>
.spp-unpurchased {
  border: 1px solid #fdba74;
  border-radius: 8px;
  overflow: hidden;
  background: #fff;
}
.spp-unpurchased__hdr {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 8px 12px;
  background: #fff7ed;
  border-bottom: 1px solid #fed7aa;
  cursor: pointer;
}
.spp-unpurchased__body {
  overflow-x: auto;
}
.spp-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.spp-cat-row td {
  padding: 5px 12px;
  background: rgba(249, 115, 22, 0.08);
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
