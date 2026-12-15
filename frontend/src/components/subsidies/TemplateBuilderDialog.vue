<template>
  <v-dialog v-model="open" fullscreen persistent :scrim="false" transition="dialog-bottom-transition">
    <v-card class="d-flex flex-column fill-height rounded-0">
      <!-- Top Header -->
      <v-toolbar color="white" density="comfortable" class="border-b px-2 flex-shrink-0">
        <v-btn
          v-if="viewMode !== 'preview'"
          :icon="sidebarCollapsed ? 'mdi-dock-left' : 'mdi-menu-open'"
          variant="text"
          size="small"
          :title="sidebarCollapsed ? 'Показать переменные' : 'Скрыть переменные'"
          @click="sidebarCollapsed = !sidebarCollapsed"
        />
        <v-icon icon="mdi-file-document-edit-outline" color="deep-purple" class="mx-2" />
        <div class="d-flex align-center flex-wrap gap-2 min-width-0">
          <span class="text-subtitle-1 font-weight-bold text-truncate">
            {{ docLabel || docType || 'Конструктор шаблона' }}
          </span>
          <v-chip v-if="isCustom" size="x-small" color="green" variant="tonal">свой</v-chip>
          <v-chip v-else size="x-small" color="grey" variant="tonal">глобальный</v-chip>
          <v-chip v-if="dirty" size="x-small" color="warning" variant="tonal">не сохранено</v-chip>
        </div>

        <v-spacer />

        <!-- View Mode Switcher -->
        <v-btn-toggle
          v-model="viewMode"
          mandatory
          density="compact"
          color="deep-purple"
          variant="outlined"
          class="mr-3"
        >
          <v-btn value="editor" size="small" class="text-none">Редактор</v-btn>
          <v-btn value="split" size="small" class="text-none">Раздельно</v-btn>
          <v-btn value="preview" size="small" class="text-none">Предпросмотр</v-btn>
        </v-btn-toggle>

        <v-btn
          variant="outlined"
          color="indigo"
          size="small"
          prepend-icon="mdi-file-word-outline"
          class="mr-2 text-none"
          :loading="downloadingDocx"
          :disabled="loadingEditor"
          @click="downloadTestDocx(subsidyId, docType, getHtml)"
        >
          Скачать тестовый .docx
        </v-btn>

        <v-btn
          color="primary"
          variant="flat"
          size="small"
          prepend-icon="mdi-content-save"
          class="mr-2 text-none"
          :loading="saving"
          :disabled="loadingEditor"
          @click="saveTemplate(subsidyId, docType, getHtml, () => emit('saved'))"
        >
          Сохранить шаблон
        </v-btn>

        <v-btn icon="mdi-close" variant="text" size="small" title="Закрыть" @click="requestClose" />
      </v-toolbar>

      <!-- Loading & Load Error -->
      <v-progress-linear v-if="loadingEditor" indeterminate color="deep-purple" />
      <v-alert v-if="loadError" type="error" variant="tonal" density="compact" class="ma-3">
        {{ loadError }}
      </v-alert>

      <!-- Main 3-Column Workspace -->
      <div class="builder-workspace d-flex flex-grow-1 overflow-hidden">
        <!-- 1. Left: Variables Sidebar -->
        <div
          v-show="!sidebarCollapsed && viewMode !== 'preview'"
          class="builder-sidebar flex-shrink-0 h-100"
        >
          <TemplateVariablesSidebar @insert="insertVariable" />
        </div>

        <!-- 2. Center: Toolbar + A4 ContentEditable Editor -->
        <div
          v-show="viewMode === 'editor' || viewMode === 'split'"
          class="builder-pane d-flex flex-column flex-1-1 overflow-hidden"
        >
          <TemplateBuilderToolbar
            :has-selected-image="!!selectedImageEl"
            :selected-image-width="selectedImageWidth"
            @exec="execFormat"
            @insert-table="insertTable"
            @insert-image="insertImage"
            @resize-image="resizeSelectedImage"
            @delete-image="deleteSelectedImage"
          />

          <div class="sheet-scroll flex-grow-1 overflow-y-auto pa-4 pa-md-6">
            <div
              ref="editorRef"
              class="a4-sheet a4-editor"
              contenteditable="true"
              spellcheck="true"
              @input="onEditorInput"
              @keyup="captureRange"
              @mouseup="captureRange"
              @focus="captureRange"
              @blur="captureRange"
              @click="onEditorClick"
            />
          </div>
        </div>

        <!-- 3. Right: Live Preview -->
        <div
          v-show="viewMode === 'preview' || viewMode === 'split'"
          class="builder-pane d-flex flex-column flex-1-1 overflow-hidden border-s"
        >
          <!-- Preview Controls Bar -->
          <div class="pa-2 border-b bg-white">
            <div class="d-flex flex-wrap align-center gap-2">
              <v-select
                v-model="selectedPurchaseId"
                :items="purchaseOptions"
                item-title="label"
                item-value="id"
                label="Предпросмотр на документе:"
                density="compact"
                variant="outlined"
                hide-details
                style="min-width: 240px; max-width: 420px;"
                @update:model-value="runPreview(subsidyId, docType, getHtml, true)"
              />
              <v-btn
                size="small"
                variant="tonal"
                color="indigo"
                prepend-icon="mdi-refresh"
                class="text-none"
                :loading="previewLoading"
                @click="runPreview(subsidyId, docType, getHtml, true)"
              >
                Обновить
              </v-btn>
              <v-spacer />
              <div class="d-flex flex-wrap align-center gap-3 text-caption">
                <span class="d-inline-flex align-center gap-1">
                  <span class="legend-swatch legend-filled" />
                  автозаполнено из карточки
                </span>
                <span class="d-inline-flex align-center gap-1">
                  <span class="legend-swatch legend-empty" />
                  не заполнено в карточке
                </span>
              </div>
            </div>
          </div>

          <v-progress-linear v-if="previewLoading" indeterminate color="indigo" height="2" />

          <v-alert v-if="previewError" type="error" variant="tonal" density="compact" class="mx-3 mt-2 flex-shrink-0">
            <div class="font-weight-bold text-caption">Ошибка синтаксиса шаблона</div>
            <div class="text-caption">{{ previewError }}</div>
          </v-alert>

          <v-alert
            v-if="previewWarnings.length"
            type="warning"
            variant="tonal"
            density="compact"
            class="mx-3 mt-2 flex-shrink-0"
          >
            <div v-for="(w, i) in previewWarnings" :key="i" class="text-caption">{{ w }}</div>
          </v-alert>

          <div class="sheet-scroll flex-grow-1 overflow-y-auto pa-4 pa-md-6">
            <!-- eslint-disable-next-line vue/no-v-html -->
            <div class="a4-sheet a4-preview" v-html="previewHtml" />
          </div>
        </div>
      </div>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useTemplateBuilder } from '@/composables/subsidies/useTemplateBuilder'
