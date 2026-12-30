<template>
  <v-tooltip v-if="mismatch" location="top" max-width="400">
    <template #activator="{ props: samTp }">
      <v-chip v-bind="samTp" size="x-small" color="error" variant="flat">
        <v-icon icon="mdi-alert-decagram" size="12" class="mr-1" />
        Не та статья
        <template v-if="(mismatch.mismatch_count ?? 0) > 1">
          ({{ mismatch.mismatch_count }})
        </template>
      </v-chip>
    </template>
    <div class="text-caption font-weight-bold mb-1">
      Несоответствие статьи расходов ({{ mismatch.status === 'kind_mismatch' ? '200 ↔ 300' : 'код статьи' }})
    </div>
    <div class="text-caption mb-1">{{ mismatch.message }}</div>
    <div class="text-caption">
      <b>План:</b> {{ mismatch.plan_code || 'не указан' }}
      <template v-if="mismatch.plan_feo_name"> — {{ mismatch.plan_feo_name }}</template>
    </div>
    <div class="text-caption">
      <b>Выписка Scroller:</b> {{ mismatch.statement_code_short || mismatch.statement_code || '—' }}
      <template v-if="mismatch.statement_expense_name"> — {{ mismatch.statement_expense_name }}</template>
    </div>
    <div v-if="mismatch.payment_number" class="text-caption mt-1">
      П/п №{{ mismatch.payment_number }}
      <template v-if="mismatch.payment_date"> от {{ fmtControlDate(mismatch.payment_date) }}</template>
    </div>
  </v-tooltip>
</template>

<script setup lang="ts">
import type { StatementArticleMismatch } from '@/composables/orders/ordersTypes'
import { fmtControlDate } from '@/utils/paymentNumberSort'

defineProps<{
  mismatch?: StatementArticleMismatch | null
}>()
</script>
