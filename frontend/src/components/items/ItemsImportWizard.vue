<template>
  <!-- Presentational Excel 2-step + Smart import dialog (the stepper UI).
       The parent keeps ALL parse/match/commit logic and owns state;
       this child only renders the stepper and emits user intents. Extracted from PurchaseItemsEditor.vue. -->
  <v-dialog :model-value="modelValue" max-width="1400" scrollable :fullscreen="mobile"
    @update:model-value="(v: boolean) => emit('update:modelValue', v)">
    <v-card>
      <v-card-title class="pa-4 d-flex align-center">
        <v-icon :icon="state.isSmartMode ? 'mdi-brain' : 'mdi-package-variant-plus'" class="mr-2" />
        {{ state.isSmartMode ? 'Умный импорт позиций' : 'Импорт товаров (файл / ссылка)' }}
        <v-spacer />
        <v-chip v-if="state.importStep > 1 && !state.isSmartMode" size="small" color="primary" variant="tonal" class="ml-2">
          Шаг {{ state.importStep }} / 3
        </v-chip>
      </v-card-title>
      <v-divider />
      <v-card-text class="pa-4 pb-0">
        <v-btn-toggle :model-value="state.isSmartMode" density="compact" mandatory color="primary" class="mb-2"
          @update:model-value="(v: boolean) => emit('switch-mode', v)">
          <v-btn :value="true" prepend-icon="mdi-brain">Авто (умный)</v-btn>
          <v-btn :value="false" prepend-icon="mdi-tune-vertical">Вручную (выбор листа и колонок)</v-btn>
        </v-btn-toggle>
        <div class="text-caption text-medium-emphasis mb-2">
          Если автоматический режим не распознал позиции (например, mojibake-кодировка или скан PDF без OCR) — переключитесь в ручной режим.
        </div>
      </v-card-text>
      <v-card-text class="pa-4">
        <!-- Excel import: Step 1 - Upload file / URL -->
        <template v-if="!state.isSmartMode && state.importStep === 1">
          <v-alert type="info" variant="tonal" density="compact" class="mb-3" icon="mdi-information-outline">
            <div class="text-body-2">
              <strong>Поддерживаемые форматы:</strong> Excel (.xlsx, .xls), Word (.docx), PDF, Google Таблицы, Яндекс Таблицы<br>
              <strong>Название листа:</strong> любое — система прочитает первый лист (или предложит выбрать)<br>
              <strong>Заголовки столбцов:</strong> определяются автоматически по ключевым словам. Могут быть в любой строке.<br>
              <strong>На следующем шаге</strong> вы увидите распознанные столбцы и укажете соответствие полей.
            </div>
          </v-alert>
          <SpreadsheetSourceInput
            v-model:sourceMode="state.sourceMode"
            v-model:fileList="state.fileList"
            v-model:sourceUrl="state.sourceUrl"
            v-model:headerRow="state.headerRow"
            :detectedHeaderRow="state.detectedHeaderRow"
            :loading="itemsImportLoading"
            :showHeaderRow="false"
            fileLabel="Выберите файл (Excel, PDF или Word)"
            accept=".xlsx,.xls,.pdf,.docx,.doc,.html,.htm"
            @load-sheets="emit('import-preview')"
            @update:sourceMode="onManualSourceModeUpdate"
            @update:fileList="onManualFileListUpdate"
          />
        </template>

        <!-- Excel import: Step 2 - Column mapping -->
        <template v-if="!state.isSmartMode && state.importStep === 2 && importPreviewData">
          <v-alert v-if="currentSheetData" type="info" variant="tonal" density="compact" class="mb-3" icon="mdi-file-table-outline">
            <strong>Лист:</strong> {{ currentSheetData.name }} ({{ currentSheetData.total_rows }} строк данных)
          </v-alert>

          <ItemsImportMappingGrid
            :state="state"
            :import-preview-data="importPreviewData"
            :current-sheet-data="currentSheetData"
            :current-sheet-headers="currentSheetHeaders"
            :target-fields="targetFields"
            :items-import-loading="itemsImportLoading"
            :mapping-has-name="mappingHasName"
            :unmapped-count="unmappedCount"
            :is-mapped="isMapped"
            :is-ignored="isIgnored"
            :is-target-filled="isTargetFilled"
            :get-column-label="getColumnLabel"
            :get-samples="getSamples"
            @sheet-changed="emit('sheet-changed', $event)"
            @apply-header-row="emit('apply-header-row')"
            @drop-to-target="(field, e) => emit('drop-to-target', field, e)"
            @drop-to-unresolved="(e) => emit('drop-to-unresolved', e)"
            @drag-start="(idx, e) => emit('drag-start', idx, e)"
            @unmap-target="(field) => emit('unmap-target', field)"
            @ignore-column="(idx) => emit('ignore-column', idx)"
          />
        </template>

        <!-- Excel import: Step 3 - Result -->
        <template v-if="!state.isSmartMode && state.importStep === 3">
          <v-alert v-if="importTruncated" type="warning" variant="tonal" density="compact" class="mb-2">
            В файле {{ importTotalInFile }} позиций, загружены первые 200 — остальные загрузите вторым файлом.
          </v-alert>
          <v-alert v-if="itemsImportResult" type="success" density="compact" class="mb-2">
            <div>Добавлено позиций: <strong>{{ (itemsImportResult as any).added ?? (itemsImportResult as any).imported }}</strong></div>
            <div v-if="(itemsImportResult as any).matched_catalog">Из каталога: {{ (itemsImportResult as any).matched_catalog }}</div>
            <div v-if="(itemsImportResult as any).new_in_catalog">Новых в каталоге: {{ (itemsImportResult as any).new_in_catalog }}</div>
          </v-alert>
          <v-alert v-if="importError" type="error" density="compact">
            {{ importError }}
          </v-alert>
        </template>

        <!-- Smart import section -->
        <template v-if="state.isSmartMode">
          <v-alert type="info" variant="tonal" density="compact" class="mb-3" icon="mdi-information-outline">
            <div class="text-body-2">
              <strong>Умный импорт</strong> — автоматически распознаёт наименования, количество и цены из файла или ссылки (Google / Яндекс).<br>
              Поддерживаются Excel, Word, PDF, HTML, Google Таблицы, Яндекс Таблицы, <strong>JPG/PNG/WEBP</strong> (фото чека с QR ФНС или текстом).<br>
            </div>
          </v-alert>

          <SpreadsheetSourceInput
            v-model:sourceMode="state.sourceMode"
            v-model:fileList="state.smartImportFileList"
            v-model:sourceUrl="state.sourceUrl"
            v-model:headerRow="state.smartHeaderRow"
            :detectedHeaderRow="state.smartDetectedHeaderRow"
            :loading="smartImportLoading"
            :showHeaderRow="false"
            fileLabel="Файл Excel, PDF, Word, HTML или фото чека"
            accept=".xlsx,.xls,.pdf,.docx,.doc,.html,.htm,.jpg,.jpeg,.png,.webp,.heic,.tif,.tiff,.jtif,.jfif"
            @load-sheets="emit('smart-preview')"
            @update:sourceMode="onSmartSourceModeUpdate"
            @update:fileList="onSmartFileListUpdate"
          />

          <!-- Выбор листа и строки заголовков для Smart режима при наличии листов -->
          <v-row v-if="state.smartSheets && state.smartSheets.length > 0" dense class="mb-3 align-start">
            <v-col cols="12" :sm="state.smartSheets.length > 1 ? 7 : 12" v-if="state.smartSheets.length > 1">
              <v-select
                v-model="state.smartSelectedSheet"
                :items="state.smartSheets.map((s: any) => ({ title: `${s.name} (${s.total_rows ?? s.rows ?? 0} строк)`, value: s.name }))"
                label="Лист книги" variant="outlined" density="compact"
                prepend-inner-icon="mdi-file-table-outline"
                @update:model-value="emit('smart-sheet-changed', $event)"
              />
            </v-col>
            <v-col cols="12" :sm="state.smartSheets.length > 1 ? 5 : 12">
              <div class="d-flex ga-2 align-start">
                <v-text-field
                  :model-value="state.smartHeaderRow ?? ''"
                  @update:model-value="(val) => { state.smartHeaderRow = val ? Number(val) : null }"
                  type="number"
                  min="1"
                  max="50"
                  clearable
                  density="compact"
                  variant="outlined"
                  label="Строка с названиями колонок"
                  placeholder="Авто"
                  :hint="state.smartDetectedHeaderRow ? `Распознана строка ${state.smartDetectedHeaderRow}` : 'Оставьте пустым для автоопределения'"
                  persistent-hint
                  class="flex-grow-1"
                  @keyup.enter="emit('apply-smart-header-row')"
                  @click:clear="() => { state.smartHeaderRow = null; emit('apply-smart-header-row') }"
                />
                <v-btn
                  color="primary"
                  variant="tonal"
                  size="small"
                  height="40"
                  :loading="smartImportLoading"
                  @click="emit('apply-smart-header-row')"
                >
                  Применить
                </v-btn>
              </div>
            </v-col>
          </v-row>

          <v-switch
            v-model="state.smartImportSkipCatalog"
            label="Не добавлять в каталог при импорте"
            hint="Позиции попадут только в эту закупку, без сопоставления с каталогом — один-в-один как в чеке."
            persistent-hint
            density="compact"
            color="primary"
            hide-details="auto"
            class="mb-3"
          />

          <v-alert v-if="importTruncated" type="warning" variant="tonal" density="compact" class="mb-3">
            В файле {{ importTotalInFile }} позиций, загружены первые 200 — остальные загрузите вторым файлом.
          </v-alert>

          <!-- Preview table -->
          <template v-if="smartImportPreview && smartImportPreview.length">
            <div class="text-subtitle-2 mb-2">
              Распознано позиций: <strong>{{ smartImportPreview.length }}</strong>
              <span v-if="smartImportColumns?.length" class="ml-2 text-caption text-medium-emphasis">
                (столбцы: {{ smartImportColumns.map(columnLabel).join(', ') }})
              </span>
            </div>

            <!-- Column mapping panel toggle -->
            <v-btn v-if="!columnMappingApplied" variant="tonal" size="small" class="mb-3"
              prepend-icon="mdi-tune" @click="state.showMappingPanel = !state.showMappingPanel">
              {{ state.showMappingPanel ? 'Скрыть' : 'Настроить' }} маппинг столбцов
            </v-btn>
            <v-chip v-if="columnMappingApplied" color="success" variant="tonal" size="small" class="mb-3">
              Маппинг применён
            </v-chip>

            <div v-if="state.showMappingPanel" class="mb-3 pa-3" style="border:1px solid #e0e0e0;border-radius:8px">
              <div class="text-caption font-weight-bold mb-2">Сопоставление столбцов файла → полей CRM</div>
              <v-row dense>
                <v-col v-for="(label, field) in crmMappingFields" :key="field" cols="12" md="4">
                  <v-select
                    v-model="state.columnFieldMapping[field]"
                    :items="crmFieldSelectItems"
                    :label="label"
                    item-title="title" item-value="value"
                    variant="outlined" density="compact" hide-details class="mb-2"
                  />
                </v-col>
              </v-row>
              <v-btn color="primary" size="small" variant="flat" @click="emit('apply-column-mapping')">
                Применить маппинг
              </v-btn>
            </div>

            <v-table density="compact" class="mb-3">
              <thead>
                <tr>
                  <th>Наименование</th>
                  <th>Тип</th>
                  <th>Кол-во</th>
                  <th>Ед.</th>
                  <th>Цена ед.</th>
                  <th>Сумма</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, ri) in smartImportPreview.slice(0, 10)" :key="ri">
                  <td>{{ row.item_name || '—' }}</td>
                  <td>{{ row.item_type || '—' }}</td>
                  <td>{{ row.quantity ?? '—' }}</td>
                  <td>{{ row.unit || '—' }}</td>
                  <td>{{ row.unit_price ?? '—' }}</td>
                  <td>{{ row.total_price ?? '—' }}</td>
                </tr>
              </tbody>
            </v-table>
            <div v-if="smartImportPreview.length > 10" class="text-caption text-medium-emphasis mb-2">
              + ещё {{ smartImportPreview.length - 10 }} строк
            </div>
          </template>

          <v-alert
            v-if="hasValidSource && smartImportPreview !== null && smartImportPreview.length === 0 && !smartImportLoading"
            type="warning" variant="tonal" class="mb-3">
            <div>Не удалось автоматически распознать таблицу в этом источнике.</div>
            <div class="mt-2 d-flex ga-2 flex-wrap">
              <v-btn size="small" variant="tonal" @click="emit('switch-mode', false)">
                Переключиться на Ручной режим
              </v-btn>
              <v-btn v-if="state.sourceMode === 'file'" size="small" variant="tonal" color="info" @click="emit('download-debug-report')">
                Скачать debug-отчёт
              </v-btn>
            </div>
          </v-alert>

          <v-alert v-if="smartImportResult" type="success" density="compact" class="mb-2">
            Добавлено позиций: <strong>{{ smartImportResult.added }}</strong>
          </v-alert>
        </template>
      </v-card-text>

      <v-card-actions class="pa-4 pt-0">
        <v-btn v-if="!state.isSmartMode && state.importStep > 1 && state.importStep < 3" variant="text" @click="state.importStep--">
          <v-icon icon="mdi-arrow-left" class="mr-1" /> Назад
        </v-btn>
        <v-spacer />
        <v-btn variant="text" @click="emit('close')">Закрыть</v-btn>

        <!-- Excel import buttons -->
        <template v-if="!state.isSmartMode">
          <v-btn v-if="state.importStep === 1" color="primary" variant="flat"
            :loading="itemsImportLoading"
            :disabled="!hasValidSource"
            @click="emit('import-preview')">
            Далее
          </v-btn>
          <v-btn v-if="state.importStep === 2 && (importPreviewData?.sheets?.length ?? 0) > 1"
            color="success" variant="tonal"
            :loading="itemsImportLoading"
            prepend-icon="mdi-table-multiple"
            @click="emit('import-all-tables')">
            Импортировать ВСЕ таблицы ({{ importPreviewData?.sheets?.length }})
          </v-btn>
          <v-btn v-if="state.importStep === 2" color="success" variant="flat"
            :loading="itemsImportLoading"
            :disabled="!mappingHasName"
            @click="emit('mapped-import')">
            Импортировать
          </v-btn>
          <v-btn v-if="state.importStep === 3" color="primary" variant="flat"
            @click="emit('close')">
            Готово
          </v-btn>
        </template>

        <!-- Smart import buttons -->
        <template v-if="state.isSmartMode">
          <v-btn v-if="!smartImportPreview" color="primary" variant="flat"
            :loading="smartImportLoading"
            :disabled="!hasValidSource"
            @click="emit('smart-preview')">
            Распознать
          </v-btn>
          <v-btn v-if="smartImportPreview && smartImportPreview.length && !smartImportResult"
            color="success" variant="flat"
            :loading="smartImportLoading"
            @click="emit('smart-import')">
            Добавить позиции
          </v-btn>
        </template>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import SpreadsheetSourceInput from '@/components/common/SpreadsheetSourceInput.vue'
