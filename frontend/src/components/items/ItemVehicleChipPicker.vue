<template>
  <div class="d-inline-flex align-center" @click.stop>
    <v-menu
      v-model="menuOpen"
      :close-on-content-click="false"
      location="bottom start"
      :disabled="readonly"
      @update:model-value="onMenuToggle"
    >
      <template #activator="{ props: menuProps }">
        <v-tooltip
          v-if="vehicleId != null"
          :text="readonly ? `ТС: ${vehicleLabel}` : 'Изменить или сбросить привязку позиции к ТС'"
          location="top"
        >
          <template #activator="{ props: tipProps }">
            <v-chip
              v-bind="readonly ? tipProps : { ...tipProps, ...menuProps }"
              size="x-small"
              variant="tonal"
              color="indigo"
              prepend-icon="mdi-car"
              :closable="!readonly"
              class="item-vehicle-chip"
              @click.stop
              @click:close.stop="emit('change', null)"
            >
              <span class="text-truncate" style="max-width: 180px">{{ vehicleLabel }}</span>
            </v-chip>
          </template>
        </v-tooltip>

        <v-tooltip
          v-else-if="!readonly"
          text="Привязать позицию к конкретной машине"
          location="top"
        >
          <template #activator="{ props: tipProps }">
            <v-btn
              v-bind="{ ...tipProps, ...menuProps }"
              icon="mdi-car-outline"
              size="x-small"
              variant="text"
              color="grey-darken-1"
              density="compact"
              @click.stop
            />
          </template>
        </v-tooltip>
      </template>

      <v-card min-width="300" max-width="360" class="pa-3" elevation="6" @click.stop>
        <div class="text-caption font-weight-bold mb-2 d-flex align-center ga-1">
          <v-icon icon="mdi-car" size="15" color="indigo" />
          <span>Привязка позиции к ТС</span>
        </div>
        <v-autocomplete
          :model-value="vehicleId ?? null"
          :items="vehicles"
          item-title="label"
          item-value="id"
          label="Выберите автомобиль"
          prepend-inner-icon="mdi-magnify"
          clearable
          density="compact"
          variant="outlined"
          hide-details
          :loading="loading"
          no-data-text="Машины не найдены"
          @update:search="q => emit('search', q)"
          @update:model-value="onSelect"
        />
        <div class="d-flex align-center justify-end ga-1 mt-2">
          <v-btn
            v-if="vehicleId != null"
            size="x-small"
            variant="text"
            color="error"
            @click="onSelect(null)"
          >
            Сбросить
          </v-btn>
          <v-btn size="x-small" variant="text" @click="menuOpen = false">Закрыть</v-btn>
        </div>
      </v-card>
    </v-menu>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

export interface VehicleOptionItem {
  id: number
  label: string
}

const props = withDefaults(defineProps<{
  vehicleId?: number | null
  vehicles?: VehicleOptionItem[]
  loading?: boolean
  readonly?: boolean
}>(), {
  vehicleId: null,
  vehicles: () => [],
  loading: false,
  readonly: false,
})

const emit = defineEmits<{
  change: [vehicleId: number | null]
  open: []
  search: [q: string]
}>()

const menuOpen = ref(false)

const vehicleLabel = computed(() => {
  if (props.vehicleId == null) return ''
  const found = props.vehicles.find(v => v.id === props.vehicleId)
  return found?.label || `ТС #${props.vehicleId}`
})

function onMenuToggle(open: boolean) {
  if (open) emit('open')
}

function onSelect(val: number | null) {
  emit('change', val ?? null)
  menuOpen.value = false
}
</script>

<style scoped>
.item-vehicle-chip {
  cursor: pointer;
}
</style>
