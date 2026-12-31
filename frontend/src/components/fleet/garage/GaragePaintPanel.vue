<template>
  <div class="paint-panel">
    <!-- Секция 1: Покраска кузова -->
    <section class="paint-sec">
      <div class="paint-sec__head">
        <span class="paint-sec__title">Цвет кузова</span>
        <span class="paint-hex tabular-nums">
          {{ selectedColor ? selectedColor : 'ЗАВОДСКОЙ' }}
        </span>
      </div>

      <div class="paint-swatches">
        <button
          v-for="swatch in PAINT_PRESETS"
          :key="swatch.id"
          type="button"
          class="paint-swatch"
          :class="{ 'paint-swatch--active': isColorActive(swatch.hex) }"
          :title="swatch.label"
          :disabled="!canEdit"
          @click="selectPresetColor(swatch.hex)"
        >
          <span
            class="paint-swatch__chip"
            :class="{ 'paint-swatch__chip--factory': swatch.hex === null }"
            :style="swatch.hex ? { backgroundColor: swatch.hex } : undefined"
          >
            <v-icon v-if="swatch.hex === null" icon="mdi-auto-fix" size="14" color="#334155" />
          </span>
          <span class="paint-swatch__name">{{ swatch.label }}</span>
        </button>
      </div>

      <!-- Свой цвет + тип покрытия -->
      <div class="paint-custom-row">
        <label class="paint-custom-picker" :class="{ 'paint-custom-picker--disabled': !canEdit }">
          <input
            type="color"
            class="paint-color-input"
            :value="selectedColor || '#EA580C'"
            :disabled="!canEdit"
            @input="onCustomColorInput"
          />
          <span class="paint-custom-picker__label">Свой HEX</span>
        </label>

        <div class="paint-finishes">
          <button
            v-for="fin in FINISH_OPTIONS"
            :key="fin.id"
            type="button"
            class="paint-fin-btn"
            :class="{ 'paint-fin-btn--active': selectedFinish === fin.id }"
            :disabled="!canEdit"
            @click="selectFinish(fin.id)"
          >
            {{ fin.label }}
          </button>
        </div>
      </div>

      <div v-if="canEdit" class="paint-actions">
        <v-btn
          size="small"
          color="#C81D4E"
          variant="flat"
          class="text-white flex-grow-1"
          prepend-icon="mdi-content-save-outline"
          :loading="savingPaint"
          @click="saveCurrentPaint"
        >
          Сохранить цвет
        </v-btn>
        <v-btn
          v-if="selectedColor !== null || selectedFinish !== 'gloss'"
          size="small"
          variant="outlined"
          :disabled="savingPaint"
          @click="resetToFactory"
        >
          Сбросить
        </v-btn>
      </div>
    </section>

    <v-divider />

    <!-- Секция 2: Выбор 3D-модели -->
    <section class="paint-sec">
      <div class="paint-sec__head">
        <span class="paint-sec__title">3D-модель в шоуруме</span>
        <span class="paint-hex">{{ catalog3d.length }} моделей</span>
      </div>

      <v-select
        :model-value="currentModelId"
        :items="modelSelectItems"
        item-title="title"
        item-value="value"
        density="compact"
        variant="outlined"
        hide-details
        bg-color="white"
        :disabled="!canEdit || savingModel"
        :loading="savingModel"
        @update:model-value="val => $emit('select-model', val)"
      />

      <v-btn
        v-if="canEdit && isModelOverride"
        size="small"
        variant="tonal"
        prepend-icon="mdi-auto-fix"
        :loading="savingModel"
        @click="$emit('select-model', null)"
      >
        Вернуть автоподбор модели
      </v-btn>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { PaintFinish } from '@/composables/fleet/garagePaint'
import type { Vehicle3DModel } from '@/composables/fleet/useVehicleGarage'

const props = defineProps<{
  paintColor: string | null
  paintFinish: PaintFinish
  currentModelId: string
  isModelOverride: boolean
  catalog3d: Vehicle3DModel[]
  canEdit: boolean
  savingPaint: boolean
  savingModel: boolean
}>()

const emit = defineEmits<{
  (e: 'preview-paint', color: string | null, finish: PaintFinish): void
  (e: 'save-paint', color: string | null, finish: PaintFinish): void
  (e: 'select-model', model3dId: string | null): void
}>()

