<template>
  <v-sheet
    v-if="audit && audit.items && audit.items.length > 0"
    rounded="lg"
    border
    class="pa-3 mb-4 bg-orange-lighten-5"
    style="border-color: #f59e0b !important;"
  >
    <div class="d-flex align-center justify-space-between flex-wrap ga-2">
      <div class="d-flex align-center ga-2">
        <v-icon color="warning" icon="mdi-alert-circle-outline" />
        <span class="font-weight-bold text-body-2">
          Проверка платёжных реквизитов из таблицы по выписке ({{ audit.issues_count }})
        </span>
      </div>

      <div class="d-flex align-center ga-2">
        <v-btn
          v-if="attachableCandidates.length > 1"
          size="small"
          color="warning"
          variant="flat"
          prepend-icon="mdi-link-variant-plus"
          :loading="batchAttaching"
          @click="attachAllSuggested"
        >
          Привязать все найденные ({{ attachableCandidates.length }})
        </v-btn>
        <v-btn
          size="x-small"
          variant="text"
          :icon="collapsed ? 'mdi-chevron-down' : 'mdi-chevron-up'"
          @click="collapsed = !collapsed"
        />
      </div>
    </div>

    <div class="text-caption text-medium-emphasis mt-1">
      В таблицах формулы ВПР часто дублируют один и тот же апрельский платёж на май и последующие месяцы.
      Ниже сопоставлены реальные платежи из выписки с правильными назначениями и документами-основаниями (актами).
    </div>

    <v-expand-transition>
      <div v-if="!collapsed" class="mt-3 d-flex flex-column ga-2">
        <v-card
          v-for="item in audit.items"
          :key="item.purchase_id"
          variant="outlined"
          class="pa-3 bg-surface"
        >
          <div class="d-flex justify-space-between align-center flex-wrap ga-2 mb-2">
            <div>
              <span class="font-weight-bold text-body-2">
                {{ item.registry_number ? `#${item.registry_number} ` : '' }}{{ item.purchase_subject || 'Закупка #' + item.purchase_id }}
              </span>
              <span v-if="item.contractor_name" class="text-caption text-medium-emphasis ml-2">
                ({{ item.contractor_name }})
              </span>
            </div>
            <div class="d-flex align-center ga-2">
              <v-chip size="x-small" color="warning" variant="tonal">
                {{ discrepancyKindLabel(item.kind) }}
              </v-chip>
              <span class="font-weight-bold text-body-2">
                {{ formatCurrency(item.amount) }} ₽
              </span>
            </div>
          </div>

          <div v-if="item.message" class="text-caption text-error mb-2">
            {{ item.message }}
          </div>

          <div class="d-flex flex-column flex-md-row ga-3">
            <!-- В таблице / сейчас -->
            <v-sheet rounded="md" border class="pa-2 flex-1-1 text-caption bg-grey-lighten-4">
              <div class="font-weight-bold mb-1 text-medium-emphasis">
                В таблице / сейчас
              </div>
              <div>
                <b>ПП:</b>
                <span v-if="item.table_doc_number"> №{{ item.table_doc_number }}</span>
                <span v-else> —</span>
                <span v-if="item.table_doc_date"> от {{ item.table_doc_date }}</span>
              </div>
              <div v-if="item.table_basis_label">
                <b>Основание:</b> {{ item.table_basis_label }}
              </div>
              <div v-if="item.table_purpose" class="text-truncate" :title="item.table_purpose">
                <b>Назначение:</b> {{ item.table_purpose }}
              </div>
            </v-sheet>

            <!-- Кандидат из выписки -->
            <v-sheet
              rounded="md"
              border
              class="pa-2 flex-1-1 text-caption"
              :class="item.suggested_bank_payment ? 'bg-green-lighten-5' : 'bg-grey-lighten-4'"
            >
              <div class="d-flex justify-space-between align-center mb-1">
                <span class="font-weight-bold text-success">
                  Кандидат из выписки
                </span>
                <v-btn
                  v-if="item.suggested_bank_payment"
                  size="x-small"
                  color="success"
                  variant="flat"
                  prepend-icon="mdi-link-variant"
                  :loading="attachingId === item.purchase_id"
                  @click="attachItem(item)"
                >
                  Привязать из выписки
                </v-btn>
              </div>

              <template v-if="item.suggested_bank_payment">
                <div>
                  <b>ПП:</b> №{{ item.suggested_bank_payment.payment_number }}
                  <span v-if="item.suggested_bank_payment.payment_date"> от {{ item.suggested_bank_payment.payment_date }}</span>
                  на {{ formatCurrency(item.suggested_bank_payment.amount) }} ₽
                </div>
                <div v-if="item.suggested_bank_payment.basis_label">
                  <b>Основание:</b> {{ item.suggested_bank_payment.basis_label }}
                </div>
                <div v-if="item.suggested_bank_payment.purpose_text" class="text-truncate" :title="item.suggested_bank_payment.purpose_text">
                  <b>Назначение:</b> {{ item.suggested_bank_payment.purpose_text }}
                </div>
              </template>
              <div v-else class="text-medium-emphasis">
                Подходящая свободная платёжка с правильным основанием пока не найдена в выписке
              </div>
            </v-sheet>
          </div>
        </v-card>
      </div>
    </v-expand-transition>
  </v-sheet>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  type StatementTableAudit,
  type TableAuditDiscrepancy,
  type useSubsidyPaymentControl,
} from '@/composables/subsidies/useSubsidyPaymentControl'
import { formatCurrency } from '@/composables/subsidies/format'
import { useToast } from '@/composables/useToast'
import { describeApiError } from '@/utils/apiErrorMessage'

