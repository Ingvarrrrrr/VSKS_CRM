<template>
  <aside class="garage-inspector">
    <div class="garage-inspector__head">
      <span class="garage-inspector__title">{{ SECTION_TITLE[activeTab] }}</span>
      <button
        type="button"
        class="garage-inspector__close"
        title="Скрыть панель (Обзор 360°)"
        @click="$emit('close')"
      >
        <v-icon icon="mdi-close" size="16" />
      </button>
    </div>

    <div class="garage-inspector__tabs">
      <button
        type="button"
        class="garage-tab"
        :class="{ 'garage-tab--active': activeTab === 'defects' }"
        @click="$emit('update:activeTab', 'defects')"
      >
        Дефекты
        <span class="garage-tab__badge" :class="{ 'garage-tab__badge--alert': openDefectsCount > 0 }">
          {{ defects.length }}
        </span>
      </button>
      <button
        type="button"
        class="garage-tab"
        :class="{ 'garage-tab--active': activeTab === 'paint' }"
        @click="$emit('update:activeTab', 'paint')"
      >
        Покраска
      </button>
      <button
        type="button"
        class="garage-tab"
        :class="{ 'garage-tab--active': activeTab === 'repairs' }"
        @click="$emit('update:activeTab', 'repairs')"
      >
        ТО
        <span class="garage-tab__badge">{{ repairs.length }}</span>
      </button>
      <button
        type="button"
        class="garage-tab"
        :class="{ 'garage-tab--active': activeTab === 'parts' }"
        @click="$emit('update:activeTab', 'parts')"
      >
        Детали
        <span class="garage-tab__badge">{{ parts.length }}</span>
      </button>
      <button
        type="button"
        class="garage-tab"
        :class="{ 'garage-tab--active': activeTab === 'guides' }"
        @click="$emit('update:activeTab', 'guides')"
      >
        3D-Ремонт
      </button>
      <button
        type="button"
        class="garage-tab"
        :class="{ 'garage-tab--active': activeTab === 'library' }"
        @click="$emit('update:activeTab', 'library')"
      >
        Библиотека
      </button>
    </div>

    <!-- Вкладка 1: Дефекты кузова -->
    <div v-if="activeTab === 'defects'" class="garage-inspector__body">
      <div class="garage-inspector__toolbar">
        <div class="garage-filter-pills">
          <button
            v-for="f in defectFilters"
            :key="f.id"
            type="button"
            class="garage-pill"
            :class="{ 'garage-pill--active': defectFilter === f.id }"
            @click="defectFilter = f.id"
          >
            {{ f.label }}
          </button>
        </div>
        <v-btn
          v-if="canEdit"
          size="small"
          :color="isPlacingDefect ? 'error' : 'primary'"
          :variant="isPlacingDefect ? 'tonal' : 'flat'"
          prepend-icon="mdi-map-marker-plus"
          @click="$emit('toggle-placing')"
        >
          {{ isPlacingDefect ? 'Отменить' : 'Отметить на кузове' }}
        </v-btn>
      </div>

      <div v-if="!filteredDefects.length" class="garage-empty">
        <v-icon icon="mdi-shield-check-outline" size="28" color="#94a3b8" />
        <span>Дефекты не найдены</span>
      </div>

      <div v-else class="garage-list">
        <div
          v-for="d in filteredDefects"
          :key="d.id"
          class="garage-card"
          :class="{
            'garage-card--dim': hasActiveFocus && !isDefectFocused(d.id),
            'garage-card--focused': hasActiveFocus && isDefectFocused(d.id),
            'garage-card--critical': d.severity === 'critical' && d.status !== 'resolved',
          }"
          @mouseenter="$emit('hover', { type: 'defect', id: d.id })"
          @mouseleave="$emit('clear-hover')"
          @click="$emit('focus-defect', d)"
        >
          <div class="garage-card__head">
            <span class="garage-sev" :class="`garage-sev--${d.severity}`">
              {{ SEVERITY_LABEL[d.severity] }}
            </span>
            <span v-if="d.zone" class="garage-zone-chip">{{ d.zone }}</span>
            <v-spacer />
            <select
              v-if="canEdit"
              class="garage-status-select"
              :value="d.status"
              @click.stop
              @change="onStatusSelect(d, $event)"
            >
              <option value="open">Открыт</option>
              <option value="in_progress">В работе</option>
              <option value="resolved">Исправлен</option>
            </select>
            <span v-else class="garage-status-chip">{{ STATUS_LABEL[d.status] }}</span>
          </div>

          <div class="garage-card__title">{{ d.title }}</div>
          <div v-if="d.comment" class="garage-card__desc">{{ d.comment }}</div>

          <div v-if="d.linked_repair_id || d.linked_purchase_item_id || canEdit" class="garage-card__foot">
            <span v-if="d.linked_repair_id" class="garage-link-tag">
              ТО #{{ d.linked_repair_id }}
            </span>
            <span v-if="d.linked_purchase_item_id" class="garage-link-tag">
              Запчасть #{{ d.linked_purchase_item_id }}
            </span>
            <v-spacer />
            <template v-if="canEdit">
              <v-btn
                icon="mdi-pencil-outline"
                size="x-small"
                variant="text"
                density="compact"
                @click.stop="$emit('edit-defect', d)"
              />
              <v-btn
                icon="mdi-delete-outline"
                size="x-small"
                variant="text"
                density="compact"
                color="error"
                @click.stop="$emit('delete-defect', d)"
              />
            </template>
          </div>
        </div>
      </div>
    </div>

    <!-- Вкладка 2: Покраска и выбор 3D-модели -->
    <div v-else-if="activeTab === 'paint'" class="garage-inspector__body">
      <GaragePaintPanel
        :paint-color="paintColor"
        :paint-finish="paintFinish"
        :current-model-id="currentModelId"
        :is-model-override="isModelOverride"
        :catalog-3d="catalog3d"
        :can-edit="canEdit"
        :saving-paint="savingPaint"
        :saving-model="savingModel"
        @preview-paint="(c, f) => $emit('preview-paint', c, f)"
        @save-paint="(c, f) => $emit('save-paint', c, f)"
        @select-model="id => $emit('select-model', id)"
      />
    </div>

    <!-- Вкладка 3: История ТО -->
    <GarageRepairsTab
      v-else-if="activeTab === 'repairs'"
      :repairs="repairs"
      :parts="parts"
      :can-edit="canEdit"
      :has-active-focus="hasActiveFocus"
      :is-repair-focused="isRepairFocused"
      :uploading-repair-id="uploadingRepairId"
      :downloading-id="downloadingAttId"
      @hover="e => $emit('hover', e)"
      @clear-hover="$emit('clear-hover')"
      @open-link-purchase="$emit('open-link-purchase', true)"
      @upload-attachment="(rid, kind, file) => $emit('upload-attachment', rid, kind, file)"
      @download-attachment="att => $emit('download-attachment', att)"
    />

    <!-- Вкладка 4: Купленные запчасти -->
    <GaragePartsTab
      v-else-if="activeTab === 'parts'"
      :parts="parts"
      :can-edit="canEdit"
      :has-active-focus="hasActiveFocus"
      :is-part-focused="isPartFocused"
      @hover="e => $emit('hover', e)"
      @clear-hover="$emit('clear-hover')"
      @open-link-purchase="$emit('open-link-purchase', false)"
      @unlink-purchase="pid => $emit('unlink-purchase', pid)"
    />

    <!-- Вкладка 5: Пошаговый 3D-мастер ремонтов -->
    <GarageRepairGuideTab
      v-else-if="activeTab === 'guides'"
      :vehicle-id="vehicle.id"
      :xray-mode="Boolean(xrayMode)"
      :demo-mode="Boolean(demoMode)"
      :demo-title="demoTitle || ''"
      :active-guide-id="activeGuideId ?? null"
      :active-step-idx="activeStepIdx ?? 0"
      @toggle-xray="v => $emit('toggle-xray', v)"
      @focus-step="s => $emit('focus-step', s)"
      @enter-demo="p => $emit('enter-demo', p)"
      @exit-demo="$emit('exit-demo')"
      @update:active-guide-id="id => $emit('update:activeGuideId', id)"
      @update:active-step-idx="idx => $emit('update:activeStepIdx', idx)"
    />

    <!-- Вкладка 6: Общая библиотека авто (PDF + 3D-сканы) -->
    <GarageLibraryTab
      v-else
      :vehicle-id="vehicle.id"
      :vehicle-brand="vehicle.brand"
      :vehicle-model="vehicle.model"
      :vehicle-body-type="vehicle.body_type"
      :active-scan-id="vehicle.custom_scan_id ?? null"
      :active-scan-title="vehicle.custom_scan_title ?? null"
      :applying-scan-id="applyingScanId"
      :can-edit="canEdit"
      @apply-scan="scanId => $emit('apply-scan', scanId)"
    />
  </aside>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import GaragePaintPanel from './GaragePaintPanel.vue'
