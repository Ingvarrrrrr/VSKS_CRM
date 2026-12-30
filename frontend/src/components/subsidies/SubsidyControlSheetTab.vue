<template>
  <div>
    <div v-if="!controlSheet" class="text-caption text-medium-emphasis text-center py-6">
      Данные контрольного листа не загружены
    </div>
    <template v-else>
      <!-- Верхняя сводка -->
      <v-sheet rounded="lg" border class="pa-3 mb-3">
        <div class="d-flex flex-wrap align-center gap-3 text-body-2">
          <span><b>В выписке:</b> {{ summary.statement_count }} ({{ formatCurrency(summary.statement_total) }})</span>
          <span><b>В плане закупок:</b> {{ summary.plan_count }} ({{ formatCurrency(summary.plan_total) }})</span>
          <v-chip size="small" color="success" variant="tonal">
            Совпало: {{ summary.matched_ok_count }}
          </v-chip>
          <v-chip size="small" color="warning" variant="tonal">
            Расхождения: {{ summary.matched_warn_count }}
          </v-chip>
          <v-chip
            size="small"
            :color="summary.code_mismatch_count > 0 ? 'deep-orange' : 'grey'"
            variant="tonal"
          >
            Ошибки кода / 200↔300: {{ summary.code_mismatch_count }}
          </v-chip>
          <v-chip
            v-if="(summary.plan_code_missing_count ?? 0) > 0"
            size="small"
            color="amber-darken-2"
            variant="tonal"
          >
            Без кода в плане: {{ summary.plan_code_missing_count }}
          </v-chip>
          <v-chip
            size="small"
            :color="summary.missing_in_plan_count > 0 ? 'error' : 'grey'"
            variant="tonal"
          >
            Нет в плане: {{ summary.missing_in_plan_count }}
          </v-chip>
          <v-chip
            size="small"
            :color="summary.missing_in_statement_count > 0 ? 'info' : 'grey'"
            variant="tonal"
          >
            Нет в выписке: {{ summary.missing_in_statement_count }}
          </v-chip>
        </div>
      </v-sheet>

      <!-- Быстрые фильтры и поиск -->
      <div class="d-flex flex-wrap align-center gap-2 mb-3">
        <v-chip
          v-for="f in filterOptions"
          :key="f.key"
          size="small"
          :variant="activeFilter === f.key ? 'flat' : 'outlined'"
          :color="f.color"
          class="cursor-pointer"
          @click="activeFilter = f.key"
        >
          {{ f.label }} ({{ f.count }})
        </v-chip>

        <v-spacer />

        <v-text-field
          v-model="search"
          placeholder="Поиск по №, контрагенту, закупке, коду…"
          prepend-inner-icon="mdi-magnify"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          style="min-width: 260px; max-width: 340px"
        />
      </div>

      <!-- Таблица контрольного листа -->
      <div class="control-sheet-scroll">
        <v-table density="compact" class="control-sheet-table">
          <thead>
            <tr>
              <th style="min-width: 95px">№ / Дата</th>
              <th style="min-width: 130px">Статус</th>
              <th style="min-width: 250px">По выписке (Контрагент · Сумма · Код 200/300)</th>
              <th style="min-width: 280px">По плану закупок (Закупка · Контрагент · Сумма · Код/Тип)</th>
              <th style="min-width: 110px" class="text-right">Разница</th>
              <th style="min-width: 260px">Замечания и проверка кода</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="r in filteredRows"
              :key="r.key"
              :class="rowBgClass(r)"
              @click="onRowClick(r)"
            >
              <td class="text-no-wrap">
                <div class="font-weight-bold">{{ r.payment_number || '—' }}</div>
                <div class="text-caption text-medium-emphasis">{{ fmtControlDate(r.payment_date) }}</div>
              </td>

              <td>
                <v-chip size="x-small" :color="statusMeta(r.status).color" variant="flat">
                  {{ statusMeta(r.status).label }}
                </v-chip>
              </td>

              <td>
                <template v-if="r.statement">
                  <div class="font-weight-medium text-truncate" style="max-width: 240px" :title="r.statement.payee_name || ''">
                    {{ r.statement.payee_name || '—' }}
                  </div>
                  <div class="d-flex align-center flex-wrap gap-1 mt-1">
                    <span class="font-weight-bold">{{ formatCurrency(r.statement.amount) }}</span>
                    <v-chip
                      v-if="r.statement.expense_code_short || r.statement.expense_code"
                      size="x-small"
                      :color="r.statement.expected_kind === 'goods' ? 'success' : r.statement.expected_kind === 'services' ? 'amber-darken-3' : 'grey'"
                      variant="tonal"
                    >
                      {{ r.statement.expense_code_short || r.statement.expense_code }}
                      <template v-if="r.statement.expected_kind_label">
                        · {{ r.statement.expected_kind_label }}
                      </template>
                    </v-chip>
                  </div>
                  <div v-if="r.statement.expense_code && r.statement.expense_code !== r.statement.expense_code_short" class="text-caption text-medium-emphasis font-mono">
                    КРЦС: {{ r.statement.expense_code }}
                  </div>
                </template>
                <span v-else class="text-caption text-medium-emphasis">— нет в выписке —</span>
              </td>

              <td @click.stop>
                <template v-if="r.plan">
                  <div class="d-flex flex-wrap align-center gap-1 mb-1">
                    <a
                      v-for="p in r.plan.purchases"
                      :key="p.id"
                      :href="`/orders/${p.id}/edit`"
                      target="_blank"
                      class="text-decoration-none"
                    >
                      <v-chip size="x-small" color="primary" variant="tonal" prepend-icon="mdi-open-in-new">
                        {{ p.registry_number || '#' + p.id }}
                      </v-chip>
                    </a>
                    <span v-if="r.plan.sheet_ref" class="text-caption text-medium-emphasis">
                      {{ r.plan.sheet_ref }}
                    </span>
                  </div>
                  <div class="text-caption text-truncate" style="max-width: 270px" :title="r.plan.contractor_name || r.plan.subject || ''">
                    {{ r.plan.contractor_name || r.plan.subject || '—' }}
                  </div>
                  <div v-if="r.plan.feo_name" class="text-caption text-indigo-darken-2 font-weight-medium text-truncate" style="max-width: 270px" :title="r.plan.feo_name">
                    {{ r.plan.feo_name }}
                  </div>
                  <div class="d-flex align-center flex-wrap gap-1 mt-1">
                    <span class="font-weight-bold">{{ formatCurrency(r.plan.amount) }}</span>
                    <v-chip
                      v-if="r.plan.kind_label"
                      size="x-small"
                      :color="r.plan.kind === 'goods' ? 'success' : r.plan.kind === 'services' ? 'amber-darken-3' : 'grey'"
                      variant="outlined"
                    >
                      {{ r.plan.kind_label }}
                    </v-chip>
                    <v-chip v-if="r.plan.code" size="x-small" variant="tonal" color="indigo">
                      Код {{ r.plan.code }}
                    </v-chip>
                  </div>
                </template>
                <template v-else>
                  <div class="text-caption text-error mb-1">В плане закупок не найдено</div>
                  <v-btn
                    v-if="r.statement"
                    size="x-small"
                    color="primary"
                    variant="tonal"
                    prepend-icon="mdi-link-plus"
                    @click.stop="emit('match', r.statement.bank_payment_id)"
                  >
                    Подобрать закупку
                  </v-btn>
                </template>
              </td>

              <td class="text-right text-no-wrap font-weight-medium">
                <span :class="Math.abs(r.diff_amount) > 0.02 ? 'text-error' : 'text-medium-emphasis'">
                  {{ formatCurrency(r.diff_amount) }}
                </span>
              </td>

              <td>
                <div class="d-flex align-start gap-1">
                  <v-icon
                    size="16"
                    :color="codeCheckMeta(r.code_check_status).color"
                    class="mt-0.5 flex-shrink-0"
                  >
                    {{ codeCheckMeta(r.code_check_status).icon }}
                  </v-icon>
                  <div class="text-caption" style="line-height: 1.35;">
                    <div v-if="r.issues.length">
                      <div v-for="(iss, idx) in r.issues" :key="idx">{{ iss }}</div>
                    </div>
                    <div v-else class="text-success">{{ r.code_check_message }}</div>
                  </div>
                </div>
                <v-btn
                  v-if="r.status === 'matched_warn' && r.statement && !r.plan?.purchases?.length"
                  size="x-small"
                  color="primary"
                  variant="text"
                  density="compact"
                  class="mt-1 px-1"
                  @click.stop="emit('match', r.statement.bank_payment_id)"
                >
                  Привязать закупку
                </v-btn>
              </td>
            </tr>
          </tbody>
        </v-table>
      </div>

      <div v-if="!filteredRows.length" class="text-caption text-medium-emphasis text-center py-6">
        Нет записей по выбранному фильтру
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ControlSheetData, ControlSheetRow, ControlSheetRowStatus } from '@/composables/subsidies/controlSheetTypes'
import { formatCurrency } from '@/composables/subsidies/format'
import { codeCheckMeta, comparePaymentNumbers, fmtControlDate } from '@/utils/paymentNumberSort'

