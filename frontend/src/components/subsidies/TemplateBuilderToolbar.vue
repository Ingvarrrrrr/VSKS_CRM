<template>
  <div class="builder-toolbar border-b bg-white px-2 py-1">
    <div class="d-flex flex-wrap align-center gap-1">
      <!-- Block type (Heading / Normal) -->
      <v-menu location="bottom start">
        <template #activator="{ props: menuProps }">
          <v-btn
            v-bind="menuProps"
            size="small"
            variant="tonal"
            prepend-icon="mdi-format-header-1"
            append-icon="mdi-menu-down"
            class="text-none"
            title="Стиль абзаца / заголовок"
            @mousedown.prevent
          >
            Текст
          </v-btn>
        </template>
        <v-list density="compact">
          <v-list-item title="Обычный текст" @mousedown.prevent @click="emit('exec', 'formatBlock', '<P>')" />
          <v-list-item @mousedown.prevent @click="emit('exec', 'formatBlock', '<H1>')">
            <v-list-item-title class="text-h6 font-weight-bold">Заголовок 1</v-list-item-title>
          </v-list-item>
          <v-list-item @mousedown.prevent @click="emit('exec', 'formatBlock', '<H2>')">
            <v-list-item-title class="text-subtitle-1 font-weight-bold">Заголовок 2</v-list-item-title>
          </v-list-item>
          <v-list-item @mousedown.prevent @click="emit('exec', 'formatBlock', '<H3>')">
            <v-list-item-title class="text-subtitle-2 font-weight-bold">Заголовок 3</v-list-item-title>
          </v-list-item>
        </v-list>
      </v-menu>

      <v-divider vertical class="mx-1 my-1" />

      <!-- Bold / Italic / Underline -->
      <v-btn
        icon="mdi-format-bold"
        size="small"
        variant="text"
        title="Жирный (Ctrl+B)"
        @mousedown.prevent
        @click="emit('exec', 'bold')"
      />
      <v-btn
        icon="mdi-format-italic"
        size="small"
        variant="text"
        title="Курсив (Ctrl+I)"
        @mousedown.prevent
        @click="emit('exec', 'italic')"
      />
      <v-btn
        icon="mdi-format-underline"
        size="small"
        variant="text"
        title="Подчёркнутый (Ctrl+U)"
        @mousedown.prevent
        @click="emit('exec', 'underline')"
      />

      <v-divider vertical class="mx-1 my-1" />

      <!-- Alignment -->
      <v-btn
        icon="mdi-format-align-left"
        size="small"
        variant="text"
        title="Выровнять по левому краю"
        @mousedown.prevent
        @click="emit('exec', 'justifyLeft')"
      />
      <v-btn
        icon="mdi-format-align-center"
        size="small"
        variant="text"
        title="По центру"
        @mousedown.prevent
        @click="emit('exec', 'justifyCenter')"
      />
      <v-btn
        icon="mdi-format-align-right"
        size="small"
        variant="text"
        title="По правому краю"
        @mousedown.prevent
        @click="emit('exec', 'justifyRight')"
      />
      <v-btn
        icon="mdi-format-align-justify"
        size="small"
        variant="text"
        title="По ширине"
        @mousedown.prevent
        @click="emit('exec', 'justifyFull')"
      />

      <v-divider vertical class="mx-1 my-1" />

      <!-- Lists -->
      <v-btn
        icon="mdi-format-list-bulleted"
        size="small"
        variant="text"
        title="Маркированный список"
        @mousedown.prevent
        @click="emit('exec', 'insertUnorderedList')"
      />
      <v-btn
        icon="mdi-format-list-numbered"
        size="small"
        variant="text"
        title="Нумерованный список"
        @mousedown.prevent
        @click="emit('exec', 'insertOrderedList')"
      />

      <v-divider vertical class="mx-1 my-1" />

      <!-- Insert Table Popover -->
      <v-menu v-model="tableMenu" :close-on-content-click="false" location="bottom start">
        <template #activator="{ props: tableMenuProps }">
          <v-btn
            v-bind="tableMenuProps"
            size="small"
            variant="tonal"
            color="indigo"
            prepend-icon="mdi-table-plus"
            class="text-none"
            title="Вставить таблицу"
            @mousedown.prevent
          >
            Таблица
          </v-btn>
        </template>
        <v-card width="240" class="pa-3">
          <div class="text-caption font-weight-bold mb-2">
            Вставить таблицу ({{ hoverRows || tableRows }} × {{ hoverCols || tableCols }})
          </div>
          <!-- Quick grid picker -->
          <div class="table-grid mb-3" @mouseleave="hoverRows = 0; hoverCols = 0">
            <div v-for="r in 6" :key="r" class="d-flex gap-1 mb-1">
              <div
                v-for="c in 6"
                :key="c"
                class="table-grid-cell"
                :class="{ active: r <= hoverRows && c <= hoverCols }"
                @mouseenter="hoverRows = r; hoverCols = c"
                @mousedown.prevent
                @click="insertTable(r, c)"
              />
            </div>
          </div>
          <!-- Quick presets + numeric inputs -->
          <div class="d-flex gap-1 mb-2">
            <v-btn size="x-small" variant="outlined" @mousedown.prevent @click="insertTable(2, 2)">2×2</v-btn>
            <v-btn size="x-small" variant="outlined" @mousedown.prevent @click="insertTable(3, 3)">3×3</v-btn>
            <v-btn size="x-small" variant="outlined" @mousedown.prevent @click="insertTable(2, 4)">2×4</v-btn>
          </div>
          <div class="d-flex align-center gap-2">
            <v-text-field
              v-model.number="tableRows"
              type="number"
              label="Строк"
              density="compact"
              variant="outlined"
              min="1"
              max="20"
              hide-details
            />
            <span class="text-caption">×</span>
            <v-text-field
              v-model.number="tableCols"
              type="number"
              label="Колонок"
              density="compact"
              variant="outlined"
              min="1"
              max="12"
              hide-details
            />
          </div>
          <v-btn
            block
            size="small"
            color="primary"
            variant="flat"
            class="mt-2 text-none"
            @mousedown.prevent
            @click="insertTable(tableRows, tableCols)"
          >
            Вставить
          </v-btn>
        </v-card>
      </v-menu>

      <!-- Insert Image -->
      <v-btn
        size="small"
        variant="tonal"
        color="teal"
        prepend-icon="mdi-image-plus"
        class="text-none"
        :loading="imageLoading"
        title="Вставить картинку или логотип"
        @mousedown.prevent
        @click="triggerImagePicker"
      >
        Картинка
      </v-btn>
      <input
        ref="imageInputRef"
        type="file"
        accept="image/*"
        style="display: none"
        @change="onImageFileSelected"
      />
    </div>

    <!-- Selected Image Contextual Controls -->
    <div
      v-if="hasSelectedImage"
      class="d-flex flex-wrap align-center gap-1 mt-1 pt-1 border-t bg-indigo-lighten-5 px-2 py-1 rounded"
    >
      <v-icon icon="mdi-image-edit-outline" size="16" color="indigo" class="mr-1" />
      <span class="text-caption font-weight-medium text-indigo-darken-2 mr-2">Ширина картинки:</span>
      <v-btn
        v-for="pct in ['25%', '50%', '75%', '100%']"
        :key="pct"
        size="x-small"
        :variant="selectedImageWidth === pct ? 'flat' : 'outlined'"
        color="indigo"
        @mousedown.prevent
        @click="emit('resize-image', pct)"
      >
        {{ pct }}
      </v-btn>
      <v-spacer />
      <v-btn
        size="x-small"
        variant="text"
        color="error"
        prepend-icon="mdi-delete-outline"
        class="text-none"
        @mousedown.prevent
        @click="emit('delete-image')"
      >
        Удалить картинку
      </v-btn>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useToast } from '@/composables/useToast'
