<template>
  <v-dialog v-model="open" max-width="920" scrollable persistent>
    <v-card>
      <v-card-title class="d-flex align-center justify-space-between pa-4 border-b">
        <div class="d-flex align-center ga-2">
          <v-icon icon="mdi-chart-timeline-variant" color="primary" />
          <span class="text-h6 font-weight-bold">Новый прогноз расходов</span>
        </div>
        <v-btn icon="mdi-close" variant="text" size="small" :disabled="submitting" @click="open = false" />
      </v-card-title>

      <v-card-text class="pa-4">
        <v-row dense>
          <v-col cols="12" md="8">
            <v-text-field
              v-model="name"
              label="Название прогноза"
              placeholder="Например: Прогноз расходов ВСКС на 2027 год"
              variant="outlined"
              density="compact"
              hide-details="auto"
            />
          </v-col>
          <v-col cols="12" md="4">
            <v-select
              v-model="targetYear"
              :items="yearChoices"
              label="Целевой год прогноза"
              variant="outlined"
              density="compact"
              hide-details="auto"
              @update:model-value="onYearChanged"
            />
          </v-col>
        </v-row>

        <div class="text-subtitle-2 font-weight-bold mt-4 mb-2">1. Источник планового ФЭО</div>
        <v-row dense>
          <v-col v-for="opt in sourceOptions" :key="opt.value" cols="12" md="4">
            <v-card
              variant="outlined"
              class="source-card pa-3 cursor-pointer h-100"
              :class="{ 'source-card--active': sourceType === opt.value }"
              @click="selectSourceType(opt.value)"
            >
              <div class="d-flex align-center ga-2 mb-1">
                <v-icon :icon="opt.icon" :color="sourceType === opt.value ? 'primary' : 'grey'" size="20" />
                <span class="text-body-2 font-weight-bold">{{ opt.title }}</span>
              </div>
              <div class="text-caption text-medium-emphasis">{{ opt.subtitle }}</div>
            </v-card>
          </v-col>
        </v-row>

        <!-- Excel upload (ФАДМ / CRM) -->
        <div v-if="sourceType !== 'subsidy'" class="mt-3">
          <div class="d-flex align-center ga-2 flex-wrap">
            <v-file-input
              v-model="selectedFiles"
              accept=".xlsx,.xls"
              :label="sourceType === 'fadm_excel' ? 'Файл Excel ФАДМ (.xlsx)' : 'Файл Excel по форме CRM (.xlsx)'"
              variant="outlined"
              density="compact"
              prepend-icon="mdi-file-excel"
              hide-details
              class="flex-grow-1"
              @update:model-value="onFilePicked"
            />
            <v-btn
              variant="tonal"
              color="primary"
              prepend-icon="mdi-eye-outline"
              :loading="previewLoading"
              :disabled="!activeFile"
              @click="runPreview"
            >
              Предпросмотр
            </v-btn>
          </div>

          <v-alert v-if="previewError" type="error" variant="tonal" density="compact" class="mt-2">
            {{ previewError }}
          </v-alert>

          <v-card v-if="preview" variant="tonal" color="primary" class="mt-3 pa-3">
            <div class="d-flex align-center justify-space-between flex-wrap ga-2">
              <div class="d-flex align-center ga-3 flex-wrap text-body-2">
                <span><strong>Позиций:</strong> {{ preview.items_count }}</span>
                <span><strong>Сумма ({{ preview.target_year }}):</strong> {{ formatRub(preview.total_amount) }}</span>
                <span v-if="preview.unit_multiplier && preview.unit_multiplier !== 1">
                  <strong>Множитель:</strong> ×{{ preview.unit_multiplier }}
                </span>
              </div>
              <div v-if="preview.detected_years?.length" class="d-flex align-center ga-1 flex-wrap">
                <span class="text-caption mr-1">Годы в файле:</span>
                <v-chip
                  v-for="y in preview.detected_years"
                  :key="y"
                  size="x-small"
                  :color="y === targetYear ? 'primary' : undefined"
                  :variant="y === targetYear ? 'flat' : 'outlined'"
                  @click="pickDetectedYear(y)"
                >
                  {{ y }}
                </v-chip>
              </div>
            </div>
            <div v-if="preview.sheets_used?.length" class="text-caption mt-1">
              Листы: {{ preview.sheets_used.join(', ') }}
            </div>
          </v-card>

          <div v-if="preview?.preview_items?.length" class="preview-table-wrap mt-2">
            <table class="preview-table">
              <thead>
                <tr>
                  <th>Код</th>
                  <th>Наименование</th>
                  <th class="text-right">Сумма на год</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(it, idx) in preview.preview_items.slice(0, 40)" :key="idx">
                  <td class="text-caption text-medium-emphasis">{{ it.code || '—' }}</td>
                  <td :style="{ paddingLeft: `${Math.min(Number(it.level || 0), 4) * 12 + 8}px` }">
                    <span :class="it.is_group ? 'font-weight-bold' : ''">{{ it.name }}</span>
                  </td>
                  <td class="text-right font-weight-medium">{{ formatRub(it.annual_plan ?? it.amount ?? 0) }}</td>
                </tr>
              </tbody>
            </table>
            <div v-if="preview.preview_items.length > 40" class="text-caption text-medium-emphasis pa-2">
              Показаны первые 40 из {{ preview.preview_items.length }} позиций
            </div>
          </div>
        </div>

        <!-- Existing subsidy -->
        <div v-else class="mt-3">
          <v-autocomplete
            v-model="targetSubsidyId"
            :items="subsidyItems"
            item-title="label"
            item-value="id"
            label="Выберите субсидию в CRM для прогноза"
            variant="outlined"
            density="compact"
            hide-details="auto"
            clearable
            :loading="subsidiesLoading"
            @update:model-value="onTargetSubsidyChanged"
          />
        </div>

        <v-divider class="my-4" />

        <div class="text-subtitle-2 font-weight-bold mb-2">
          2. Историческая база (прошлые субсидии для расчёта сезонности и лагов оплаты)
        </div>
        <v-autocomplete
          v-model="sourceSubsidyIds"
          :items="subsidyItems"
          item-title="label"
          item-value="id"
          label="Прошлые субсидии (одна или несколько)"
          variant="outlined"
          density="compact"
          multiple
          chips
          closable-chips
          hide-details="auto"
          :loading="subsidiesLoading"
        />

        <!-- Optional year weights -->
        <div v-if="selectedSourceYears.length > 0" class="mt-3">
          <div class="text-caption text-medium-emphasis mb-1">
            Веса лет статистики (необязательно, по умолчанию 1.0):
          </div>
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
      </v-card-text>

      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="text" :disabled="submitting" @click="open = false">Отмена</v-btn>
        <v-btn
          color="primary"
          variant="flat"
          prepend-icon="mdi-calculator-variant"
          :loading="submitting"
          :disabled="!canSubmit"
          @click="submit"
        >
          Построить прогноз
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  createForecast,
  listSubsidiesForForecast,
  previewUploadForecast,
  type ForecastDetail,
  type ForecastPreviewUploadResponse,
  type ForecastSourceType,
  type SubsidyOption,
} from '@/api/forecasts'
import { formatRub } from '@/composables/forecasts/format'
import { useToast } from '@/composables/useToast'

