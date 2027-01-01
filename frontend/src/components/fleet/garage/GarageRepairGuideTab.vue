<template>
  <div class="garage-inspector__body rg-wrap">
    <!-- Плашка активного демо-режима -->
    <div v-if="demoMode" class="rg-demo-active">
      <div class="rg-demo-active__top">
        <v-icon icon="mdi-car-sports" size="18" color="#C81D4E" />
        <span>Демо-режим: {{ demoTitle || '2005 Mazda MX-5 Miata (NB)' }}</span>
      </div>
      <div class="rg-demo-active__sub">
        Интерактивный образец на базе iprotsiuk/garage · 4 пошаговых 3D-ремонта
      </div>
      <v-btn
        size="small"
        color="#0F172A"
        variant="flat"
        class="text-white"
        prepend-icon="mdi-arrow-left"
        @click="onExitDemo"
      >
        ← Вернуться к своему ТС
      </v-btn>
    </div>

    <!-- Карточка-кнопка запуска демо Mazda MX-5 -->
    <button
      v-else
      type="button"
      class="rg-demo-card"
      :disabled="loadingDemo"
      @click="onStartDemo"
    >
      <div class="rg-demo-card__badge">
        <v-icon icon="mdi-play-circle-outline" size="14" />
        <span>{{ loadingDemo ? 'Загрузка 3D-демо…' : 'Живой пример 3D-ремонта' }}</span>
      </div>
      <div class="rg-demo-card__title">
        Открыть живой пример: 2005 Mazda MX-5 (iprotsiuk/garage)
      </div>
      <div class="rg-demo-card__desc">
        4 готовых 3D-ремонта (масло, ГРМ, тормоза, стеклоподъёмник) с рентгеном кузова и автоперелётом камеры
      </div>
    </button>

    <!-- Переключатель рентгена кузова (X-Ray) -->
    <div class="rg-xray-bar" :class="{ 'rg-xray-bar--on': xrayMode }">
      <div class="rg-xray-bar__label">
        <v-icon
          :icon="xrayMode ? 'mdi-eye-outline' : 'mdi-car-outline'"
          size="17"
          :color="xrayMode ? '#2563EB' : '#475569'"
        />
        <span>Рентген кузова (X-Ray)</span>
      </div>
      <v-switch
        :model-value="xrayMode"
        color="primary"
        density="compact"
        hide-details
        inset
        @update:model-value="val => $emit('toggle-xray', Boolean(val))"
      />
    </div>

    <v-alert v-if="libraryError" type="error" variant="tonal" density="compact" class="text-caption">
      {{ libraryError }}
    </v-alert>

    <div v-if="loadingLibrary || loadingGuides || loadingDemo" class="garage-empty">
      <v-progress-circular indeterminate color="#C81D4E" size="28" width="3" />
      <span>Загрузка 3D-инструкций…</span>
    </div>

    <!-- Экран 1: Список ремонтов -->
    <template v-else-if="!selectedGuide">
      <div v-if="!demoMode && activeModel" class="rg-model-chip">
        <span>Модель: {{ activeModel.brand }} {{ activeModel.model }}</span>
        <span class="garage-tab__badge tabular-nums">{{ guides.length }}</span>
      </div>

      <div v-if="!guides.length" class="garage-empty">
        <v-icon icon="mdi-wrench-cog-outline" size="30" color="#94a3b8" />
        <span>Для этого ТС 3D-ремонты пока не добавлены</span>
        <span class="text-caption text-medium-emphasis text-center">
          Нажмите на карточку «2005 Mazda MX-5» выше, чтобы увидеть интерактивный 3D-гид в действии
        </span>
      </div>

      <div v-else class="garage-list">
        <div
          v-for="g in guides"
          :key="g.id"
          class="rg-guide-card"
          @click="openGuide(g)"
        >
          <div class="rg-guide-card__badges">
            <span class="rg-cat-badge">
              {{ GUIDE_CATEGORY_LABEL[g.category] || g.category }}
            </span>
            <span class="rg-diff-badge" :class="`rg-diff-badge--${g.difficulty}`">
              {{ GUIDE_DIFFICULTY_LABEL[g.difficulty] || g.difficulty }}
            </span>
            <span class="rg-meta-chip tabular-nums">~{{ g.estimated_minutes }} мин</span>
            <span class="rg-meta-chip tabular-nums">{{ g.steps.length }} шагов</span>
          </div>
          <div class="rg-guide-card__title">{{ g.title }}</div>
          <div v-if="g.summary" class="rg-guide-card__summary">{{ g.summary }}</div>
          <div class="rg-guide-card__foot">
            <span>{{ g.source_label || 'Пошаговый 3D-гид' }}</span>
            <span>Открыть →</span>
          </div>
        </div>
      </div>
    </template>

    <!-- Экран 2: Пошаговый 3D-мастер активного ремонта -->
    <template v-else>
      <div class="rg-wizard-head">
        <div class="d-flex align-center justify-space-between ga-2">
          <v-btn
            size="x-small"
            variant="text"
            color="#0F172A"
            prepend-icon="mdi-arrow-left"
            @click="closeGuide"
          >
            К списку ремонтов
          </v-btn>
          <span class="rg-cat-badge">
            {{ GUIDE_CATEGORY_LABEL[selectedGuide.category] || selectedGuide.category }}
          </span>
        </div>
        <div class="rg-wizard-head__title">{{ selectedGuide.title }}</div>
        <div class="rg-guide-card__badges">
          <span class="rg-diff-badge" :class="`rg-diff-badge--${selectedGuide.difficulty}`">
            {{ GUIDE_DIFFICULTY_LABEL[selectedGuide.difficulty] || selectedGuide.difficulty }}
          </span>
          <span class="rg-meta-chip tabular-nums">~{{ selectedGuide.estimated_minutes }} мин</span>
          <span v-if="selectedGuide.parts.length" class="rg-meta-chip tabular-nums">
            Деталей: {{ selectedGuide.parts.length }}
          </span>
        </div>
      </div>

      <!-- Прогресс и навигация по шагам -->
      <div v-if="selectedGuide.steps.length" class="rg-nav">
        <v-progress-linear
          :model-value="progressPercent"
          color="#C81D4E"
          bg-color="#E2E8F0"
          height="6"
          rounded
        />
        <div class="rg-nav__row">
          <v-btn
            size="x-small"
            variant="outlined"
            :disabled="stepIdx <= 0"
            @click="goToStep(stepIdx - 1)"
          >
            ← Назад
          </v-btn>
          <span class="rg-nav__counter tabular-nums">
            Шаг {{ stepIdx + 1 }} из {{ selectedGuide.steps.length }}
          </span>
          <v-btn
            size="x-small"
            color="#C81D4E"
            variant="flat"
            class="text-white"
            :disabled="stepIdx >= selectedGuide.steps.length - 1"
            @click="goToStep(stepIdx + 1)"
          >
            Далее →
          </v-btn>
        </div>
        <div class="rg-dots">
          <button
            v-for="(s, idx) in selectedGuide.steps"
            :key="s.step_no"
            type="button"
            class="rg-dot tabular-nums"
            :class="{
              'rg-dot--active': idx === stepIdx,
              'rg-dot--done': idx < stepIdx,
            }"
            :title="s.title"
            @click="goToStep(idx)"
          >
            {{ idx + 1 }}
          </button>
        </div>
      </div>

      <!-- Карточка текущего шага -->
      <div v-if="currentStep" class="rg-step-card">
        <div class="rg-step-card__node">
          <span class="d-flex align-center ga-1">
            <v-icon icon="mdi-crosshairs-gps" size="15" color="#EA580C" />
            <span>{{ currentStep.part_label }}</span>
          </span>
          <v-btn
            size="x-small"
            variant="text"
            color="#C2410C"
            density="compact"
            prepend-icon="mdi-camera-iris"
            @click="focusCurrentStep"
          >
            Навести
          </v-btn>
        </div>

        <div class="rg-step-card__title">
          Шаг {{ currentStep.step_no }}. {{ currentStep.title }}
        </div>
        <div class="rg-step-card__text">{{ currentStep.instruction }}</div>

        <div v-if="currentStep.torque_nm" class="rg-torque-badge">
          <v-icon icon="mdi-wrench-clock" size="15" />
          <span>Момент затяжки: {{ currentStep.torque_nm }}</span>
        </div>

        <div v-if="currentStep.warning" class="rg-warning-box">
          <v-icon icon="mdi-alert-outline" size="17" color="#CA8A04" class="flex-shrink-0" />
          <span>{{ currentStep.warning }}</span>
        </div>

        <div v-if="stepTools.length" class="rg-tools">
          <span v-for="tool in stepTools" :key="tool" class="rg-tool-chip">
            <v-icon icon="mdi-tools" size="12" color="#475569" />
            {{ tool }}
          </span>
        </div>
      </div>

      <!-- Запчасти и расходники -->
      <div v-if="selectedGuide.parts.length" class="rg-parts-box">
        <div class="rg-parts-box__title">Запчасти и расходники для этого ремонта</div>
        <div v-for="(part, idx) in selectedGuide.parts" :key="idx" class="rg-part-item">
          <div>
            <div class="rg-part-item__name">{{ part.name }}</div>
            <div class="rg-part-item__meta">
              <span v-if="part.part_number" class="rg-pn">{{ part.part_number }}</span>
              <span class="tabular-nums">{{ part.qty }} {{ part.unit || 'шт' }}</span>
              <span v-if="part.note">· {{ part.note }}</span>
            </div>
          </div>
        </div>
        <v-btn
          size="small"
          color="primary"
          variant="flat"
          prepend-icon="mdi-cart-plus"
          block
          @click="createPartsOrder"
        >
          Создать заявку на запчасти
        </v-btn>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import {
  GUIDE_CATEGORY_LABEL,
  GUIDE_DIFFICULTY_LABEL,
  type RepairGuideItem,
  type RepairGuideStep,
} from '@/composables/fleet/garageTypes'
import { useVehicleLibrary } from '@/composables/fleet/useVehicleLibrary'

