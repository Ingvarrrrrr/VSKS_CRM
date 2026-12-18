<template>
  <v-card variant="outlined" class="summary-period-card">
    <div class="d-flex align-center justify-space-between flex-wrap ga-2 pa-3 border-b">
      <div class="d-flex align-center flex-wrap ga-2">
        <v-btn size="x-small" variant="tonal" prepend-icon="mdi-arrow-collapse-vertical" @click="collapseAll">
          Свернуть до кварталов
        </v-btn>
        <v-btn size="x-small" variant="tonal" color="primary" prepend-icon="mdi-arrow-expand-vertical" @click="expandAll">
          Развернуть месяцы
        </v-btn>
        <template v-if="hasBaseComparison && baseYears.length > 0">
          <v-divider vertical class="mx-1" />
          <v-chip
            v-for="y in baseYears"
            :key="y.subsidy_id"
            size="x-small"
            variant="tonal"
            color="primary"
          >
            База {{ y.year }}: {{ y.name }} ({{ Math.round(y.weight * 100) }}%, {{ formatBaseSourceLabel(y.base_source) }})
          </v-chip>
        </template>
      </div>
      <div class="text-caption text-medium-emphasis">
        {{ hasBaseComparison ? `Нарастающим итогом · План: ${formatRub(baseComparison?.annual_plan)}` : 'Ед. изм.: руб.' }}
      </div>
    </div>

    <!-- Режим с базой сравнения прошлых лет -->
    <div v-if="hasBaseComparison" class="summary-table-wrap">
      <table class="summary-table" @mouseleave="onTableLeave">
        <thead>
          <tr>
            <th class="col-period" @mouseenter="onHeaderEnter('', null)">Период</th>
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
          <template v-for="grp in comparisonGroups" :key="`cmp-q-${grp.quarter}`">
            <tr
              v-if="grp.qRow"
              class="row-quarter"
              :class="rowClass(grp.quarter, `cmp-q-${grp.quarter}`)"
              @click="toggleQuarter(grp.quarter)"
            >
              <td class="col-period font-weight-bold" @mouseenter="onCellEnter(grp.quarter, `cmp-q-${grp.quarter}`, null, null)">
                <div class="d-flex align-center ga-1">
                  <v-icon :icon="expandedQuarters.has(grp.quarter) ? 'mdi-chevron-down' : 'mdi-chevron-right'" size="18" />
                  <span>{{ grp.qRow.label }}</span>
                </div>
              </td>
              <td class="col-num font-weight-bold text-primary" :class="colClass('c_rub', 'contracting')" @mouseenter="onCellEnter(grp.quarter, `cmp-q-${grp.quarter}`, 'c_rub', 'contracting')">{{ formatRub(grp.qRow.forecast_contracting) }}</td>
              <td class="col-num font-weight-bold text-primary" :class="colClass('c_pct', 'contracting')" @mouseenter="onCellEnter(grp.quarter, `cmp-q-${grp.quarter}`, 'c_pct', 'contracting')">{{ formatPctValue(grp.qRow.forecast_contracting_pct) }}</td>
              <td class="col-num" :class="colClass('c_base', 'base_contracting')" @mouseenter="onCellEnter(grp.quarter, `cmp-q-${grp.quarter}`, 'c_base', 'base_contracting')">
                <ForecastBasePctCell
                  :avg-pct="grp.qRow.base_avg_contracting_pct"
                  :by-year="grp.qRow.base_by_year_contracting_pct"
                  :years="baseYears"
                  bold
                />
              </td>
              <td class="col-num font-weight-bold text-success" :class="colClass('p_rub', 'payment')" @mouseenter="onCellEnter(grp.quarter, `cmp-q-${grp.quarter}`, 'p_rub', 'payment')">{{ formatRub(grp.qRow.forecast_payment) }}</td>
              <td class="col-num font-weight-bold text-success" :class="colClass('p_pct', 'payment')" @mouseenter="onCellEnter(grp.quarter, `cmp-q-${grp.quarter}`, 'p_pct', 'payment')">{{ formatPctValue(grp.qRow.forecast_payment_pct) }}</td>
              <td class="col-num" :class="colClass('p_base', 'base_payment')" @mouseenter="onCellEnter(grp.quarter, `cmp-q-${grp.quarter}`, 'p_base', 'base_payment')">
                <ForecastBasePctCell
                  :avg-pct="grp.qRow.base_avg_payment_pct"
                  :by-year="grp.qRow.base_by_year_payment_pct"
                  :years="baseYears"
                  bold
                />
              </td>
              <td class="col-expl" @mouseenter="onCellEnter(grp.quarter, `cmp-q-${grp.quarter}`, null, null)">
                <v-tooltip v-if="grp.qRow.explanation && grp.qRow.explanation.length > 160" location="top" max-width="460">
                  <template #activator="{ props: tip }">
                    <div v-bind="tip" class="expl-text expl-clamped font-weight-medium">{{ grp.qRow.explanation }}</div>
                  </template>
                  <div class="text-caption">{{ grp.qRow.explanation }}</div>
                </v-tooltip>
                <div v-else class="expl-text font-weight-medium">{{ grp.qRow.explanation || '—' }}</div>
              </td>
            </tr>

            <template v-if="expandedQuarters.has(grp.quarter)">
              <tr
                v-for="m in grp.months"
                :key="`cmp-m-${m.key}`"
                class="row-month"
                :class="rowClass(grp.quarter, `cmp-m-${m.key}`)"
              >
                <td class="col-period pl-8" @mouseenter="onCellEnter(grp.quarter, `cmp-m-${m.key}`, null, null)">{{ m.label }}</td>
                <td class="col-num text-primary" :class="colClass('c_rub', 'contracting')" @mouseenter="onCellEnter(grp.quarter, `cmp-m-${m.key}`, 'c_rub', 'contracting')">{{ formatRub(m.forecast_contracting) }}</td>
                <td class="col-num text-primary" :class="colClass('c_pct', 'contracting')" @mouseenter="onCellEnter(grp.quarter, `cmp-m-${m.key}`, 'c_pct', 'contracting')">{{ formatPctValue(m.forecast_contracting_pct) }}</td>
                <td class="col-num" :class="colClass('c_base', 'base_contracting')" @mouseenter="onCellEnter(grp.quarter, `cmp-m-${m.key}`, 'c_base', 'base_contracting')">
                  <ForecastBasePctCell
                    :avg-pct="m.base_avg_contracting_pct"
                    :by-year="m.base_by_year_contracting_pct"
                    :years="baseYears"
                  />
                </td>
                <td class="col-num text-success" :class="colClass('p_rub', 'payment')" @mouseenter="onCellEnter(grp.quarter, `cmp-m-${m.key}`, 'p_rub', 'payment')">{{ formatRub(m.forecast_payment) }}</td>
                <td class="col-num text-success" :class="colClass('p_pct', 'payment')" @mouseenter="onCellEnter(grp.quarter, `cmp-m-${m.key}`, 'p_pct', 'payment')">{{ formatPctValue(m.forecast_payment_pct) }}</td>
                <td class="col-num" :class="colClass('p_base', 'base_payment')" @mouseenter="onCellEnter(grp.quarter, `cmp-m-${m.key}`, 'p_base', 'base_payment')">
                  <ForecastBasePctCell
                    :avg-pct="m.base_avg_payment_pct"
                    :by-year="m.base_by_year_payment_pct"
                    :years="baseYears"
                  />
                </td>
                <td class="col-expl" @mouseenter="onCellEnter(grp.quarter, `cmp-m-${m.key}`, null, null)">
                  <v-tooltip v-if="m.explanation && m.explanation.length > 160" location="top" max-width="460">
                    <template #activator="{ props: tip }">
                      <div v-bind="tip" class="expl-text expl-clamped">{{ m.explanation }}</div>
                    </template>
                    <div class="text-caption">{{ m.explanation }}</div>
                  </v-tooltip>
                  <div v-else class="expl-text">{{ m.explanation || '—' }}</div>
                </td>
              </tr>
            </template>
          </template>
        </tbody>
        <tfoot v-if="comparisonTotalRow">
          <tr class="row-total">
            <td class="col-period font-weight-bold" @mouseenter="onCellEnter(null, null, null, null)">ИТОГО ЗА ГОД</td>
            <td class="col-num font-weight-bold text-primary" :class="colClass('c_rub', 'contracting')" @mouseenter="onCellEnter(null, null, 'c_rub', 'contracting')">{{ formatRub(comparisonTotalRow.forecast_contracting) }}</td>
            <td class="col-num font-weight-bold text-primary" :class="colClass('c_pct', 'contracting')" @mouseenter="onCellEnter(null, null, 'c_pct', 'contracting')">{{ formatPctValue(comparisonTotalRow.forecast_contracting_pct) }}</td>
            <td class="col-num" :class="colClass('c_base', 'base_contracting')" @mouseenter="onCellEnter(null, null, 'c_base', 'base_contracting')">
              <ForecastBasePctCell
                :avg-pct="comparisonTotalRow.base_avg_contracting_pct"
                :by-year="comparisonTotalRow.base_by_year_contracting_pct"
                :years="baseYears"
                bold
              />
            </td>
            <td class="col-num font-weight-bold text-success" :class="colClass('p_rub', 'payment')" @mouseenter="onCellEnter(null, null, 'p_rub', 'payment')">{{ formatRub(comparisonTotalRow.forecast_payment) }}</td>
            <td class="col-num font-weight-bold text-success" :class="colClass('p_pct', 'payment')" @mouseenter="onCellEnter(null, null, 'p_pct', 'payment')">{{ formatPctValue(comparisonTotalRow.forecast_payment_pct) }}</td>
            <td class="col-num" :class="colClass('p_base', 'base_payment')" @mouseenter="onCellEnter(null, null, 'p_base', 'base_payment')">
              <ForecastBasePctCell
                :avg-pct="comparisonTotalRow.base_avg_payment_pct"
                :by-year="comparisonTotalRow.base_by_year_payment_pct"
                :years="baseYears"
                bold
              />
            </td>
            <td class="col-expl text-caption text-medium-emphasis" @mouseenter="onCellEnter(null, null, null, null)">
              Годовой план: {{ formatRub(baseComparison?.annual_plan) }}
            </td>
          </tr>
        </tfoot>
      </table>
    </div>

    <!-- Фолбэк для старых прогнозов без base_comparison -->
    <div v-else class="summary-table-wrap">
      <table class="summary-table" @mouseleave="onTableLeave">
        <thead>
          <tr>
            <th class="col-period" @mouseenter="onHeaderEnter('', null)">Период</th>
            <th class="col-num" :class="colClass('c_period', 'contracting')" @mouseenter="onHeaderEnter('c_period', 'contracting')">Контрактация за период</th>
            <th class="col-num" :class="colClass('p_period', 'payment')" @mouseenter="onHeaderEnter('p_period', 'payment')">Оплата за период</th>
            <th class="col-num" :class="colClass('c_cum', 'contracting')" @mouseenter="onHeaderEnter('c_cum', 'contracting')">Контрактация (нарастающим)</th>
            <th class="col-num" :class="colClass('p_cum', 'payment')" @mouseenter="onHeaderEnter('p_cum', 'payment')">Оплата (нарастающим)</th>
            <th class="col-num" :class="colClass('unpaid', null)" @mouseenter="onHeaderEnter('unpaid', null)">Неоплачено по контрактам</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="q in enrichedPeriods" :key="`sq-${q.quarter}`">
            <tr
              class="row-quarter"
              :class="rowClass(q.quarter, `sq-${q.quarter}`)"
              @click="toggleQuarter(q.quarter)"
            >
              <td class="col-period font-weight-bold" @mouseenter="onCellEnter(q.quarter, `sq-${q.quarter}`, null, null)">
                <div class="d-flex align-center ga-1">
                  <v-icon :icon="expandedQuarters.has(q.quarter) ? 'mdi-chevron-down' : 'mdi-chevron-right'" size="18" />
                  <span>{{ q.label }}</span>
                </div>
              </td>
              <td class="col-num font-weight-bold text-primary" :class="colClass('c_period', 'contracting')" @mouseenter="onCellEnter(q.quarter, `sq-${q.quarter}`, 'c_period', 'contracting')">{{ formatRub(q.contracting) }}</td>
              <td class="col-num font-weight-bold text-success" :class="colClass('p_period', 'payment')" @mouseenter="onCellEnter(q.quarter, `sq-${q.quarter}`, 'p_period', 'payment')">{{ formatRub(q.payment) }}</td>
              <td class="col-num font-weight-bold text-primary" :class="colClass('c_cum', 'contracting')" @mouseenter="onCellEnter(q.quarter, `sq-${q.quarter}`, 'c_cum', 'contracting')">{{ formatRub(q.cumContracting) }}</td>
              <td class="col-num font-weight-bold text-success" :class="colClass('p_cum', 'payment')" @mouseenter="onCellEnter(q.quarter, `sq-${q.quarter}`, 'p_cum', 'payment')">{{ formatRub(q.cumPayment) }}</td>
              <td class="col-num font-weight-bold" :class="[gapClass(q.unpaid), colClass('unpaid', null)]" @mouseenter="onCellEnter(q.quarter, `sq-${q.quarter}`, 'unpaid', null)">{{ formatRub(q.unpaid) }}</td>
            </tr>
            <template v-if="expandedQuarters.has(q.quarter)">
              <tr
                v-for="m in q.months"
                :key="`sm-${q.quarter}-${m.month}`"
                class="row-month"
                :class="rowClass(q.quarter, `sm-${q.quarter}-${m.month}`)"
              >
                <td class="col-period pl-8" @mouseenter="onCellEnter(q.quarter, `sm-${q.quarter}-${m.month}`, null, null)">{{ m.label }}</td>
                <td class="col-num" :class="colClass('c_period', 'contracting')" @mouseenter="onCellEnter(q.quarter, `sm-${q.quarter}-${m.month}`, 'c_period', 'contracting')">{{ formatRub(m.contracting) }}</td>
                <td class="col-num" :class="colClass('p_period', 'payment')" @mouseenter="onCellEnter(q.quarter, `sm-${q.quarter}-${m.month}`, 'p_period', 'payment')">{{ formatRub(m.payment) }}</td>
                <td class="col-num" :class="colClass('c_cum', 'contracting')" @mouseenter="onCellEnter(q.quarter, `sm-${q.quarter}-${m.month}`, 'c_cum', 'contracting')">{{ formatRub(m.cumContracting) }}</td>
                <td class="col-num" :class="colClass('p_cum', 'payment')" @mouseenter="onCellEnter(q.quarter, `sm-${q.quarter}-${m.month}`, 'p_cum', 'payment')">{{ formatRub(m.cumPayment) }}</td>
                <td class="col-num" :class="[gapClass(m.unpaid), colClass('unpaid', null)]" @mouseenter="onCellEnter(q.quarter, `sm-${q.quarter}-${m.month}`, 'unpaid', null)">{{ formatRub(m.unpaid) }}</td>
              </tr>
            </template>
          </template>
          <tr v-if="!enrichedPeriods || enrichedPeriods.length === 0">
            <td colspan="6" class="text-center text-medium-emphasis py-8">Нет данных помесячного прогноза</td>
          </tr>
        </tbody>
        <tfoot v-if="enrichedPeriods && enrichedPeriods.length > 0">
          <tr class="row-total">
            <td class="col-period font-weight-bold" @mouseenter="onCellEnter(null, null, null, null)">ИТОГО ЗА ГОД</td>
            <td class="col-num font-weight-bold text-primary" :class="colClass('c_period', 'contracting')" @mouseenter="onCellEnter(null, null, 'c_period', 'contracting')">{{ formatRub(totals.contracting) }}</td>
            <td class="col-num font-weight-bold text-success" :class="colClass('p_period', 'payment')" @mouseenter="onCellEnter(null, null, 'p_period', 'payment')">{{ formatRub(totals.payment) }}</td>
            <td class="col-num font-weight-bold text-primary" :class="colClass('c_cum', 'contracting')" @mouseenter="onCellEnter(null, null, 'c_cum', 'contracting')">{{ formatRub(totals.contracting) }}</td>
            <td class="col-num font-weight-bold text-success" :class="colClass('p_cum', 'payment')" @mouseenter="onCellEnter(null, null, 'p_cum', 'payment')">{{ formatRub(totals.payment) }}</td>
            <td class="col-num font-weight-bold" :class="[gapClass(totals.diff), colClass('unpaid', null)]" @mouseenter="onCellEnter(null, null, 'unpaid', null)">{{ formatRub(totals.diff) }}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  </v-card>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { BaseComparisonOut, BasePeriodComparisonRow, ForecastPeriodQuarter } from '@/api/forecasts'
