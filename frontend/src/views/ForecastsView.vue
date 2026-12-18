<template>
  <div class="forecasts-page">
    <!-- Header -->
    <div class="d-flex align-center justify-space-between flex-wrap ga-3 mb-4">
      <div class="d-flex align-center ga-3">
        <v-icon icon="mdi-chart-timeline-variant" size="32" color="primary" />
        <div>
          <div class="text-h5 font-weight-bold" style="line-height: 1.2">Прогноз расходов</div>
          <div class="text-caption text-medium-emphasis">
            Помесячный прогноз контрактации и кассового исполнения по статьям ФЭО и исторической статистике
          </div>
        </div>
      </div>

      <div class="d-flex align-center flex-wrap ga-2">
        <v-btn v-if="activeForecast" variant="outlined" prepend-icon="mdi-microsoft-excel" :loading="exporting" @click="handleExport">
          Скачать Excel
        </v-btn>
        <v-btn v-if="activeForecast" variant="tonal" color="primary" prepend-icon="mdi-refresh" @click="recalcDialogOpen = true">
          Сделать прогноз
        </v-btn>
        <v-btn color="primary" variant="flat" prepend-icon="mdi-plus" @click="openCreateDialog(null)">
          Новый прогноз
        </v-btn>
      </div>
    </div>

    <!-- Saved scenarios strip -->
    <div v-if="loadingList" class="d-flex justify-center py-8">
      <v-progress-circular indeterminate color="primary" size="40" />
    </div>

    <template v-else>
      <div v-if="scenarios.length > 0" class="scenarios-strip mb-4">
        <v-card
          v-for="s in scenarios"
          :key="s.id"
          variant="outlined"
          class="scenario-card cursor-pointer"
          :class="{ 'scenario-card--active': activeId === s.id }"
          @click="selectForecast(s.id)"
        >
          <div class="pa-3">
            <div class="d-flex align-start justify-space-between ga-2">
              <div class="text-body-2 font-weight-bold text-truncate" :title="s.name">
                {{ s.name }}
              </div>
              <v-btn
                icon="mdi-delete-outline"
                size="x-small"
                variant="text"
                color="error"
                density="compact"
                title="Удалить прогноз"
                @click.stop="askDelete(s)"
              />
            </div>
            <div class="d-flex align-center ga-1 mt-1 flex-wrap">
              <v-chip size="x-small" color="primary" variant="tonal">{{ s.target_year }} г.</v-chip>
              <v-chip size="x-small" variant="outlined">{{ SOURCE_TYPE_LABELS[s.source_type] || s.source_type }}</v-chip>
              <span class="text-caption text-medium-emphasis">{{ s.items_count }} поз.</span>
            </div>
            <div class="d-flex align-center justify-space-between mt-2 text-caption">
              <span class="text-medium-emphasis">План:</span>
              <span class="font-weight-bold">{{ formatRub(s.total_annual_plan) }}</span>
            </div>
            <div class="d-flex align-center justify-space-between text-caption">
              <span class="text-medium-emphasis">Оплата:</span>
              <span class="font-weight-medium text-success">{{ formatRub(s.total_payment) }}</span>
            </div>
          </div>
        </v-card>
      </div>

      <!-- Empty state -->
      <v-card v-if="scenarios.length === 0" variant="outlined" class="pa-10 text-center">
        <v-icon icon="mdi-chart-timeline-variant" size="64" color="grey-lighten-1" />
        <div class="text-h6 mt-3">Пока нет сохранённых прогнозов</div>
        <div class="text-body-2 text-medium-emphasis mt-1 mb-4">
          Загрузите Excel ФАДМ/CRM или выберите существующую субсидию, чтобы рассчитать помесячный график контрактации и оплат.
        </div>
        <v-btn color="primary" variant="flat" prepend-icon="mdi-plus" @click="openCreateDialog(null)">
          Новый прогноз
        </v-btn>
      </v-card>

      <!-- Active forecast workspace -->
      <template v-else>
        <div v-if="loadingDetail" class="d-flex justify-center py-12">
          <v-progress-circular indeterminate color="primary" size="48" />
        </div>

        <template v-else-if="activeForecast">
          <!-- Warnings -->
          <v-alert
            v-if="activeForecast.warnings?.length"
            type="warning"
            variant="tonal"
            density="compact"
            class="mb-4"
            icon="mdi-alert-outline"
          >
            <div v-for="(w, idx) in activeForecast.warnings" :key="idx" class="text-body-2">
              {{ w }}
            </div>
          </v-alert>

          <!-- KPI + Chart row -->
          <v-row dense class="mb-4">
            <v-col cols="12" lg="7">
              <v-row dense class="h-100">
                <v-col cols="12" sm="6">
                  <v-card variant="outlined" class="kpi-box pa-3 h-100">
                    <div class="text-caption text-medium-emphasis text-uppercase">Годовой план</div>
                    <div class="text-h5 font-weight-bold mt-1">
                      {{ formatRub(activeForecast.total_annual_plan) }}
                    </div>
                    <div class="text-caption text-medium-emphasis mt-1">
                      {{ activeForecast.target_year }} год · {{ activeForecast.items_count }} позиций
                      <v-chip v-if="activeForecast.exclude_payroll" size="x-small" variant="tonal" class="ml-1">
                        без ФОТ
                      </v-chip>
                    </div>
                  </v-card>
                </v-col>

                <v-col cols="12" sm="6">
                  <v-card variant="outlined" class="kpi-box pa-3 h-100">
                    <div class="text-caption text-medium-emphasis text-uppercase">Контрактация</div>
                    <div class="text-h5 font-weight-bold text-primary mt-1">
                      {{ formatRub(activeForecast.summary?.contracting_total ?? activeForecast.total_contracting) }}
                    </div>
                    <div class="text-caption text-medium-emphasis mt-1">
                      {{ formatPercent(activeForecast.summary?.contracting_total ?? activeForecast.total_contracting, activeForecast.total_annual_plan) }} от годового плана
                    </div>
                  </v-card>
                </v-col>

                <v-col cols="12" sm="6">
                  <v-card variant="outlined" class="kpi-box pa-3 h-100">
                    <div class="text-caption text-medium-emphasis text-uppercase">Оплата</div>
                    <div class="text-h5 font-weight-bold text-success mt-1">
                      {{ formatRub(activeForecast.summary?.payment_total ?? activeForecast.total_payment) }}
                    </div>
                    <div class="text-caption text-medium-emphasis mt-1">
                      {{ formatPercent(activeForecast.summary?.payment_total ?? activeForecast.total_payment, activeForecast.total_annual_plan) }} от годового плана
                    </div>
                  </v-card>
                </v-col>

                <v-col cols="12" sm="6">
                  <v-card variant="outlined" class="kpi-box pa-3 h-100">
                    <div class="text-caption text-medium-emphasis text-uppercase">Товары / Услуги</div>
                    <div class="d-flex flex-column ga-1 mt-1">
                      <div class="d-flex align-center justify-space-between text-body-2">
                        <span class="d-flex align-center ga-1">
                          <span class="dot dot--goods" /> Товары (оплата):
                        </span>
                        <span class="font-weight-bold">{{ formatRub(goodsStats.payment_total) }}</span>
                      </div>
                      <div class="d-flex align-center justify-space-between text-body-2">
                        <span class="d-flex align-center ga-1">
                          <span class="dot dot--services" /> Услуги (оплата):
                        </span>
                        <span class="font-weight-bold">{{ formatRub(servicesStats.payment_total) }}</span>
                      </div>
                      <div class="text-caption text-medium-emphasis">
                        План: {{ formatRub(goodsStats.annual_plan) }} / {{ formatRub(servicesStats.annual_plan) }}
                      </div>
                    </div>
                  </v-card>
                </v-col>
              </v-row>
            </v-col>

            <v-col cols="12" lg="5">
              <ForecastQuarterChart
                :summary="activeForecast.summary"
                :base-comparison="activeForecast.base_comparison"
                :hovered-quarter="hoveredQuarter"
                :hovered-metric="hoveredMetric"
                @hover-quarter="hoveredQuarter = $event"
                @hover-metric="hoveredMetric = $event"
              />
            </v-col>
          </v-row>

          <!-- Key switcher -->
          <div class="d-flex align-center justify-space-between flex-wrap ga-2 mb-3">
            <v-btn-toggle v-model="viewMode" mandatory density="comfortable" variant="outlined" color="primary">
              <v-btn value="summary" prepend-icon="mdi-table-eye">Сводная</v-btn>
              <v-btn value="feo" prepend-icon="mdi-file-tree">Статьи ФЭО</v-btn>
              <v-btn value="period" prepend-icon="mdi-calendar-clock">Кварталы → Месяцы → Статьи</v-btn>
            </v-btn-toggle>

            <div class="text-caption text-medium-emphasis">
              Клик по сумме месяца в режиме «Статьи ФЭО» позволяет скорректировать её вручную
            </div>
          </div>

          <template v-if="viewMode === 'summary'">
            <ForecastSummaryPeriodTable
              :by-period="activeForecast.by_period || []"
              :base-comparison="activeForecast.base_comparison"
              :hovered-quarter="hoveredQuarter"
              :hovered-metric="hoveredMetric"
              @hover-quarter="hoveredQuarter = $event"
              @hover-metric="hoveredMetric = $event"
            />
            <ForecastBaseTypeTable
              v-if="activeForecast.base_comparison?.by_type_cumulative?.length"
              :rows="activeForecast.base_comparison.by_type_cumulative"
              :years="activeForecast.base_comparison.years || []"
              :hovered-quarter="hoveredQuarter"
              :hovered-metric="hoveredMetric"
              class="mt-4"
              @hover-quarter="hoveredQuarter = $event"
              @hover-metric="hoveredMetric = $event"
            />
          </template>

          <ForecastByFeoTable
            v-else-if="viewMode === 'feo'"
            :items="activeForecast.items || []"
            :summary="activeForecast.summary"
            :total-annual-plan="activeForecast.total_annual_plan"
            :saving-item-id="savingItemId"
            :base-comparison="activeForecast.base_comparison"
            @patch-item="handlePatchItem"
          />

          <ForecastByPeriodTable
            v-else
            :by-period="activeForecast.by_period || []"
          />
        </template>
      </template>
    </template>

    <!-- Dialogs -->
    <ForecastCreateDialog
      v-model="createDialogOpen"
      :initial-subsidy-id="initialSubsidyId"
      @created="onForecastCreated"
    />

    <ForecastRecalcDialog
      v-model="recalcDialogOpen"
      :forecast="activeForecast"
      @recalculated="onForecastRecalculated"
    />

    <v-dialog v-model="deleteDialogOpen" max-width="440">
      <v-card>
        <v-card-title class="text-h6 pa-4">Удалить прогноз?</v-card-title>
        <v-card-text class="px-4 pb-2">
          Прогноз «{{ deleteTarget?.name }}» будет удалён без возможности восстановления.
        </v-card-text>
        <v-card-actions class="pa-4">
          <v-spacer />
          <v-btn variant="text" :disabled="deleting" @click="deleteDialogOpen = false">Отмена</v-btn>
          <v-btn color="error" variant="flat" :loading="deleting" @click="confirmDelete">Удалить</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  deleteForecast,
  exportForecastXlsx,
  getForecast,
  listForecasts,
  patchForecastItem,
  type ForecastDetail,
  type ForecastSummary,
  type PatchForecastItemPayload,
} from '@/api/forecasts'
import ForecastBaseTypeTable from '@/components/forecasts/ForecastBaseTypeTable.vue'
import ForecastByFeoTable from '@/components/forecasts/ForecastByFeoTable.vue'
import ForecastByPeriodTable from '@/components/forecasts/ForecastByPeriodTable.vue'
import ForecastCreateDialog from '@/components/forecasts/ForecastCreateDialog.vue'
import ForecastQuarterChart from '@/components/forecasts/ForecastQuarterChart.vue'
import ForecastRecalcDialog from '@/components/forecasts/ForecastRecalcDialog.vue'
import ForecastSummaryPeriodTable from '@/components/forecasts/ForecastSummaryPeriodTable.vue'
import type { ForecastHoverMetric } from '@/components/forecasts/forecastHover'
import '@/components/forecasts/forecastPage.css'
import { SOURCE_TYPE_LABELS, formatPercent, formatRub } from '@/composables/forecasts/format'
import { useToast } from '@/composables/useToast'

