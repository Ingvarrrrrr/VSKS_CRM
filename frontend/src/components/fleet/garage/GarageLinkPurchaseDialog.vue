<template>
  <v-dialog
    :model-value="modelValue"
    max-width="640"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <v-card class="garage-dialog">
      <v-card-title class="d-flex align-center justify-space-between px-5 pt-4 pb-2">
        <span class="text-subtitle-1 font-weight-bold">
          Привязать закупку к автомобилю
        </span>
        <v-btn icon="mdi-close" variant="text" size="small" @click="$emit('update:modelValue', false)" />
      </v-card-title>

      <v-card-text class="px-5 pt-2 pb-4">
        <v-text-field
          v-model="searchQuery"
          density="compact"
          variant="outlined"
          clearable
          hide-details
          autofocus
          label="Поиск закупки по номеру или предмету"
          placeholder="Например: ТО, шины, РЕЕ-2026…"
          prepend-inner-icon="mdi-magnify"
          class="mb-3"
          @update:model-value="onSearchInput"
        />

        <div class="garage-link-list mb-3">
          <div v-if="searching" class="d-flex align-center justify-center py-6 ga-2 text-caption text-medium-emphasis">
            <v-progress-circular indeterminate size="18" width="2" color="#C81D4E" />
            <span>Поиск закупок…</span>
          </div>

          <div v-else-if="!purchases.length" class="py-6 text-center text-caption text-medium-emphasis">
            Закупки не найдены
          </div>

          <button
            v-for="p in purchases"
            v-else
            :key="p.id"
            type="button"
            class="garage-link-row"
            :class="{ 'garage-link-row--selected': selectedId === p.id }"
            @click="selectPurchase(p)"
          >
            <div class="garage-link-row__main">
              <div class="garage-link-row__title">
                <span>№{{ p.purchase_number || p.id }}</span>
                <span v-if="p.purchase_date" class="garage-link-row__date tabular-nums">
                  от {{ formatGarageDate(p.purchase_date) }}
                </span>
                <span v-if="p.vehicle_plate" class="garage-link-row__plate">
                  {{ p.vehicle_plate }}
                </span>
              </div>
              <div class="garage-link-row__sub">
                {{ p.subject || 'Без предмета закупки' }}
              </div>
            </div>
            <div class="garage-link-row__meta tabular-nums">
              <div class="garage-link-row__sum">{{ formatGarageRub(p.total_amount) }}</div>
              <div class="garage-link-row__cnt">{{ p.items_count }} поз.</div>
            </div>
          </button>
        </div>

        <v-divider class="mb-3" />

        <v-checkbox
          v-model="createRepair"
          density="compact"
          hide-details
          color="#C81D4E"
          label="Создать новую запись в истории ТО"
          class="mb-2"
        />

        <v-select
          v-if="!createRepair"
          v-model="selectedRepairId"
          :items="repairOptions"
          label="Привязать к существующему ТО (необязательно)"
          density="compact"
          variant="outlined"
          clearable
          hide-details
          no-data-text="Нет записей ТО"
        />

        <div v-else class="d-flex flex-column ga-2 mt-2">
          <v-row dense>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model="repairDate"
                type="date"
                label="Дата ТО / ремонта"
                density="compact"
                variant="outlined"
                hide-details
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-text-field
                v-model.number="mileageAtRepair"
                type="number"
                label="Пробег, км"
                density="compact"
                variant="outlined"
                hide-details
              />
            </v-col>
          </v-row>
          <v-text-field
            v-model="performedByName"
            label="Сервис / исполнитель"
            density="compact"
            variant="outlined"
            hide-details
          />
          <v-textarea
            v-model="repairDescription"
            label="Описание работ"
            rows="2"
            density="compact"
            variant="outlined"
            hide-details
          />
        </div>
      </v-card-text>

      <v-divider />
      <v-card-actions class="px-5 py-3">
        <v-spacer />
        <v-btn variant="text" @click="$emit('update:modelValue', false)">Отмена</v-btn>
        <v-btn
          color="#C81D4E"
          variant="flat"
          class="text-white"
          :loading="saving"
          :disabled="!selectedId"
          @click="submit"
        >
          Привязать к машине
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  formatGarageDate,
  formatGarageRub,
  type GarageLinkablePurchase,
  type GarageLinkPurchasePayload,
  type GarageRepair,
} from '@/composables/fleet/useVehicleGarage'

