<template>
  <v-card variant="outlined" class="base-type-card">
    <div class="d-flex align-center justify-space-between flex-wrap ga-2 pa-3 border-b">
      <div class="d-flex align-center ga-2">
        <v-icon icon="mdi-shape-outline" size="18" color="primary" />
        <span class="text-subtitle-2 font-weight-bold">
          Товары и Услуги (нарастающим итогом по кварталам)
        </span>
      </div>

      <v-btn-toggle
        v-model="typeFilter"
        density="compact"
        mandatory
        variant="outlined"
        color="primary"
        style="height: 26px"
      >
        <v-btn size="x-small" value="all">Все</v-btn>
        <v-btn size="x-small" value="goods">Товары</v-btn>
        <v-btn size="x-small" value="services">Услуги</v-btn>
        <v-btn size="x-small" value="total">Итого</v-btn>
      </v-btn-toggle>
    </div>

    <div class="summary-table-wrap">
      <table class="summary-table" @mouseleave="onTableLeave">
        <thead>
          <tr>
            <th @mouseenter="onHeaderEnter('', null)">Категория</th>
            <th @mouseenter="onHeaderEnter('', null)">Период</th>
            <th class="col-num" :class="colClass('plan', null)" @mouseenter="onHeaderEnter('plan', null)">План на год (₽)</th>
            <th class="col-num" :class="colClass('c_rub', 'contracting')" @mouseenter="onHeaderEnter('c_rub', 'contracting')">Прогноз Контр. (₽)</th>
            <th class="col-num" :class="colClass('c_pct', 'contracting')" @mouseenter="onHeaderEnter('c_pct', 'contracting')">Прогноз Контр. (%)</th>
            <th class="col-num" :class="colClass('c_base', 'base_contracting')" @mouseenter="onHeaderEnter('c_base', 'base_contracting')">База прошлых лет Контр. (%)</th>
            <th class="col-num" :class="colClass('p_rub', 'payment')" @mouseenter="onHeaderEnter('p_rub', 'payment')">Прогноз Опл. (₽)</th>
            <th class="col-num" :class="colClass('p_pct', 'payment')" @mouseenter="onHeaderEnter('p_pct', 'payment')">Прогноз Опл. (%)</th>
            <th class="col-num" :class="colClass('p_base', 'base_payment')" @mouseenter="onHeaderEnter('p_base', 'base_payment')">База прошлых лет Опл. (%)</th>
            <th class="col-expl" @mouseenter="onHeaderEnter('', null)">Пояснение (из чего сложился период)</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="(row, idx) in filteredRows"
            :key="`${row.item_type}-${row.quarter}-${idx}`"
            :class="[
              row.item_type === 'total' ? 'row-total-type' : '',
              isGroupEnd(idx) ? 'row-group-sep' : '',
              rowClass(row.quarter, `${row.item_type}-${row.quarter}-${idx}`),
            ]"
          >
            <td class="col-type" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, null, null)">
              <div class="d-flex align-center ga-2">
                <span
                  class="type-dot"
                  :class="`type-dot--${row.item_type}`"
                />
                <span :class="row.item_type === 'total' ? 'font-weight-bold' : 'font-weight-medium'">
                  {{ row.item_type_label }}
                </span>
              </div>
            </td>
            <td class="font-weight-medium whitespace-nowrap" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, null, null)">{{ row.period_label }}</td>
            <td class="col-num" :class="colClass('plan', null)" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, 'plan', null)">{{ formatRub(row.annual_plan) }}</td>
            <td class="col-num font-weight-medium text-primary" :class="colClass('c_rub', 'contracting')" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, 'c_rub', 'contracting')">{{ formatRub(row.forecast_contracting) }}</td>
            <td class="col-num text-primary font-weight-medium" :class="colClass('c_pct', 'contracting')" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, 'c_pct', 'contracting')">{{ formatPctValue(row.forecast_contracting_pct) }}</td>
            <td class="col-num" :class="colClass('c_base', 'base_contracting')" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, 'c_base', 'base_contracting')">
              <ForecastBasePctCell
                :avg-pct="row.base_avg_contracting_pct"
                :by-year="row.base_by_year_contracting_pct"
                :years="years"
                :bold="row.item_type === 'total'"
              />
            </td>
            <td class="col-num font-weight-medium text-success" :class="colClass('p_rub', 'payment')" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, 'p_rub', 'payment')">{{ formatRub(row.forecast_payment) }}</td>
            <td class="col-num text-success font-weight-medium" :class="colClass('p_pct', 'payment')" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, 'p_pct', 'payment')">{{ formatPctValue(row.forecast_payment_pct) }}</td>
            <td class="col-num" :class="colClass('p_base', 'base_payment')" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, 'p_base', 'base_payment')">
              <ForecastBasePctCell
                :avg-pct="row.base_avg_payment_pct"
                :by-year="row.base_by_year_payment_pct"
                :years="years"
                :bold="row.item_type === 'total'"
              />
            </td>
            <td class="col-expl" @mouseenter="onCellEnter(row.quarter, `${row.item_type}-${row.quarter}-${idx}`, null, null)">
              <v-tooltip v-if="row.explanation && row.explanation.length > 160" location="top" max-width="460">
                <template #activator="{ props: tip }">
                  <div v-bind="tip" class="expl-text expl-clamped">{{ row.explanation }}</div>
                </template>
                <div class="text-caption">{{ row.explanation }}</div>
              </v-tooltip>
              <div v-else class="expl-text">{{ row.explanation || '—' }}</div>
            </td>
          </tr>
          <tr v-if="filteredRows.length === 0">
            <td colspan="10" class="text-center text-medium-emphasis py-6">
              Нет данных по товарам и услугам
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </v-card>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { BaseTypeQuarterRow, BaseYearMeta } from '@/api/forecasts'
import { formatPctValue, formatRub } from '@/composables/forecasts/format'
import ForecastBasePctCell from './ForecastBasePctCell.vue'
import { getColHighlightClass, getQuarterRowHighlightClass, type ForecastHoverMetric } from './forecastHover'
import './forecastCrossHighlight.css'

