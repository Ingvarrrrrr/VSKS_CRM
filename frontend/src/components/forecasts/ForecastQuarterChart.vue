<template>
  <v-card variant="outlined" class="forecast-chart-card h-100 d-flex flex-column">
    <v-card-text class="pa-3 d-flex flex-column flex-grow-1">
      <!-- Header + Legend -->
      <div class="d-flex align-center justify-space-between mb-2 flex-wrap ga-2">
        <div class="text-subtitle-2 font-weight-bold d-flex align-center ga-2">
          <v-icon icon="mdi-chart-bar" size="18" color="primary" />
          <span>{{ chartTitle }}</span>
        </div>

        <v-btn-toggle
          v-if="hasBaseComparison"
          v-model="userMode"
          density="compact"
          mandatory
          variant="outlined"
          color="primary"
          class="chart-mode-toggle"
        >
          <v-btn size="x-small" value="pct">% с базой</v-btn>
          <v-btn size="x-small" value="rub">₽ за кв.</v-btn>
        </v-btn-toggle>
      </div>

      <!-- Interactive Legend -->
      <div class="d-flex align-center flex-wrap ga-2 mb-2">
        <button
          v-for="s in legendSeries"
          :key="s.key"
          type="button"
          class="legend-pill"
          :class="{
            'legend-pill--active': hoveredMetric === s.key,
            'legend-pill--dimmed': hoveredMetric != null && hoveredMetric !== s.key,
          }"
          @mouseenter="emit('hover-metric', s.key)"
          @mouseleave="emit('hover-metric', null)"
        >
          <span class="legend-dot" :class="`legend-dot--${s.key}`" />
          <span>{{ s.label }}</span>
        </button>
      </div>

      <!-- Chart area -->
      <div v-if="hasData" class="chart-stage flex-grow-1" @mouseleave="clearChartHover">
        <div class="chart-grid-area">
          <!-- Y-axis ticks & grid lines -->
          <div class="y-grid-lines">
            <div v-for="tick in yTicks" :key="tick.label" class="y-grid-row">
              <span class="y-tick-label">{{ tick.label }}</span>
              <span class="y-grid-line" />
            </div>
          </div>

          <!-- Quarter groups Q1..Q4 -->
          <div class="quarters-row">
            <div
              v-for="qData in quarterGroups"
              :key="qData.quarter"
              class="quarter-col"
              :class="{
                'quarter-col--active': hoveredQuarter === qData.quarter,
                'quarter-col--dimmed': hoveredQuarter != null && hoveredQuarter !== qData.quarter,
              }"
              @mouseenter="onQuarterEnter(qData.quarter)"
              @mouseleave="onQuarterLeave"
            >
              <div class="bars-cluster">
                <div
                  v-for="bar in qData.bars"
                  :key="bar.key"
                  class="bar-slot"
                  @mouseenter.stop="onBarEnter(qData.quarter, bar.key)"
                  @mouseleave="onBarLeave"
                >
                  <div class="bar-value-tag" :class="{ 'bar-value-tag--visible': isBarLabelVisible(qData.quarter, bar.key) }">
                    {{ bar.shortLabel }}
                  </div>
                  <div class="bar-track">
                    <div
                      class="bar-fill"
                      :class="[
                        `bar-fill--${bar.key}`,
                        {
                          'bar-fill--active': hasAnyHover && isBarActive(qData.quarter, bar.key),
                          'bar-fill--dimmed': hasAnyHover && !isBarActive(qData.quarter, bar.key),
                        },
                      ]"
                      :style="{ height: `${bar.heightPct}%` }"
                    />
                  </div>
                </div>
              </div>

              <div
                class="quarter-x-label"
                :class="{ 'quarter-x-label--active': hoveredQuarter === qData.quarter }"
              >
                {{ qData.label }}
              </div>
            </div>
          </div>
        </div>

        <!-- Synchronized detail readout strip -->
        <div class="chart-readout mt-2">
          <template v-if="activeQuarterSummary">
            <span class="font-weight-bold text-primary mr-2">{{ activeQuarterSummary.label }}:</span>
            <span
              v-for="item in activeQuarterSummary.items"
              :key="item.key"
              class="readout-chip"
              :class="{
                'readout-chip--active': hoveredMetric === item.key,
                'readout-chip--dimmed': hoveredMetric != null && hoveredMetric !== item.key,
              }"
            >
              <span class="legend-dot" :class="`legend-dot--${item.key}`" />
              <span>{{ item.label }}: <strong>{{ item.text }}</strong></span>
            </span>
          </template>
          <span v-else class="text-caption text-medium-emphasis">
            Наведите на квартал, серию или строку таблицы для кросс-подсветки
          </span>
        </div>
      </div>

      <div v-else class="text-center text-caption text-medium-emphasis py-8">
        Нет данных по кварталам
      </div>
    </v-card-text>
  </v-card>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { BaseComparisonOut, BasePeriodComparisonRow, ForecastSummaryBlock } from '@/api/forecasts'
