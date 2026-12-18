<template>
  <div class="base-pct-cell">
    <v-tooltip v-if="years.length > 0 && breakdownText" location="top" max-width="340">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="d-inline-flex flex-column align-end cursor-help">
          <span :class="bold ? 'font-weight-bold' : 'font-weight-medium'">
            {{ formatPctValue(avgPct) }}
          </span>
          <span v-if="years.length > 1" class="base-years-sub">
            {{ breakdownText }}
          </span>
        </div>
      </template>
      <div class="text-caption">
        <div class="font-weight-bold mb-1">База по годам (среднее: {{ formatPctValue(avgPct) }})</div>
        <div v-for="y in sortedYears" :key="y.subsidy_id" class="d-flex justify-space-between ga-3">
          <span>
            {{ y.year }} ({{ y.name }}, вес {{ Math.round(y.weight * 100) }}%, {{ formatBaseSourceLabel(y.base_source) }}):
          </span>
          <span class="font-weight-bold">
            {{ formatPctValue(byYear?.[String(y.year)]) }}
          </span>
        </div>
      </div>
    </v-tooltip>
    <span v-else :class="bold ? 'font-weight-bold' : ''">
      {{ formatPctValue(avgPct) }}
    </span>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { BaseYearMeta } from '@/api/forecasts'
import { formatBaseSourceLabel, formatBaseYearsBreakdown, formatPctValue } from '@/composables/forecasts/format'

const props = defineProps<{
  avgPct: number | null | undefined
  byYear: Record<string, number> | null | undefined
  years: BaseYearMeta[]
  bold?: boolean
}>()

const sortedYears = computed(() => [...(props.years || [])].sort((a, b) => a.year - b.year))
const breakdownText = computed(() => formatBaseYearsBreakdown(props.byYear, props.years))
</script>

<style scoped>
.base-pct-cell {
  display: inline-block;
  line-height: 1.25;
}
.base-years-sub {
  font-size: 10.5px;
  color: rgba(var(--v-theme-on-surface), 0.62);
  white-space: nowrap;
  margin-top: 1px;
}
.cursor-help {
  cursor: help;
}
</style>
