<template>
  <div class="garage-inspector__body">
    <div v-if="canEdit" class="garage-inspector__toolbar">
      <v-btn
        size="small"
        color="#C81D4E"
        variant="flat"
        class="text-white"
        prepend-icon="mdi-link-plus"
        block
        @click="$emit('open-link-purchase')"
      >
        + Привязать закупку / акт
      </v-btn>
    </div>

    <input
      ref="fileInputRef"
      type="file"
      hidden
      accept=".pdf,.doc,.docx,.jpg,.jpeg,.png,.webp,.heic,.tif,.tiff,.jtif,.jfif"
      @change="onFileSelected"
    />

    <div v-if="!repairs.length" class="garage-empty">
      <v-icon icon="mdi-wrench-outline" size="28" color="#94a3b8" />
      <span>Записи ТО и ремонтов отсутствуют</span>
    </div>

    <div v-else class="garage-list">
      <div
        v-for="r in repairs"
        :key="r.id"
        class="garage-card"
        :class="{
          'garage-card--dim': hasActiveFocus && !isRepairFocused(r.id),
          'garage-card--focused': hasActiveFocus && isRepairFocused(r.id),
        }"
        @mouseenter="$emit('hover', { type: 'repair', id: r.id })"
        @mouseleave="$emit('clear-hover')"
      >
        <div class="garage-card__head">
          <span class="garage-date tabular-nums">{{ formatGarageDate(r.date) }}</span>
          <span v-if="r.mileage_at_repair != null" class="garage-zone-chip tabular-nums">
            {{ r.mileage_at_repair.toLocaleString('ru-RU') }} км
          </span>
          <v-spacer />
          <span class="garage-status-chip" :class="`garage-rstatus--${r.status}`">
            {{ REPAIR_STATUS_LABEL[r.status] ?? r.status }}
          </span>
        </div>

        <div class="garage-card__title">
          {{ r.description || 'Техническое обслуживание / ремонт' }}
        </div>
        <div v-if="r.performed_by_name" class="garage-card__desc">
          Сервис: {{ r.performed_by_name }}
        </div>

        <!-- Прикреплённые документы -->
        <div v-if="r.attachments && r.attachments.length" class="garage-att-list mt-2">
          <button
            v-for="att in r.attachments"
            :key="att.id"
            type="button"
            class="garage-att-chip"
            :disabled="downloadingId === att.id"
            :title="`Открыть / скачать: ${att.filename}`"
            @click.stop="$emit('download-attachment', att)"
          >
            <v-icon :icon="fileIcon(att.mime_type)" size="13" />
            <span class="garage-att-chip__kind">{{ ATTACHMENT_KIND_LABEL[att.kind] || 'Файл' }}:</span>
            <span class="garage-att-chip__name">{{ att.filename }}</span>
          </button>
        </div>

        <div class="garage-card__foot">
          <span class="garage-link-tag tabular-nums">
            Запчастей: {{ partsCountByRepair(r.id) }}
          </span>

          <v-menu v-if="canEdit" location="bottom start">
            <template #activator="{ props: menuProps }">
              <v-btn
                v-bind="menuProps"
                size="x-small"
                variant="tonal"
                color="primary"
                density="compact"
                :loading="uploadingRepairId === r.id"
                @click.stop
              >
                + Акт / файл
              </v-btn>
            </template>
            <v-list density="compact" min-width="160">
              <v-list-item
                v-for="k in ATTACHMENT_KINDS"
                :key="k.kind"
                :title="k.label"
                :prepend-icon="k.icon"
                @click="triggerUpload(r.id, k.kind)"
              />
            </v-list>
          </v-menu>

          <v-spacer />
          <span class="garage-money tabular-nums">{{ formatGarageRub(r.cost_amount) }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import {
  ATTACHMENT_KIND_LABEL,
  formatGarageDate,
  formatGarageRub,
  type GarageHoverEntity,
  type GaragePart,
  type GarageRepair,
  type GarageRepairAttachment,
} from '@/composables/fleet/useVehicleGarage'

const props = defineProps<{
  repairs: GarageRepair[]
  parts: GaragePart[]
  canEdit: boolean
  hasActiveFocus: boolean
  isRepairFocused: (id: number) => boolean
  uploadingRepairId?: number | null
  downloadingId?: number | null
}>()

const emit = defineEmits<{
  (e: 'hover', entity: GarageHoverEntity): void
  (e: 'clear-hover'): void
  (e: 'open-link-purchase'): void
  (e: 'upload-attachment', repairId: number, kind: string, file: File): void
  (e: 'download-attachment', att: GarageRepairAttachment): void
}>()

const REPAIR_STATUS_LABEL: Record<string, string> = {
  planned: 'Планируется',
  in_progress: 'В работе',
  done: 'Выполнен',
  cancelled: 'Отменён',
}

const ATTACHMENT_KINDS = [
  { kind: 'act', label: 'Акт', icon: 'mdi-file-document-check-outline' },
  { kind: 'order_form', label: 'Заказ-наряд', icon: 'mdi-clipboard-text-outline' },
  { kind: 'invoice', label: 'Счёт', icon: 'mdi-receipt-text-outline' },
  { kind: 'photo', label: 'Фото', icon: 'mdi-image-outline' },
]

const fileInputRef = ref<HTMLInputElement | null>(null)
const pendingTarget = ref<{ repairId: number; kind: string } | null>(null)

function partsCountByRepair(repairId: number): number {
  return props.parts.filter(p => p.repair_id === repairId).length
}

function triggerUpload(repairId: number, kind: string) {
  pendingTarget.value = { repairId, kind }
  fileInputRef.value?.click()
}

function onFileSelected(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !pendingTarget.value) return
  emit('upload-attachment', pendingTarget.value.repairId, pendingTarget.value.kind, file)
  pendingTarget.value = null
}

function fileIcon(mime: string | null): string {
  if (!mime) return 'mdi-file-outline'
  if (mime.startsWith('image/')) return 'mdi-image-outline'
  if (mime === 'application/pdf') return 'mdi-file-pdf-box'
  if (mime.includes('word')) return 'mdi-file-word-box'
  return 'mdi-file-outline'
}
</script>

<style scoped src="./garageInspector.css"></style>
<style scoped>
.garage-att-list {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.garage-att-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  padding: 2px 7px;
  border-radius: 6px;
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  color: #1e293b;
  font-size: 11px;
  cursor: pointer;
  transition: border-color 0.14s ease, background 0.14s ease;
}
.garage-att-chip:hover {
  border-color: #c81d4e;
  background: #fff1f2;
  color: #9f1239;
}
.garage-att-chip__kind {
  font-weight: 700;
  flex-shrink: 0;
}
.garage-att-chip__name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 190px;
}
</style>
