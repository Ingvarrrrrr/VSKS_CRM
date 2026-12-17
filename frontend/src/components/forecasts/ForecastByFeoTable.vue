<template>
  <v-card variant="outlined" class="feo-forecast-card">
    <!-- Toolbar -->
    <div class="d-flex align-center justify-space-between flex-wrap ga-2 pa-3 border-b">
      <div class="d-flex align-center flex-wrap ga-2">
        <v-btn-toggle v-model="rowFilter" density="compact" mandatory variant="outlined" color="primary" style="height:28px">
          <v-btn size="x-small" value="both">Оба</v-btn>
          <v-btn size="x-small" value="contracting">Контрактация</v-btn>
          <v-btn size="x-small" value="payment">Оплата</v-btn>
        </v-btn-toggle>

        <v-divider vertical class="mx-1" />

        <v-btn size="x-small" variant="tonal" prepend-icon="mdi-arrow-expand-vertical" @click="expandAllGroups">
          Развернуть группы
        </v-btn>
        <v-btn size="x-small" variant="tonal" prepend-icon="mdi-arrow-collapse-vertical" @click="collapseAllGroups">
          Свернуть группы
        </v-btn>

        <v-divider vertical class="mx-1" />

        <v-btn
          size="x-small"
          variant="tonal"
          :color="allQuartersExpanded ? 'primary' : undefined"
          prepend-icon="mdi-calendar-range"
          @click="toggleAllQuarters"
        >
          {{ allQuartersExpanded ? 'Только кварталы' : 'Раскрыть все месяцы' }}
        </v-btn>
      </div>

      <div class="d-flex align-center ga-2 flex-wrap">
        <v-text-field
          v-model="searchQuery"
          placeholder="Поиск статьи ФЭО..."
          prepend-inner-icon="mdi-magnify"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          style="min-width: 220px"
        />
      </div>
    </div>

    <!-- Table -->
    <div class="feo-table-wrap">
      <table class="feo-table">
        <thead>
          <tr>
            <th class="sticky-col col-name" rowspan="2">Статья ФЭО</th>
            <th class="col-num" rowspan="2">План на год</th>
            <th class="col-mode" rowspan="2">Способ расчёта</th>
            <th class="col-kind" rowspan="2">Показатель</th>

            <template v-for="(qLabel, qi) in QUARTER_LABELS" :key="`qh-${qi}`">
              <th
                :colspan="expandedQuarters.has(qi) ? 4 : 1"
                class="col-quarter-group"
              >
                <div class="d-flex align-center justify-center ga-1">
                  <span>{{ qLabel }}</span>
                  <v-btn
                    :icon="expandedQuarters.has(qi) ? 'mdi-minus-box-outline' : 'mdi-plus-box-outline'"
                    size="x-small"
                    variant="text"
                    density="compact"
                    :title="expandedQuarters.has(qi) ? `Свернуть месяцы ${qLabel}` : `Показать месяцы ${qLabel}`"
                    @click="toggleQuarter(qi)"
                  />
                </div>
              </th>
            </template>

            <th class="col-num col-year-total" rowspan="2">Итого год</th>
          </tr>
          <tr>
            <template v-for="(qLabel, qi) in QUARTER_LABELS" :key="`qsub-${qi}`">
              <template v-if="expandedQuarters.has(qi)">
                <th
                  v-for="mIdx in QUARTER_MONTH_INDICES[qi]"
                  :key="`mh-${mIdx}`"
                  class="col-month"
                >
                  {{ MONTH_SHORT_NAMES[mIdx] }}
                </th>
                <th class="col-q-total">Итого {{ qLabel }}</th>
              </template>
              <th v-else class="col-q-collapsed">Итого {{ qLabel }}</th>
            </template>
          </tr>
        </thead>

        <tbody>
          <template v-for="item in visibleItems" :key="item.id">
            <tr
              v-for="(kind, kIdx) in activeKinds"
              :key="`${item.id}-${kind}`"
              :class="[
                item.is_group ? 'row-group' : 'row-leaf',
                (item.balance_warning || item.timing_warning) ? 'row-warning' : '',
                kind === 'payment' && rowFilter === 'both' ? 'row-pair-end' : '',
              ]"
            >
              <!-- Статья ФЭО (rowspan=2 при режиме Оба) -->
              <td v-if="kIdx === 0" :rowspan="activeKinds.length" class="sticky-col col-name">
                <div class="d-flex align-start ga-1" :style="{ paddingLeft: `${Math.min(item.level, 5) * 14}px` }">
                  <v-btn
                    v-if="item.is_group"
                    :icon="expandedGroups.has(item.id) ? 'mdi-chevron-down' : 'mdi-chevron-right'"
                    size="x-small"
                    variant="text"
                    density="compact"
                    class="mt-n1"
                    @click="toggleGroup(item.id)"
                  />
                  <span v-else style="width: 20px; flex-shrink: 0" />

                  <div class="flex-grow-1 min-w-0">
                    <div class="d-flex align-center ga-1 flex-wrap">
                      <span v-if="item.code" class="text-caption text-medium-emphasis">{{ item.code }}</span>
                      <span :class="item.is_group ? 'font-weight-bold' : 'font-weight-medium'">
                        {{ item.name }}
                      </span>
                      <v-chip
                        v-if="!item.is_group"
                        size="x-small"
                        variant="tonal"
                        :color="ITEM_TYPE_COLORS[item.item_type] || 'grey'"
                      >
                        {{ ITEM_TYPE_LABELS[item.item_type] || item.item_type }}
                      </v-chip>

                      <!-- Match info tooltip -->
                      <v-tooltip v-if="item.match_reason || item.match_confidence != null" location="top" max-width="360">
                        <template #activator="{ props: tip }">
                          <v-icon
                            v-bind="tip"
                            icon="mdi-information-outline"
                            size="15"
                            color="primary"
                            class="cursor-pointer"
                          />
                        </template>
                        <div class="text-caption">
                          <div v-if="item.match_confidence != null" class="font-weight-bold">
                            Уверенность сопоставления: {{ Math.round(item.match_confidence * 100) }}%
                          </div>
                          <div v-if="item.match_reason">{{ item.match_reason }}</div>
                          <div v-if="item.matched_category_names?.length" class="mt-1">
                            Категории: {{ item.matched_category_names.join(', ') }}
                          </div>
                        </div>
                      </v-tooltip>

                      <!-- Warnings -->
                      <v-tooltip v-if="item.balance_warning" location="top" max-width="340">
                        <template #activator="{ props: tip }">
                          <v-icon v-bind="tip" icon="mdi-alert" size="16" color="error" />
                        </template>
                        <span>{{ item.balance_warning }}</span>
                      </v-tooltip>
                      <v-tooltip v-if="item.timing_warning" location="top" max-width="340">
                        <template #activator="{ props: tip }">
                          <v-icon v-bind="tip" icon="mdi-clock-alert-outline" size="16" color="warning" />
                        </template>
                        <span>{{ item.timing_warning }}</span>
                      </v-tooltip>
                    </div>
                  </div>
                </div>
              </td>

              <!-- План на год -->
              <td v-if="kIdx === 0" :rowspan="activeKinds.length" class="col-num font-weight-medium">
                {{ formatRub(item.annual_plan) }}
              </td>

              <!-- Способ расчёта -->
              <td v-if="kIdx === 0" :rowspan="activeKinds.length" class="col-mode">
                <v-select
                  v-if="!item.is_group"
                  :model-value="item.mode"
                  :items="MODE_OPTIONS"
                  item-title="title"
                  item-value="value"
                  density="compact"
                  variant="outlined"
                  hide-details
                  :disabled="savingItemId === item.id"
                  class="mode-select"
                  @update:model-value="(val) => onModeChange(item, val)"
                />
                <span v-else class="text-caption text-medium-emphasis">Группа</span>
              </td>

              <!-- Показатель -->
              <td class="col-kind">
                <span
                  class="kind-pill"
                  :class="kind === 'contracting' ? 'kind-pill--c' : 'kind-pill--p'"
                >
                  {{ kind === 'contracting' ? 'Контрактация' : 'Оплата' }}
                </span>
              </td>

              <!-- Кварталы / Месяцы -->
              <template v-for="(_, qi) in QUARTER_LABELS" :key="`cell-${item.id}-${kind}-${qi}`">
                <template v-if="expandedQuarters.has(qi)">
                  <td
                    v-for="mIdx in QUARTER_MONTH_INDICES[qi]"
                    :key="`mcell-${item.id}-${kind}-${mIdx}`"
                    class="col-num col-month-cell"
                    :class="{ 'cell-editable': !item.is_group }"
                    @click="!item.is_group && startEditCell(item, kind, mIdx)"
                  >
                    <input
                      v-if="isEditing(item.id, kind, mIdx)"
                      ref="activeInputRef"
                      v-model="editingValue"
                      type="number"
                      step="1"
                      min="0"
                      class="cell-input"
                      @click.stop
                      @keydown.enter.prevent="commitEdit(item, kind, mIdx)"
                      @keydown.esc.prevent="cancelEdit"
                      @blur="commitEdit(item, kind, mIdx)"
                    />
                    <span v-else>
                      {{ formatRub(monthVal(item, kind, mIdx)) }}
                    </span>
                  </td>
                  <td class="col-num col-q-total-cell font-weight-medium">
                    {{ formatRub(quarterVal(item, kind, qi)) }}
                  </td>
                </template>
                <td v-else class="col-num">
                  {{ formatRub(quarterVal(item, kind, qi)) }}
                </td>
              </template>

              <!-- Итого год -->
              <td
                class="col-num col-year-total font-weight-bold"
                :class="item.balance_warning ? 'text-error' : ''"
              >
                {{ formatRub(totalVal(item, kind)) }}
              </td>
            </tr>
          </template>

          <tr v-if="visibleItems.length === 0">
            <td :colspan="totalColSpan" class="text-center text-medium-emphasis py-8">
              Статьи ФЭО не найдены
            </td>
          </tr>
        </tbody>

        <!-- Итоговая строка по прогнозу -->
        <tfoot v-if="summary">
          <tr v-for="(kind, kIdx) in activeKinds" :key="`foot-${kind}`" class="row-footer">
            <td v-if="kIdx === 0" :rowspan="activeKinds.length" class="sticky-col col-name font-weight-bold">
              ИТОГО ПО ПРОГНОЗУ
            </td>
            <td v-if="kIdx === 0" :rowspan="activeKinds.length" class="col-num font-weight-bold">
              {{ formatRub(totalAnnualPlan) }}
            </td>
            <td v-if="kIdx === 0" :rowspan="activeKinds.length" />
            <td class="col-kind font-weight-bold">
              {{ kind === 'contracting' ? 'Контрактация' : 'Оплата' }}
            </td>
            <template v-for="(_, qi) in QUARTER_LABELS" :key="`f-${kind}-${qi}`">
              <template v-if="expandedQuarters.has(qi)">
                <td v-for="mIdx in QUARTER_MONTH_INDICES[qi]" :key="`fm-${kind}-${mIdx}`" class="col-num font-weight-bold">
                  {{ formatRub(summaryMonthVal(kind, mIdx)) }}
                </td>
                <td class="col-num col-q-total-cell font-weight-bold">
                  {{ formatRub(summaryQuarterVal(kind, qi)) }}
                </td>
              </template>
              <td v-else class="col-num font-weight-bold">
                {{ formatRub(summaryQuarterVal(kind, qi)) }}
              </td>
            </template>
            <td class="col-num col-year-total font-weight-bold">
              {{ formatRub(kind === 'contracting' ? summary.contracting_total : summary.payment_total) }}
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  </v-card>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import type { ForecastItem, ForecastItemMode, ForecastSummaryBlock, PatchForecastItemPayload } from '@/api/forecasts'
import {
  ITEM_TYPE_COLORS,
  ITEM_TYPE_LABELS,
  MODE_OPTIONS,
  MONTH_SHORT_NAMES,
  QUARTER_LABELS,
  QUARTER_MONTH_INDICES,
  formatRub,
} from '@/composables/forecasts/format'
import { useFeoForecastTree } from '@/composables/forecasts/useFeoForecastTree'
import './forecastFeoTable.css'