const route = useRoute()
const router = useRouter()
const toast = useToast()

const scenarios = ref<ForecastSummary[]>([])
const activeId = ref<number | null>(null)
const activeForecast = ref<ForecastDetail | null>(null)

const loadingList = ref(false)
const loadingDetail = ref(false)
const savingItemId = ref<number | null>(null)
const exporting = ref(false)

const viewMode = ref<'summary' | 'feo' | 'period'>('summary')
const hoveredQuarter = ref<number | null>(null)
const hoveredMetric = ref<ForecastHoverMetric | null>(null)
const createDialogOpen = ref(false)
const initialSubsidyId = ref<number | null>(null)
const recalcDialogOpen = ref(false)

const deleteDialogOpen = ref(false)
const deleteTarget = ref<ForecastSummary | null>(null)
const deleting = ref(false)

const goodsStats = computed(() => {
  const g = activeForecast.value?.summary?.by_type?.goods
  return g || { annual_plan: 0, contracting_total: 0, payment_total: 0 }
})

const servicesStats = computed(() => {
  const s = activeForecast.value?.summary?.by_type?.services
  return s || { annual_plan: 0, contracting_total: 0, payment_total: 0 }
})

function openCreateDialog(subsidyId: number | null) {
  initialSubsidyId.value = subsidyId
  createDialogOpen.value = true
}