const props = defineProps<{
  audit?: StatementTableAudit | null
  subsidyId?: number | null
  control: ReturnType<typeof useSubsidyPaymentControl>
}>()

const toast = useToast()
const collapsed = ref(false)
const attachingId = ref<number | null>(null)
const batchAttaching = ref(false)

const attachableCandidates = computed(() => {
  return (props.audit?.items || []).filter(
    (it) => it.suggested_bank_payment && it.suggested_bank_payment.id,
  )
})

function discrepancyKindLabel(kind: string): string {
  switch (kind) {
    case 'duplicate_basis':
      return 'Дубль основания / месяца'
    case 'missing_in_statement':
      return 'Нет в выписке'
    case 'unconfirmed_has_match':
      return 'Есть совпадение в выписке'
    default:
      return kind
  }
}

async function attachItem(item: TableAuditDiscrepancy) {
  if (!props.subsidyId || !item.suggested_bank_payment?.id) return
  attachingId.value = item.purchase_id
  try {
    const res = await props.control.attachPurchase(
      props.subsidyId,
      item.suggested_bank_payment.id,
      item.purchase_id,
    )
    if (res.ok) {
      toast.addToast(`Платёж №${item.suggested_bank_payment.payment_number} успешно привязан`, 'success')
      await props.control.reload()
    }
  } catch (e: any) {
    toast.addToast(describeApiError(e, { fallback: 'Не удалось привязать платёж' }), 'error')
  } finally {
    attachingId.value = null
  }
}

async function attachAllSuggested() {
  if (!props.subsidyId || attachableCandidates.value.length === 0) return
  batchAttaching.value = true
  let successCount = 0
  try {
    for (const item of attachableCandidates.value) {
      if (!item.suggested_bank_payment?.id) continue
      try {
        await props.control.attachPurchase(
          props.subsidyId,
          item.suggested_bank_payment.id,
          item.purchase_id,
        )
        successCount++
      } catch (err) {
        console.error(`Failed to attach purchase ${item.purchase_id}:`, err)
      }
    }
    toast.addToast(`Успешно привязано ${successCount} платежей из выписки`, 'success')
    await props.control.reload()
  } finally {
    batchAttaching.value = false
  }
}
</script>