import { formatBaseSourceLabel, formatPctValue, formatRub } from '@/composables/forecasts/format'
import ForecastBasePctCell from './ForecastBasePctCell.vue'
import { getColHighlightClass, getQuarterRowHighlightClass, type ForecastHoverMetric } from './forecastHover'
import './forecastCrossHighlight.css'

const props = defineProps<{
  byPeriod: ForecastPeriodQuarter[]
  baseComparison?: BaseComparisonOut | null
  hoveredQuarter?: number | null
  hoveredMetric?: ForecastHoverMetric | null
}>()

const emit = defineEmits<{
  (e: 'hover-quarter', q: number | null): void
  (e: 'hover-metric', m: ForecastHoverMetric | null): void
}>()

const expandedQuarters = ref<Set<number>>(new Set([1, 2, 3, 4]))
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

const hasBaseComparison = computed(() =>
  Boolean(props.baseComparison?.periods_cumulative && props.baseComparison.periods_cumulative.length > 0)
)

const baseYears = computed(() =>
  [...(props.baseComparison?.years || [])].sort((a, b) => a.year - b.year)
)

const comparisonGroups = computed(() => {
  const rows = props.baseComparison?.periods_cumulative || []
  return [1, 2, 3, 4].map(q => {
    const qRows = rows.filter(r => r.quarter === q)
    const qRow = qRows.find(r => r.is_quarter || r.month === null) || null
    const months = qRows
      .filter(r => !r.is_quarter && r.month !== null)
      .sort((a, b) => (a.month || 0) - (b.month || 0))
    return { quarter: q, qRow, months }
  }).filter(g => g.qRow || g.months.length > 0)
})