const props = defineProps<{
  modelValue: boolean
  initialSubsidyId?: number | null
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'created', forecast: ForecastDetail): void
}>()

const open = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit('update:modelValue', v),
})

const toast = useToast()

const sourceOptions: Array<{ value: ForecastSourceType; title: string; subtitle: string; icon: string }> = [
  {
    value: 'fadm_excel',
    title: 'Excel ФАДМ',
    subtitle: 'Сводный лист + Приложения 2..N',
    icon: 'mdi-file-excel-box',
  },
  {
    value: 'crm_excel',
    title: 'Excel по форме CRM',
    subtitle: 'Шаблон выгрузки/импорта ФЭО',
    icon: 'mdi-microsoft-excel',
  },
  {
    value: 'subsidy',
    title: 'Субсидия в CRM',
    subtitle: 'Уже заведённая субсидия и её ФЭО',
    icon: 'mdi-cash-multiple',
  },
]

const currentYear = new Date().getFullYear()
const yearChoices = computed(() => {
  const base = [currentYear - 1, currentYear, currentYear + 1, currentYear + 2, currentYear + 3]
  for (const y of preview.value?.detected_years || []) {
    if (!base.includes(y)) base.push(y)
  }
  return base.sort((a, b) => a - b)
})

const name = ref('')
const targetYear = ref<number>(Math.max(2027, currentYear + 1))
const sourceType = ref<ForecastSourceType>('fadm_excel')
const targetSubsidyId = ref<number | null>(null)
const sourceSubsidyIds = ref<number[]>([])
const yearWeights = ref<Record<string, number>>({})
const excludePayroll = ref(true)

const selectedFiles = ref<File[] | File | null>(null)
const activeFile = computed<File | null>(() => {
  if (!selectedFiles.value) return null
  return Array.isArray(selectedFiles.value) ? (selectedFiles.value[0] || null) : selectedFiles.value
})

const preview = ref<ForecastPreviewUploadResponse | null>(null)
const previewLoading = ref(false)
const previewError = ref('')
const submitting = ref(false)

