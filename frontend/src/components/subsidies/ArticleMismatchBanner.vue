<template>
  <template v-if="summary && (hasCritical || hasMissingPlanCode)">
    <!-- Критичный баннер несоответствия статей (Scroller ↔ План ФЭО) -->
    <v-alert
      v-if="hasCritical"
      type="error"
      variant="tonal"
      density="compact"
      class="mb-3"
      icon="mdi-alert-decagram"
    >
      <div class="d-flex align-center justify-space-between flex-wrap gap-2">
        <div class="text-body-2 font-weight-bold">
          <template v-if="summary.mismatch_count > 0">
            Несоответствие статей расходов (Scroller ↔ План):
            {{ summary.mismatch_count }} {{ pluralPayment(summary.mismatch_count) }}
            на сумму {{ formatCurrency(summary.mismatch_total) }}
          </template>
          <template v-else>
            Несоответствие статей расходов (Scroller ↔ План):
            {{ summary.suspect_not_reconciled_count }} подозрительных
            {{ pluralPayment(summary.suspect_not_reconciled_count) }} по несверяемым статьям
            на сумму {{ formatCurrency(summary.suspect_not_reconciled_total) }}
          </template>
        </div>

        <v-btn
          v-if="flows.length > 5"
          size="x-small"
          variant="text"
          color="error"
          :append-icon="showFlows ? 'mdi-chevron-up' : 'mdi-chevron-down'"
          @click="showFlows = !showFlows"
        >
          {{ showFlows ? 'Скрыть перетоки' : `Перетоки (${flows.length})` }}
        </v-btn>
      </div>

      <div
        v-if="summary.mismatch_count > 0 && summary.suspect_not_reconciled_count > 0"
        class="text-caption mt-1"
      >
        + {{ summary.suspect_not_reconciled_count }} подозрительных по несверяемым статьям
        на сумму {{ formatCurrency(summary.suspect_not_reconciled_total) }}
      </div>

      <div v-if="summary.plan_code_missing_count > 0" class="text-caption mt-1">
        + у {{ summary.plan_code_missing_count }} привязанных платежей в плане ФЭО не указан код
        ({{ formatCurrency(summary.plan_code_missing_total) }}) — точная сверка невозможна
      </div>

      <!-- Мини-таблица перетоков статей -->
      <v-expand-transition>
        <div v-if="flows.length && showFlows" class="mt-2 mismatch-flows-wrap">
          <v-table density="compact" class="mismatch-flows-table">
            <thead>
              <tr>
                <th>План (статья / код)</th>
                <th style="width: 24px"></th>
                <th>Выписка Scroller (код / статья)</th>
                <th class="text-right">Кол-во</th>
                <th class="text-right">Сумма</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(f, idx) in flows" :key="idx">
                <td>
                  <span v-if="f.plan_code" class="font-weight-bold mr-1">{{ f.plan_code }}</span>
                  <span>{{ f.plan_feo_name || (f.plan_code ? '' : 'Не указана в плане') }}</span>
                </td>
                <td class="text-center text-medium-emphasis">→</td>
                <td>
                  <span v-if="f.statement_code" class="font-weight-bold mr-1">{{ f.statement_code }}</span>
                  <span>{{ f.statement_expense_name || '—' }}</span>
                  <v-chip
                    size="x-small"
                    :color="flowStatusColor(f.status)"
                    variant="tonal"
                    class="ml-1"
                  >
                    {{ flowStatusLabel(f.status) }}
                  </v-chip>
                </td>
                <td class="text-right text-no-wrap">{{ f.count }}</td>
                <td class="text-right text-no-wrap font-weight-bold">{{ formatCurrency(f.total) }}</td>
              </tr>
            </tbody>
          </v-table>
        </div>
      </v-expand-transition>

      <div class="d-flex flex-wrap gap-2 mt-2">
        <v-btn
          size="x-small"
          color="error"
          variant="flat"
          prepend-icon="mdi-clipboard-alert-outline"
          @click="emit('go-control-sheet', 'code_errors')"
        >
          Показать в Контрольном листе
        </v-btn>
        <v-btn
          size="x-small"
          color="error"
          variant="outlined"
          prepend-icon="mdi-format-list-bulleted"
          @click="emit('go-rows', 'article_mismatch')"
        >
          Показать в Платёжках
        </v-btn>
      </div>
    </v-alert>

    <!-- Некритичная плашка: есть привязанные платежи без кода в плане ФЭО -->
    <v-alert
      v-else-if="hasMissingPlanCode"
      type="warning"
      variant="tonal"
      density="compact"
      class="mb-3"
      icon="mdi-help-circle-outline"
    >
      <div class="d-flex align-center justify-space-between flex-wrap gap-2">
        <span class="text-body-2">
          У {{ summary.plan_code_missing_count }} привязанных платежей в плане ФЭО не указан
          казначейский код — точная сверка статьи невозможна
        </span>
        <v-btn
          size="x-small"
          color="amber-darken-3"
          variant="tonal"
          prepend-icon="mdi-clipboard-search-outline"
          @click="emit('go-control-sheet', 'plan_code_missing')"
        >
          Показать в Контрольном листе
        </v-btn>
      </div>
    </v-alert>
  </template>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type {
  ArticleMismatchFlow,
  ArticleMismatchesSummary,
} from '@/composables/subsidies/paymentControlTypes'
import { formatCurrency } from '@/composables/subsidies/format'

const props = defineProps<{
  summary: ArticleMismatchesSummary | null | undefined
}>()

const emit = defineEmits<{
  (e: 'go-control-sheet', filter: 'code_errors' | 'plan_code_missing'): void
  (e: 'go-rows', filter: 'article_mismatch'): void
}>()

const hasCritical = computed(() => {
  const s = props.summary
  return !!s && ((s.mismatch_count || 0) > 0 || (s.suspect_not_reconciled_count || 0) > 0)
})

const hasMissingPlanCode = computed(() => (props.summary?.plan_code_missing_count || 0) > 0)
const flows = computed(() => props.summary?.flows || [])

const showFlows = ref(true)
watch(() => flows.value.length, (len) => {
  showFlows.value = len <= 5
}, { immediate: true })

function pluralPayment(n: number): string {
  const mod10 = n % 10
  const mod100 = n % 100
  if (mod10 === 1 && mod100 !== 11) return 'платёж'
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return 'платежа'
  return 'платежей'
}

function flowStatusLabel(st: ArticleMismatchFlow['status']): string {
  if (st === 'kind_mismatch') return '200 ↔ 300'
  if (st === 'suspect_non_reconciled') return 'Несверяемая'
  return 'Код'
}

function flowStatusColor(st: ArticleMismatchFlow['status']): string {
  if (st === 'kind_mismatch' || st === 'suspect_non_reconciled') return 'error'
  return 'deep-orange'
}
</script>

<style scoped>
.mismatch-flows-wrap {
  border-radius: 6px;
  overflow-x: auto;
  background: rgba(255, 255, 255, 0.72);
  border: 1px solid rgba(211, 47, 47, 0.2);
}
.mismatch-flows-table {
  background: transparent !important;
  font-size: 12px;
}
.mismatch-flows-table th,
.mismatch-flows-table td {
  padding: 4px 8px !important;
  height: auto !important;
}
</style>
