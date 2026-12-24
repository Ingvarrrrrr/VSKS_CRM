<template>
  <v-dialog v-model="open" max-width="540" scrollable :fullscreen="mobile">
    <v-card>
      <v-card-title class="d-flex align-center pa-4">
        <v-icon icon="mdi-file-word-outline" color="blue-darken-2" class="mr-2" />
        Выгрузка авансового отчёта (АО-1)
        <v-btn icon="mdi-close" variant="text" size="small" class="ml-auto" @click="open = false" />
      </v-card-title>
      <v-divider />
      <v-card-text class="pt-4">
        <div v-if="loading" class="d-flex justify-center py-4">
          <v-progress-circular indeterminate color="blue-darken-2" />
        </div>
        <v-autocomplete
          v-else
          v-model="selectedEmployeeId"
          :items="employees"
          item-title="full_name"
          item-value="id"
          label="Подотчётное лицо (на кого возмещать)"
          variant="outlined"
          density="compact"
          clearable
          hide-details="auto"
          hint="Выберите сотрудника организации субсидии для оформления бланка АО-1"
          persistent-hint
          no-data-text="Нет сотрудников организации субсидии"
        >
          <template #item="{ item, props }">
            <v-list-item v-bind="props">
              <template #subtitle>
                <span v-if="item.raw.position" class="text-caption text-medium-emphasis">{{ item.raw.position }}</span>
              </template>
            </v-list-item>
          </template>
        </v-autocomplete>
      </v-card-text>
      <v-divider />
      <v-card-actions class="pa-4">
        <v-spacer />
        <v-btn variant="text" @click="open = false">Отмена</v-btn>
        <v-btn
          color="blue-darken-2"
          variant="tonal"
          prepend-icon="mdi-file-word-outline"
          :loading="downloading"
          :disabled="loading"
          @click="$emit('confirm')"
        >
          Скачать АО-1 (Word)
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { useDisplay } from 'vuetify'

export interface Ao1EmployeeOption {
  id: number
  full_name: string
  position?: string | null
}

const open = defineModel<boolean>('open', { default: false })
const selectedEmployeeId = defineModel<number | null>('selectedEmployeeId', { default: null })

defineProps<{
  employees: Ao1EmployeeOption[]
  loading?: boolean
  downloading?: boolean
}>()

defineEmits<{
  (e: 'confirm'): void
}>()

const { mobile } = useDisplay()
</script>
