<template>
  <div class="garage-inspector__body">
    <div v-if="loadingLibrary" class="garage-empty">
      <v-progress-circular indeterminate color="#C81D4E" size="28" width="3" />
      <span>Загрузка общей библиотеки…</span>
    </div>

    <template v-else>
      <v-alert
        v-if="libraryError"
        type="error"
        variant="tonal"
        density="compact"
        class="text-caption"
      >
        {{ libraryError }}
      </v-alert>

      <!-- Верхняя плашка: привязанная модель общей библиотеки -->
      <section class="lib-banner">
        <div class="lib-banner__head">
          <div class="lib-banner__badge">
            <v-icon icon="mdi-earth" size="13" />
            <span>Общая база всех организаций</span>
          </div>
          <span v-if="forVehicle?.all_models_count" class="lib-banner__cnt tabular-nums">
            Моделей: {{ forVehicle.all_models_count }}
          </span>
        </div>

        <div v-if="activeModel" class="lib-banner__title">
          {{ activeModelLabel }}
        </div>
        <div v-else class="lib-banner__empty">
          Для {{ vehicleTitle || 'этого ТС' }} модель в библиотеке пока не найдена
        </div>

        <v-autocomplete
          :model-value="activeModel?.id ?? null"
          :items="modelOptions"
          item-title="title"
          item-value="value"
          label="Модель в библиотеке"
          placeholder="Выберите модель…"
          density="compact"
          variant="outlined"
          hide-details
          bg-color="white"
          :loading="loadingModelDetail"
          no-data-text="Модели не найдены"
          @update:model-value="onSelectModel"
        />

        <v-btn
          v-if="canEdit"
          size="small"
          variant="tonal"
          color="primary"
          prepend-icon="mdi-plus-box-outline"
          block
          @click="createModelOpen = true"
        >
          + Добавить модель в библиотеку
        </v-btn>
      </section>

      <template v-if="activeModel">
        <!-- Блок 1: Руководства по эксплуатации и ремонту (PDF) -->
        <section class="lib-sec">
          <div class="lib-sec__head">
            <span class="lib-sec__title">
              Руководства (PDF)
              <span class="garage-tab__badge tabular-nums">{{ activeModel.manuals.length }}</span>
            </span>
            <v-btn
              v-if="canEdit"
              size="x-small"
              color="#C81D4E"
              variant="flat"
              class="text-white"
              prepend-icon="mdi-file-upload-outline"
              @click="uploadManualOpen = true"
            >
              + Загрузить PDF
            </v-btn>
          </div>

          <v-text-field
            v-model="manualSearchQuery"
            density="compact"
            variant="outlined"
            hide-details
            clearable
            bg-color="white"
            placeholder="Поиск по тексту руководств…"
            prepend-inner-icon="mdi-text-search"
            :loading="searchingManuals"
            @update:model-value="onSearchManualInput"
          />

          <div v-if="manualSearchQuery && !searchingManuals" class="lib-hits">
            <div v-if="!searchHits.length" class="lib-hits__empty">
              По запросу «{{ manualSearchQuery }}» совпадений в PDF не найдено
            </div>
            <button
              v-for="(hit, idx) in searchHits"
              :key="`${hit.manual_id}-${hit.page_number}-${idx}`"
              type="button"
              class="lib-hit"
              @click="onOpenSearchHit(hit)"
            >
              <div class="lib-hit__head">
                <span class="lib-hit__doc">{{ hit.manual_title }}</span>
                <span class="lib-hit__page tabular-nums">стр. {{ hit.page_number }}</span>
              </div>
              <div class="lib-hit__snippet">{{ hit.snippet }}</div>
            </button>
          </div>

          <div v-if="!activeModel.manuals.length" class="lib-empty-box">
            Руководства для этой модели ещё не загружены
          </div>

          <div v-else class="garage-list">
            <div v-for="m in activeModel.manuals" :key="m.id" class="garage-card lib-card">
              <div class="garage-card__head">
                <span class="garage-zone-chip">
                  {{ MANUAL_TYPE_LABEL[m.manual_type] || m.manual_type }}
                </span>
                <span v-if="m.page_count" class="garage-link-tag tabular-nums">
                  {{ m.page_count }} стр.
                </span>
                <span class="garage-link-tag tabular-nums">
                  {{ formatLibraryFileSize(m.file_size) }}
                </span>
                <v-spacer />
              </div>

              <div class="garage-card__title">{{ m.title }}</div>
              <div v-if="m.uploaded_by_org_name" class="garage-card__desc">
                Добавил: {{ m.uploaded_by_org_name }}
              </div>

              <div class="garage-card__foot">
                <v-btn
                  size="x-small"
                  variant="tonal"
                  color="primary"
                  prepend-icon="mdi-file-pdf-box"
                  :loading="downloadingManualId === m.id"
                  @click="onOpenManual(m, false)"
                >
                  Открыть PDF
                </v-btn>
                <v-btn
                  size="x-small"
                  variant="text"
                  icon="mdi-download-outline"
                  title="Скачать PDF"
                  :loading="downloadingManualId === m.id"
                  @click="onOpenManual(m, true)"
                />
                <v-spacer />
                <v-btn
                  v-if="canEdit"
                  size="x-small"
                  variant="text"
                  color="error"
                  icon="mdi-delete-outline"
                  title="Удалить руководство"
                  :loading="deletingManualId === m.id"
                  @click="onDeleteManual(m)"
                />
              </div>
            </div>
          </div>
        </section>

        <v-divider />

        <!-- Блок 2: Пользовательские 3D-сканы (.glb) -->
        <GarageLibraryScansSection
          :scans="activeModel.scans"
          :active-scan-id="activeScanId"
          :active-scan-title="activeScanTitle"
          :applying-scan-id="applyingScanId"
          :deleting-scan-id="deletingScanId"
          :can-edit="canEdit"
          @open-upload="uploadScanOpen = true"
          @apply-scan="scanId => $emit('apply-scan', scanId)"
          @delete-scan="onDeleteScan"
        />
      </template>
    </template>

    <GarageLibraryUploadDialogs
      v-model:create-model-open="createModelOpen"
      v-model:upload-manual-open="uploadManualOpen"
      v-model:upload-scan-open="uploadScanOpen"
      :default-brand="vehicleBrand"
      :default-model="vehicleModel"
      :default-body-type="vehicleBodyType"
      :creating-model="creatingModel"
      :uploading-manual="uploadingManual"
      :uploading-scan="uploadingScan"
      @create-model="onCreateModel"
      @upload-manual="onUploadManual"
      @upload-scan="onUploadScan"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useToast } from '@/composables/useToast'