const props = defineProps<{
  vehicleId: number
  xrayMode: boolean
  demoMode: boolean
  demoTitle: string
  activeGuideId: number | null
  activeStepIdx: number
}>()

const emit = defineEmits<{
  (e: 'toggle-xray', enabled: boolean): void
  (e: 'focus-step', step: RepairGuideStep | null): void
  (e: 'enter-demo', payload: { previewUrl: string; label: string }): void
  (e: 'exit-demo'): void
  (e: 'update:activeGuideId', id: number | null): void
  (e: 'update:activeStepIdx', idx: number): void
}>()

const router = useRouter()
const { error: toastError } = useToast()

const {
  activeModel,
  guides,
  loadingLibrary,
  loadingGuides,
  loadingDemo,
  libraryError,
  loadForVehicle,
  loadDemoMazda,
} = useVehicleLibrary()

const selectedGuide = computed(() =>
  props.activeGuideId == null
    ? null
    : guides.value.find(g => g.id === props.activeGuideId) ?? null,
)

const stepIdx = computed(() => {
  const steps = selectedGuide.value?.steps ?? []
  if (!steps.length) return 0
  return Math.max(0, Math.min(props.activeStepIdx, steps.length - 1))
})

const currentStep = computed<RepairGuideStep | null>(
  () => selectedGuide.value?.steps[stepIdx.value] ?? null,
)

