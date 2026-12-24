<template>
  <!-- ── Approver Picker Dialog ── -->
  <v-dialog v-model="docPickerOpen" max-width="560" scrollable :fullscreen="mobile">
    <v-card>
      <v-card-title class="d-flex align-center pa-4">
        <v-icon icon="mdi-account-check-outline" color="teal" class="mr-2" />
        {{ docPickerType.startsWith('service_note') ? 'Служебная записка — выбор инициатора' : 'Лист согласования — выбор согласующих' }}
        <v-btn icon="mdi-close" variant="text" size="small" class="ml-auto" @click="docPickerOpen = false" />
      </v-card-title>
      <v-divider />
      <v-card-text>
        <div v-if="loadingDocApprovers" class="d-flex justify-center py-4">
          <v-progress-circular indeterminate color="teal" />
        </div>
        <!-- service_note: инициатору согласующие не нужны (служебка — до
             согласования), поэтому заглушка «не настроены согласующие»
             (ПРАВИЛО владельца, 14.10.2026) показывается ТОЛЬКО для
             approval_sheet — выбор инициатора должен быть доступен всегда. -->
        <div v-else-if="!docPickerType.startsWith('service_note') && !docApprovers.length" class="text-center text-medium-emphasis py-4">
          Для этой субсидии не настроены согласующие.<br>
          Откройте страницу Субсидии → кнопка «Согласующие».
        </div>
        <!-- service_note: autocomplete по «штату» организации субсидии,
             сокращённому по роли выбирающего (см. backend
             app/services/service_note_initiators.py, правило владельца
             14.10.2026): администратор/владелец — любой сотрудник, остальные
             — сам + подчинённые, оба набора пересечены со штатом организации. -->
        <div v-else-if="docPickerType.startsWith('service_note')" class="mt-1">
          <v-autocomplete
            v-model="pickerInitiatorId"
            :items="actAsList"
            item-title="full_name"
            item-value="id"
            label="Специалист (инициатор)"
            variant="outlined"
            density="compact"
            clearable
            hide-details
            :hint="'Доступны сотрудники организации субсидии, которых вы можете указать инициатором'"
            persistent-hint
            :no-data-text="loadingDocApprovers ? 'Загрузка...' : 'Нет сотрудников организации субсидии'"
          >
            <template #item="{ item, props }">
              <v-list-item v-bind="props">
                <template #subtitle>
                  <span v-if="item.raw.position" class="text-caption text-medium-emphasis">{{ item.raw.position }}</span>
                </template>
              </v-list-item>
            </template>
          </v-autocomplete>
        </div>
        <!-- approval_sheet: responsible person + checkboxes -->
        <div v-else>
          <!-- Ответственный исполнитель -->
          <div class="d-flex align-start gap-2 mb-4">
            <v-autocomplete
              v-model="pickerResponsibleName"
              :items="responsibleOptions"
              item-title="display"
              item-value="full_name"
              label="Ответственный исполнитель"
              variant="outlined"
              density="compact"
              clearable
              class="flex-grow-1"
              :return-object="false"
              autocomplete="off"
              hint="По умолчанию — ответственный исполнитель этой закупки. Можно выбрать другого сотрудника или запись справочника."
              persistent-hint
            />
            <v-tooltip text="Добавить в справочник" location="top">
              <template #activator="{ props: tip }">
                <v-btn v-bind="tip" icon="mdi-account-plus-outline" size="small"
                  variant="tonal" color="teal" class="mt-1" @click="$emit('add-responsible')" />
              </template>
            </v-tooltip>
          </div>
          <v-divider class="mb-3" />
          <div class="text-body-2 font-weight-medium mb-2">Согласующие</div>
          <v-checkbox
            v-for="a in docApprovers"
            :key="a.id"
            v-model="pickerApproverIds"
            :value="a.id"
            :label="`${a.order_num}. ${a.role_name} — ${a.full_name}`"
            density="compact"
            hide-details
          />
        </div>
      </v-card-text>
      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="text" @click="docPickerOpen = false">Отмена</v-btn>
        <v-btn
          color="teal"
          variant="tonal"
          prepend-icon="mdi-download"
          :loading="docLoading === docPickerType"
          :disabled="docPickerType.startsWith('service_note') ? !pickerInitiatorId : !pickerApproverIds.length"
          @click="$emit('download')"
        >
          Скачать
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <!-- Phase 27.2-02: Диалог выбора закрывающих документов перед скачиванием СЗ -->
  <v-dialog v-model="acceptanceOpen" max-width="640" scrollable :fullscreen="mobile">
    <v-card>
      <v-card-title class="d-flex align-center pa-4">
        <v-icon icon="mdi-file-check-outline" color="teal" class="mr-2" />
        Выберите закрывающие документы
        <v-btn icon="mdi-close" variant="text" size="small" class="ml-auto" @click="acceptanceOpen = false" />
      </v-card-title>
      <v-divider />
      <v-card-text>
        <p class="text-body-2 text-medium-emphasis mb-3">
          Отметьте документы, по которым формируется служебная записка на оплату.
          Сумма будет сложена автоматически.
        </p>
        <v-list density="compact">
          <v-list-item
            v-for="(doc, idx) in acceptanceDocs"
            :key="idx"
            class="px-1"
            @click="toggleAcceptanceDoc(idx)"
          >
            <template #prepend>
              <span class="doc-row-index text-caption text-medium-emphasis mr-1">{{ idx + 1 }}.</span>
              <v-checkbox-btn v-model="acceptanceSelected" :value="idx" @click.stop />
            </template>
            <v-list-item-title class="text-body-2 text-wrap">
              <template v-if="hasReceiptMeta(rowMeta(doc, idx))">
                <span class="font-weight-medium">{{ rowSellerName(idx) || rowDocLabel(doc) }}</span>
                <v-chip
                  v-if="rowAmount(doc, idx) != null"
                  size="x-small"
                  color="teal"
                  variant="tonal"
                  class="ml-2 font-weight-medium"
                >
                  {{ formatReceiptSum(rowAmount(doc, idx)!) }}
                </v-chip>
                <span v-if="rowDateText(doc, idx)" class="text-caption text-medium-emphasis ml-2">
                  от {{ rowDateText(doc, idx) }}
                </span>
                <span v-if="rowFilename(idx)" class="text-caption text-medium-emphasis ml-2">
                  ({{ rowFilename(idx) }})
                </span>
              </template>
              <template v-else>
                <span class="font-weight-medium">{{ rowDocLabel(doc) }}</span>
                <span class="text-caption text-medium-emphasis ml-2">
                  от {{ rowDateText(doc, idx) || '—' }}
                </span>
                <span v-if="rowFilename(idx)" class="text-caption text-medium-emphasis ml-2">
                  ({{ rowFilename(idx) }})
                </span>
              </template>
            </v-list-item-title>
            <v-list-item-subtitle
              v-if="rowSellerName(idx) && (doc.name || doc.number)"
              class="text-caption"
            >
              {{ rowDocLabel(doc) }}
            </v-list-item-subtitle>
          </v-list-item>
        </v-list>
      </v-card-text>
      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="text" @click="acceptanceOpen = false">Отмена</v-btn>
        <v-btn
          color="teal"
          variant="tonal"
          prepend-icon="mdi-download"
          :disabled="!acceptanceSelected.length"
          @click="$emit('confirm-acceptance')"
        >
          Скачать
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { inject, ref } from 'vue'
import { useDisplay } from 'vuetify'
import { ACCEPTANCE_DOC_META_KEY, type AcceptanceDocDisplayMeta } from '@/composables/purchase/useDocPickerDialogs'
import { formatReceiptDate, formatReceiptSum, hasReceiptMeta, type ReceiptFileMeta } from '@/utils/formatReceiptFile'