type FilterKey = 'all' | 'discrepancies' | 'missing_in_plan' | 'missing_in_statement' | 'code_errors' | 'plan_code_missing'

const props = defineProps<{
  controlSheet: ControlSheetData | null | undefined
  initialFilter?: FilterKey
}>()

const emit = defineEmits<{
  (e: 'match', bankPaymentId: number): void
}>()

const activeFilter = ref<FilterKey>(props.initialFilter ?? 'all')
const search = ref('')

function setFilter(key: FilterKey) {
  activeFilter.value = key
}

defineExpose({ setFilter })

const summary = computed(() => props.controlSheet?.summary ?? {
  statement_count: 0,
  plan_count: 0,
  matched_ok_count: 0,
  matched_warn_count: 0,
  code_mismatch_count: 0,
  missing_in_plan_count: 0,
  missing_in_statement_count: 0,
  statement_total: 0,
  plan_total: 0,
})

const sortedRows = computed<ControlSheetRow[]>(() => {
  const raw = props.controlSheet?.rows ?? []
  return [...raw].sort((a, b) => comparePaymentNumbers(a.payment_number, b.payment_number))
})

const filterOptions = computed(() => {
  const rows = sortedRows.value
  return [
    { key: 'all' as FilterKey, label: 'Все', color: 'primary', count: rows.length },
    {
      key: 'discrepancies' as FilterKey,
      label: 'Только расхождения',
      color: 'warning',
      count: rows.filter(r => r.status !== 'matched_ok').length,
    },
    {
      key: 'missing_in_plan' as FilterKey,
      label: 'Нет в плане',
      color: 'error',
      count: rows.filter(r => r.status === 'missing_in_plan').length,
    },
    {
      key: 'missing_in_statement' as FilterKey,
      label: 'Нет в выписке',
      color: 'info',
      count: rows.filter(r => r.status === 'missing_in_statement').length,
    },
    {
      key: 'code_errors' as FilterKey,
      label: 'Ошибки кода / 200↔300',
      color: 'deep-orange',
      count: rows.filter(r =>
        r.code_check_status === 'code_mismatch'
        || r.code_check_status === 'kind_mismatch'
        || r.code_check_status === 'suspect_non_reconciled',
      ).length,
    },
    ...(((summary.value.plan_code_missing_count ?? 0) > 0 || rows.some(r => r.code_check_status === 'plan_code_missing'))
      ? [{
          key: 'plan_code_missing' as FilterKey,
          label: 'Без кода в плане',
          color: 'amber-darken-2',
          count: rows.filter(r => r.code_check_status === 'plan_code_missing').length,
        }]
      : []),
  ]
})

