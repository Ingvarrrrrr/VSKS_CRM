<template>
  <div class="fm-badge-wrap" :class="{ 'fm-badge-wrap--embedded': embedded }">
    <!-- Фирменный бейдж авто Forza Motorsport 3 -->
    <div class="fm-car-badge">
      <div class="fm-car-badge__main">
        <div class="fm-car-badge__title">{{ titleLine }}</div>
        <div class="fm-car-badge__sub">{{ subLine }}</div>
      </div>
      <div class="fm-car-badge__class" :title="vehicle.model_3d_category">
        <span class="fm-class-code" :style="{ backgroundColor: classBadge.color }">
          {{ classBadge.code }}
        </span>
        <span class="fm-class-stat tabular-nums">{{ classStatText }}</span>
      </div>
    </div>

    <!-- Компактные кнопки пресетов камеры как LB/RB на референсе -->
    <div class="fm-cam-presets">
      <button
        v-for="p in presets"
        :key="p.id"
        type="button"
        class="fm-cam-btn"
        @click="$emit('camera-preset', p.id)"
      >
        {{ p.label }}
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { VehicleGarageSummary } from '@/composables/fleet/useVehicleGarage'
import type { CameraPreset } from '@/composables/fleet/useGarageThreeScene'

const props = defineProps<{
  vehicle: VehicleGarageSummary
  embedded?: boolean
}>()

defineEmits<{
  (e: 'camera-preset', preset: CameraPreset): void
}>()

const presets: Array<{ id: CameraPreset; label: string }> = [
  { id: 'front34', label: '3/4' },
  { id: 'rear34', label: 'Сзади' },
  { id: 'side', label: 'Сбоку' },
  { id: 'top', label: 'Сверху' },
  { id: 'reset', label: 'Сброс' },
]

const titleLine = computed(() => {
  const parts: string[] = []
  if (props.vehicle.year_of_manufacture) parts.push(String(props.vehicle.year_of_manufacture))
  const name = [props.vehicle.brand, props.vehicle.model].filter(Boolean).join(' ')
  parts.push(name || 'ТРАНСПОРТНОЕ СРЕДСТВО')
  return parts.join(' ').toUpperCase()
})

const subLine = computed(() => {
  const plate = (props.vehicle.plate || 'БЕЗ ГОСНОМЕРА').toUpperCase()
  const cat = (props.vehicle.model_3d_category || 'АВТОТРАНСПОРТ').toUpperCase()
  return `${plate} · ${cat}`
})

const classBadge = computed(() => {
  const cat = (props.vehicle.model_3d_category || '').toLowerCase()
  if (cat.includes('груз')) return { code: 'ГР', color: '#D97706' }
  if (cat.includes('спец') || cat.includes('мото')) return { code: 'СП', color: '#C81D4E' }
  if (cat.includes('легков')) return { code: 'ЛГ', color: '#2563EB' }
  if (cat.includes('фургон') || cat.includes('микро') || cat.includes('автобус')) {
    return { code: 'АВ', color: '#0D9488' }
  }
  if (cat.includes('прицеп')) return { code: 'ПР', color: '#64748B' }
  return { code: 'ВН', color: '#EA580C' }
})

const classStatText = computed(() => {
  if (props.vehicle.current_odometer_km != null) {
    return `${props.vehicle.current_odometer_km.toLocaleString('ru-RU')} КМ`
  }
  if (props.vehicle.engine_power_hp != null) {
    return `${props.vehicle.engine_power_hp} ЛС`
  }
  return props.vehicle.year_of_manufacture ? String(props.vehicle.year_of_manufacture) : 'ВСКС'
})
</script>

<style scoped>
.fm-badge-wrap {
  position: absolute;
  right: 22px;
  bottom: 52px;
  z-index: 20;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
  user-select: none;
}

.fm-badge-wrap--embedded {
  right: 84px;
}

.fm-car-badge {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 9px 14px 9px 16px;
  border-radius: 3px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.88) 0%, rgba(235, 240, 246, 0.82) 100%);
  backdrop-filter: blur(10px);
  border: 1px solid rgba(15, 23, 42, 0.22);
  box-shadow: 0 6px 20px rgba(15, 23, 42, 0.12);
}

.fm-car-badge__main {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 1px;
}

.fm-car-badge__title {
  font-size: 20px;
  font-weight: 800;
  letter-spacing: 0.4px;
  line-height: 1.1;
  color: #0f172a;
}

.fm-car-badge__sub {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.8px;
  color: #475569;
}

.fm-car-badge__class {
  display: inline-flex;
  align-items: stretch;
  border-radius: 3px;
  overflow: hidden;
  border: 1px solid rgba(15, 23, 42, 0.28);
  height: 28px;
}

.fm-class-code {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0 8px;
  color: #ffffff;
  font-size: 13px;
  font-weight: 900;
  letter-spacing: 0.5px;
}

.fm-class-stat {
  display: inline-flex;
  align-items: center;
  padding: 0 9px;
  background: #1e293b;
  color: #f8fafc;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.4px;
}

.fm-cam-presets {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.fm-cam-btn {
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid rgba(15, 23, 42, 0.24);
  background: rgba(255, 255, 255, 0.86);
  backdrop-filter: blur(8px);
  color: #1e293b;
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.3px;
  cursor: pointer;
  transition: background 0.14s ease, border-color 0.14s ease;
}

.fm-cam-btn:hover {
  background: #ffffff;
  border-color: #c81d4e;
  color: #c81d4e;
}

.tabular-nums {
  font-variant-numeric: tabular-nums;
}

@media (max-width: 720px) {
  .fm-badge-wrap {
    right: 12px;
    bottom: 50px;
  }
  .fm-badge-wrap--embedded {
    right: 12px;
  }
  .fm-car-badge__title { font-size: 15px; }
}
</style>
