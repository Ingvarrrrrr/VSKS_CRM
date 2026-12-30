<template>
  <div class="dash-header-wrap mb-4">
    <div class="dash-header mb-3">
      <div class="dash-header-left">
        <v-icon icon="mdi-view-dashboard-outline" size="34" color="#fb923c" class="mr-3" />
        <div>
          <div class="dash-title gradient-text">Дашборд</div>
          <div class="dash-subtitle">GALA · Управление закупками · {{ selectedYear }}</div>
        </div>
      </div>
      <div class="dash-header-right flex-wrap ga-2">
        <v-chip-group v-model="selectedYear" mandatory class="year-chips">
          <v-chip
            v-for="year in availableYears" :key="year" :value="year"
            filter variant="elevated" color="primary" size="small"
          >{{ year }}</v-chip>
        </v-chip-group>
        <v-select
          v-model="selectedSubsidyIds"
          :items="allSubsidies.filter((s: any) => s.year === selectedYear)"
          item-title="name" item-value="id"
          label="Субсидии"
          variant="outlined" multiple chips clearable density="compact"
          style="min-width: 220px; max-width: 340px;"
          hide-details class="ml-1"
        />
        <v-btn
          v-if="!mobile && layoutMode === 'classic'"
          :icon="isEditing ? 'mdi-lock-open' : 'mdi-cursor-move'"
          :variant="isEditing ? 'flat' : 'tonal'"
          :color="isEditing ? 'warning' : 'default'"
          size="small"
          @click="$emit('toggle-editing')"
          :title="isEditing ? 'Завершить редактирование' : 'Настроить расположение'"
        />
        <v-btn
          v-if="isEditing && !mobile && layoutMode === 'classic'"
          icon="mdi-restore" variant="tonal" color="error"
          size="small"
          @click="$emit('reset-layout')"
          title="Сбросить расположение"
        />
        <v-btn
          icon="mdi-refresh" variant="tonal" color="primary"
          :loading="loading" @click="$emit('refresh')" size="small"
        />
        <v-chip-group
          v-model="dashboardToggleMode"
          mandatory
          selected-class="text-primary"
        >
          <v-chip value="classic" size="small" variant="outlined" prepend-icon="mdi-view-dashboard" style="min-height: 44px">
            Классик
          </v-chip>
          <v-chip value="radar" size="small" variant="outlined" prepend-icon="mdi-radar" style="min-height: 44px">
            Радар
          </v-chip>
        </v-chip-group>
      </div>
    </div>

    <div class="d-flex align-center justify-space-between flex-wrap ga-2">
      <v-btn-toggle
        v-model="layoutMode"
        mandatory
        density="compact"
        variant="outlined"
        color="primary"
        divided
        class="dash-layout-toggle flex-wrap"
      >
        <v-btn value="classic" size="small" prepend-icon="mdi-view-dashboard-outline">Классический</v-btn>
        <v-btn value="pulse" size="small" prepend-icon="mdi-pulse">Пульт</v-btn>
        <v-btn value="waterfall" size="small" prepend-icon="mdi-chart-waterfall">Водопад</v-btn>
        <v-btn value="cockpit" size="small" prepend-icon="mdi-view-split-vertical">Кокпит</v-btn>
        <v-btn value="analytics" size="small" prepend-icon="mdi-grid">Аналитика</v-btn>
        <v-btn value="control-tower" size="small" prepend-icon="mdi-tower-fire">Башня контроля</v-btn>
      </v-btn-toggle>
    </div>
  </div>
</template>

<script setup lang="ts">
export type DashboardLayoutMode = 'classic' | 'pulse' | 'waterfall' | 'cockpit' | 'analytics' | 'control-tower'

defineProps<{
  availableYears: number[]
  allSubsidies: any[]
  isEditing: boolean
  mobile: boolean
  loading: boolean
}>()

defineEmits<{
  (e: 'toggle-editing'): void
  (e: 'reset-layout'): void
  (e: 'refresh'): void
}>()

const selectedYear = defineModel<number>('selectedYear', { required: true })
const selectedSubsidyIds = defineModel<number[]>('selectedSubsidyIds', { required: true })
const dashboardToggleMode = defineModel<'classic' | 'radar'>('dashboardToggleMode', { required: true })
const layoutMode = defineModel<DashboardLayoutMode>('layoutMode', { default: 'classic' })
</script>