import ItemsImportMappingGrid from './ItemsImportMappingGrid.vue'
import { importColumnLabel as columnLabel } from '@/constants/importColumnLabels'
import { useDisplay } from 'vuetify'
import './itemsImportGrid.css'

const { mobile } = useDisplay()

interface TargetField { value: string; title: string; required?: boolean; hint?: string }
interface CrmFieldSelectItem { title: string; value: string }

interface WizardState {
  isSmartMode: boolean
  sourceMode: 'file' | 'url'
  sourceUrl: string
  headerRow: number | null
  detectedHeaderRow: number | null
  itemsImportFile: File | null
  fileList: File[] | File | null
  importStep: number
  importSelectedSheet: string
  dragMapping: Record<string, number | null>
  dragOverTarget: string | null
  smartImportFile: File | null
  smartImportFileList: File[] | File | null
  smartImportSkipCatalog: boolean
  showMappingPanel: boolean
  columnFieldMapping: Record<string, string>
  smartSheets?: any[]
  smartSelectedSheet?: string
  smartHeaderRow?: number | null
  smartDetectedHeaderRow?: number | null
}

const props = defineProps<{
  modelValue: boolean
  state: WizardState
  importPreviewData: any
  itemsImportResult: Record<string, any> | null
  itemsImportLoading: boolean
  importError: string
  currentSheetData: any
  currentSheetHeaders: any[]
  mappingHasName: boolean
  unmappedCount: number
  targetFields: TargetField[]
  smartImportPreview: any[] | null
  smartImportColumns: string[] | null
  smartImportResult: { added: number; matched_catalog: number; unmatched: number } | null
  smartImportLoading: boolean
  importTotalInFile?: number | null
  importTruncated?: boolean
  columnMappingApplied: boolean
  crmMappingFields: Record<string, string>
  crmFieldSelectItems: CrmFieldSelectItem[]
  isMapped: (idx: number) => boolean
  isIgnored: (idx: number) => boolean
  isTargetFilled: (field: string) => boolean
  getColumnLabel: (idx: number) => string
  getSamples: (idx: number) => string[]
}>()