function handleRouteQuery() {
  const subParam = route.query.subsidy_id
  if (subParam) {
    const num = Number(subParam)
    if (!Number.isNaN(num) && num > 0) {
      openCreateDialog(num)
      router.replace({ path: '/forecasts', query: {} })
      return
    }
  }
  if (route.query.create === '1') {
    openCreateDialog(null)
    router.replace({ path: '/forecasts', query: {} })
  }
}

async function loadScenarios(preferredId?: number | null) {
  loadingList.value = true
  try {
    scenarios.value = await listForecasts()
    if (scenarios.value.length === 0) {
      activeId.value = null
      activeForecast.value = null
      return
    }
    const targetId =
      preferredId && scenarios.value.some(s => s.id === preferredId)
        ? preferredId
        : (activeId.value && scenarios.value.some(s => s.id === activeId.value)
            ? activeId.value
            : scenarios.value[0].id)
    await selectForecast(targetId)
  } catch (e: any) {
    toast.error(e?.detail || e?.message || 'Не удалось загрузить прогнозы')
  } finally {
    loadingList.value = false
  }
}

async function selectForecast(id: number) {
  activeId.value = id
  loadingDetail.value = true
  try {
    activeForecast.value = await getForecast(id)
  } catch (e: any) {
    toast.error(e?.detail || e?.message || 'Не удалось загрузить детали прогноза')
  } finally {
    loadingDetail.value = false
  }
}