const PAINT_PRESETS: Array<{ id: string; label: string; hex: string | null }> = [
  { id: 'factory', label: 'Заводской', hex: null },
  { id: 'white_vsks', label: 'Белый ВСКС', hex: '#F4F6F9' },
  { id: 'orange_vsks', label: 'Оранжевый', hex: '#EA580C' },
  { id: 'khaki', label: 'Хаки', hex: '#4D5D3B' },
  { id: 'olive', label: 'Олива', hex: '#556B2F' },
  { id: 'graphite', label: 'Графит', hex: '#374151' },
  { id: 'black', label: 'Чёрный', hex: '#111827' },
  { id: 'blue', label: 'Синий', hex: '#1D4ED8' },
  { id: 'red', label: 'Красный', hex: '#C81D4E' },
  { id: 'sand', label: 'Песочный', hex: '#C2A67D' },
  { id: 'silver', label: 'Серебро', hex: '#B8C2CC' },
  { id: 'burgundy', label: 'Бордовый', hex: '#7F1D1D' },
]

const FINISH_OPTIONS: Array<{ id: PaintFinish; label: string }> = [
  { id: 'gloss', label: 'Глянец' },
  { id: 'metallic', label: 'Металлик' },
  { id: 'matte', label: 'Мат' },
]

const selectedColor = ref<string | null>(props.paintColor)
const selectedFinish = ref<PaintFinish>(props.paintFinish || 'gloss')

watch(
  () => [props.paintColor, props.paintFinish] as const,
  ([color, finish]) => {
    selectedColor.value = color ?? null
    selectedFinish.value = finish || 'gloss'
  },
)

const modelSelectItems = computed(() =>
  props.catalog3d.map(m => ({
    value: m.id,
    title: `${m.label} · ${m.category}`,
  })),
)

function isColorActive(hex: string | null): boolean {
  if (hex === null) return selectedColor.value === null
  return (selectedColor.value || '').toUpperCase() === hex.toUpperCase()
}

function selectPresetColor(hex: string | null) {
  selectedColor.value = hex
  emit('preview-paint', selectedColor.value, selectedFinish.value)
}

function onCustomColorInput(ev: Event) {
  const val = (ev.target as HTMLInputElement).value.toUpperCase()
  selectedColor.value = val
  emit('preview-paint', selectedColor.value, selectedFinish.value)
}

function selectFinish(finish: PaintFinish) {
  selectedFinish.value = finish
  emit('preview-paint', selectedColor.value, selectedFinish.value)
}

function saveCurrentPaint() {
  emit('save-paint', selectedColor.value, selectedFinish.value)
}

function resetToFactory() {
  selectedColor.value = null
  selectedFinish.value = 'gloss'
  emit('preview-paint', null, 'gloss')
  emit('save-paint', null, 'gloss')
}
</script>

<style scoped>
.paint-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.paint-sec {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.paint-sec__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.paint-sec__title {
  font-size: 12px;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.5px;
  color: #0f172a;
}
.paint-hex {
  font-size: 11px;
  font-weight: 700;
  color: #475569;
  background: #f1f5f9;
  padding: 2px 7px;
  border-radius: 5px;
}
.paint-swatches {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
}
.paint-swatch {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 6px 4px;
  border-radius: 8px;
  border: 1.5px solid #e2e8f0;
  background: #ffffff;
  cursor: pointer;
  transition: border-color 0.14s ease, transform 0.14s ease;
}
.paint-swatch:hover:not(:disabled) {
  border-color: #94a3b8;
  transform: translateY(-1px);
}
.paint-swatch--active {
  border-color: #c81d4e;
  background: #fff1f5;
}
.paint-swatch__chip {
  width: 26px;
  height: 26px;
  border-radius: 6px;
  border: 1px solid rgba(15, 23, 42, 0.22);
  display: flex;
  align-items: center;
  justify-content: center;
}
.paint-swatch__chip--factory {
  background: linear-gradient(135deg, #f8fafc 0%, #cbd5e1 100%);
}
.paint-swatch__name {
  font-size: 10px;
  font-weight: 600;
  color: #334155;
  line-height: 1.15;
  text-align: center;
}
.paint-custom-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.paint-custom-picker {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  cursor: pointer;
}
.paint-custom-picker--disabled {
  opacity: 0.6;
  cursor: default;
}
.paint-color-input {
  width: 22px;
  height: 22px;
  border: none;
  padding: 0;
  background: transparent;
  cursor: pointer;
}
.paint-custom-picker__label {
  font-size: 11px;
  font-weight: 600;
  color: #334155;
  white-space: nowrap;
}
.paint-finishes {
  flex: 1;
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4px;
}
.paint-fin-btn {
  padding: 6px 4px;
  border-radius: 7px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  font-size: 11px;
  font-weight: 700;
  color: #334155;
  cursor: pointer;
}
.paint-fin-btn--active {
  background: #0f172a;
  border-color: #0f172a;
  color: #ffffff;
}
.paint-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.tabular-nums {
  font-variant-numeric: tabular-nums;
}
</style>
