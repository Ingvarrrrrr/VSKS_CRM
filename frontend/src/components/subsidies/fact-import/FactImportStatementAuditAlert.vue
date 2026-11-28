<template>
  <v-alert
    v-if="audit && audit.checked_count > 0"
    :type="audit.suspect_count > 0 ? 'warning' : 'success'"
    variant="tonal"
    density="compact"
    class="mb-3"
    :icon="audit.suspect_count > 0 ? 'mdi-alert-circle-check-outline' : 'mdi-check-decagram-outline'"
  >
    <div class="d-flex align-center justify-space-between flex-wrap ga-2">
      <div class="text-body-2">
        <span class="font-weight-bold">
          {{ audit.suspect_count > 0 ? 'Проверка реквизитов платёжек по выписке:' : 'Реквизиты платёжек подтверждены по выписке:' }}
        </span>
        проверено {{ audit.checked_count }},
        подтверждено по выписке {{ audit.verified_count }}
        <template v-if="audit.suspect_count > 0">
          , <span class="text-error font-weight-bold">требуют внимания: {{ audit.suspect_count }}</span>
        </template>
      </div>
      <v-btn
        v-if="audit.issues.length > 0"
        size="x-small"
        variant="text"
        :append-icon="expanded ? 'mdi-chevron-up' : 'mdi-chevron-down'"
        @click="expanded = !expanded"
      >
        {{ expanded ? 'Скрыть детали' : `Показать замечания (${audit.issues.length})` }}
      </v-btn>
    </div>

    <div v-if="audit.suspect_count > 0 && !expanded" class="text-caption text-medium-emphasis mt-1">
      В таблицах формулы ВПР могут дублировать одну платёжку на несколько месяцев. GALA проверила соответствие назначений и оснований платежей.
    </div>

    <v-expand-transition>
      <div v-if="expanded && audit.issues.length > 0" class="mt-2 pt-2" style="border-top: 1px dashed rgba(0,0,0,0.12);">
        <div class="d-flex flex-column ga-2">
          <v-sheet
            v-for="(issue, idx) in audit.issues"
            :key="idx"
            rounded="md"
            border
            class="pa-2 bg-surface text-caption"
          >
            <div class="d-flex align-center justify-space-between flex-wrap ga-2">
              <div>
                <v-chip size="x-small" color="warning" variant="flat" class="mr-1">
                  Строка {{ issue.row }}
                </v-chip>
                <span class="font-weight-medium">{{ issue.message }}</span>
              </div>
              <v-chip size="x-small" variant="tonal" color="grey-darken-1">
                {{ issueKindLabel(issue.kind) }}
              </v-chip>
            </div>

            <!-- Что в таблице -->
            <div class="mt-1 pl-2 text-medium-emphasis" style="border-left: 2px solid rgba(0,0,0,0.15);">
              <div>
                <b>В таблице:</b>
                <span v-if="issue.sheet_doc_number"> ПП №{{ issue.sheet_doc_number }}</span>
                <span v-if="issue.sheet_doc_date"> от {{ issue.sheet_doc_date }}</span>
                <span v-if="issue.sheet_basis"> · основание: {{ issue.sheet_basis }}</span>
              </div>
              <div v-if="issue.sheet_purpose" class="text-truncate" :title="issue.sheet_purpose">
                Назначение: {{ issue.sheet_purpose }}
              </div>
            </div>

            <!-- Подсказка из выписки -->
            <v-alert
              v-if="issue.suggested_bank_payment"
              type="success"
              variant="tonal"
              density="compact"
              icon="mdi-lightbulb-on-outline"
              class="mt-2 mb-0 pa-2 text-caption"
            >
              <div class="font-weight-medium text-success">
                В выписке найдена свободная платёжка: ПП №{{ issue.suggested_bank_payment.payment_number }}
                <span v-if="issue.suggested_bank_payment.payment_date"> от {{ issue.suggested_bank_payment.payment_date }}</span>
                на {{ formatCurrency(issue.suggested_bank_payment.amount) }} ₽
                <span v-if="issue.suggested_bank_payment.basis_label"> (основание: {{ issue.suggested_bank_payment.basis_label }})</span>
              </div>
              <div v-if="issue.suggested_bank_payment.purpose_text" class="text-caption text-truncate" :title="issue.suggested_bank_payment.purpose_text">
                {{ issue.suggested_bank_payment.purpose_text }}
              </div>
              <div class="text-caption text-medium-emphasis mt-1">
                После импорта GALA привяжет её при сверке, ошибочный дубль из таблицы не будет зафиксирован.
              </div>
            </v-alert>
          </v-sheet>
        </div>
      </div>
    </v-expand-transition>
  </v-alert>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import type { FactStatementAuditSummary } from '@/composables/subsidies/factImportHelpers'
import { formatCurrency } from '@/composables/subsidies/format'

defineProps<{
  audit?: FactStatementAuditSummary | null
}>()

const expanded = ref(false)

function issueKindLabel(kind: string): string {
  switch (kind) {
    case 'sheet_payment_duplicate':
      return 'Дубль платежа / ВПР'
    case 'sheet_payment_period_mismatch':
      return 'Несовпадение периода'
    case 'statement_not_found':
      return 'Нет в выписке'
    case 'statement_already_used':
      return 'Платёжка уже занята'
    default:
      return kind
  }
}
</script>