const props = defineProps<{
  items: ForecastItem[]
  summary: ForecastSummaryBlock | null | undefined
  totalAnnualPlan: number
  savingItemId?: number | null
}>()

const emit = defineEmits<{
  (e: 'patch-item', itemId: number, payload: PatchForecastItemPayload): void
}>()

type RowKind = 'contracting' | 'payment'

const rowFilter = ref<'both' | RowKind>('both')
const searchQuery = ref('')
const expandedQuarters = ref<Set<number>>(new Set())

const {
  expandedGroups,
  toggleGroup,
  expandAllGroups,
  collapseAllGroups,
  visibleItems,
} = useFeoForecastTree(computed(() => props.items), searchQuery)

const activeKinds = computed<RowKind[]>(() => {
  if (rowFilter.value === 'contracting') return ['contracting']
  if (rowFilter.value === 'payment') return ['payment']
  return ['contracting', 'payment']
})

const allQuartersExpanded = computed(() => expandedQuarters.value.size === 4)

const totalColSpan = computed(() => {
  let qCols = 0
  for (let i = 0; i < 4; i++) {
    qCols += expandedQuarters.value.has(i) ? 4 : 1
  }
  return 4 + qCols + 1
})

function toggleQuarter(qi: number) {
  const next = new Set(expandedQuarters.value)
  if (next.has(qi)) next.delete(qi)
  else next.add(qi)
  expandedQuarters.value = next
}

