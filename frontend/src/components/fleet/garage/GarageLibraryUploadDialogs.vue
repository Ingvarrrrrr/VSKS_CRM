<template>
  <!-- 1. Диалог создания модели в общей библиотеке -->
  <v-dialog
    :model-value="createModelOpen"
    max-width="480"
    @update:model-value="$emit('update:createModelOpen', $event)"
  >
    <v-card class="garage-dialog">
      <v-card-title class="d-flex align-center justify-space-between px-5 pt-4 pb-2">
        <span class="text-subtitle-1 font-weight-bold">
          Новая модель в общей библиотеке
        </span>
        <v-btn
          icon="mdi-close"
          variant="text"
          size="small"
          @click="$emit('update:createModelOpen', false)"
        />
      </v-card-title>
      <v-card-text class="px-5 pt-2 pb-4 d-flex flex-column ga-3">
        <div class="text-caption text-medium-emphasis">
          Модель, загруженные руководства PDF и 3D-сканы будут доступны всем организациям ВСКС.
        </div>
        <v-text-field
          v-model="modelForm.brand"
          label="Марка *"
          placeholder="Например: Haval, КАМАЗ, ГАЗель"
          density="compact"
          variant="outlined"
          hide-details
        />
        <v-text-field
          v-model="modelForm.model"
          label="Модель *"
          placeholder="Например: Dargo, 43118, Next"
          density="compact"
          variant="outlined"
          hide-details
        />
        <v-row dense>
          <v-col cols="12" sm="6">
            <v-text-field
              v-model="modelForm.generation"
              label="Поколение / модификация"
              placeholder="Например: 2022–н.в."
              density="compact"
              variant="outlined"
              hide-details
            />
          </v-col>
          <v-col cols="12" sm="6">
            <v-text-field
              v-model="modelForm.body_type"
              label="Тип кузова"
              placeholder="Внедорожник, фургон…"
              density="compact"
              variant="outlined"
              hide-details
            />
          </v-col>
        </v-row>
      </v-card-text>
      <v-divider />
      <v-card-actions class="px-5 py-3">
        <v-spacer />
        <v-btn variant="text" @click="$emit('update:createModelOpen', false)">Отмена</v-btn>
        <v-btn
          color="#C81D4E"
          variant="flat"
          class="text-white"
          :loading="creatingModel"
          :disabled="!modelForm.brand.trim() || !modelForm.model.trim()"
          @click="submitCreateModel"
        >
          Создать модель
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <!-- 2. Диалог загрузки PDF-руководства -->
  <v-dialog
    :model-value="uploadManualOpen"
    max-width="480"
    @update:model-value="$emit('update:uploadManualOpen', $event)"
  >
    <v-card class="garage-dialog">
      <v-card-title class="d-flex align-center justify-space-between px-5 pt-4 pb-2">
        <span class="text-subtitle-1 font-weight-bold">
          Загрузить руководство (PDF)
        </span>
        <v-btn
          icon="mdi-close"
          variant="text"
          size="small"
          @click="$emit('update:uploadManualOpen', false)"
        />
      </v-card-title>
      <v-card-text class="px-5 pt-2 pb-4 d-flex flex-column ga-3">
        <v-text-field
          v-model="manualForm.title"
          label="Название документа *"
          placeholder="Например: Руководство по эксплуатации"
          density="compact"
          variant="outlined"
          hide-details
        />
        <v-select
          v-model="manualForm.manual_type"
          :items="MANUAL_TYPE_OPTIONS"
          label="Раздел / тип документа"
          density="compact"
          variant="outlined"
          hide-details
        />
        <v-file-input
          v-model="manualFileList"
          label="PDF-файл *"
          accept=".pdf,application/pdf"
          prepend-icon="mdi-file-pdf-box"
          density="compact"
          variant="outlined"
          hide-details
          show-size
          @update:model-value="onManualFileChange"
        />
      </v-card-text>
      <v-divider />
      <v-card-actions class="px-5 py-3">
        <v-spacer />
        <v-btn variant="text" @click="$emit('update:uploadManualOpen', false)">Отмена</v-btn>
        <v-btn
          color="#C81D4E"
          variant="flat"
          class="text-white"
          :loading="uploadingManual"
          :disabled="!manualForm.title.trim() || !manualSelectedFile"
          @click="submitUploadManual"
        >
          Загрузить PDF
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <!-- 3. Диалог загрузки 3D-скана (.glb) -->
  <v-dialog
    :model-value="uploadScanOpen"
    max-width="500"
    @update:model-value="$emit('update:uploadScanOpen', $event)"
  >
    <v-card class="garage-dialog">
      <v-card-title class="d-flex align-center justify-space-between px-5 pt-4 pb-2">
        <span class="text-subtitle-1 font-weight-bold">
          Загрузить 3D-скан (.glb)
        </span>
        <v-btn
          icon="mdi-close"
          variant="text"
          size="small"
          @click="$emit('update:uploadScanOpen', false)"
        />
      </v-card-title>
      <v-card-text class="px-5 pt-2 pb-4 d-flex flex-column ga-3">
        <div class="text-caption text-medium-emphasis">
          Отсканируйте автомобиль или узел в Scaniverse / KIRI Engine и экспортируйте в формат <code>.glb</code>.
        </div>
        <v-text-field
          v-model="scanForm.title"
          label="Название 3D-скана *"
          placeholder="Например: Скан кузова (Scaniverse)"
          density="compact"
          variant="outlined"
          hide-details
        />
        <v-row dense>
          <v-col cols="12" sm="6">
            <v-select
              v-model="scanForm.scan_scope"
              :items="SCAN_SCOPE_OPTIONS"
              label="Зона сканирования"
              density="compact"
              variant="outlined"
              hide-details
            />
          </v-col>
          <v-col cols="12" sm="6">
            <v-combobox
              v-model="scanForm.source_app"
              :items="SOURCE_APP_PRESETS"
              label="Приложение сканера"
              density="compact"
              variant="outlined"
              hide-details
            />
          </v-col>
        </v-row>
        <v-file-input
          v-model="scanFileList"
          label="Файл 3D-скана (.glb) *"
          accept=".glb,model/gltf-binary"
          prepend-icon="mdi-cube-scan"
          density="compact"
          variant="outlined"
          hide-details
          show-size
          @update:model-value="onScanFileChange"
        />
      </v-card-text>
      <v-divider />
      <v-card-actions class="px-5 py-3">
        <v-spacer />
        <v-btn variant="text" @click="$emit('update:uploadScanOpen', false)">Отмена</v-btn>
        <v-btn
          color="#C81D4E"
          variant="flat"
          class="text-white"
          :loading="uploadingScan"
          :disabled="!scanForm.title.trim() || !scanSelectedFile"
          @click="submitUploadScan"
        >
          Загрузить скан
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import {
  MANUAL_TYPE_OPTIONS,
  SCAN_SCOPE_OPTIONS,
  type VehicleLibraryModelCreatePayload,
} from '@/composables/fleet/garageTypes'

