<template>
  <v-dialog v-model="open" max-width="640" scrollable>
    <v-card>
      <v-card-title class="d-flex align-center justify-space-between pa-4 border-b">
        <div class="d-flex align-center ga-2">
          <v-icon icon="mdi-refresh" color="primary" />
          <span class="text-h6 font-weight-bold">Пересчитать прогноз</span>
        </div>
        <v-btn icon="mdi-close" variant="text" size="small" :disabled="loading" @click="open = false" />
      </v-card-title>

      <v-card-text class="pa-4">
        <v-autocomplete
          v-model="sourceSubsidyIds"
          :items="subsidyItems"
          item-title="label"
          item-value="id"
          label="Субсидии-источники статистики"
          variant="outlined"
          density="compact"
          multiple
          chips
          closable-chips
          hide-details="auto"
          :loading="subsidiesLoading"
        />

        <div v-if="selectedSourceYears.length > 0" class="mt-3">
          <div class="text-caption text-medium-emphasis mb-1">Веса лет статистики:</div>
          <div class="d-flex align-center flex-wrap ga-2">
            <v-text-field
              v-for="y in selectedSourceYears"
              :key="y"
              v-model.number="yearWeights[String(y)]"
              :label="`${y} год`"
              type="number"
              step="0.1"
              min="0"
              variant="outlined"
              density="compact"
              hide-details
              style="max-width: 120px"
            />
          </div>
        </div>

        <v-checkbox
          v-model="excludePayroll"
          label="Исключить ФОТ и командировочные"
          density="compact"
          hide-details
          color="primary"
          class="mt-3"
        />
        <v-checkbox
          v-model="useSemantic"
          label="Использовать семантический поиск категорий (для нечётких названий)"
          density="compact"
          hide-details
          color="primary"
          class="mt-1"
        />
      </v-card-text>

      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="text" :disabled="loading" @click="open = false">Отмена</v-btn>
        <v-btn color="primary" variant="flat" :loading="loading" @click="submit">
          Пересчитать
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  listSubsidiesForForecast,
  recalculateForecast,
  type ForecastDetail,
  type SubsidyOption,
} from '@/api/forecasts'
import { useToast } from '@/composables/useToast'

const props = defineProps<{
  modelValue: boolean
  forecast: ForecastDetail | null
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'recalculated', forecast: ForecastDetail): void
}>()

const open = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit('update:modelValue', v),
})

const toast = useToast()
const subsidies = ref<SubsidyOption[]>([])
const subsidiesLoading = ref(false)
const loading = ref(false)

const sourceSubsidyIds = ref<number[]>([])
const yearWeights = ref<Record<string, number>>({})
const excludePayroll = ref(true)
const useSemantic = ref(true)

const subsidyItems = computed(() =>
  subsidies.value.map(s => ({ ...s, label: `${s.name} (${s.year} г.)` })),
)

const selectedSourceYears = computed(() => {
  const years = new Set<number>()
  for (const id of sourceSubsidyIds.value) {
    const found = subsidies.value.find(s => s.id === id)
    if (found?.year) years.add(found.year)
  }
  return [...years].sort((a, b) => a - b)
})

watch(selectedSourceYears, (years) => {
  const next: Record<string, number> = {}
  for (const y of years) {
    const key = String(y)
    next[key] = yearWeights.value[key] ?? 1
  }
  yearWeights.value = next
})

watch(
  () => props.modelValue,
  async (val) => {
    if (!val || !props.forecast) return
    sourceSubsidyIds.value = [...(props.forecast.source_subsidy_ids || [])]
    yearWeights.value = { ...(props.forecast.year_weights || {}) }
    excludePayroll.value = props.forecast.exclude_payroll ?? true
    if (subsidies.value.length === 0) {
      subsidiesLoading.value = true
      try {
        subsidies.value = await listSubsidiesForForecast()
      } catch {
        // toast already shown by apiFetch
      } finally {
        subsidiesLoading.value = false
      }
    }
  },
)

async function submit() {
  if (!props.forecast) return
  loading.value = true
  try {
    const updated = await recalculateForecast(props.forecast.id, {
      source_subsidy_ids: sourceSubsidyIds.value,
      year_weights: Object.keys(yearWeights.value).length > 0 ? yearWeights.value : null,
      exclude_payroll: excludePayroll.value,
      use_semantic: useSemantic.value,
    })
    toast.success('Прогноз пересчитан')
    open.value = false
    emit('recalculated', updated)
  } catch (e: any) {
    toast.error(e?.detail || e?.message || 'Ошибка пересчёта прогноза')
  } finally {
    loading.value = false
  }
}
</script>