import { QUARTER_LABELS, formatPctValue, formatRub, formatRubCompact } from '@/composables/forecasts/format'
import type { ForecastHoverMetric } from './forecastHover'
import './forecastQuarterChart.css'

const props = defineProps<{
  summary: ForecastSummaryBlock | null | undefined
  baseComparison?: BaseComparisonOut | null
  hoveredQuarter?: number | null
  hoveredMetric?: ForecastHoverMetric | null
}>()

const emit = defineEmits<{
  (e: 'hover-quarter', q: number | null): void
  (e: 'hover-metric', m: ForecastHoverMetric | null): void
}>()

const userMode = ref<'pct' | 'rub'>('pct')

const baseQuarterRows = computed<BasePeriodComparisonRow[]>(() => {
  const rows = props.baseComparison?.periods_cumulative || []
  return rows.filter(r => r.is_quarter || r.month === null).sort((a, b) => a.quarter - b.quarter)
})

const hasBaseComparison = computed(() => baseQuarterRows.value.length > 0)
const effectiveMode = computed<'pct' | 'rub'>(() => (hasBaseComparison.value ? userMode.value : 'rub'))

const chartTitle = computed(() =>
  effectiveMode.value === 'pct'
    ? 'Нарастающий профиль (%): Прогноз vs База прошлых лет'
    : 'Поквартальный профиль: Контрактация vs Оплата'
)

interface LegendItem {
  key: ForecastHoverMetric
  label: string
}

const legendSeries = computed<LegendItem[]>(() => {
  if (effectiveMode.value === 'pct') {
    return [
      { key: 'contracting', label: 'Прогноз Контр.' },
      { key: 'base_contracting', label: 'База Контр.' },
      { key: 'payment', label: 'Прогноз Опл.' },
      { key: 'base_payment', label: 'База Опл.' },
    ]
  }
  return [
    { key: 'contracting', label: 'Контрактация' },
    { key: 'payment', label: 'Оплата' },
  ]
})

const hasData = computed(() => {
  if (effectiveMode.value === 'pct') return baseQuarterRows.value.length > 0
  const c = props.summary?.contracting_quarters || []
  const p = props.summary?.payment_quarters || []
  return c.some(v => Number(v) !== 0) || p.some(v => Number(v) !== 0)
})

const maxChartValue = computed(() => {
  if (effectiveMode.value === 'pct') {
    const vals = baseQuarterRows.value.flatMap(r => [
      r.forecast_contracting_pct,
      r.base_avg_contracting_pct,
      r.forecast_payment_pct,
      r.base_avg_payment_pct,
    ])
    const maxV = Math.max(100, ...vals.map(v => Number(v) || 0))
    return Math.ceil(maxV / 25) * 25
  }
  const c = (props.summary?.contracting_quarters || []).map(v => Number(v) || 0)
  const p = (props.summary?.payment_quarters || []).map(v => Number(v) || 0)
  const maxV = Math.max(...c, ...p, 1)
  return maxV * 1.15
})

const yTicks = computed(() => {
  const maxV = maxChartValue.value
  const steps = [1, 0.75, 0.5, 0.25, 0]
  return steps.map(frac => {
    const val = maxV * frac
    return {
      label: effectiveMode.value === 'pct' ? `${Math.round(val)}%` : formatRubCompact(val),
    }
  })
})

function barHeight(val: number): number {
  const maxV = maxChartValue.value
  if (maxV <= 0 || val <= 0) return 0
  return Math.max(3, Math.min(100, (val / maxV) * 100))
}

