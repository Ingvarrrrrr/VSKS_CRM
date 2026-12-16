<template>
  <v-dialog :model-value="modelValue" max-width="520" persistent :fullscreen="mobile"
    @update:model-value="emit('update:modelValue', $event)">
    <v-card>
      <v-card-title class="pa-4 text-subtitle-1 font-weight-bold">
        <v-icon color="primary" class="mr-2">mdi-database-sync-outline</v-icon>
        Данные из {{ sourceLabel }} отличаются
      </v-card-title>
      <v-card-text class="pa-4 pt-0">
        <p class="text-body-2 text-medium-emphasis mb-3">Следующие поля изменились. Обновить?</p>
        <v-table density="compact">
          <thead>
            <tr>
              <th>Поле</th>
              <th>Сейчас</th>
              <th>Из {{ sourceLabel }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in items" :key="d.label">
              <td class="text-caption font-weight-medium">{{ d.label }}</td>
              <td class="text-caption text-medium-emphasis">{{ d.old }}</td>
              <td class="text-caption text-success">{{ d.new }}</td>
            </tr>
          </tbody>
        </v-table>
        <p class="text-caption text-medium-emphasis mt-3">
          Поля не из списка (контактное лицо, основание, реквизиты) останутся без изменений.
        </p>
      </v-card-text>
      <v-card-actions class="pa-4 pt-0">
        <v-spacer />
        <v-btn variant="text" @click="emit('update:modelValue', false)">Отмена</v-btn>
        <v-btn color="primary" variant="flat" @click="emit('apply')">Обновить</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
defineProps<{
  modelValue: boolean
  mobile: boolean
  sourceLabel: string
  items: { label: string; old: string; new: string }[]
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'apply'): void
}>()
</script>