function toggleAllQuarters() {
  if (allQuartersExpanded.value) {
    expandedQuarters.value = new Set()
  } else {
    expandedQuarters.value = new Set([0, 1, 2, 3])
  }
}

function monthVal(item: ForecastItem, kind: RowKind, mIdx: number): number {
  const arr = kind === 'contracting' ? item.contracting_months : item.payment_months
  return Number(arr?.[mIdx] || 0)
}

function quarterVal(item: ForecastItem, kind: RowKind, qi: number): number {
  const arr = kind === 'contracting' ? item.contracting_quarters : item.payment_quarters
  return Number(arr?.[qi] || 0)
}

function totalVal(item: ForecastItem, kind: RowKind): number {
  return Number(kind === 'contracting' ? item.contracting_total : item.payment_total) || 0
}

function summaryMonthVal(kind: RowKind, mIdx: number): number {
  if (!props.summary) return 0
  const arr = kind === 'contracting' ? props.summary.contracting_months : props.summary.payment_months
  return Number(arr?.[mIdx] || 0)
}

function summaryQuarterVal(kind: RowKind, qi: number): number {
  if (!props.summary) return 0
  const arr = kind === 'contracting' ? props.summary.contracting_quarters : props.summary.payment_quarters
  return Number(arr?.[qi] || 0)
}