const subsidies = ref<SubsidyOption[]>([])
const subsidiesLoading = ref(false)

const subsidyItems = computed(() =>
  subsidies.value.map(s => ({
    ...s,
    label: `${s.name} (${s.year} г.)`,
  })),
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

async function loadSubsidies() {
  if (subsidies.value.length > 0) return
  subsidiesLoading.value = true
  try {
    subsidies.value = await listSubsidiesForForecast()
  } catch (e: any) {
    toast.error(e?.message || 'Не удалось загрузить список субсидий')
  } finally {
    subsidiesLoading.value = false
  }
}

watch(
  () => props.modelValue,
  async (val) => {
    if (!val) return
    await loadSubsidies()
    previewError.value = ''
    if (props.initialSubsidyId) {
      sourceType.value = 'subsidy'
      targetSubsidyId.value = props.initialSubsidyId
      onTargetSubsidyChanged(props.initialSubsidyId)
    }
    if (sourceSubsidyIds.value.length === 0 && subsidies.value.length > 0) {
      const past = subsidies.value.filter(s => s.year <= currentYear && s.feo_filled !== false)
      if (past.length > 0) {
        sourceSubsidyIds.value = past.slice(0, 3).map(s => s.id)
      }
    }
  },
  { immediate: true },
)

function selectSourceType(next: ForecastSourceType) {
  sourceType.value = next
  preview.value = null
  previewError.value = ''
}

function onTargetSubsidyChanged(id: number | null) {
  if (!id) return
  const sub = subsidies.value.find(s => s.id === id)
  if (sub) {
    if (!name.value.trim()) name.value = `Прогноз: ${sub.name}`
    if (sub.year) targetYear.value = sub.year
  }
}

async function onFilePicked() {
  preview.value = null
  previewError.value = ''
  const f = activeFile.value
  if (f) {
    if (!name.value.trim()) {
      name.value = f.name.replace(/\.(xlsx|xls)$/i, '')
    }
    await runPreview()
  }
}

async function runPreview() {
  const f = activeFile.value
  if (!f || sourceType.value === 'subsidy') return
  previewLoading.value = true
  previewError.value = ''
  try {
    const res = await previewUploadForecast(f, sourceType.value, targetYear.value)
    preview.value = res
    if (res.target_year) targetYear.value = res.target_year
  } catch (e: any) {
    previewError.value = e?.detail || e?.message || 'Ошибка разбора файла Excel'
    preview.value = null
  } finally {
    previewLoading.value = false
  }
}

async function pickDetectedYear(y: number) {
  if (y === targetYear.value) return
  targetYear.value = y
  await runPreview()
}

async function onYearChanged() {
  if (sourceType.value !== 'subsidy' && activeFile.value) {
    await runPreview()
  }
}

const canSubmit = computed(() => {
  if (!name.value.trim()) return false
  if (sourceType.value === 'subsidy') return !!targetSubsidyId.value
  return !!preview.value && (preview.value.preview_items?.length ?? 0) > 0
})

async function submit() {
  if (!canSubmit.value) return
  submitting.value = true
  try {
    const weightsPayload: Record<string, number> = {}
    for (const [k, v] of Object.entries(yearWeights.value)) {
      if (v != null && !Number.isNaN(Number(v))) weightsPayload[k] = Number(v)
    }
    const created = await createForecast({
      name: name.value.trim(),
      target_year: targetYear.value,
      source_type: sourceType.value,
      target_subsidy_id: sourceType.value === 'subsidy' ? targetSubsidyId.value : null,
      source_subsidy_ids: sourceSubsidyIds.value,
      year_weights: Object.keys(weightsPayload).length > 0 ? weightsPayload : null,
      exclude_payroll: excludePayroll.value,
      items: sourceType.value === 'subsidy' ? undefined : preview.value?.preview_items,
    })
    toast.success(`Прогноз «${created.name}» построен`)
    open.value = false
    emit('created', created)
  } catch (e: any) {
    toast.error(e?.detail || e?.message || 'Не удалось построить прогноз')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.source-card {
  border-radius: 10px;
  transition: border-color 0.15s, background-color 0.15s;
}
.source-card--active {
  border-color: rgb(var(--v-theme-primary)) !important;
  background: rgba(var(--v-theme-primary), 0.06);
}
.preview-table-wrap {
  max-height: 220px;
  overflow: auto;
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  border-radius: 8px;
}
.preview-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.preview-table th,
.preview-table td {
  padding: 6px 8px;
  border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.08);
}
.preview-table thead th {
  position: sticky;
  top: 0;
  background: rgb(var(--v-theme-surface));
  text-align: left;
  font-weight: 600;
}
</style>
