<template>
  <v-dialog
    :model-value="modelValue"
    max-width="760"
    :fullscreen="mobile"
    scrollable
    persistent
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
  >
    <v-card>
      <v-card-title class="d-flex align-center text-subtitle-1 font-weight-bold px-4 pt-4">
        <v-icon icon="mdi-cart-arrow-down" color="teal" class="mr-2" />
        <span>Добавить в закупку ({{ editableRows.length }} поз.)</span>
        <v-spacer />
        <v-btn icon="mdi-close" variant="text" size="small" :disabled="submitting" @click="close" />
      </v-card-title>

      <v-card-text class="px-4 pb-4" style="max-height: 75vh">
        <v-alert type="info" variant="tonal" density="compact" class="mb-3" icon="mdi-information-outline">
          Выберите закупку — выбранные позиции из плана добавятся в её состав, а сумма закупки пересчитается. Можно перенести часть количества — остаток останется в плане для других закупок. Если закупка уже в работе, она автоматически отправится на пересогласование.
        </v-alert>

        <v-alert v-if="skippedCount && skippedCount > 0" type="warning" variant="tonal" density="compact" class="mb-3">
          {{ formatAppendSkippedMessage(skippedCount) }}
        </v-alert>

        <v-alert v-if="loadError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ loadError }}
          <template #append>
            <v-btn size="small" variant="text" color="error" @click="loadPurchases">Повторить</v-btn>
          </template>
        </v-alert>

        <div class="text-caption font-weight-medium mb-1">Целевая закупка</div>
        <v-autocomplete
          v-model="selectedPurchaseId"
          :items="purchaseOptions"
          :loading="loadingPurchases"
          :custom-filter="filterPurchase"
          item-title="displayTitle"
          item-value="id"
          placeholder="Поиск по номеру, названию или контрагенту…"
          variant="outlined"
          density="compact"
          clearable
          hide-details
          no-data-text="Нет доступных закупок для добавления"
          class="mb-3 append-purchase-select"
        >
          <template #selection="{ item }">
            <div class="d-flex align-center justify-space-between append-selection-row">
              <span class="text-body-2 font-weight-medium text-truncate" style="min-width: 0; flex: 1">{{ item.raw.displayTitle }}</span>
              <v-chip size="x-small" variant="flat" :color="purchaseStatusColor(item.raw.status)" style="flex-shrink: 0">
                {{ item.raw.status === 'planned' ? 'Запланирована' : (purchaseStatusLabel(item.raw.status) || item.raw.status) }}
              </v-chip>
            </div>
          </template>
          <template #item="{ props: itemProps, item }">
            <v-list-item v-bind="itemProps" title="">
              <div class="d-flex align-center justify-space-between" style="gap: 8px">
                <div style="min-width: 0; flex: 1">
                  <div class="text-body-2 font-weight-medium">{{ item.raw.displayTitle }}</div>
                  <div class="text-caption text-medium-emphasis">
                    {{ item.raw.contractorName || 'Контрагент не указан' }}
                    <template v-if="item.raw.amount > 0"> · {{ formatCurrency(item.raw.amount) }}</template>
                  </div>
                </div>
                <v-chip size="x-small" variant="flat" :color="purchaseStatusColor(item.raw.status)" style="flex-shrink: 0">
                  {{ item.raw.status === 'planned' ? 'Запланирована' : (purchaseStatusLabel(item.raw.status) || item.raw.status) }}
                </v-chip>
              </div>
            </v-list-item>
          </template>
        </v-autocomplete>

        <div class="text-caption font-weight-medium text-medium-emphasis mb-2">
          Выбранные плановые позиции (можно указать часть количества — остаток останется в плане для других закупок):
        </div>

        <div class="append-items-wrap">
          <table class="append-items-table">
            <thead>
              <tr>
                <th>Позиция</th>
                <th class="text-right" style="width: 145px">Остаток плана</th>
                <th class="text-right" style="width: 150px">Перенести кол-во</th>
                <th class="text-right" style="width: 135px">Цена / Сумма</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in editableRows" :key="row.feo_planned_item_id">
                <td>
                  <div class="font-weight-medium">{{ row.name }}</div>
                </td>
                <td class="text-right text-medium-emphasis">
                  <div>{{ row.residual_quantity }} {{ row.unit || 'шт' }}</div>
                  <div v-if="row.residual_amount != null && Number(row.residual_amount) > 0" class="text-caption">
                    {{ formatCurrency(row.residual_amount) }}
                  </div>
                </td>
                <td class="text-right">
                  <v-text-field
                    v-model.number="row.quantity"
                    type="number"
                    step="any"
                    min="0.0001"
                    :max="row.residual_quantity ?? undefined"
                    density="compact"
                    variant="outlined"
                    hide-details="auto"
                    :error="Boolean(qtyError(row))"
                    :error-messages="qtyError(row)"
                    :suffix="row.unit || undefined"
                    class="append-qty-input"
                  />
                </td>
                <td class="text-right">
                  <div class="text-caption text-medium-emphasis">
                    {{ formatCurrency(Number(row.unit_price || 0)) }} / {{ row.unit || 'шт' }}
                  </div>
                  <div class="font-weight-medium">
                    {{ formatCurrency((Number(row.quantity) || 0) * Number(row.unit_price || 0)) }}
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <v-alert v-if="submitError" type="error" variant="tonal" density="compact" class="mt-3">
          {{ submitError }}
        </v-alert>
      </v-card-text>

      <v-card-actions class="px-4 pb-4">
        <v-spacer />
        <v-btn variant="text" :disabled="submitting" @click="close">Отмена</v-btn>
        <v-btn
          color="teal"
          variant="flat"
          prepend-icon="mdi-cart-arrow-down"
          :loading="submitting"
          :disabled="!canSubmit"
          @click="submit"
        >
          Перенести в закупку
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useDisplay } from 'vuetify'
import { apiFetch } from '@/api'
import { useToast } from '@/composables/useToast'
import { formatCurrency } from '@/composables/subsidies/format'
import { purchaseStatusColor, purchaseStatusLabel } from '@/constants/purchaseStatus'
import { describeApiError } from '@/utils/apiErrorMessage'
import { matchesAllWords, searchWords } from '@/utils/textSearch'
import {
  formatAppendSkippedMessage,
  type AppendFromPlanResponse,
  type AppendPlanItemInput,
} from '@/composables/subsidies/useAppendToPurchaseDialog'