function onModeChange(item: ForecastItem, mode: ForecastItemMode) {
  if (!mode || mode === item.mode) return
  emit('patch-item', item.id, { mode })
}

// ── Inline month editing ──
const editingKey = ref<string | null>(null)
const editingValue = ref<string>('')
const originalValue = ref<number>(0)
const activeInputRef = ref<HTMLInputElement[] | null>(null)

function isEditing(itemId: number, kind: RowKind, mIdx: number): boolean {
  return editingKey.value === `${itemId}:${kind}:${mIdx}`
}

async function startEditCell(item: ForecastItem, kind: RowKind, mIdx: number) {
  const cur = monthVal(item, kind, mIdx)
  editingKey.value = `${item.id}:${kind}:${mIdx}`
  originalValue.value = Math.round(cur)
  editingValue.value = String(Math.round(cur))
  await nextTick()
  const inp = activeInputRef.value?.[0]
  if (inp) {
    inp.focus()
    inp.select()
  }
}

function cancelEdit() {
  editingKey.value = null
}

function commitEdit(item: ForecastItem, kind: RowKind, mIdx: number) {
  const key = `${item.id}:${kind}:${mIdx}`
  if (editingKey.value !== key) return
  editingKey.value = null
  const parsed = Number(editingValue.value)
  if (Number.isNaN(parsed) || parsed < 0) return
  if (Math.round(parsed) === Math.round(originalValue.value)) return

  const base = kind === 'contracting' ? [...item.contracting_months] : [...item.payment_months]
  while (base.length < 12) base.push(0)
  base[mIdx] = parsed
  if (kind === 'contracting') {
    emit('patch-item', item.id, { contracting_months: base })
  } else {
    emit('patch-item', item.id, { payment_months: base })
  }
}
</script>
