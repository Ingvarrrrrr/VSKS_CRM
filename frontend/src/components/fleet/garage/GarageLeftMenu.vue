<template>
  <nav class="fm-left-hud" aria-label="Меню 3D-гаража">
    <!-- Верхние действия: возврат в карточку авто и полноэкранный режим -->
    <div class="fm-top-actions">
      <button
        type="button"
        class="fm-top-btn fm-top-btn--back"
        @click="$emit('select', 'exit')"
      >
        <v-icon icon="mdi-arrow-left" size="15" />
        <span>Карточка авто</span>
      </button>
      <button
        type="button"
        class="fm-top-btn fm-top-btn--fs"
        :class="{ 'fm-top-btn--active': isFullscreen }"
        :title="isFullscreen ? 'Выйти из полноэкранного режима (Esc)' : 'На весь экран'"
        @click="$emit('toggle-fullscreen')"
      >
        <v-icon :icon="isFullscreen ? 'mdi-fullscreen-exit' : 'mdi-fullscreen'" size="16" />
        <span>{{ isFullscreen ? 'Свернуть' : 'На весь экран' }}</span>
      </button>
    </div>

    <!-- Фирменный заголовок в стиле Forza Motorsport 3 с техническими уголками -->
    <div class="fm-brand">
      <span class="fm-corner fm-corner--tl" />
      <span class="fm-corner fm-corner--tr" />
      <span class="fm-corner fm-corner--bl" />
      <div class="fm-brand__main">GALA GARAGE</div>
      <div v-if="vehicleTitle || vehiclePlate" class="fm-brand__vehicle">
        <span v-if="vehicleTitle" class="fm-brand__model">{{ vehicleTitle }}</span>
        <span v-if="vehiclePlate" class="fm-brand__plate">{{ vehiclePlate }}</span>
      </div>
      <div class="fm-brand__sub">{{ orgTitle }}</div>
    </div>

    <!-- 6 фирменных плиток меню -->
    <div class="fm-menu">
      <button
        v-for="item in menuItems"
        :key="item.id"
        type="button"
        class="fm-tile"
        :class="{
          'fm-tile--active': activeSection === item.id,
          'fm-tile--exit': item.id === 'exit',
        }"
        @click="$emit('select', item.id)"
      >
        <div class="fm-tile__inner">
          <div class="fm-tile__text">
            <span class="fm-tile__title">
              <v-icon v-if="item.icon" :icon="item.icon" size="17" class="mr-1" />
              {{ item.title }}
            </span>
            <span v-if="item.subtitle" class="fm-tile__sub">{{ item.subtitle }}</span>
          </div>
          <span v-if="activeSection === item.id" class="fm-tile__arrow" aria-hidden="true">▶</span>
        </div>
      </button>
    </div>
  </nav>
</template>

<script setup lang="ts">
import { computed } from 'vue'

export type GarageSectionId =
  | 'overview'
  | 'defects'
  | 'paint'
  | 'repairs'
  | 'parts'
  | 'guides'
  | 'library'
  | 'exit'

const props = defineProps<{
  activeSection: Exclude<GarageSectionId, 'exit'>
  ownerOrgName: string | null
  vehicleTitle?: string
  vehiclePlate?: string | null
  isFullscreen?: boolean
  defectsCount: number
  modelsCount: number
  repairsCount: number
  partsCount: number
}>()

defineEmits<{
  (e: 'select', section: GarageSectionId): void
  (e: 'toggle-fullscreen'): void
}>()

const orgTitle = computed(() => {
  const name = (props.ownerOrgName || '').trim()
  return name ? `ВСКС АВТОПАРК · ${name.toUpperCase()}` : 'ВСКС АВТОПАРК'
})

const menuItems = computed<
  Array<{ id: GarageSectionId; title: string; subtitle: string; icon?: string }>
>(() => [
  {
    id: 'overview',
    title: 'ОСМОТР 360°',
    subtitle: 'СВОБОДНАЯ КАМЕРА И РАКУРСЫ',
  },
  {
    id: 'defects',
    title: 'ДЕФЕКТЫ КУЗОВА',
    subtitle: `3D-МЕТКИ НА КУЗОВЕ · ${props.defectsCount}`,
  },
  {
    id: 'paint',
    title: 'ПОКРАСКА И МОДЕЛЬ',
    subtitle: `ЦВЕТ КУЗОВА · ${props.modelsCount} 3D-МОДЕЛЕЙ`,
  },
  {
    id: 'repairs',
    title: 'ИСТОРИЯ ТО',
    subtitle: `РЕМОНТЫ И ОБСЛУЖИВАНИЕ · ${props.repairsCount}`,
  },
  {
    id: 'parts',
    title: 'ЗАПЧАСТИ',
    subtitle: `КУПЛЕННЫЕ ДЕТАЛИ И ФОТО · ${props.partsCount}`,
  },
  {
    id: 'guides',
    title: '3D-РЕМОНТ',
    subtitle: 'ПОШАГОВЫЙ 3D-ГИД',
    icon: 'mdi-wrench-cog-outline',
  },
  {
    id: 'library',
    title: 'БИБЛИОТЕКА',
    subtitle: 'PDF И 3D-СКАНЫ',
    icon: 'mdi-book-open-page-variant-outline',
  },
  {
    id: 'exit',
    title: '← В КАРТОЧКУ ТС',
    subtitle: 'ВЕРНУТЬСЯ В GALA',
  },
])
</script>