import GarageRepairsTab from './GarageRepairsTab.vue'
import GaragePartsTab from './GaragePartsTab.vue'
import GarageRepairGuideTab from './GarageRepairGuideTab.vue'
import GarageLibraryTab from './GarageLibraryTab.vue'
import type { PaintFinish } from '@/composables/fleet/garagePaint'
import {
  type DefectSeverity,
  type DefectStatus,
  type GarageDefect,
  type GarageHoverEntity,
  type GaragePart,
  type GarageRepair,
  type GarageRepairAttachment,
  type RepairGuideStep,
  type Vehicle3DModel,
  type VehicleGarageSummary,
} from '@/composables/fleet/useVehicleGarage'

export type InspectorTab = 'defects' | 'paint' | 'repairs' | 'parts' | 'guides' | 'library'

const props = defineProps<{
  activeTab: InspectorTab
  vehicle: VehicleGarageSummary
  defects: GarageDefect[]
  repairs: GarageRepair[]
  parts: GaragePart[]
  catalog3d: Vehicle3DModel[]
  paintColor: string | null
  paintFinish: PaintFinish
  currentModelId: string
  isModelOverride: boolean
  savingPaint: boolean
  savingModel: boolean
  canEdit: boolean
  isPlacingDefect: boolean
  hasActiveFocus: boolean
  isDefectFocused: (id: number) => boolean
  isRepairFocused: (id: number) => boolean
  isPartFocused: (id: number) => boolean
  uploadingRepairId?: number | null
  downloadingAttId?: number | null
  applyingScanId?: number | null
  xrayMode?: boolean
  demoMode?: boolean
  demoTitle?: string
  activeGuideId?: number | null
  activeStepIdx?: number
}>()