const EXCLUDED_PURCHASE_STATUSES = new Set([
  'delivered', 'paid', 'completed', 'closed', 'cancelled', 'split',
])

interface PurchaseOption {
  id: number
  displayTitle: string
  contractorName: string
  status: string
  amount: number
  searchText: string
}

interface EditableRow extends AppendPlanItemInput {
  quantity: number
}

const props = defineProps<{
  modelValue: boolean
  subsidyId: number | null | undefined
  items: AppendPlanItemInput[]
  skippedCount?: number
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'appended', payload: AppendFromPlanResponse): void
}>()

const { mobile } = useDisplay()
const toast = useToast()

const loadingPurchases = ref(false)
const loadError = ref<string | null>(null)
const purchaseOptions = ref<PurchaseOption[]>([])
const selectedPurchaseId = ref<number | null>(null)
const editableRows = ref<EditableRow[]>([])
const submitting = ref(false)
const submitError = ref<string | null>(null)

function syncRowsFromProps() {
  editableRows.value = (props.items || [])
    .filter(it => Number(it.residual_quantity) > 0 && Number(it.unit_price) > 0)
    .map(it => ({
      ...it,
      quantity: Number(it.residual_quantity),
    }))
}

async function loadPurchases() {
  const sid = props.subsidyId
  if (!sid) {
    purchaseOptions.value = []
    return
  }
  loadingPurchases.value = true
  loadError.value = null
  try {
    const raw = await apiFetch<any[]>(`/purchases/?subsidy_id=${sid}&limit=500`, {
      suppressErrorDialog: true,
    })
    const list = Array.isArray(raw) ? raw : []
    purchaseOptions.value = list
      .filter(p => !EXCLUDED_PURCHASE_STATUSES.has(String(p?.status || '').toLowerCase()))
      .map((p): PurchaseOption => {
        const num = p.registry_number || (p.purchase_number != null ? `№ ${p.purchase_number}` : `#${p.id}`)
        const subj = String(p.subject || p.item_name || '').trim() || `Закупка #${p.id}`
        const contractor = String(p.contractor_name || '').trim()
        const amount = Number(p.amounts?.effective ?? p.contract_price ?? p.planned_total_price ?? 0)
        const displayTitle = `${num} · ${subj}`
        return {
          id: Number(p.id),
          displayTitle,
          contractorName: contractor,
          status: String(p.status || ''),
          amount: Number.isFinite(amount) ? amount : 0,
          searchText: [p.registry_number, p.purchase_number, `#${p.id}`, subj, contractor, purchaseStatusLabel(p.status)]
            .filter(Boolean)
            .join(' '),
        }
      })
  } catch (e: any) {
    purchaseOptions.value = []
    loadError.value = describeApiError(e, { fallback: 'Не удалось загрузить закупки субсидии' })
  } finally {
    loadingPurchases.value = false
  }
}