import {
  formatLibraryFileSize,
  MANUAL_TYPE_LABEL,
  type VehicleLibraryModelCreatePayload,
  type VehicleManualItem,
  type VehicleManualSearchHit,
  type VehicleScanItem,
} from '@/composables/fleet/garageTypes'
import { useVehicleLibrary } from '@/composables/fleet/useVehicleLibrary'
import GarageLibraryScansSection from './GarageLibraryScansSection.vue'
import GarageLibraryUploadDialogs from './GarageLibraryUploadDialogs.vue'

const props = defineProps<{
  vehicleId: number
  vehicleBrand?: string | null
  vehicleModel?: string | null
  vehicleBodyType?: string | null
  activeScanId?: number | null
  activeScanTitle?: string | null
  applyingScanId?: number | null
  canEdit: boolean
}>()

const emit = defineEmits<{
  (e: 'apply-scan', scanId: number | null): void
}>()

const { success: toastSuccess, error: toastError } = useToast()
const {
  forVehicle, allModels, activeModel, searchHits,
  loadingLibrary, loadingModelDetail, creatingModel, uploadingManual, uploadingScan,
  searchingManuals, downloadingManualId, deletingManualId, deletingScanId, libraryError,
  loadForVehicle, selectModel, createModel, uploadManual, openManualPdf,
  searchManuals, deleteManual, uploadScan, deleteScan,
} = useVehicleLibrary()

const createModelOpen = ref(false)
const uploadManualOpen = ref(false)
const uploadScanOpen = ref(false)
const manualSearchQuery = ref('')
let searchTimer: ReturnType<typeof setTimeout> | null = null

const vehicleTitle = computed(() =>
  [props.vehicleBrand, props.vehicleModel].filter(Boolean).join(' '),
)