type AcceptanceDocRow = { name: string; number: string; date: string; amount: number | null; file_id?: number | null; type?: string | null; receipt_id?: number | null; source?: string | null }

const docPickerOpen = defineModel<boolean>('docPickerOpen', { default: false })
const acceptanceOpen = defineModel<boolean>('acceptanceOpen', { default: false })
const pickerInitiatorId = defineModel<number | null>('pickerInitiatorId', { default: null })
const pickerResponsibleName = defineModel<string>('pickerResponsibleName', { default: '' })
const pickerApproverIds = defineModel<number[]>('pickerApproverIds', { default: () => [] })
const acceptanceSelected = defineModel<number[]>('acceptanceSelected', { default: () => [] })

defineProps<{
  docPickerType: string
  loadingDocApprovers: boolean
  docApprovers: { id: number; role_name: string; full_name: string; order_num: number; is_default: boolean; can_initiate: boolean }[]
  actAsList: { id: number; full_name: string; position?: string | null }[]
  responsibleOptions: any[]
  docLoading: string | null
  acceptanceDocs: AcceptanceDocRow[]
  isAdvanceMode?: boolean
}>()

defineEmits<{
  (e: 'download'): void
  (e: 'confirm-acceptance'): void
  (e: 'add-responsible'): void
}>()

const { mobile } = useDisplay()
const acceptanceDocMeta = inject(ACCEPTANCE_DOC_META_KEY, () => ref<AcceptanceDocDisplayMeta[]>([]), true)

function rowDisplayMeta(idx: number): AcceptanceDocDisplayMeta {
  return acceptanceDocMeta.value[idx] || {}
}

function rowSellerName(idx: number): string | null {
  return rowDisplayMeta(idx).receipt_seller_name || null
}

function rowFilename(idx: number): string | null {
  return rowDisplayMeta(idx).filename || null
}

function rowAmount(doc: AcceptanceDocRow, idx: number): number | null {
  if (doc.amount != null) return Number(doc.amount)
  const metaSum = rowDisplayMeta(idx).receipt_total_sum
  return metaSum != null ? Number(metaSum) : null
}

function rowMeta(doc: AcceptanceDocRow, idx: number): ReceiptFileMeta {
  return {
    filename: rowFilename(idx) || '',
    receipt_seller_name: rowSellerName(idx),
    receipt_total_sum: rowAmount(doc, idx),
    receipt_date: doc.date || rowDisplayMeta(idx).receipt_date || null,
  }
}

function rowDateText(doc: AcceptanceDocRow, idx: number): string {
  const raw = doc.date || rowDisplayMeta(idx).receipt_date
  if (!raw) return ''
  const s = String(raw).trim()
  if (!s) return ''
  if (/^\d{2}\.\d{2}\.\d{4}$/.test(s)) return s
  const formatted = formatReceiptDate(s)
  return formatted === 'Invalid Date' ? s : formatted
}

function rowDocLabel(doc: AcceptanceDocRow): string {
  const name = (doc.name || '').trim() || 'Документ'
  const num = (doc.number || '').trim()
  return num ? `${name} № ${num}` : name
}

function toggleAcceptanceDoc(idx: number) {
  const cur = acceptanceSelected.value
  acceptanceSelected.value = cur.includes(idx)
    ? cur.filter(i => i !== idx)
    : [...cur, idx]
}
</script>

<style scoped>
.doc-row-index {
  min-width: 24px;
  text-align: right;
  font-variant-numeric: tabular-nums;
  flex-shrink: 0;
}
</style>
