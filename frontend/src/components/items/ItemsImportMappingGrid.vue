<template>
  <!-- Выбор листа и строки заголовков -->
  <v-row dense class="mb-3 align-start">
    <v-col cols="12" :sm="importPreviewData.sheets.length > 1 ? 7 : 12" v-if="importPreviewData.sheets.length > 1">
      <v-select
        :model-value="state.importSelectedSheet"
        :items="importPreviewData.sheets.map((s: any) => ({ title: `${s.name} (${s.total_rows} строк)`, value: s.name }))"
        label="Лист книги" variant="outlined" density="compact"
        prepend-inner-icon="mdi-file-table-outline"
        @update:model-value="emit('sheet-changed', $event)"
      />
    </v-col>
    <v-col cols="12" :sm="importPreviewData.sheets.length > 1 ? 5 : 12">
      <div class="d-flex ga-2 align-start">
        <v-text-field
          :model-value="state.headerRow ?? ''"
          @update:model-value="(val) => { state.headerRow = val ? Number(val) : null }"
          type="number"
          min="1"
          max="50"
          clearable
          density="compact"
          variant="outlined"
          label="Строка с названиями колонок"
          placeholder="Авто"
          :hint="headerRowHint"
          persistent-hint
          class="flex-grow-1"
          @keyup.enter="emit('apply-header-row')"
          @click:clear="() => { state.headerRow = null; emit('apply-header-row') }"
        />
        <v-btn
          color="primary"
          variant="tonal"
          size="small"
          height="40"
          :loading="itemsImportLoading"
          @click="emit('apply-header-row')"
        >
          Применить
        </v-btn>
      </div>
    </v-col>
  </v-row>

  <!-- COLUMN TABLE: headers on top, cards below -->
  <div class="imap-grid">
    <div v-for="target in targetFields" :key="target.value"
      class="imap-col"
      :class="{
        'imap-col--over': state.dragOverTarget === target.value,
        'imap-col--filled': isTargetFilled(target.value),
        'imap-col--required': target.required && !isTargetFilled(target.value),
      }"
      @dragover.prevent="state.dragOverTarget = target.value"
      @dragleave="state.dragOverTarget = null"
      @drop.prevent="emit('drop-to-target', target.value, $event)">
      <div class="imap-col-hdr">{{ target.title }}<span v-if="target.required" style="color:#e53935">*</span></div>
      <div class="imap-col-body">
        <div v-if="isTargetFilled(target.value)"
          class="imap-card"
          draggable="true"
          @dragstart="emit('drag-start', state.dragMapping[target.value] as number, $event)">
          <div class="imap-card-row">
            <span class="imap-card-name">{{ getColumnLabel(state.dragMapping[target.value] as number) }}</span>
            <button class="imap-card-x" @click.stop="emit('unmap-target', target.value)">×</button>
          </div>
          <div class="imap-card-samples">{{ getSamples(state.dragMapping[target.value] as number).join(', ') || '—' }}</div>
        </div>
        <div v-else class="imap-col-empty">—</div>
      </div>
    </div>
  </div>

  <!-- NOT RESOLVED section -->
  <div class="imap-unresolved mt-3"
    :class="{ 'imap-unresolved--over': state.dragOverTarget === '_unresolved' }"
    @dragover.prevent="state.dragOverTarget = '_unresolved'"
    @dragleave="state.dragOverTarget = null"
    @drop.prevent="emit('drop-to-unresolved', $event)">
    <span class="imap-unresolved-label">Не определилось</span>
    <div class="d-flex gap-2 flex-wrap mt-1">
      <template v-for="(_, colIdx) in currentSheetHeaders" :key="colIdx">
        <div v-if="!isMapped(colIdx) && !isIgnored(colIdx)"
          class="imap-card imap-card--free"
          draggable="true"
          @dragstart="emit('drag-start', colIdx, $event)">
          <div class="imap-card-row">
            <span class="imap-card-name">{{ getColumnLabel(colIdx) }}</span>
            <button class="imap-card-x imap-card-x--grey" title="Убрать" @click.stop="emit('ignore-column', colIdx)">×</button>
          </div>
          <div class="imap-card-samples">{{ getSamples(colIdx).join(', ') || '—' }}</div>
        </div>
      </template>
      <span v-if="unmappedCount === 0" style="font-size:11px;color:#888;align-self:center">все распределены ✓</span>
    </div>
  </div>

  <v-alert v-if="!mappingHasName" type="warning" density="compact" icon="mdi-alert" class="mt-3">
    Укажите столбец «Наименование»
  </v-alert>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  state: any
  importPreviewData: any
  currentSheetData: any
  currentSheetHeaders: any[]
  targetFields: any[]
  itemsImportLoading: boolean
  mappingHasName: boolean
  unmappedCount: number
  isMapped: (idx: number) => boolean
  isIgnored: (idx: number) => boolean
  isTargetFilled: (field: string) => boolean
  getColumnLabel: (idx: number) => string
  getSamples: (idx: number) => string[]
}>()

const emit = defineEmits<{
  'sheet-changed': [sheet: string]
  'apply-header-row': []
  'drop-to-target': [field: string, e: DragEvent]
  'drop-to-unresolved': [e: DragEvent]
  'drag-start': [idx: number, e: DragEvent]
  'unmap-target': [field: string]
  'ignore-column': [idx: number]
}>()

const headerRowHint = computed(() => {
  const cur = props.currentSheetData ? (props.currentSheetData.header_row_offset ?? 0) + 1 : props.state.detectedHeaderRow
  if (props.state.headerRow != null && cur != null && props.state.headerRow !== cur) {
    return `Строка изменена на ${props.state.headerRow} (активна ${cur}). Нажмите «Применить»`
  }
  return cur ? `Сейчас строка заголовков: ${cur} (укажите другую, например 3)` : 'Оставьте пустым для автоопределения или укажите номер строки'
})
</script>
