<template>
  <v-card variant="outlined" class="period-card">
    <div class="d-flex align-center justify-space-between flex-wrap ga-2 pa-3 border-b">
      <div class="d-flex align-center flex-wrap ga-2">
        <v-btn size="x-small" variant="tonal" prepend-icon="mdi-arrow-collapse-vertical" @click="collapseToQuarters">
          Свернуть до кварталов
        </v-btn>
        <v-btn size="x-small" variant="tonal" prepend-icon="mdi-calendar-month" @click="expandToMonths">
          До месяцев
        </v-btn>
        <v-btn size="x-small" variant="tonal" color="primary" prepend-icon="mdi-arrow-expand-vertical" @click="expandAll">
          Развернуть всё
        </v-btn>
      </div>
      <div class="d-flex align-center flex-wrap ga-2">
        <v-btn-toggle v-model="typeFilter" density="compact" mandatory variant="outlined" color="primary" style="height:28px">
          <v-btn size="x-small" value="all">Все типы</v-btn>
          <v-btn size="x-small" value="goods">Товары</v-btn>
          <v-btn size="x-small" value="services">Услуги</v-btn>
        </v-btn-toggle>
        <v-text-field
          v-model="searchQuery"
          placeholder="Поиск статьи или кода..."
          prepend-inner-icon="mdi-magnify"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          style="min-width: 220px"
        />
      </div>
    </div>

    <div class="period-table-wrap">
      <table class="period-table">
        <thead>
          <tr>
            <th class="col-period">Период / Категория / Статья</th>
            <th class="col-type">Тип (Товар/Услуга)</th>
            <th class="col-num">Плановая контрактация</th>
            <th class="col-num">Плановая оплата</th>
            <th class="col-num">Накопительный разрыв</th>
            <th class="col-reason">Основа расчёта</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="q in byPeriod" :key="`q-${q.quarter}`">
            <!-- Уровень 1: Квартал -->
            <tr class="row-quarter" @click="toggleQuarter(q.quarter)">
              <td class="col-period font-weight-bold">
                <div class="d-flex align-center ga-1">
                  <v-icon
                    :icon="expandedQuarters.has(q.quarter) ? 'mdi-chevron-down' : 'mdi-chevron-right'"
                    size="18"
                  />
                  <span>{{ q.label }}</span>
                  <v-chip size="x-small" variant="tonal" color="primary" class="ml-1">
                    {{ q.months.length }} мес.
                  </v-chip>
                </div>
              </td>
              <td class="col-type text-medium-emphasis">—</td>
              <td class="col-num font-weight-bold text-primary">{{ formatRub(q.contracting) }}</td>
              <td class="col-num font-weight-bold text-success">{{ formatRub(q.payment) }}</td>
              <td class="col-num font-weight-bold" :class="gapClass(q.cumulative_gap)">
                {{ formatRub(q.cumulative_gap) }}
              </td>
              <td class="col-reason text-caption text-medium-emphasis">Итог за {{ q.label }}</td>
            </tr>

            <!-- Уровень 2: Месяцы -->
            <template v-if="expandedQuarters.has(q.quarter)">
              <template v-for="m in q.months" :key="`m-${q.quarter}-${m.month}`">
                <tr class="row-month" @click="toggleMonth(m.month)">
                  <td class="col-period font-weight-medium pl-7">
                    <div class="d-flex align-center ga-1">
                      <v-icon
                        :icon="expandedMonths.has(m.month) ? 'mdi-chevron-down' : 'mdi-chevron-right'"
                        size="16"
                      />
                      <span>{{ m.label }}</span>
                      <span class="text-caption text-medium-emphasis ml-1">
                        ({{ filteredMonthItems(m).length }})
                      </span>
                    </div>
                  </td>
                  <td class="col-type text-medium-emphasis">—</td>
                  <td class="col-num font-weight-medium">{{ formatRub(m.contracting) }}</td>
                  <td class="col-num font-weight-medium">{{ formatRub(m.payment) }}</td>
                  <td class="col-num" :class="gapClass(m.cumulative_gap)">
                    {{ formatRub(m.cumulative_gap) }}
                  </td>
                  <td class="col-reason text-caption text-medium-emphasis">Помесячный итог</td>
                </tr>

                <!-- Уровень 3: Статьи ФЭО -->
                <template v-if="expandedMonths.has(m.month)">
                  <tr v-if="filteredMonthItems(m).length === 0" class="row-empty">
                    <td colspan="6" class="text-center text-caption text-medium-emphasis py-2">
                      Нет расходов в этом месяце по текущему фильтру
                    </td>
                  </tr>
                  <tr
                    v-for="item in filteredMonthItems(m)"
                    :key="`item-${m.month}-${item.item_id}`"
                    class="row-item"
                  >
                    <td class="col-period pl-12">
                      <div class="d-flex flex-column">
                        <span class="text-body-2">
                          <span v-if="item.code" class="text-caption text-medium-emphasis mr-1">{{ item.code }}</span>
                          {{ item.name }}
                        </span>
                        <span v-if="item.parent_name" class="text-caption text-medium-emphasis">
                          {{ item.parent_name }}
                        </span>
                      </div>
                    </td>
                    <td class="col-type">
                      <v-chip
                        size="x-small"
                        variant="tonal"
                        :color="ITEM_TYPE_COLORS[item.item_type] || 'grey'"
                      >
                        {{ ITEM_TYPE_LABELS[item.item_type] || item.item_type }}
                      </v-chip>
                    </td>
                    <td class="col-num">{{ formatRub(item.contracting) }}</td>
                    <td class="col-num">{{ formatRub(item.payment) }}</td>
                    <td class="col-num text-medium-emphasis">—</td>
                    <td class="col-reason">
                      <div class="d-flex align-center ga-1 flex-wrap">
                        <v-chip size="x-small" variant="outlined">
                          {{ MODE_LABELS[item.mode] || item.mode }}
                        </v-chip>
                        <span
                          v-if="item.match_reason"
                          class="text-caption text-medium-emphasis text-truncate"
                          style="max-width: 260px"
                          :title="item.match_reason"
                        >
                          {{ item.match_reason }}
                        </span>
                      </div>
                    </td>
                  </tr>
                </template>
              </template>
            </template>
          </template>

          <tr v-if="!byPeriod || byPeriod.length === 0">
            <td colspan="6" class="text-center text-medium-emphasis py-8">
              Нет данных помесячного прогноза
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </v-card>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import type { ForecastPeriodItem, ForecastPeriodMonth, ForecastPeriodQuarter } from '@/api/forecasts'
import {
  ITEM_TYPE_COLORS,
  ITEM_TYPE_LABELS,
  MODE_LABELS,
  formatRub,
} from '@/composables/forecasts/format'