const quarterGroups = computed(() => {
  const maxV = maxChartValue.value
  void maxV
  return [1, 2, 3, 4].map((q, qi) => {
    const label = QUARTER_LABELS[qi]
    if (effectiveMode.value === 'pct') {
      const row = baseQuarterRows.value.find(r => r.quarter === q)
      const fc = Number(row?.forecast_contracting_pct || 0)
      const bc = Number(row?.base_avg_contracting_pct || 0)
      const fp = Number(row?.forecast_payment_pct || 0)
      const bp = Number(row?.base_avg_payment_pct || 0)
      return {
        quarter: q,
        label,
        row,
        bars: [
          { key: 'contracting' as ForecastHoverMetric, value: fc, heightPct: barHeight(fc), shortLabel: `${Math.round(fc)}%` },
          { key: 'base_contracting' as ForecastHoverMetric, value: bc, heightPct: barHeight(bc), shortLabel: `${Math.round(bc)}%` },
          { key: 'payment' as ForecastHoverMetric, value: fp, heightPct: barHeight(fp), shortLabel: `${Math.round(fp)}%` },
          { key: 'base_payment' as ForecastHoverMetric, value: bp, heightPct: barHeight(bp), shortLabel: `${Math.round(bp)}%` },
        ],
      }
    }
    const cVal = Number(props.summary?.contracting_quarters?.[qi] || 0)
    const pVal = Number(props.summary?.payment_quarters?.[qi] || 0)
    const row = baseQuarterRows.value.find(r => r.quarter === q)
    return {
      quarter: q,
      label,
      row,
      bars: [
        { key: 'contracting' as ForecastHoverMetric, value: cVal, heightPct: barHeight(cVal), shortLabel: formatRubCompact(cVal) },
        { key: 'payment' as ForecastHoverMetric, value: pVal, heightPct: barHeight(pVal), shortLabel: formatRubCompact(pVal) },
      ],
    }
  })
})

const hasAnyHover = computed(() => props.hoveredQuarter != null || props.hoveredMetric != null)

function isBarActive(quarter: number, metric: ForecastHoverMetric): boolean {
  const qOk = props.hoveredQuarter == null || props.hoveredQuarter === quarter
  const mOk = props.hoveredMetric == null || props.hoveredMetric === metric
  return qOk && mOk
}

function isBarLabelVisible(quarter: number, metric: ForecastHoverMetric): boolean {
  if (!hasAnyHover.value) return false
  return isBarActive(quarter, metric)
}

const activeQuarterSummary = computed(() => {
  if (props.hoveredQuarter == null) return null
  const grp = quarterGroups.value.find(g => g.quarter === props.hoveredQuarter)
  if (!grp) return null
  const qi = grp.quarter - 1
  if (grp.row) {
    return {
      label: grp.label,
      items: [
        {
          key: 'contracting' as ForecastHoverMetric,
          label: 'Контр.',
          text: `${formatPctValue(grp.row.forecast_contracting_pct)} (${formatRub(grp.row.forecast_contracting)})`,
        },
        {
          key: 'base_contracting' as ForecastHoverMetric,
          label: 'База контр.',
          text: formatPctValue(grp.row.base_avg_contracting_pct),
        },
        {
          key: 'payment' as ForecastHoverMetric,
          label: 'Опл.',
          text: `${formatPctValue(grp.row.forecast_payment_pct)} (${formatRub(grp.row.forecast_payment)})`,
        },
        {
          key: 'base_payment' as ForecastHoverMetric,
          label: 'База опл.',
          text: formatPctValue(grp.row.base_avg_payment_pct),
        },
      ],
    }
  }
  const cVal = Number(props.summary?.contracting_quarters?.[qi] || 0)
  const pVal = Number(props.summary?.payment_quarters?.[qi] || 0)
  return {
    label: grp.label,
    items: [
      { key: 'contracting' as ForecastHoverMetric, label: 'Контр.', text: formatRub(cVal) },
      { key: 'payment' as ForecastHoverMetric, label: 'Опл.', text: formatRub(pVal) },
    ],
  }
})

function onQuarterEnter(q: number) {
  emit('hover-quarter', q)
}
function onQuarterLeave() {
  emit('hover-quarter', null)
  emit('hover-metric', null)
}
function onBarEnter(q: number, metric: ForecastHoverMetric) {
  emit('hover-quarter', q)
  emit('hover-metric', metric)
}
function onBarLeave() {
  emit('hover-metric', null)
}
function clearChartHover() {
  emit('hover-quarter', null)
  emit('hover-metric', null)
}
</script>