const props = withDefaults(defineProps<{
  modelValue: boolean
  repairs: GarageRepair[]
  defaultCreateRepair?: boolean
  searchFn: (q: string) => Promise<GarageLinkablePurchase[]>
  saving?: boolean
}>(), {
  defaultCreateRepair: false,
  saving: false,
})

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'link', payload: GarageLinkPurchasePayload): void
}>()

const searchQuery = ref('')
const searching = ref(false)
const purchases = ref<GarageLinkablePurchase[]>([])
const selectedId = ref<number | null>(null)
const createRepair = ref(false)
const selectedRepairId = ref<number | null>(null)
const repairDate = ref('')
const mileageAtRepair = ref<number | null>(null)
const performedByName = ref('')
const repairDescription = ref('')

let debounceTimer: ReturnType<typeof setTimeout> | null = null

const repairOptions = computed(() =>
  props.repairs.map(r => ({
    value: r.id,
    title: `${formatGarageDate(r.date)} · ${r.description || `ТО #${r.id}`}`,
  })),
)

async function runSearch(q: string) {
  searching.value = true
  try {
    purchases.value = await props.searchFn(q)
  } finally {
    searching.value = false
  }
}

function onSearchInput(val: string | null) {
  if (debounceTimer) clearTimeout(debounceTimer)
  debounceTimer = setTimeout(() => runSearch(val || ''), 300)
}

function selectPurchase(p: GarageLinkablePurchase) {
  selectedId.value = p.id
  if (!repairDescription.value.trim() && p.subject) {
    repairDescription.value = p.subject
  }
  if (!repairDate.value && p.purchase_date) {
    repairDate.value = p.purchase_date.slice(0, 10)
  }
}

watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    searchQuery.value = ''
    selectedId.value = null
    createRepair.value = !!props.defaultCreateRepair
    selectedRepairId.value = null
    repairDate.value = new Date().toISOString().slice(0, 10)
    mileageAtRepair.value = null
    performedByName.value = ''
    repairDescription.value = ''
    runSearch('')
  },
)

function submit() {
  if (!selectedId.value) return
  if (createRepair.value) {
    emit('link', {
      purchase_id: selectedId.value,
      create_repair: true,
      repair_date: repairDate.value || null,
      repair_description: repairDescription.value.trim() || null,
      mileage_at_repair: mileageAtRepair.value != null && !Number.isNaN(mileageAtRepair.value) ? Number(mileageAtRepair.value) : null,
      performed_by_name: performedByName.value.trim() || null,
    })
  } else {
    emit('link', {
      purchase_id: selectedId.value,
      repair_id: selectedRepairId.value,
      create_repair: false,
    })
  }
}
</script>

<style scoped>
.garage-dialog {
  background: #ffffff;
  border: 1px solid #d8dce0;
  border-top: 3px solid #c81d4e;
}
.garage-link-list {
  max-height: 240px;
  overflow-y: auto;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
}
.garage-link-row {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 12px;
  border: none;
  border-bottom: 1px solid #e2e8f0;
  background: transparent;
  text-align: left;
  cursor: pointer;
  transition: background 0.14s ease;
}
.garage-link-row:last-child {
  border-bottom: none;
}
.garage-link-row:hover {
  background: #eef2f7;
}
.garage-link-row--selected {
  background: rgba(200, 29, 78, 0.08);
  box-shadow: inset 3px 0 0 #c81d4e;
}
.garage-link-row__main {
  flex: 1;
  min-width: 0;
}
.garage-link-row__title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12.5px;
  font-weight: 700;
  color: #0f172a;
}
.garage-link-row__date {
  font-weight: 500;
  color: #64748b;
  font-size: 11.5px;
}
.garage-link-row__plate {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
  background: #e2e8f0;
  color: #334155;
}
.garage-link-row__sub {
  font-size: 11.5px;
  color: #475569;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin-top: 2px;
}
.garage-link-row__meta {
  text-align: right;
  flex-shrink: 0;
}
.garage-link-row__sum {
  font-size: 12px;
  font-weight: 700;
  color: #0f172a;
}
.garage-link-row__cnt {
  font-size: 11px;
  color: #64748b;
}
.tabular-nums {
  font-variant-numeric: tabular-nums;
}
</style>
