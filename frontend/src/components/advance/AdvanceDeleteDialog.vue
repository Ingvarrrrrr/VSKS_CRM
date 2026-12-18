<template>
  <v-dialog v-model="dialog.show" max-width="440">
    <v-card>
      <v-card-title class="text-h6 pt-4 px-6 d-flex align-center gap-2">
        <v-icon icon="mdi-alert-circle-outline" color="error" />
        {{ dialog.bulk ? 'Удалить авансовые отчёты' : 'Удалить авансовый отчёт' }}
      </v-card-title>
      <v-card-text class="px-6">
        <template v-if="dialog.bulk">
          Удалить <strong>{{ selectedCount }}</strong> выбранных авансовых отчётов? Действие нельзя отменить.
        </template>
        <template v-else>
          Удалить авансовый отчёт <strong>{{ singleLabel }}</strong>? Действие нельзя отменить.
        </template>
      </v-card-text>
      <v-card-actions class="px-6 pb-4">
        <v-spacer />
        <v-btn variant="text" :disabled="dialog.deleting" @click="dialog.show = false">Отмена</v-btn>
        <v-btn color="error" :loading="dialog.deleting" @click="onDelete">Удалить</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'

export interface AdvanceDeleteTarget {
  id: number
  registry_number?: string | null
  purchase_number?: number
  subject?: string
  item_name?: string
  displayName?: string
}

const props = defineProps<{
  dialog: { show: boolean; single: AdvanceDeleteTarget | null; bulk: boolean; deleting: boolean }
  selectedCount: number
  onDelete: () => void
}>()

const singleLabel = computed(() => {
  const item = props.dialog.single
  if (!item) return ''
  const num = item.registry_number || (item.purchase_number ? `#${item.purchase_number}` : `#${item.id}`)
  const name = item.subject || item.item_name || (item.displayName && item.displayName !== '—' ? item.displayName : '')
  return name ? `${num} — ${name}` : num
})
</script>