const emit = defineEmits<{
  'update:modelValue': [v: boolean]
  'switch-mode': [smart: boolean]
  close: []
  'import-preview': []
  'mapped-import': []
  'import-all-tables': []
  'smart-preview': []
  'smart-import': []
  'apply-column-mapping': []
  'download-debug-report': []
  'drop-to-target': [field: string, e: DragEvent]
  'drop-to-unresolved': [e: DragEvent]
  'drag-start': [idx: number, e: DragEvent]
  'unmap-target': [field: string]
  'ignore-column': [idx: number]
  'sheet-changed': [sheet: string]
  'apply-header-row': []
  'smart-sheet-changed': [sheet: string]
  'apply-smart-header-row': []
}>()

const hasValidSource = computed(() => {
  if (props.state.sourceMode === 'url') {
    return !!props.state.sourceUrl && props.state.sourceUrl.trim().length > 0
  }
  return props.state.isSmartMode ? !!props.state.smartImportFile : !!props.state.itemsImportFile
})

function onManualSourceModeUpdate(mode: 'file' | 'url') {
  props.state.sourceMode = mode
  if (mode === 'url') {
    props.state.itemsImportFile = null
    props.state.fileList = null
  } else {
    props.state.sourceUrl = ''
  }
}

function onManualFileListUpdate(files: File[] | File | null) {
  props.state.fileList = files
  props.state.itemsImportFile = Array.isArray(files) ? (files[0] ?? null) : (files ?? null)
}

function onSmartSourceModeUpdate(mode: 'file' | 'url') {
  props.state.sourceMode = mode
  if (mode === 'url') {
    props.state.smartImportFile = null
    props.state.smartImportFileList = null
  } else {
    props.state.sourceUrl = ''
  }
}

function onSmartFileListUpdate(files: File[] | File | null) {
  props.state.smartImportFileList = files
  props.state.smartImportFile = Array.isArray(files) ? (files[0] ?? null) : (files ?? null)
}
</script>