const filteredRows = computed(() => {
  let list = sortedRows.value
  if (activeFilter.value === 'discrepancies') {
    list = list.filter(r => r.status !== 'matched_ok')
  } else if (activeFilter.value === 'missing_in_plan') {
    list = list.filter(r => r.status === 'missing_in_plan')
  } else if (activeFilter.value === 'missing_in_statement') {
    list = list.filter(r => r.status === 'missing_in_statement')
  } else if (activeFilter.value === 'code_errors') {
    list = list.filter(r =>
      r.code_check_status === 'code_mismatch'
      || r.code_check_status === 'kind_mismatch'
      || r.code_check_status === 'suspect_non_reconciled',
    )
  } else if (activeFilter.value === 'plan_code_missing') {
    list = list.filter(r => r.code_check_status === 'plan_code_missing')
  }

  const q = search.value?.trim().toLowerCase()
  if (q) {
    list = list.filter(r => {
      const target = [
        r.payment_number || '',
        r.statement?.payee_name || '',
        r.statement?.payee_inn || '',
        r.statement?.expense_code || '',
        r.statement?.expense_code_short || '',
        r.plan?.registry_number || '',
        r.plan?.sheet_ref || '',
        r.plan?.contractor_name || '',
        r.plan?.subject || '',
        r.plan?.code || '',
        r.plan?.feo_name || '',
        r.code_check_message || '',
        ...(r.issues || []),
      ].join(' ').toLowerCase()
      return target.includes(q)
    })
  }
  return list
})

function statusMeta(status: ControlSheetRowStatus): { label: string; color: string } {
  switch (status) {
    case 'matched_ok':
      return { label: 'Совпало', color: 'success' }
    case 'matched_warn':
      return { label: 'Расхождение', color: 'warning' }
    case 'missing_in_plan':
      return { label: 'Нет в плане', color: 'error' }
    case 'missing_in_statement':
      return { label: 'Нет в выписке', color: 'info' }
  }
}

function rowBgClass(r: ControlSheetRow): string {
  if (r.status === 'missing_in_plan') return 'bg-red-lighten-5 cursor-pointer'
  if (r.status === 'matched_warn') return 'bg-orange-lighten-5'
  if (r.status === 'missing_in_statement') return 'bg-blue-lighten-5'
  return ''
}

function onRowClick(r: ControlSheetRow) {
  if (r.status === 'missing_in_plan' && r.statement?.bank_payment_id) {
    emit('match', r.statement.bank_payment_id)
  }
}
</script>

<style scoped>
.control-sheet-scroll {
  overflow-x: auto;
}
.control-sheet-table {
  min-width: 1080px;
}
.control-sheet-table th,
.control-sheet-table td {
  vertical-align: top;
  padding-top: 8px !important;
  padding-bottom: 8px !important;
}
.font-mono {
  font-family: monospace;
}
</style>