import { resizeImageFileToDataUrl } from './templateEditorUtils'

defineProps<{
  hasSelectedImage?: boolean
  selectedImageWidth?: string
}>()

const emit = defineEmits<{
  (e: 'exec', command: string, value?: string): void
  (e: 'insert-table', rows: number, cols: number): void
  (e: 'insert-image', dataUrl: string): void
  (e: 'resize-image', widthPct: string): void
  (e: 'delete-image'): void
}>()

const toast = useToast()

const tableMenu = ref(false)
const tableRows = ref(3)
const tableCols = ref(3)
const hoverRows = ref(0)
const hoverCols = ref(0)

const imageInputRef = ref<HTMLInputElement | null>(null)
const imageLoading = ref(false)

function insertTable(rows: number, cols: number) {
  const safeRows = Math.max(1, Math.min(20, Number(rows) || 2))
  const safeCols = Math.max(1, Math.min(12, Number(cols) || 2))
  tableMenu.value = false
  emit('insert-table', safeRows, safeCols)
}

function triggerImagePicker() {
  imageInputRef.value?.click()
}

async function onImageFileSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  imageLoading.value = true
  try {
    const dataUrl = await resizeImageFileToDataUrl(file, 1200)
    emit('insert-image', dataUrl)
  } catch (err: any) {
    toast.addToast(err?.message || 'Ошибка чтения изображения', 'error')
  } finally {
    imageLoading.value = false
    input.value = ''
  }
}
</script>

<style scoped>
.table-grid-cell {
  width: 24px;
  height: 20px;
  border: 1px solid #cbd5e1;
  border-radius: 2px;
  cursor: pointer;
  background: #f8fafc;
  transition: background-color 0.08s ease, border-color 0.08s ease;
}
.table-grid-cell.active {
  background: #c7d2fe;
  border-color: #4f46e5;
}
</style>
