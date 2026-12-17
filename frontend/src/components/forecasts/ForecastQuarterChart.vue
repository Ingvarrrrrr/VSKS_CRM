<template>
  <v-card variant="outlined" class="forecast-chart-card">
    <v-card-text class="pa-3">
      <div class="d-flex align-center justify-space-between mb-1 flex-wrap ga-2">
        <div class="text-subtitle-2 font-weight-bold d-flex align-center ga-2">
          <v-icon icon="mdi-chart-bar" size="18" color="primary" />
          Поквартальный профиль: Контрактация vs Оплата
        </div>
        <div class="d-flex align-center ga-3 text-caption text-medium-emphasis">
          <span class="d-flex align-center ga-1">
            <span class="legend-dot" style="background:#3B82F6" />
            Контрактация
          </span>
          <span class="d-flex align-center ga-1">
            <span class="legend-dot" style="background:#10B981" />
            Оплата
          </span>
        </div>
      </div>

      <apexchart
        v-if="chartAlive && hasData"
        type="bar"
        height="190"
        :options="chartOptions"
        :series="chartSeries"
      />
      <div v-else class="text-center text-caption text-medium-emphasis py-8">
        Нет данных по кварталам
      </div>
    </v-card-text>
  </v-card>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import { useTheme } from 'vuetify'
import type { ForecastSummaryBlock } from '@/api/forecasts'
import { useKeepAliveChartGuard } from '@/composables/dashboard/useKeepAliveChartGuard'
import { QUARTER_LABELS, formatRub, formatRubCompact } from '@/composables/forecasts/format'

const apexchart = defineAsyncComponent(() => import('vue3-apexcharts').then(m => m.default))
const chartAlive = useKeepAliveChartGuard()

const props = defineProps<{
  summary: ForecastSummaryBlock | null | undefined
}>()

const theme = useTheme()
const isDark = computed(() => theme.global.name.value === 'dark')

const contractingQ = computed(() => {
  const arr = props.summary?.contracting_quarters || [0, 0, 0, 0]
  return [0, 1, 2, 3].map(i => Number(arr[i] || 0))
})

const paymentQ = computed(() => {
  const arr = props.summary?.payment_quarters || [0, 0, 0, 0]
  return [0, 1, 2, 3].map(i => Number(arr[i] || 0))
})

const hasData = computed(() =>
  contractingQ.value.some(v => v !== 0) || paymentQ.value.some(v => v !== 0)
)

const chartSeries = computed(() => [
  { name: 'Контрактация', data: contractingQ.value },
  { name: 'Оплата', data: paymentQ.value },
])

const chartOptions = computed(() => {
  const textCol = isDark.value ? '#CBD5E1' : '#475569'
  const gridCol = isDark.value ? 'rgba(255,255,255,0.08)' : '#E2E8F0'
  return {
    chart: {
      type: 'bar',
      toolbar: { show: false },
      background: 'transparent',
      foreColor: textCol,
      fontFamily: 'inherit',
    },
    theme: { mode: isDark.value ? 'dark' : 'light' },
    colors: ['#3B82F6', '#10B981'],
    plotOptions: {
      bar: {
        horizontal: false,
        columnWidth: '52%',
        borderRadius: 4,
      },
    },
    dataLabels: { enabled: false },
    stroke: { show: true, width: 2, colors: ['transparent'] },
    xaxis: {
      categories: [...QUARTER_LABELS],
      axisBorder: { color: gridCol },
      axisTicks: { show: false },
    },
    yaxis: {
      labels: {
        formatter: (val: number) => formatRubCompact(val),
      },
    },
    grid: {
      borderColor: gridCol,
      strokeDashArray: 3,
    },
    legend: { show: false },
    tooltip: {
      theme: isDark.value ? 'dark' : 'light',
      y: {
        formatter: (val: number) => formatRub(val),
      },
    },
  }
})
</script>

<style scoped>
.forecast-chart-card {
  border-radius: 12px;
}
.legend-dot {
  width: 10px;
  height: 10px;
  border-radius: 3px;
  display: inline-block;
}
</style>