const props = defineProps<{
  rows: BaseTypeQuarterRow[]
  years: BaseYearMeta[]
  hoveredQuarter?: number | null
  hoveredMetric?: ForecastHoverMetric | null
}>()

const emit = defineEmits<{
  (e: 'hover-quarter', q: number | null): void
  (e: 'hover-metric', m: ForecastHoverMetric | null): void
}>()

const typeFilter = ref<'all' | 'goods' | 'services' | 'total'>('all')
const localHoveredCol = ref<string | null>(null)
const localHoveredRowKey = ref<string | null>(null)

function onHeaderEnter(colKey: string, metric: ForecastHoverMetric | null) {
  localHoveredCol.value = colKey || null
  localHoveredRowKey.value = null
  emit('hover-quarter', null)
  emit('hover-metric', metric)
}

function onCellEnter(
  quarter: number | null,
  rowKey: string | null,
  colKey: string | null,
  metric: ForecastHoverMetric | null,
) {
  localHoveredRowKey.value = rowKey
  localHoveredCol.value = colKey
  emit('hover-quarter', quarter)
  emit('hover-metric', metric)
}

function onTableLeave() {
  localHoveredCol.value = null
  localHoveredRowKey.value = null
  emit('hover-quarter', null)
  emit('hover-metric', null)
}

function colClass(colKey: string, metric: ForecastHoverMetric | null) {
  return getColHighlightClass(colKey, metric, localHoveredCol.value, props.hoveredMetric)
}

function rowClass(quarter: number, rowKey: string) {
  return getQuarterRowHighlightClass(quarter, rowKey, localHoveredRowKey.value, props.hoveredQuarter)
}

const TYPE_ORDER: Record<string, number> = { goods: 0, services: 1, total: 2 }

const filteredRows = computed(() => {
  const list = (props.rows || []).filter(r =>
    typeFilter.value === 'all' ? true : r.item_type === typeFilter.value
  )
  return [...list].sort((a, b) => {
    const tDiff = (TYPE_ORDER[a.item_type] ?? 9) - (TYPE_ORDER[b.item_type] ?? 9)
    return tDiff !== 0 ? tDiff : a.quarter - b.quarter
  })
})

function isGroupEnd(idx: number): boolean {
  const list = filteredRows.value
  if (idx >= list.length - 1) return false
  return list[idx].item_type !== list[idx + 1].item_type
}
</script>

<style scoped>
.base-type-card { border-radius: 12px; overflow: hidden; }
.summary-table-wrap { overflow-x: auto; }
.summary-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.summary-table th {
  background: rgb(var(--v-theme-surface));
  border-bottom: 2px solid rgba(var(--v-theme-on-surface), 0.12);
  padding: 10px 12px;
  text-align: left;
  font-weight: 600;
  font-size: 12px;
  white-space: nowrap;
}
.summary-table th.col-num,
.summary-table td.col-num {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.summary-table td {
  padding: 8px 12px;
  border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.07);
  vertical-align: top;
}
.row-total-type {
  background: rgba(var(--v-theme-primary), 0.04);
}
.row-group-sep td {
  border-bottom: 2px solid rgba(var(--v-theme-on-surface), 0.15);
}
.col-type { min-width: 115px; white-space: nowrap; }
.col-expl { min-width: 240px; max-width: 380px; }
.expl-text { font-size: 12px; line-height: 1.35; color: rgba(var(--v-theme-on-surface), 0.82); white-space: normal; }
.expl-clamped {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  cursor: help;
}
.type-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex-shrink: 0; }
.type-dot--goods { background: #3B82F6; }
.type-dot--services { background: #10B981; }
.type-dot--total { background: #64748B; }
.whitespace-nowrap { white-space: nowrap; }
</style>