const props = defineProps<{
  byPeriod: ForecastPeriodQuarter[]
}>()

const expandedQuarters = ref<Set<number>>(new Set([1, 2, 3, 4]))
const expandedMonths = ref<Set<number>>(new Set())
const typeFilter = ref<'all' | 'goods' | 'services'>('all')
const searchQuery = ref('')

watch(
  () => props.byPeriod,
  (quarters) => {
    if (quarters && quarters.length > 0 && expandedQuarters.value.size === 0) {
      expandedQuarters.value = new Set(quarters.map(q => q.quarter))
    }
  },
  { immediate: true },
)

function toggleQuarter(q: number) {
  const next = new Set(expandedQuarters.value)
  if (next.has(q)) next.delete(q)
  else next.add(q)
  expandedQuarters.value = next
}

function toggleMonth(m: number) {
  const next = new Set(expandedMonths.value)
  if (next.has(m)) next.delete(m)
  else next.add(m)
  expandedMonths.value = next
}

function collapseToQuarters() {
  expandedQuarters.value = new Set()
  expandedMonths.value = new Set()
}

function expandToMonths() {
  expandedQuarters.value = new Set(props.byPeriod.map(q => q.quarter))
  expandedMonths.value = new Set()
}

function expandAll() {
  expandedQuarters.value = new Set(props.byPeriod.map(q => q.quarter))
  const mIds: number[] = []
  for (const q of props.byPeriod) {
    for (const m of q.months) mIds.push(m.month)
  }
  expandedMonths.value = new Set(mIds)
}

function filteredMonthItems(month: ForecastPeriodMonth): ForecastPeriodItem[] {
  const q = (searchQuery.value || '').trim().toLowerCase()
  return (month.items || []).filter((item) => {
    if (typeFilter.value !== 'all' && item.item_type !== typeFilter.value) return false
    if (!q) return true
    const hay = `${item.code || ''} ${item.name} ${item.parent_name || ''}`.toLowerCase()
    return hay.includes(q)
  })
}

function gapClass(gap: number): string {
  if (gap > 0.5) return 'text-warning'
  if (gap < -0.5) return 'text-error'
  return 'text-medium-emphasis'
}
</script>

<style scoped>
.period-card {
  border-radius: 12px;
  overflow: hidden;
}
.period-table-wrap {
  overflow-x: auto;
  max-height: 70vh;
}
.period-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.period-table th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: rgb(var(--v-theme-surface));
  border-bottom: 2px solid rgba(var(--v-theme-on-surface), 0.12);
  padding: 10px 12px;
  text-align: left;
  font-weight: 600;
  font-size: 12px;
  white-space: nowrap;
}
.period-table th.col-num,
.period-table td.col-num {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.period-table td {
  padding: 8px 12px;
  border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.07);
}
.row-quarter {
  cursor: pointer;
  background: rgba(var(--v-theme-primary), 0.06);
}
.row-quarter:hover {
  background: rgba(var(--v-theme-primary), 0.11);
}
.row-month {
  cursor: pointer;
  background: rgba(var(--v-theme-on-surface), 0.025);
}
.row-month:hover {
  background: rgba(var(--v-theme-on-surface), 0.055);
}
.row-item:hover {
  background: rgba(var(--v-theme-on-surface), 0.03);
}
.col-period {
  min-width: 280px;
}
.col-type {
  width: 110px;
}
.col-reason {
  min-width: 220px;
}
</style>