watch(() => props.modelValue, (open) => {
  if (!open) return
  selectedPurchaseId.value = null
  submitError.value = null
  syncRowsFromProps()
  void loadPurchases()
}, { immediate: true })

watch(() => props.items, () => {
  if (props.modelValue) syncRowsFromProps()
}, { deep: true })

function filterPurchase(_value: string, query: string, item: any): boolean {
  const words = searchWords(query)
  if (!words.length) return true
  return matchesAllWords(item?.raw?.searchText || '', words)
}

function qtyError(row: EditableRow): string | undefined {
  const q = Number(row.quantity)
  if (!Number.isFinite(q) || q <= 0) return 'Укажите > 0'
  const maxQ = Number(row.residual_quantity)
  if (Number.isFinite(maxQ) && maxQ > 0 && q > maxQ) return `Макс. ${maxQ}`
  return undefined
}

const canSubmit = computed(() =>
  !submitting.value
  && selectedPurchaseId.value != null
  && editableRows.value.length > 0
  && editableRows.value.every(r => !qtyError(r) && Number(r.unit_price) > 0),
)

function close() {
  if (submitting.value) return
  emit('update:modelValue', false)
}

async function submit() {
  if (!canSubmit.value || !selectedPurchaseId.value) return
  submitting.value = true
  submitError.value = null
  try {
    const payload = {
      subsidy_id: props.subsidyId ?? undefined,
      items: editableRows.value.map(r => ({
        feo_planned_item_id: r.feo_planned_item_id,
        quantity: Number(r.quantity),
        item_name: r.name?.trim() || `Позиция #${r.feo_planned_item_id}`,
        ...(r.unit_price != null ? { unit_price: Number(r.unit_price) } : {}),
      })),
    }
    const res = await apiFetch<AppendFromPlanResponse>(
      `/purchases/${selectedPurchaseId.value}/append-from-plan`,
      { method: 'POST', body: JSON.stringify(payload), suppressErrorDialog: true },
    )
    const count = res?.added_count ?? res?.items_count ?? payload.items.length
    if (res?.reapproval_triggered) {
      const reason = res.reapproval_reason ? ` (${res.reapproval_reason})` : ''
      toast.addToast(`Перенесено ${count} поз. в закупку. Отправлено на пересогласование${reason}`, 'warning')
    } else {
      toast.addToast(`Перенесено ${count} поз. в закупку`, 'success')
    }
    emit('appended', {
      ...res,
      purchase_id: res?.purchase_id ?? selectedPurchaseId.value,
      added_count: count,
      items_count: count,
    })
    emit('update:modelValue', false)
  } catch (e: any) {
    submitError.value = describeApiError(e, { fallback: 'Не удалось перенести позиции в закупку' })
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.append-items-wrap {
  overflow-x: auto;
  border: 1px solid rgba(0, 0, 0, 0.1);
  border-radius: 6px;
}
.append-items-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.append-items-table th {
  text-align: left;
  font-weight: 600;
  color: rgba(0, 0, 0, 0.65);
  background: rgba(0, 0, 0, 0.025);
  border-bottom: 1px solid rgba(0, 0, 0, 0.12);
  padding: 6px 8px;
}
.append-items-table td {
  padding: 6px 8px;
  border-bottom: 1px solid rgba(0, 0, 0, 0.06);
  vertical-align: middle;
}
.append-items-table tr:last-child td {
  border-bottom: none;
}
.append-purchase-select :deep(.v-autocomplete__selection) {
  max-width: 100%;
  min-width: 0;
}
.append-selection-row {
  gap: 8px;
  min-width: 0;
  max-width: 100%;
  width: 100%;
}
.append-qty-input :deep(input) {
  text-align: right;
  font-size: 12px;
}
</style>