import TemplateVariablesSidebar from './TemplateVariablesSidebar.vue'
import TemplateBuilderToolbar from './TemplateBuilderToolbar.vue'
import {
  buildTableElement,
  captureSelectionRange,
  getCleanEditorHtml,
  insertNodeAtRange,
  insertTextAtRange,
  restoreSelectionRange,
} from './templateEditorUtils'

const props = defineProps<{
  subsidyId: number | null
  docType: string | null
}>()

const emit = defineEmits<{
  (e: 'saved'): void
}>()

const open = defineModel<boolean>({ default: false })

const viewMode = ref<'editor' | 'split' | 'preview'>('split')
const sidebarCollapsed = ref(false)
const editorRef = ref<HTMLElement | null>(null)
const currentHtml = ref('')
let savedRange: Range | null = null

const selectedImageEl = ref<HTMLImageElement | null>(null)
const selectedImageWidth = ref('')

const {
  loadingEditor,
  loadError,
  saving,
  downloadingDocx,
  dirty,
  docLabel,
  isCustom,
  selectedPurchaseId,
  purchaseOptions,
  previewHtml,
  previewLoading,
  previewError,
  previewWarnings,
  loadEditorData,
  runPreview,
  schedulePreview,
  downloadTestDocx,
  saveTemplate,
  cleanup,
} = useTemplateBuilder()

function getHtml(): string {
  return editorRef.value ? getCleanEditorHtml(editorRef.value) : currentHtml.value
}

function captureRange() {
  const r = captureSelectionRange(editorRef.value)
  if (r) savedRange = r
}

function handleSelectionChange() {
  if (open.value) captureRange()
}

onMounted(() => {
  document.addEventListener('selectionchange', handleSelectionChange)
})

onBeforeUnmount(() => {
  document.removeEventListener('selectionchange', handleSelectionChange)
  cleanup()
})

function clearSelectedImage() {
  if (selectedImageEl.value) {
    selectedImageEl.value.removeAttribute('data-builder-selected')
    selectedImageEl.value = null
    selectedImageWidth.value = ''
  }
}

function selectImage(img: HTMLImageElement) {
  if (selectedImageEl.value && selectedImageEl.value !== img) {
    selectedImageEl.value.removeAttribute('data-builder-selected')
  }
  img.setAttribute('data-builder-selected', 'true')
  selectedImageEl.value = img
  selectedImageWidth.value = img.style.width || ''
}