const progressPercent = computed(() => {
  const total = selectedGuide.value?.steps.length ?? 0
  return total ? Math.round(((stepIdx.value + 1) / total) * 100) : 0
})

const stepTools = computed(() => {
  const st = currentStep.value?.tools
  if (st && st.length) return st
  return selectedGuide.value?.tools ?? []
})

function focusCurrentStep() {
  if (currentStep.value) emit('focus-step', currentStep.value)
}

function openGuide(guide: RepairGuideItem) {
  emit('update:activeGuideId', guide.id)
  emit('update:activeStepIdx', 0)
  if (guide.steps.length) {
    emit('focus-step', guide.steps[0])
  }
}

function closeGuide() {
  emit('update:activeGuideId', null)
  emit('update:activeStepIdx', 0)
  emit('focus-step', null)
}

function goToStep(nextIdx: number) {
  const steps = selectedGuide.value?.steps ?? []
  if (nextIdx < 0 || nextIdx >= steps.length) return
  emit('update:activeStepIdx', nextIdx)
  emit('focus-step', steps[nextIdx])
}

async function onStartDemo() {
  try {
    emit('update:activeGuideId', null)
    emit('update:activeStepIdx', 0)
    const res = await loadDemoMazda()
    emit('enter-demo', {
      previewUrl: res.preview_3d_url,
      label: res.preview_3d_label,
    })
  } catch (e: any) {
    toastError(e?.detail || e?.message || 'Не удалось загрузить демо Mazda MX-5')
  }
}

function onExitDemo() {
  emit('update:activeGuideId', null)
  emit('update:activeStepIdx', 0)
  emit('focus-step', null)
  emit('exit-demo')
  if (props.vehicleId) loadForVehicle(props.vehicleId).catch(() => {})
}

function createPartsOrder() {
  const guide = selectedGuide.value
  if (!guide) return
  const partsText = guide.parts
    .map(p => `${p.name}${p.part_number ? ` (${p.part_number})` : ''} — ${p.qty} ${p.unit || 'шт'}`)
    .join('; ')
  const note = `Ремонт: ${guide.title}. Запчасти: ${partsText}`
  router.push({
    path: '/orders/new',
    query: {
      vehicle_id: String(props.vehicleId),
      note,
    },
  })
}

onMounted(() => {
  if (props.demoMode) {
    loadDemoMazda().catch(() => {})
  } else if (props.vehicleId) {
    loadForVehicle(props.vehicleId).catch(() => {})
  }
})

watch(() => props.vehicleId, (id) => {
  if (!props.demoMode && id) loadForVehicle(id).catch(() => {})
})
</script>

<style scoped src="./garageInspector.css"></style>
<style scoped src="./garageRepairGuide.css"></style>
