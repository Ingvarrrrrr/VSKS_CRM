<template>
  <div v-if="focus.hasAnyFocus.value" class="gl-focus-banner">
    <div class="d-flex align-center ga-2 flex-wrap">
      <v-icon icon="mdi-crosshairs-gps" size="16" color="primary" />
      <span class="font-weight-medium">Фокус: {{ label }}</span>
      <span class="gl-muted">— связанные показатели подсвечены, остальные приглушены</span>
    </div>
    <v-btn
      size="x-small"
      variant="tonal"
      color="primary"
      prepend-icon="mdi-close"
      @click="focus.clearFocus()"
    >
      Сбросить
    </v-btn>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { DashboardCrossFocus } from '@/composables/dashboard/useDashboardCrossFocus'
import type { SubsidyMetricItem } from '@/composables/dashboard/useDashboardLayoutMetrics'
import { purchaseMethodLabel } from '@/constants/purchaseStatus'
import { MONTH_LABELS_SHORT } from '@/composables/dashboard/useDashboardLayoutMetrics'

const STAGE_TITLES: Record<string, string> = {
  budget: 'Бюджет ФЭО',
  plan: 'План-График',
  ordered: 'Заказано',
  contracts: 'Договоры',
  delivered: 'Поставлено',
  paid: 'Оплачено',
  unpaid: 'Поставлено, не оплачено',
  free: 'Свободно',
  economy: 'Экономия',
  redistributable: 'К перераспределению',
}

const props = defineProps<{
  focus: DashboardCrossFocus
  subsidies: SubsidyMetricItem[]
}>()

const label = computed(() => {
  const f = props.focus
  if (f.activeSubsidyId.value != null) {
    const s = props.subsidies.find(x => x.id === f.activeSubsidyId.value)
    if (s) return s.name
  }
  if (f.hoveredStage.value) return STAGE_TITLES[f.hoveredStage.value] || f.hoveredStage.value
  if (f.hoveredMethod.value) {
    return f.hoveredMethod.value === 'unknown'
      ? 'Не указано'
      : (purchaseMethodLabel(f.hoveredMethod.value) || f.hoveredMethod.value)
  }
  if (f.hoveredMonth.value != null) {
    return MONTH_LABELS_SHORT[f.hoveredMonth.value - 1] || `Месяц ${f.hoveredMonth.value}`
  }
  return 'Выбранный элемент'
})
</script>
