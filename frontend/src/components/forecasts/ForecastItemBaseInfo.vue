<template>
  <v-tooltip location="right" max-width="440">
    <template #activator="{ props: tip }">
      <div v-bind="tip" class="item-base-badge mt-1 d-inline-flex align-center ga-1">
        <v-icon icon="mdi-scale-balance" size="13" color="primary" />
        <span class="item-base-badge__text text-truncate">
          {{ comparison.explanation || 'Сравнение с базой Q1–Q4' }}
        </span>
      </div>
    </template>

    <div class="text-caption">
      <div class="font-weight-bold mb-1">Обоснование и сравнение с базой прошлых лет</div>
      <div v-if="comparison.base_annual_amount > 0" class="mb-1">
        Базовый годовой объём: <strong>{{ formatRub(comparison.base_annual_amount) }}</strong>
      </div>
      <div v-if="comparison.explanation" class="mb-2">{{ comparison.explanation }}</div>

      <table class="mini-q-table">
        <thead>
          <tr>
            <th>Кв.</th>
            <th>Контр. (Прогноз / База)</th>
            <th>Опл. (Прогноз / База)</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="qi in 4" :key="qi">
            <td class="font-weight-bold">Q{{ qi }}</td>
            <td>
              {{ formatPctValue(comparison.forecast_q_contracting_pct?.[qi - 1]) }}
              <span class="opacity-75">/ {{ formatPctValue(comparison.base_q_contracting_pct?.[qi - 1]) }}</span>
            </td>
            <td>
              {{ formatPctValue(comparison.forecast_q_payment_pct?.[qi - 1]) }}
              <span class="opacity-75">/ {{ formatPctValue(comparison.base_q_payment_pct?.[qi - 1]) }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </v-tooltip>
</template>

<script setup lang="ts">
import type { BaseItemComparison } from '@/api/forecasts'
import { formatPctValue, formatRub } from '@/composables/forecasts/format'

defineProps<{
  comparison: BaseItemComparison
}>()
</script>

<style scoped>
.item-base-badge {
  max-width: 170px;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(var(--v-theme-primary), 0.08);
  color: rgb(var(--v-theme-primary));
  font-size: 11px;
  line-height: 1.3;
  cursor: help;
}
.item-base-badge__text {
  max-width: 145px;
  display: inline-block;
}
.mini-q-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.mini-q-table th,
.mini-q-table td {
  padding: 2px 6px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.16);
  text-align: right;
}
.mini-q-table th:first-child,
.mini-q-table td:first-child {
  text-align: left;
}
</style>