const emit = defineEmits<{
  (e: 'update:activeTab', tab: InspectorTab): void
  (e: 'close'): void
  (e: 'toggle-placing'): void
  (e: 'focus-defect', defect: GarageDefect): void
  (e: 'edit-defect', defect: GarageDefect): void
  (e: 'delete-defect', defect: GarageDefect): void
  (e: 'change-defect-status', defect: GarageDefect, status: DefectStatus): void
  (e: 'hover', entity: GarageHoverEntity): void
  (e: 'clear-hover'): void
  (e: 'preview-paint', color: string | null, finish: PaintFinish): void
  (e: 'save-paint', color: string | null, finish: PaintFinish): void
  (e: 'select-model', model3dId: string | null): void
  (e: 'open-link-purchase', defaultCreateRepair: boolean): void
  (e: 'unlink-purchase', purchaseId: number): void
  (e: 'upload-attachment', repairId: number, kind: string, file: File): void
  (e: 'download-attachment', att: GarageRepairAttachment): void
  (e: 'apply-scan', scanId: number | null): void
  (e: 'toggle-xray', enabled: boolean): void
  (e: 'focus-step', step: RepairGuideStep | null): void
  (e: 'enter-demo', payload: { previewUrl: string; label: string }): void
  (e: 'exit-demo'): void
  (e: 'update:activeGuideId', id: number | null): void
  (e: 'update:activeStepIdx', idx: number): void
}>()

const SECTION_TITLE: Record<InspectorTab, string> = {
  defects: 'Дефекты кузова',
  paint: 'Покраска и 3D-модель',
  repairs: 'История ТО и ремонтов',
  parts: 'Купленные запчасти',
  guides: 'Пошаговый 3D-ремонт',
  library: 'Библиотека авто',
}

const defectFilter = ref<'all' | 'open' | 'resolved'>('all')

const defectFilters: Array<{ id: 'all' | 'open' | 'resolved'; label: string }> = [
  { id: 'all', label: 'Все' },
  { id: 'open', label: 'Открытые' },
  { id: 'resolved', label: 'Исправленные' },
]

const SEVERITY_LABEL: Record<DefectSeverity, string> = {
  low: 'Низкая',
  medium: 'Средняя',
  high: 'Высокая',
  critical: 'Критичная',
}

const STATUS_LABEL: Record<DefectStatus, string> = {
  open: 'Открыт',
  in_progress: 'В работе',
  resolved: 'Исправлен',
}

const openDefectsCount = computed(() => props.defects.filter(d => d.status !== 'resolved').length)

const filteredDefects = computed(() => {
  if (defectFilter.value === 'open') return props.defects.filter(d => d.status !== 'resolved')
  if (defectFilter.value === 'resolved') return props.defects.filter(d => d.status === 'resolved')
  return props.defects
})

function onStatusSelect(defect: GarageDefect, ev: Event) {
  const value = (ev.target as HTMLSelectElement).value as DefectStatus
  emit('change-defect-status', defect, value)
}
</script>

<style scoped src="./garageInspector.css"></style>