const comparisonTotalRow = computed<BasePeriodComparisonRow | null>(() => {
  const rows = props.baseComparison?.periods_cumulative || []
  const quarters = rows.filter(r => r.is_quarter || r.month === null).sort((a, b) => a.quarter - b.quarter)
  return quarters[quarters.length - 1] || rows[rows.length - 1] || null
})

const enrichedPeriods = computed(() => {
  let cumC = 0
  let cumP = 0
  return (props.byPeriod || []).map(q => {
    const months = (q.months && q.months.length > 0)
      ? q.months.map(m => {
          cumC += m.contracting || 0
          cumP += m.payment || 0
          return { ...m, cumContracting: cumC, cumPayment: cumP, unpaid: cumC - cumP }
        })
      : (() => {
          cumC += q.contracting || 0
          cumP += q.payment || 0
          return []
        })()
    return { ...q, cumContracting: cumC, cumPayment: cumP, unpaid: cumC - cumP, months }
  })
})

const totals = computed(() => {
  const contracting = (props.byPeriod || []).reduce((acc, q) => acc + (q.contracting || 0), 0)
  const payment = (props.byPeriod || []).reduce((acc, q) => acc + (q.payment || 0), 0)
  return { contracting, payment, diff: contracting - payment }
})

function toggleQuarter(q: number) {
  const next = new Set(expandedQuarters.value)
  if (next.has(q)) next.delete(q)
  else next.add(q)
  expandedQuarters.value = next
}