<style scoped>
.fm-left-hud {
  position: absolute;
  top: 16px;
  left: 24px;
  width: 312px;
  z-index: 20;
  display: flex;
  flex-direction: column;
  gap: 9px;
  pointer-events: none;
  user-select: none;
}

.fm-top-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  pointer-events: auto;
}

.fm-top-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 4px;
  border: 1px solid rgba(15, 23, 42, 0.24);
  background: rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(10px);
  box-shadow: 0 3px 10px rgba(15, 23, 42, 0.08);
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.3px;
  color: #0f172a;
  cursor: pointer;
  white-space: nowrap;
  transition: transform 0.14s ease, border-color 0.14s ease, background 0.14s ease, color 0.14s ease;
}

.fm-top-btn:hover {
  border-color: #c81d4e;
  background: #ffffff;
  color: #c81d4e;
}

.fm-top-btn--back {
  flex: 1 1 auto;
  justify-content: center;
}

.fm-top-btn--active {
  background: #0f172a;
  border-color: #0f172a;
  color: #ffffff;
}

.fm-top-btn--active:hover {
  background: #1e293b;
  border-color: #c81d4e;
  color: #ffffff;
}

.fm-brand {
  position: relative;
  padding: 10px 16px 8px 16px;
}
.fm-corner {
  position: absolute;
  pointer-events: none;
}
.fm-corner--tl {
  top: 0;
  left: 0;
  width: 48px;
  height: 28px;
  border-top: 1.5px solid rgba(15, 23, 42, 0.55);
  border-left: 1.5px solid rgba(15, 23, 42, 0.55);
}
.fm-corner--tr {
  top: 0;
  right: 12px;
  width: 72px;
  height: 18px;
  border-top: 3px solid rgba(71, 85, 105, 0.72);
  border-right: 1.5px solid rgba(15, 23, 42, 0.45);
}
.fm-corner--bl {
  bottom: 0;
  left: 0;
  width: 58px;
  height: 16px;
  border-bottom: 1.5px solid rgba(15, 23, 42, 0.5);
  border-left: 1.5px solid rgba(15, 23, 42, 0.5);
}

.fm-brand__main {
  font-size: 28px;
  font-weight: 900;
  letter-spacing: 2px;
  line-height: 1;
  color: #111827;
  text-transform: uppercase;
}
.fm-brand__vehicle {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 5px;
  min-width: 0;
}
.fm-brand__model {
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.5px;
  color: #0f172a;
  text-transform: uppercase;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fm-brand__plate {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: 3px;
  background: #0f172a;
  color: #f8fafc;
  font-size: 10.5px;
  font-weight: 800;
  letter-spacing: 0.6px;
  text-transform: uppercase;
}
.fm-brand__sub {
  margin-top: 3px;
  font-size: 11.5px;
  font-weight: 800;
  letter-spacing: 2px;
  color: #b91c3b;
  text-transform: uppercase;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.fm-menu {
  display: flex;
  flex-direction: column;
  gap: 5px;
  pointer-events: auto;
}

.fm-tile {
  position: relative;
  width: 100%;
  padding: 2px;
  border-radius: 3px;
  border: 1px solid rgba(15, 23, 42, 0.24);
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.88) 0%, rgba(232, 237, 243, 0.82) 100%);
  backdrop-filter: blur(8px);
  box-shadow: 0 3px 10px rgba(15, 23, 42, 0.08);
  text-align: left;
  cursor: pointer;
  transition: transform 0.14s ease, border-color 0.14s ease, box-shadow 0.14s ease, background 0.14s ease;
}

.fm-tile:hover {
  transform: translateX(3px);
  border-color: rgba(200, 29, 78, 0.65);
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.96) 0%, rgba(241, 245, 249, 0.92) 100%);
}

.fm-tile--active {
  border: 2.5px solid #c81d4e;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.97) 0%, rgba(248, 250, 252, 0.94) 100%);
  box-shadow: 0 6px 20px rgba(200, 29, 78, 0.22);
}

.fm-tile--exit {
  margin-top: 2px;
  background: linear-gradient(180deg, rgba(248, 250, 252, 0.82) 0%, rgba(226, 232, 240, 0.78) 100%);
}

.fm-tile__inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 13px;
  border: 1px solid rgba(255, 255, 255, 0.75);
}

.fm-tile__text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.fm-tile__title {
  font-size: 16px;
  font-weight: 800;
  letter-spacing: 0.9px;
  line-height: 1.15;
  color: #0f172a;
  text-transform: uppercase;
}

.fm-tile__sub {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.7px;
  color: #475569;
  text-transform: uppercase;
}

.fm-tile--active .fm-tile__sub {
  color: #9f1239;
}

.fm-tile__arrow {
  font-size: 14px;
  line-height: 1;
  color: #c81d4e;
  flex-shrink: 0;
}

@media (max-width: 960px) {
  .fm-left-hud {
    top: 12px;
    left: 12px;
    width: 260px;
    gap: 8px;
  }
  .fm-top-btn {
    padding: 5px 8px;
    font-size: 11px;
  }
  .fm-brand__main { font-size: 21px; }
  .fm-tile__title { font-size: 13.5px; }
  .fm-tile__inner { padding: 6px 10px; }
}
</style>
