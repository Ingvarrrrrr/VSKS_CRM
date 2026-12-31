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
    <div v-else-if="activeTab === 'repairs'" class="garage-inspector__body">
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

          <div class="garage-card__foot">
            <span class="garage-link-tag tabular-nums">
              Запчастей: {{ partsCountByRepair(r.id) }}
            </span>
            <span v-if="r.attachments_count > 0" class="garage-link-tag tabular-nums">
              Файлов: {{ r.attachments_count }}
            </span>
            <v-spacer />
            <span class="garage-money tabular-nums">{{ formatGarageRub(r.cost_amount) }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Вкладка 3: Купленные запчасти -->
    <div v-else class="garage-inspector__body">
      <div class="garage-inspector__toolbar">
        <v-text-field
          v-model="partSearch"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          placeholder="Поиск запчасти или № закупки…"
          prepend-inner-icon="mdi-magnify"
          bg-color="white"
        />
      </div>

      <div v-if="!groupedPurchases.length" class="garage-empty">
        <v-icon icon="mdi-cog-outline" size="28" color="#94a3b8" />
        <span>Привязанные закупки запчастей не найдены</span>
      </div>

      <div v-else class="garage-list">
        <div
          v-for="grp in groupedPurchases"
          :key="grp.purchase_id"
          class="garage-purchase-group"
        >
          <button
            type="button"
            class="garage-purchase-head"
            @click="toggleGroup(grp.purchase_id)"
          >
            <v-icon
              :icon="collapsedGroups.has(grp.purchase_id) ? 'mdi-chevron-right' : 'mdi-chevron-down'"
              size="16"
            />
            <div class="garage-purchase-head__info">
              <div class="garage-purchase-head__title">
                Закупка №{{ grp.purchase_number || grp.purchase_id }}
                <span v-if="grp.purchase_date" class="garage-purchase-head__date tabular-nums">
                  от {{ formatGarageDate(grp.purchase_date) }}
                </span>
              </div>
              <div v-if="grp.purchase_subject" class="garage-purchase-head__sub">
                {{ grp.purchase_subject }}
              </div>
            </div>
            <router-link
              :to="`/orders/${grp.purchase_id}`"
              class="garage-order-link"
              title="Открыть закупку"
              @click.stop
            >
              <v-icon icon="mdi-open-in-new" size="14" />
            </router-link>
          </button>

          <div v-if="!collapsedGroups.has(grp.purchase_id)" class="garage-parts-items">
            <div
              v-for="p in grp.items"
              :key="p.item_id"
              class="garage-part-row"
              :class="{
                'garage-card--dim': hasActiveFocus && !isPartFocused(p.item_id),
                'garage-card--focused': hasActiveFocus && isPartFocused(p.item_id),
              }"
              @mouseenter="$emit('hover', { type: 'part', id: p.item_id })"
              @mouseleave="$emit('clear-hover')"
            >
              <div class="garage-part-thumb">
                <img
                  v-if="p.product_photo_url && !brokenPhotos.has(p.item_id)"
                  :src="p.product_photo_url"
                  :alt="p.item_name"
                  @error="brokenPhotos.add(p.item_id)"
                />
                <v-icon v-else icon="mdi-car-cog" size="18" color="#94a3b8" />
              </div>

              <div class="garage-part-info">
                <div class="garage-part-name">{{ p.item_name }}</div>
                <div class="garage-part-meta tabular-nums">
                  <span v-if="p.category">{{ p.category }} · </span>
                  <span v-if="p.quantity != null">{{ p.quantity }} {{ p.unit || 'шт' }}</span>
                  <span v-if="p.unit_price != null"> × {{ formatGarageRub(p.unit_price) }}</span>
                </div>
              </div>

              <div class="garage-part-sum tabular-nums">
                {{ formatGarageRub(p.total_price) }}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import GaragePaintPanel from './GaragePaintPanel.vue'
import type { PaintFinish } from '@/composables/fleet/garagePaint'
import {
  formatGarageDate,
  formatGarageRub,
  type DefectSeverity,
  type DefectStatus,
  type GarageDefect,
  type GarageHoverEntity,
  type GaragePart,
  type GarageRepair,
  type Vehicle3DModel,
} from '@/composables/fleet/useVehicleGarage'

export type InspectorTab = 'defects' | 'paint' | 'repairs' | 'parts'

const props = defineProps<{
  activeTab: InspectorTab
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
}>()

const SECTION_TITLE: Record<InspectorTab, string> = {
  defects: 'Дефекты кузова',
  paint: 'Покраска и 3D-модель',
  repairs: 'История ТО и ремонтов',
  parts: 'Купленные запчасти',
}

const defectFilter = ref<'all' | 'open' | 'resolved'>('all')
const partSearch = ref('')
const collapsedGroups = reactive(new Set<number>())
const brokenPhotos = reactive(new Set<number>())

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

const REPAIR_STATUS_LABEL: Record<string, string> = {
  planned: 'Планируется',
  in_progress: 'В работе',
  done: 'Выполнен',
  cancelled: 'Отменён',
}

const openDefectsCount = computed(() => props.defects.filter(d => d.status !== 'resolved').length)

const filteredDefects = computed(() => {
  if (defectFilter.value === 'open') return props.defects.filter(d => d.status !== 'resolved')
  if (defectFilter.value === 'resolved') return props.defects.filter(d => d.status === 'resolved')
  return props.defects
})

function partsCountByRepair(repairId: number): number {
  return props.parts.filter(p => p.repair_id === repairId).length
}

function onStatusSelect(defect: GarageDefect, ev: Event) {
  const value = (ev.target as HTMLSelectElement).value as DefectStatus
  emit('change-defect-status', defect, value)
}

function toggleGroup(purchaseId: number) {
  if (collapsedGroups.has(purchaseId)) collapsedGroups.delete(purchaseId)
  else collapsedGroups.add(purchaseId)
}

const groupedPurchases = computed(() => {
  const q = (partSearch.value || '').trim().toLowerCase()
  const groups = new Map<
    number,
    {
      purchase_id: number
      purchase_number: string | null
      purchase_date: string | null
      purchase_subject: string | null
      items: GaragePart[]
    }
  >()
  for (const part of props.parts) {
    if (q) {
      const hay = `${part.item_name} ${part.purchase_number ?? ''} ${part.purchase_subject ?? ''}`.toLowerCase()
      if (!hay.includes(q)) continue
    }
    if (!groups.has(part.purchase_id)) {
      groups.set(part.purchase_id, {
        purchase_id: part.purchase_id,
        purchase_number: part.purchase_number,
        purchase_date: part.purchase_date,
        purchase_subject: part.purchase_subject,
        items: [],
      })
    }
    groups.get(part.purchase_id)!.items.push(part)
  }
  return Array.from(groups.values())
})
</script>

<style scoped src="./garageInspector.css"></style>