function collapseAll() {
  expandedQuarters.value = new Set()
}

function expandAll() {
  const qs = hasBaseComparison.value
    ? comparisonGroups.value.map(g => g.quarter)
    : (props.byPeriod || []).map(q => q.quarter)
  expandedQuarters.value = new Set(qs)
}

function gapClass(val: number): string {
  if (val > 0.5) return 'text-warning'
  if (val < -0.5) return 'text-error'
  return 'text-medium-emphasis'
}
</script>

<style scoped>
.summary-period-card { border-radius: 12px; overflow: hidden; }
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
.row-quarter { cursor: pointer; background: rgba(var(--v-theme-primary), 0.06); }
.row-quarter:hover { background: rgba(var(--v-theme-primary), 0.11); }
.row-month:hover { background: rgba(var(--v-theme-on-surface), 0.03); }
.row-total td {
  background: rgba(var(--v-theme-on-surface), 0.06);
  border-top: 2px solid rgba(var(--v-theme-on-surface), 0.15);
  border-bottom: none;
}
.col-period { min-width: 190px; white-space: nowrap; }
.col-expl { min-width: 240px; max-width: 380px; }
.expl-text { font-size: 12px; line-height: 1.35; color: rgba(var(--v-theme-on-surface), 0.82); white-space: normal; }
.expl-clamped {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  cursor: help;
}
</style>