const activeModelLabel = computed(() => {
  const m = activeModel.value
  return m ? [m.brand, m.model, m.generation].filter(Boolean).join(' ') : ''
})

const modelOptions = computed(() => {
  const map = new Map<number, { value: number; title: string }>()
  for (const s of [...(forVehicle.value?.suggestions ?? []), ...allModels.value]) {
    if (map.has(s.id)) continue
    const name = [s.brand, s.model, s.generation].filter(Boolean).join(' ')
    map.set(s.id, {
      value: s.id,
      title: `${name} (${s.manuals_count} PDF · ${s.scans_count} 3D)`,
    })
  }
  return Array.from(map.values())
})

function onSelectModel(modelId: number | null) {
  manualSearchQuery.value = ''
  selectModel(modelId)
}

function onSearchManualInput(val: string | null) {
  if (searchTimer) clearTimeout(searchTimer)
  const q = (val || '').trim()
  if (!q) {
    searchHits.value = []
    return
  }
  searchTimer = setTimeout(() => {
    searchManuals(activeModel.value?.id ?? null, q).catch(() => {})
  }, 350)
}

async function onCreateModel(payload: VehicleLibraryModelCreatePayload) {
  try {
    await createModel(payload)
    createModelOpen.value = false
    toastSuccess('Модель добавлена в общую библиотеку')
  } catch (e: any) {
    toastError(e?.detail || e?.message || 'Не удалось создать модель')
  }
}

async function onUploadManual(payload: { title: string; manual_type: string; file: File }) {
  if (!activeModel.value) return
  try {
    await uploadManual(activeModel.value.id, payload)
    uploadManualOpen.value = false
    toastSuccess('PDF-руководство загружено')
  } catch (e: any) {
    toastError(e?.detail || e?.message || 'Не удалось загрузить PDF')
  }
}

async function onOpenManual(manual: VehicleManualItem, forceDownload: boolean, pageNumber?: number) {
  try {
    await openManualPdf(manual, forceDownload, pageNumber)
  } catch (e: any) {
    toastError(e?.message || 'Не удалось открыть PDF')
  }
}

async function onOpenSearchHit(hit: VehicleManualSearchHit) {
  const existing = activeModel.value?.manuals.find(m => m.id === hit.manual_id)
  const target: VehicleManualItem = existing ?? {
    id: hit.manual_id,
    library_model_id: activeModel.value?.id ?? 0,
    title: hit.manual_title,
    manual_type: 'other',
    file_name: `${hit.manual_title}.pdf`,
    file_size: 0,
    page_count: null,
    uploaded_by_org_name: null,
    created_at: '',
  }
  await onOpenManual(target, false, hit.page_number)
}

async function onDeleteManual(manual: VehicleManualItem) {
  if (!window.confirm(`Удалить руководство «${manual.title}» из общей библиотеки?`)) return
  try {
    await deleteManual(manual.id)
    toastSuccess('Руководство удалено')
  } catch (e: any) {
    toastError(e?.detail || e?.message || 'Не удалось удалить руководство')
  }
}

async function onUploadScan(payload: {
  title: string
  scan_scope: string
  source_app: string
  file: File
}) {
  if (!activeModel.value) return
  try {
    await uploadScan(activeModel.value.id, payload)
    uploadScanOpen.value = false
    toastSuccess('3D-скан загружен в общую библиотеку')
  } catch (e: any) {
    toastError(e?.detail || e?.message || 'Не удалось загрузить 3D-скан')
  }
}

async function onDeleteScan(scan: VehicleScanItem) {
  if (!window.confirm(`Удалить 3D-скан «${scan.title}» из общей библиотеки?`)) return
  try {
    await deleteScan(scan.id)
    if (props.activeScanId === scan.id) emit('apply-scan', null)
    toastSuccess('3D-скан удалён')
  } catch (e: any) {
    toastError(e?.detail || e?.message || 'Не удалось удалить 3D-скан')
  }
}

onMounted(() => {
  if (props.vehicleId) loadForVehicle(props.vehicleId)
})

watch(() => props.vehicleId, (id) => {
  manualSearchQuery.value = ''
  if (id) loadForVehicle(id)
})
</script>

<style scoped src="./garageInspector.css"></style>
<style scoped src="./garageLibrary.css"></style>
