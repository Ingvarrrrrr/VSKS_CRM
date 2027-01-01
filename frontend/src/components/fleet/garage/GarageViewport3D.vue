<template>
  <div
    ref="containerRef"
    class="garage-vp"
    :class="{ 'garage-vp--placing': isPlacingDefect }"
  >
    <canvas ref="canvasRef" class="garage-vp__canvas" />

    <!-- 2D-оверлей 3D-пинов дефектов -->
    <div class="garage-vp__pins">
      <button
        v-for="pin in renderedPins"
        :key="pin.id"
        type="button"
        class="garage-pin"
        :class="[
          `garage-pin--${pin.defect.status === 'resolved' ? 'resolved' : pin.defect.severity}`,
          {
            'garage-pin--dim': hasActiveFocus && !isDefectFocused(pin.defect.id),
            'garage-pin--active': hasActiveFocus && isDefectFocused(pin.defect.id),
            'garage-pin--back': pin.backfacing,
          },
        ]"
        :style="{ left: `${pin.x}px`, top: `${pin.y}px` }"
        @mouseenter="$emit('hover-defect', pin.defect.id)"
        @mouseleave="$emit('clear-hover')"
        @click.stop="$emit('select-defect', pin.defect)"
      >
        <span class="garage-pin__dot">
          <v-icon
            v-if="pin.defect.status === 'resolved'"
            icon="mdi-check"
            size="11"
            color="white"
          />
          <span v-else class="garage-pin__idx">{{ pin.index }}</span>
        </span>
        <span class="garage-pin__tip">
          <strong>{{ pin.defect.title }}</strong>
          <span v-if="pin.defect.zone" class="garage-pin__zone">{{ pin.defect.zone }}</span>
        </span>
      </button>
    </div>

    <!-- Подсказка режима расстановки дефекта -->
    <transition name="fade">
      <div v-if="isPlacingDefect" class="garage-vp__place-banner">
        <v-icon icon="mdi-crosshairs-gps" size="18" color="#C23B22" />
        <span>Кликните по кузову машины, чтобы поставить метку дефекта</span>
        <v-btn
          size="x-small"
          variant="text"
          color="default"
          @click="$emit('cancel-placing')"
        >
          Отмена
        </v-btn>
      </div>
    </transition>

    <!-- Плавающая панель Демо / X-Ray / активный узел ремонта -->
    <transition name="fade">
      <div
        v-if="!isPlacingDefect && (demoMode || xrayMode || activeStepLabel)"
        class="garage-vp__hud-pills"
      >
        <span v-if="demoMode" class="garage-vp__pill garage-vp__pill--demo">
          <v-icon icon="mdi-car-sports" size="15" />
          <span>Демо: {{ demoTitle || 'Mazda MX-5 (NB)' }}</span>
          <button type="button" class="garage-vp__pill-x" title="Вернуться к своему ТС" @click="$emit('exit-demo')">
            ×
          </button>
        </span>
        <span v-if="activeStepLabel" class="garage-vp__pill garage-vp__pill--step">
          <v-icon icon="mdi-crosshairs-gps" size="15" />
          <span>{{ activeStepLabel }}</span>
        </span>
        <button
          v-if="xrayMode || demoMode || activeStepLabel"
          type="button"
          class="garage-vp__pill garage-vp__pill--xray"
          :class="{ 'garage-vp__pill--xray-on': xrayMode }"
          @click="$emit('toggle-xray', !xrayMode)"
        >
          <v-icon :icon="xrayMode ? 'mdi-eye-outline' : 'mdi-car-outline'" size="15" />
          <span>{{ xrayMode ? 'X-Ray: ВКЛ' : 'X-Ray' }}</span>
        </button>
      </div>
    </transition>

    <!-- Спиннер загрузки .glb -->
    <div v-if="loadingModel" class="garage-vp__loader">
      <v-progress-circular indeterminate color="primary" size="36" width="3" />
      <span class="garage-vp__loader-text">Загрузка 3D-модели…</span>
    </div>

    <!-- Ошибка загрузки .glb -->
    <div v-else-if="modelError" class="garage-vp__error">
      <v-icon icon="mdi-cube-off-outline" size="32" color="#C23B22" />
      <div>{{ modelError }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { GarageDefect } from '@/composables/fleet/useVehicleGarage'
import type { ProjectedPin } from '@/composables/fleet/useGarageThreeScene'

const props = defineProps<{
  defects: GarageDefect[]
  projectedPins: ProjectedPin[]
  loadingModel: boolean
  modelError: string | null
  isPlacingDefect: boolean
  hasActiveFocus: boolean
  isDefectFocused: (id: number) => boolean
  xrayMode?: boolean
  demoMode?: boolean
  demoTitle?: string
  activeStepLabel?: string | null
}>()

defineEmits<{
  (e: 'select-defect', defect: GarageDefect): void
  (e: 'hover-defect', defectId: number): void
  (e: 'clear-hover'): void
  (e: 'cancel-placing'): void
  (e: 'toggle-xray', enabled: boolean): void
  (e: 'exit-demo'): void
}>()

const containerRef = ref<HTMLElement | null>(null)
const canvasRef = ref<HTMLCanvasElement | null>(null)

defineExpose({ containerRef, canvasRef })

const renderedPins = computed(() => {
  const defectMap = new Map<number, { defect: GarageDefect; index: number }>()
  props.defects.forEach((d, idx) => defectMap.set(d.id, { defect: d, index: idx + 1 }))
  return props.projectedPins
    .filter(p => p.visible && defectMap.has(p.id))
    .map(p => {
      const info = defectMap.get(p.id)!
      return { ...p, defect: info.defect, index: info.index }
    })
})
</script>

<style scoped>
.garage-vp {
  position: relative;
  width: 100%;
  height: 100%;
  background: #e6ecf3;
  overflow: hidden;
  user-select: none;
}
.garage-vp--placing,
.garage-vp--placing .garage-vp__canvas {
  cursor: crosshair;
}
.garage-vp__canvas {
  display: block;
  width: 100%;
  height: 100%;
  outline: none;
}
.garage-vp__pins {
  position: absolute;
  inset: 0;
  pointer-events: none;
  overflow: hidden;
}
.garage-pin {
  position: absolute;
  transform: translate(-50%, -50%);
  pointer-events: auto;
  background: none;
  border: none;
  padding: 0;
  cursor: pointer;
  z-index: 4;
  transition: opacity 0.18s ease, transform 0.18s ease;
}
.garage-pin--back {
  opacity: 0.38;
  z-index: 2;
}
.garage-pin--dim {
  opacity: 0.32 !important;
}
.garage-pin--active {
  transform: translate(-50%, -50%) scale(1.18);
  z-index: 6;
}
.garage-pin__dot {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  border: 2px solid #ffffff;
  box-shadow: 0 3px 10px rgba(15, 23, 42, 0.25);
}
.garage-pin--low .garage-pin__dot { background: #64748b; }
.garage-pin--medium .garage-pin__dot { background: #d97706; }
.garage-pin--high .garage-pin__dot { background: #ea580c; }
.garage-pin--critical .garage-pin__dot { background: #c23b22; }
.garage-pin--resolved .garage-pin__dot { background: #16a34a; }

.garage-pin__tip {
  position: absolute;
  left: 50%;
  bottom: calc(100% + 8px);
  transform: translateX(-50%);
  white-space: nowrap;
  padding: 5px 9px;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(10px);
  border: 1px solid #d8dce0;
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.12);
  color: #1e293b;
  font-size: 11.5px;
  line-height: 1.25;
  display: none;
  flex-direction: column;
  text-align: left;
  pointer-events: none;
}
.garage-pin:hover .garage-pin__tip,
.garage-pin--active .garage-pin__tip {
  display: flex;
}
.garage-pin__zone {
  font-size: 10.5px;
  color: #64748b;
}

.garage-vp__place-banner {
  position: absolute;
  top: 16px;
  left: 50%;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 14px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(12px);
  border: 1px solid #c23b22;
  box-shadow: 0 8px 24px rgba(194, 59, 34, 0.15);
  font-size: 12.5px;
  font-weight: 600;
  color: #1e293b;
  z-index: 8;
}

.garage-vp__loader,
.garage-vp__error {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  background: rgba(238, 241, 245, 0.72);
  backdrop-filter: blur(4px);
  color: #334155;
  font-size: 13px;
  font-weight: 600;
  z-index: 7;
}

.garage-vp__controls {
  position: absolute;
  left: 16px;
  bottom: 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  z-index: 5;
}
.garage-vp__presets {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 5px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(12px);
  border: 1px solid #d8dce0;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.06);
}
.garage-preset-btn {
  display: inline-flex;
  align-items: center;
  padding: 5px 10px;
  border-radius: 8px;
  border: none;
  background: transparent;
  color: #334155;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}
.garage-preset-btn:hover {
  background: #e8edf3;
  color: #0f172a;
}
.garage-vp__hint {
  font-size: 11px;
  color: #64748b;
  padding-left: 4px;
}

.garage-vp__hud-pills {
  position: absolute;
  top: 16px;
  left: 50%;
  transform: translateX(-50%);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 6px;
  max-width: calc(100% - 760px);
  z-index: 9;
  pointer-events: none;
}

.garage-vp__pill {
  pointer-events: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(10px);
  border: 1px solid rgba(15, 23, 42, 0.18);
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.12);
  font-size: 12px;
  font-weight: 700;
  color: #0f172a;
}

.garage-vp__pill--demo {
  border-color: #c81d4e;
  color: #9f1239;
}

.garage-vp__pill--step {
  border-color: #ea580c;
  color: #c2410c;
}

.garage-vp__pill--xray {
  cursor: pointer;
}

.garage-vp__pill--xray-on {
  background: #eff6ff;
  border-color: #2563eb;
  color: #1d4ed8;
}

.garage-vp__pill-x {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  border: none;
  background: rgba(159, 18, 57, 0.12);
  color: #9f1239;
  font-size: 14px;
  line-height: 1;
  cursor: pointer;
}

@media (max-width: 1200px) {
  .garage-vp__hud-pills {
    max-width: calc(100% - 32px);
    top: auto;
    bottom: 58px;
  }
}
</style>