function syncScenarioSummary(detail: ForecastDetail) {
  const idx = scenarios.value.findIndex(s => s.id === detail.id)
  const summaryItem: ForecastSummary = {
    id: detail.id,
    name: detail.name,
    target_year: detail.target_year,
    source_type: detail.source_type,
    target_subsidy_id: detail.target_subsidy_id,
    source_subsidy_ids: detail.source_subsidy_ids,
    year_weights: detail.year_weights,
    total_annual_plan: detail.total_annual_plan,
    total_contracting: detail.total_contracting,
    total_payment: detail.total_payment,
    items_count: detail.items_count,
    created_at: detail.created_at,
    updated_at: detail.updated_at,
    exclude_payroll: detail.exclude_payroll,
  }
  if (idx >= 0) {
    scenarios.value[idx] = summaryItem
  } else {
    scenarios.value.unshift(summaryItem)
  }
}

function onForecastCreated(detail: ForecastDetail) {
  syncScenarioSummary(detail)
  activeId.value = detail.id
  activeForecast.value = detail
}

function onForecastRecalculated(detail: ForecastDetail) {
  syncScenarioSummary(detail)
  activeForecast.value = detail
}

async function handlePatchItem(itemId: number, payload: PatchForecastItemPayload) {
  if (!activeForecast.value) return
  savingItemId.value = itemId
  try {
    const updated = await patchForecastItem(activeForecast.value.id, itemId, payload)
    activeForecast.value = updated
    syncScenarioSummary(updated)
    toast.success('Позиция прогноза сохранена', { duration: 2500 })
  } catch (e: any) {
    toast.error(e?.detail || e?.message || 'Не удалось сохранить изменение')
  } finally {
    savingItemId.value = null
  }
}

async function handleExport() {
  if (!activeForecast.value) return
  exporting.value = true
  try {
    await exportForecastXlsx(activeForecast.value.id, activeForecast.value.name)
  } catch (e: any) {
    toast.error(e?.detail || e?.message || 'Не удалось выгрузить Excel')
  } finally {
    exporting.value = false
  }
}

function askDelete(s: ForecastSummary) {
  deleteTarget.value = s
  deleteDialogOpen.value = true
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  const id = deleteTarget.value.id
  deleting.value = true
  try {
    await deleteForecast(id)
    scenarios.value = scenarios.value.filter(s => s.id !== id)
    deleteDialogOpen.value = false
    deleteTarget.value = null
    toast.success('Прогноз удалён')
    if (activeId.value === id) {
      if (scenarios.value.length > 0) {
        await selectForecast(scenarios.value[0].id)
      } else {
        activeId.value = null
        activeForecast.value = null
      }
    }
  } catch (e: any) {
    toast.error(e?.detail || e?.message || 'Не удалось удалить прогноз')
  } finally {
    deleting.value = false
  }
}

onMounted(async () => {
  handleRouteQuery()
  const qId = route.query.id ? Number(route.query.id) : null
  await loadScenarios(qId && !Number.isNaN(qId) ? qId : null)
})

watch(() => route.query, () => {
  handleRouteQuery()
})

watch([viewMode, activeId], () => {
  hoveredQuarter.value = null
  hoveredMetric.value = null
})
</script>
