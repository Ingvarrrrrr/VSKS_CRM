<template>
  <v-dialog :model-value="modelValue" max-width="540" @update:model-value="$emit('update:modelValue', $event)">
    <v-card class="garage-dialog">
      <v-card-title class="d-flex align-center justify-space-between px-5 pt-4 pb-2">
        <span class="text-subtitle-1 font-weight-bold">
          {{ editingDefect ? 'Редактировать дефект' : 'Новая метка дефекта на 3D-модели' }}
        </span>
        <v-btn icon="mdi-close" variant="text" size="small" @click="$emit('update:modelValue', false)" />
      </v-card-title>

      <v-card-text class="px-5 pt-2 pb-4">
        <v-text-field
          v-model="form.title"
          label="Название дефекта *"
          density="compact"
          variant="outlined"
          placeholder="Например: Вмятина на переднем крыле"
          class="mb-3"
          autofocus
        />

        <div class="mb-3">
          <div class="text-caption text-medium-emphasis mb-1">Зона кузова</div>
          <div class="d-flex flex-wrap gap-1 mb-2">
            <v-chip
              v-for="z in ZONE_PRESETS"
              :key="z"
              size="x-small"
              :variant="form.zone === z ? 'flat' : 'outlined'"
              :color="form.zone === z ? 'primary' : undefined"
              class="cursor-pointer"
              @click="form.zone = form.zone === z ? '' : z"
            >
              {{ z }}
            </v-chip>
          </div>
          <v-text-field
            v-model="form.zone"
            label="Или укажите свою зону"
            density="compact"
            variant="outlined"
            hide-details
          />
        </div>

        <v-row dense class="mb-2">
          <v-col cols="6">
            <v-select
              v-model="form.severity"
              label="Серьёзность"
              :items="SEVERITY_OPTIONS"
              density="compact"
              variant="outlined"
              hide-details
            />
          </v-col>
          <v-col cols="6">
            <v-select
              v-model="form.status"
              label="Статус"
              :items="STATUS_OPTIONS"
              density="compact"
              variant="outlined"
              hide-details
            />
          </v-col>
        </v-row>

        <v-textarea
          v-model="form.comment"
          label="Комментарий"
          rows="2"
          density="compact"
          variant="outlined"
          class="mb-2"
          hide-details
        />

        <v-row dense class="mt-2">
          <v-col cols="12" sm="6">
            <v-select
              v-model="form.linked_repair_id"
              label="Связанный ремонт / ТО"
              :items="repairOptions"
              density="compact"
              variant="outlined"
              clearable
              hide-details
            />
          </v-col>
          <v-col cols="12" sm="6">
            <v-select
              v-model="form.linked_purchase_item_id"
              label="Купленная запчасть"
              :items="partOptions"
              density="compact"
              variant="outlined"
              clearable
              hide-details
            />
          </v-col>
        </v-row>
      </v-card-text>

      <v-divider />
      <v-card-actions class="px-5 py-3">
        <v-spacer />
        <v-btn variant="text" @click="$emit('update:modelValue', false)">Отмена</v-btn>
        <v-btn
          color="primary"
          variant="flat"
          :loading="saving"
          :disabled="!form.title.trim()"
          @click="submit"
        >
          {{ editingDefect ? 'Сохранить' : 'Добавить метку' }}
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import {
  formatGarageDate,
  type DefectSeverity,
  type DefectStatus,
  type GarageDefect,
  type GaragePart,
  type GarageRepair,
} from '@/composables/fleet/useVehicleGarage'

const props = defineProps<{
  modelValue: boolean
  editingDefect: GarageDefect | null
  repairs: GarageRepair[]
  parts: GaragePart[]
  saving: boolean
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (
    e: 'save',
    payload: {
      title: string
      comment: string | null
      zone: string | null
      severity: DefectSeverity
      status: DefectStatus
      linked_repair_id: number | null
      linked_purchase_item_id: number | null
    },
  ): void
}>()

const ZONE_PRESETS = [
  'Капот',
  'Бампер',
  'Левое крыло',
  'Правое крыло',
  'Дверь',
  'Крыша',
  'Кузов / Борт',
]

const SEVERITY_OPTIONS = [
  { value: 'low', title: 'Низкая' },
  { value: 'medium', title: 'Средняя' },
  { value: 'high', title: 'Высокая' },
  { value: 'critical', title: 'Критичная' },
]

const STATUS_OPTIONS = [
  { value: 'open', title: 'Открыт' },
  { value: 'in_progress', title: 'В работе' },
  { value: 'resolved', title: 'Исправлен' },
]

const form = reactive({
  title: '',
  comment: '',
  zone: '',
  severity: 'medium' as DefectSeverity,
  status: 'open' as DefectStatus,
  linked_repair_id: null as number | null,
  linked_purchase_item_id: null as number | null,
})

watch(
  () => [props.modelValue, props.editingDefect] as const,
  ([open, def]) => {
    if (!open) return
    form.title = def?.title ?? ''
    form.comment = def?.comment ?? ''
    form.zone = def?.zone ?? ''
    form.severity = def?.severity ?? 'medium'
    form.status = def?.status ?? 'open'
    form.linked_repair_id = def?.linked_repair_id ?? null
    form.linked_purchase_item_id = def?.linked_purchase_item_id ?? null
  },
  { immediate: true },
)

const repairOptions = computed(() =>
  props.repairs.map(r => ({
    value: r.id,
    title: `${formatGarageDate(r.date)} · ${r.description || `ТО #${r.id}`}`,
  })),
)

const partOptions = computed(() =>
  props.parts.map(p => ({
    value: p.item_id,
    title: `${p.item_name} (Закупка №${p.purchase_number || p.purchase_id})`,
  })),
)

function submit() {
  if (!form.title.trim()) return
  emit('save', {
    title: form.title.trim(),
    comment: form.comment.trim() || null,
    zone: form.zone.trim() || null,
    severity: form.severity,
    status: form.status,
    linked_repair_id: form.linked_repair_id,
    linked_purchase_item_id: form.linked_purchase_item_id,
  })
}
</script>

<style scoped>
.garage-dialog {
  background: #ffffff;
  border: 1px solid #d8dce0;
}
.cursor-pointer {
  cursor: pointer;
}
</style>