function onEditorClick(event: MouseEvent) {
  const target = event.target as HTMLElement | null
  if (target && target.tagName === 'IMG') {
    selectImage(target as HTMLImageElement)
  } else {
    clearSelectedImage()
  }
  captureRange()
}

function syncHtmlFromEditor() {
  currentHtml.value = getCleanEditorHtml(editorRef.value)
  dirty.value = true
  schedulePreview(props.subsidyId, props.docType, getHtml)
}

function onEditorInput() {
  captureRange()
  syncHtmlFromEditor()
}

watch(
  [open, () => props.subsidyId, () => props.docType],
  ([isOpen]) => {
    if (isOpen && props.subsidyId && props.docType) {
      clearSelectedImage()
      savedRange = null
      void loadEditorData(
        props.subsidyId,
        props.docType,
        async (initialHtml) => {
          currentHtml.value = initialHtml
          await nextTick()
          if (editorRef.value) editorRef.value.innerHTML = initialHtml
        },
        getHtml,
      )
    }
  },
  { immediate: true },
)

function insertVariable(tag: string) {
  clearSelectedImage()
  savedRange = insertTextAtRange(editorRef.value, savedRange, tag)
  syncHtmlFromEditor()
}

function execFormat(command: string, value?: string) {
  savedRange = restoreSelectionRange(editorRef.value, savedRange)
  document.execCommand(command, false, value)
  captureRange()
  syncHtmlFromEditor()
}

function insertTable(rows: number, cols: number) {
  clearSelectedImage()
  const table = buildTableElement(rows, cols)
  savedRange = insertNodeAtRange(editorRef.value, savedRange, table)
  syncHtmlFromEditor()
}

function insertImage(dataUrl: string) {
  clearSelectedImage()
  const img = document.createElement('img')
  img.src = dataUrl
  img.style.maxWidth = '100%'
  img.style.width = '50%'
  img.style.height = 'auto'
  savedRange = insertNodeAtRange(editorRef.value, savedRange, img)
  selectImage(img)
  syncHtmlFromEditor()
}

function resizeSelectedImage(widthPct: string) {
  if (!selectedImageEl.value) return
  selectedImageEl.value.style.width = widthPct
  selectedImageEl.value.style.maxWidth = '100%'
  selectedImageEl.value.style.height = 'auto'
  selectedImageWidth.value = widthPct
  syncHtmlFromEditor()
}

function deleteSelectedImage() {
  if (!selectedImageEl.value) return
  selectedImageEl.value.remove()
  clearSelectedImage()
  syncHtmlFromEditor()
}

function requestClose() {
  if (dirty.value && !window.confirm('Есть несохранённые изменения. Закрыть конструктор?')) {
    return
  }
  open.value = false
}
</script>

<style scoped>
.builder-workspace {
  min-height: 0;
}
.builder-sidebar {
  width: 280px;
}
.builder-pane {
  min-width: 0;
  min-height: 0;
}
.sheet-scroll {
  background: #e9edf2;
}
.a4-sheet {
  width: 210mm;
  max-width: 100%;
  min-height: 297mm;
  margin: 0 auto;
  padding: 20mm 15mm 20mm 25mm;
  background: #ffffff;
  box-shadow: 0 2px 14px rgba(15, 23, 42, 0.12);
  border-radius: 2px;
  font-family: 'Times New Roman', Times, serif;
  font-size: 12pt;
  line-height: 1.4;
  color: #111827;
  outline: none;
  overflow-wrap: anywhere;
}
.a4-sheet :deep(table) {
  border-collapse: collapse;
  width: 100%;
  margin: 8px 0;
}
.a4-sheet :deep(td),
.a4-sheet :deep(th) {
  border: 1px solid #334155;
  padding: 4px 6px;
  vertical-align: top;
}
.a4-editor :deep(table[data-borderless="1"] td),
.a4-editor :deep(table[data-borderless="1"] th) {
  border: 1px dashed #cbd5e1 !important;
}
.a4-preview :deep(table[data-borderless="1"]),
.a4-preview :deep(table[data-borderless="1"] td),
.a4-preview :deep(table[data-borderless="1"] th) {
  border: none !important;
}
.a4-sheet :deep(img) {
  max-width: 100%;
  height: auto;
  cursor: pointer;
}
.a4-sheet :deep(img[data-builder-selected]) {
  outline: 2px solid #3f51b5;
  outline-offset: 2px;
}
.legend-swatch {
  display: inline-block;
  width: 12px;
  height: 12px;
  border-radius: 2px;
  border: 1px solid rgba(0, 0, 0, 0.18);
}
.legend-filled {
  background: #fef08a;
}
.legend-empty {
  background: #fecdd3;
}
</style>
