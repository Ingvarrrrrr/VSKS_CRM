<template>
  <v-card variant="outlined" class="summary-period-card">
    <div class="d-flex align-center justify-space-between flex-wrap ga-2 pa-3 border-b">
      <div class="d-flex align-center ga-2">
        <v-btn size="x-small" variant="tonal" prepend-icon="mdi-arrow-collapse-vertical" @click="collapseAll">
          Свернуть до кварталов
        </v-btn>
        <v-btn size="x-small" variant="tonal" color="primary" prepend-icon="mdi-arrow-expand-vertical" @click="expandAll">
          Развернуть месяцы
        </v-btn>
      </div>
      <div class="text-caption text-medium-emphasis">Ед. изм.: руб.</div>
    </div>

    <div class="summary-table-wrap">
      <table class="summary-table">
        <thead>
          <tr>
            <th class="col-period">Период</th>
            <th class="col-num">Контрактация за период</th>
            <th class="col-num">Оплата за период</th>
            <th class="col-num">Контрактация (нарастающим)</th>
            <th class="col-num">Оплата (нарастающим)</th>
            <th class="col-num">Неоплачено по контрактам</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="q in enrichedPeriods" :key="`sq-${q.quarter}`">
            <tr class="row-quarter" @click="toggleQuarter(q.quarter)">
              <td class="col-period font-weight-bold">
                <div class="d-flex align-center ga-1">
                  <v-icon :icon="expandedQuarters.has(q.quarter) ? 'mdi-chevron-down' : 'mdi-chevron-right'" size="18" />
                  <span>{{ q.label }}</span>
                </div>
              </td>
              <td class="col-num font-weight-bold text-primary">{{ formatRub(q.contracting) }}</td>
              <td class="col-num font-weight-bold text-success">{{ formatRub(q.payment) }}</td>
              <td class="col-num font-weight-bold text-primary">{{ formatRub(q.cumContracting) }}</td>
              <td class="col-num font-weight-bold text-success">{{ formatRub(q.cumPayment) }}</td>
              <td class="col-num font-weight-bold" :class="gapClass(q.unpaid)">
                {{ formatRub(q.unpaid) }}
              </td>
            </tr>
            <template v-if="expandedQuarters.has(q.quarter)">
              <tr v-for="m in q.months" :key="`sm-${q.quarter}-${m.month}`" class="row-month">
                <td class="col-period pl-8">{{ m.label }}</td>
                <td class="col-num">{{ formatRub(m.contracting) }}</td>
                <td class="col-num">{{ formatRub(m.payment) }}</td>
                <td class="col-num">{{ formatRub(m.cumContracting) }}</td>
                <td class="col-num">{{ formatRub(m.cumPayment) }}</td>
                <td class="col-num" :class="gapClass(m.unpaid)">
                  {{ formatRub(m.unpaid) }}
                </td>
              </tr>
            </template>
          </template>
          <tr v-if="!enrichedPeriods || enrichedPeriods.length === 0">
            <td colspan="6" class="text-center text-medium-emphasis py-8">Нет данных помесячного прогноза</td>
          </tr>
        </tbody>
        <tfoot v-if="enrichedPeriods && enrichedPeriods.length > 0">
          <tr class="row-total">
            <td class="col-period font-weight-bold">ИТОГО ЗА ГОД</td>
            <td class="col-num font-weight-bold text-primary">{{ formatRub(totals.contracting) }}</td>
            <td class="col-num font-weight-bold text-success">{{ formatRub(totals.payment) }}</td>
            <td class="col-num font-weight-bold text-primary">{{ formatRub(totals.contracting) }}</td>
            <td class="col-num font-weight-bold text-success">{{ formatRub(totals.payment) }}</td>
            <td class="col-num font-weight-bold" :class="gapClass(totals.diff)">{{ formatRub(totals.diff) }}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  </v-card>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ForecastPeriodQuarter } from '@/api/forecasts'
import { formatRub } from '@/composables/forecasts/format'

const props = defineProps<{ byPeriod: ForecastPeriodQuarter[] }>()
const expandedQuarters = ref<Set<number>>(new Set([1, 2, 3, 4]))

const enrichedPeriods = computed(() => {
  let cumC = 0
  let cumP = 0
  return (props.byPeriod || []).map(q => {
    const months = (q.months && q.months.length > 0)
      ? q.months.map(m => {
          cumC += m.contracting || 0
          cumP += m.payment || 0
          return {
            ...m,
            cumContracting: cumC,
            cumPayment: cumP,
            unpaid: cumC - cumP,
          }
        })
      : (() => {
          cumC += q.contracting || 0
          cumP += q.payment || 0
          return []
        })()
    return {
      ...q,
      cumContracting: cumC,
      cumPayment: cumP,
      unpaid: cumC - cumP,
      months,
    }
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
  expandedQuarters.value = new Set((props.byPeriod || []).map(q => q.quarter))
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
  padding: 10px 14px;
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
  padding: 8px 14px;
  border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.07);
}
.row-quarter { cursor: pointer; background: rgba(var(--v-theme-primary), 0.06); }
.row-quarter:hover { background: rgba(var(--v-theme-primary), 0.11); }
.row-month:hover { background: rgba(var(--v-theme-on-surface), 0.03); }
.row-total td {
  background: rgba(var(--v-theme-on-surface), 0.06);
  border-top: 2px solid rgba(var(--v-theme-on-surface), 0.15);
  border-bottom: none;
}
.col-period { min-width: 240px; }
</style>
