<template>
  <footer class="fm-bottom-bar">
    <div class="fm-bottom-bar__left">
      <div class="fm-stat fm-stat--org">
        <v-icon icon="mdi-shield-account-outline" size="16" color="#334155" />
        <span>{{ ownerOrgName || 'ЦС ВСКС' }}</span>
      </div>

      <div class="fm-sep" />

      <div class="fm-stat tabular-nums">
        <span class="fm-stat__lbl">ПРОБЕГ</span>
        <span class="fm-stat__val">
          {{ odometerKm != null ? `${odometerKm.toLocaleString('ru-RU')} км` : '—' }}
        </span>
      </div>

      <div class="fm-sep" />

      <!-- Шкала ресурса до ТО (аналог XP на референсе) -->
      <div class="fm-to-meter">
        <span class="fm-xp-tag">ТО</span>
        <div class="fm-xp-track" title="Остаток ресурса до следующего ТО">
          <div
            class="fm-xp-fill"
            :class="{ 'fm-xp-fill--alert': isToUrgent }"
            :style="{ width: `${toProgressPercent}%` }"
          />
        </div>
        <span class="fm-stat__val tabular-nums" :class="{ 'fm-stat__val--alert': isToUrgent }">
          {{ toRemainingLabel }}
        </span>
      </div>

      <div class="fm-sep" />

      <div class="fm-stat tabular-nums">
        <span class="fm-xp-tag fm-xp-tag--dark">₽</span>
        <span class="fm-stat__val">{{ formatGarageRub(totalCosts) }}</span>
      </div>
    </div>

    <div class="fm-bottom-bar__right">
      <span class="fm-hint">
        <span class="fm-btn-dot fm-btn-dot--green">A</span>
        ЛКМ Вращать
      </span>
      <span class="fm-hint">
        <span class="fm-btn-dot fm-btn-dot--red">B</span>
        Колесо Зум
      </span>
      <button type="button" class="fm-hint fm-hint--btn" @click="$emit('toggle-placing')">
        <span class="fm-btn-dot fm-btn-dot--yellow">Y</span>
        {{ isPlacingDefect ? 'Отменить метку' : 'Метка на кузове' }}
      </button>
      <button type="button" class="fm-hint fm-hint--btn" @click="$emit('exit')">
        <span class="fm-btn-dot fm-btn-dot--blue">X</span>
        {{ isFullscreen ? 'В карточку' : 'ESC Выход' }}
      </button>
    </div>
  </footer>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import {
  formatGarageRub,
  type GarageSummaryMetrics,
} from '@/composables/fleet/useVehicleGarage'

const props = defineProps<{
  ownerOrgName: string | null
  odometerKm: number | null
  lastToMileageKm: number | null
  nextToKm: number | null
  summary: GarageSummaryMetrics
  isPlacingDefect: boolean
  isFullscreen?: boolean
}>()

defineEmits<{
  (e: 'toggle-placing'): void
  (e: 'exit'): void
}>()

const totalCosts = computed(
  () => (props.summary.repairs_total_cost || 0) + (props.summary.parts_total_cost || 0),
)

const isToUrgent = computed(
  () => props.summary.km_to_next_to != null && props.summary.km_to_next_to <= 1000,
)

const toRemainingLabel = computed(() => {
  if (props.summary.km_to_next_to == null) return '—'
  return `${props.summary.km_to_next_to.toLocaleString('ru-RU')} км`
})

const toProgressPercent = computed(() => {
  const rem = props.summary.km_to_next_to
  if (rem == null) return 0
  if (rem <= 0) return 6
  if (
    props.nextToKm != null &&
    props.lastToMileageKm != null &&
    props.nextToKm > props.lastToMileageKm
  ) {
    const interval = props.nextToKm - props.lastToMileageKm
    return Math.max(8, Math.min(100, Math.round((rem / interval) * 100)))
  }
  return Math.max(8, Math.min(100, Math.round((rem / 15000) * 100)))
})
</script>

<style scoped>
.fm-bottom-bar {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 44px;
  z-index: 25;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 24px;
  background: rgba(244, 247, 250, 0.88);
  backdrop-filter: blur(10px);
  border-top: 1px solid rgba(15, 23, 42, 0.16);
  user-select: none;
}

.fm-bottom-bar__left,
.fm-bottom-bar__right {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}

.fm-stat {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  color: #1e293b;
  white-space: nowrap;
}

.fm-stat--org {
  font-weight: 700;
  min-width: 0;
}

.fm-stat--org span {
  max-width: 190px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.fm-stat__lbl {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.5px;
  color: #64748b;
}

.fm-stat__val {
  font-weight: 800;
  color: #0f172a;
}

.fm-stat__val--alert {
  color: #c23b22;
}

.fm-sep {
  width: 1px;
  height: 18px;
  background: rgba(15, 23, 42, 0.18);
}

.fm-to-meter {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  white-space: nowrap;
}

.fm-xp-tag {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 1px 6px;
  border-radius: 3px;
  background: #f59e0b;
  color: #ffffff;
  font-size: 10px;
  font-weight: 900;
  letter-spacing: 0.4px;
}

.fm-xp-tag--dark {
  background: #334155;
}

.fm-xp-track {
  width: 82px;
  height: 9px;
  border-radius: 2px;
  background: rgba(15, 23, 42, 0.14);
  border: 1px solid rgba(15, 23, 42, 0.22);
  overflow: hidden;
}

.fm-xp-fill {
  height: 100%;
  background: linear-gradient(90deg, #eab308 0%, #f59e0b 100%);
  transition: width 0.25s ease;
}

.fm-xp-fill--alert {
  background: linear-gradient(90deg, #dc2626 0%, #ea580c 100%);
}

.fm-hint {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 700;
  color: #1e293b;
  white-space: nowrap;
}

.fm-hint--btn {
  border: none;
  background: transparent;
  padding: 4px 6px;
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.14s ease;
}

.fm-hint--btn:hover {
  background: rgba(15, 23, 42, 0.08);
}

.fm-btn-dot {
  width: 19px;
  height: 19px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 10.5px;
  font-weight: 900;
  color: #ffffff;
  box-shadow: inset 0 -1px 2px rgba(0, 0, 0, 0.28);
}

.fm-btn-dot--green { background: #4d9f35; }
.fm-btn-dot--red { background: #d63230; }
.fm-btn-dot--yellow { background: #eab308; color: #1e293b; }
.fm-btn-dot--blue { background: #2563eb; }

.tabular-nums {
  font-variant-numeric: tabular-nums;
}

@media (max-width: 1120px) {
  .fm-bottom-bar__right {
    display: none;
  }
}
</style>