const props = defineProps<{
  createModelOpen: boolean
  uploadManualOpen: boolean
  uploadScanOpen: boolean
  defaultBrand?: string | null
  defaultModel?: string | null
  defaultBodyType?: string | null
  creatingModel?: boolean
  uploadingManual?: boolean
  uploadingScan?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:createModelOpen', v: boolean): void
  (e: 'update:uploadManualOpen', v: boolean): void
  (e: 'update:uploadScanOpen', v: boolean): void
  (e: 'create-model', payload: VehicleLibraryModelCreatePayload): void
  (e: 'upload-manual', payload: { title: string; manual_type: string; file: File }): void
  (e: 'upload-scan', payload: { title: string; scan_scope: string; source_app: string; file: File }): void
}>()

const SOURCE_APP_PRESETS = ['Scaniverse', 'KIRI Engine', 'Polycam', 'Luma', 'Другое']

const modelForm = reactive({
  brand: '',
  model: '',
  generation: '',
  body_type: '',
})

const manualForm = reactive({
  title: '',
  manual_type: 'owner',
})
const manualFileList = ref<File | File[] | null>(null)
const manualSelectedFile = computed<File | null>(() => {
  const f = manualFileList.value
  return Array.isArray(f) ? f[0] ?? null : f
})

const scanForm = reactive({
  title: '',
  scan_scope: 'exterior',
  source_app: 'Scaniverse',
})
const scanFileList = ref<File | File[] | null>(null)
const scanSelectedFile = computed<File | null>(() => {
  const f = scanFileList.value
  return Array.isArray(f) ? f[0] ?? null : f
})

watch(() => props.createModelOpen, (open) => {
  if (!open) return
  modelForm.brand = (props.defaultBrand || '').trim()
  modelForm.model = (props.defaultModel || '').trim()
  modelForm.generation = ''
  modelForm.body_type = (props.defaultBodyType || '').trim()
})

watch(() => props.uploadManualOpen, (open) => {
  if (!open) return
  manualForm.title = ''
  manualForm.manual_type = 'owner'
  manualFileList.value = null
})

watch(() => props.uploadScanOpen, (open) => {
  if (!open) return
  scanForm.title = ''
  scanForm.scan_scope = 'exterior'
  scanForm.source_app = 'Scaniverse'
  scanFileList.value = null
})

function onManualFileChange(val: File | File[] | null) {
  const f = Array.isArray(val) ? val[0] : val
  if (f && !manualForm.title.trim()) {
    manualForm.title = f.name.replace(/\.pdf$/i, '')
  }
}

function onScanFileChange(val: File | File[] | null) {
  const f = Array.isArray(val) ? val[0] : val
  if (f && !scanForm.title.trim()) {
    scanForm.title = f.name.replace(/\.glb$/i, '')
  }
}

function submitCreateModel() {
  if (!modelForm.brand.trim() || !modelForm.model.trim()) return
  emit('create-model', {
    brand: modelForm.brand.trim(),
    model: modelForm.model.trim(),
    generation: modelForm.generation.trim() || null,
    body_type: modelForm.body_type.trim() || null,
  })
}

function submitUploadManual() {
  const file = manualSelectedFile.value
  if (!manualForm.title.trim() || !file) return
  emit('upload-manual', {
    title: manualForm.title.trim(),
    manual_type: manualForm.manual_type,
    file,
  })
}

function submitUploadScan() {
  const file = scanSelectedFile.value
  if (!scanForm.title.trim() || !file) return
  emit('upload-scan', {
    title: scanForm.title.trim(),
    scan_scope: scanForm.scan_scope,
    source_app: (scanForm.source_app || '').trim() || 'Scaniverse',
    file,
  })
}
</script>

<style scoped>
.garage-dialog {
  background: #ffffff;
  border: 1px solid #d8dce0;
  border-top: 3px solid #c81d4e;
}
</style>
