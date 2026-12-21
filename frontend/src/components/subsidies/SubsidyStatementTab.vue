<template>
  <div>
    <!-- Панель управления над таблицей + цветовая легенда -->
    <div class="d-flex flex-wrap align-center gap-2 mb-2">
      <v-text-field
        v-model="search"
        placeholder="Поиск по № / контрагенту / ИНН / назначению…"
        prepend-inner-icon="mdi-magnify"
        density="compact"
        variant="outlined"
        hide-details
        clearable
        style="max-width: 360px"
      />
      <v-btn
        v-if="activeFilterCount > 0"
        variant="tonal"
        color="warning"
        density="compact"
        prepend-icon="mdi-filter-off"
        @click="clearAllFilters"
      >
        Сбросить фильтры ({{ activeFilterCount }})
      </v-btn>
      <v-spacer />
      <div class="d-flex align-center gap-3 text-caption text-medium-emphasis">
        <span>Показано: <b>{{ filteredRows.length }}</b> / {{ rows.length }}</span>
        <v-divider vertical class="my-1" />
        <span>Итог: <b class="text-body-2 text-high-emphasis">{{ formatCurrency(filteredTotal) }}</b></span>
      </div>
    </div>

    <!-- Интерактивная легенда цветов (клик фильтрует строки) -->
    <div class="d-flex flex-wrap align-center gap-2 mb-3 text-caption">
      <span class="text-medium-emphasis mr-1">Подсветка строк (кликните на платёж, чтобы сматчить с 1 или несколькими закупками):</span>
      <v-chip
        size="small"
        :variant="colorFilter === 'all' ? 'flat' : 'outlined'"
        color="primary"
        class="cursor-pointer"
        @click="colorFilter = 'all'"
      >
        Все ({{ rows.length }})
      </v-chip>
      <v-chip
        size="small"
        :variant="colorFilter === 'goods' ? 'flat' : 'tonal'"
        class="cursor-pointer legend-chip-goods"
        @click="colorFilter = colorFilter === 'goods' ? 'all' : 'goods'"
      >
        <span class="legend-dot legend-dot-goods mr-1" />
        Зелёный — Товары ({{ goodsMatchedCount }})
      </v-chip>
      <v-chip
        size="small"
        :variant="colorFilter === 'services' ? 'flat' : 'tonal'"
        class="cursor-pointer legend-chip-services"
        @click="colorFilter = colorFilter === 'services' ? 'all' : 'services'"
      >
        <span class="legend-dot legend-dot-services mr-1" />
        Песочный — Услуги ({{ servicesMatchedCount }})
      </v-chip>
      <v-chip
        size="small"
        :variant="colorFilter === 'unmatched' ? 'flat' : 'outlined'"
        color="error"
        class="cursor-pointer"
        @click="colorFilter = colorFilter === 'unmatched' ? 'all' : 'unmatched'"
      >
        Без закупки ({{ unmatchedProcurementCount }})
      </v-chip>
      <v-chip
        size="small"
        :variant="colorFilter === 'code_error' ? 'flat' : 'outlined'"
        color="deep-orange"
        class="cursor-pointer"
        @click="colorFilter = colorFilter === 'code_error' ? 'all' : 'code_error'"
      >
        Ошибки кода / 200↔300 ({{ codeErrorCount }})
      </v-chip>
    </div>

    <div v-if="loading" class="d-flex justify-center py-8">
      <v-progress-circular indeterminate color="primary" />
    </div>
    <v-alert v-else-if="loadError" type="error" variant="tonal" density="compact">{{ loadError }}</v-alert>
    <template v-else>
      <div class="statement-table-scroll">
        <v-table density="compact" class="statement-table">
          <thead>
            <tr>
              <th v-for="col in tableColumns" :key="col.key" :style="{ minWidth: col.width }" :class="col.align === 'end' ? 'text-right' : ''">
                <ColumnHeaderMenu
                  :col-key="col.key"
                  :title="col.title"
                  :col-type="col.type"
                  :align="col.align"
                  :hide-action="false"
                  :items="col.type === 'enum' ? uniqValues(rows, col.key) : undefined"
                  :model-value="colFilters[col.key] ?? null"
                  :sort-by="getSortBy(col.key)"
                  @update:model-value="v => setFilter(col.key, v)"
                  @sort="dir => applySort(col.key, dir)"
                />
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="r in filteredRows"
              :key="r.id"
              :id="`statement-row-${r.payment_number}`"
              :class="statementRowClass(r)"
              class="statement-clickable-row"
              title="Нажмите, чтобы сопоставить платёж с одной или несколькими закупками"
              @click="emit('match', r.id)"
            >
              <td class="text-no-wrap font-weight-medium">{{ r.payment_number || '—' }}</td>
              <td class="text-no-wrap">{{ fmtControlDate(r.payment_date) }}</td>
              <td class="text-caption">{{ statementStatusLabel(r.status) }}</td>
              <td style="max-width:200px" class="text-truncate" :title="r.payee_name || ''">{{ r.payee_name || '—' }}</td>
              <td class="text-no-wrap font-mono">{{ r.payee_inn || '—' }}</td>
              <td style="max-width:220px" class="text-truncate" :title="getStatementRowValue(r, 'basis_doc_display') || ''">{{ getStatementRowValue(r, 'basis_doc_display') || '—' }}</td>
              <td class="text-right text-no-wrap font-weight-medium">{{ formatCurrency(r.amount) }}</td>
              <td style="max-width:280px" @click.stop>
                <PaymentPurposeCell :text="r.purpose_text" />
              </td>
              <td class="text-caption" style="max-width:180px">{{ r.expense_name || r.expense_code || '—' }}</td>
              <td class="text-caption font-weight-medium">
                <div class="font-mono">{{ getStatementRowValue(r, 'expense_code_short') || '—' }}</div>
                <v-chip
                  v-if="rowExpectedKind(r)"
                  size="x-small"
                  :color="rowExpectedKind(r) === 'goods' ? 'success' : 'amber-darken-3'"
                  variant="tonal"
                  class="mt-1"
                >
                  {{ rowExpectedKind(r) === 'goods' ? 'Товар' : 'Услуга' }}
                </v-chip>
              </td>
              <td style="min-width:210px" @click.stop>
                <template v-if="r.attached && r.attached.length">
                  <div class="d-flex align-center gap-1 flex-wrap mb-1">
                    <span
                      class="matched-kind-badge"
                      :class="resolveStatementRowKind(r) === 'goods' ? 'badge-goods' : 'badge-services'"
                    >
                      {{ resolveStatementRowKind(r) === 'goods' ? 'Товар' : 'Услуга' }}
                    </span>
                    <v-icon
                      size="16"
                      :color="codeCheckMeta(r.code_check_status || 'ok').color"
                      :title="r.code_check_message || codeCheckMeta(r.code_check_status || 'ok').label"
                    >
                      {{ codeCheckMeta(r.code_check_status || 'ok').icon }}
                    </v-icon>
                    <span
                      v-if="r.code_check_status === 'kind_mismatch' || r.code_check_status === 'code_mismatch'"
                      class="text-caption font-weight-medium"
                      :class="r.code_check_status === 'kind_mismatch' ? 'text-error' : 'text-warning'"
                      :title="r.code_check_message || ''"
                    >
                      {{ r.code_check_status === 'kind_mismatch' ? '200/300!' : 'Код!' }}
                    </span>
                    <v-btn
                      size="x-small"
                      variant="text"
                      color="primary"
                      density="compact"
                      prepend-icon="mdi-link-edit"
                      @click.stop="emit('match', r.id)"
                    >
                      Изменить
                    </v-btn>
                  </div>
                  <div v-for="a in r.attached" :key="a.purchase_id" class="d-flex align-center gap-1 flex-wrap">
                    <a :href="`/orders/${a.purchase_id}/edit`" target="_blank" @click.stop>
                      <v-chip size="x-small" color="success" variant="tonal">{{ a.registry_number || '#' + a.purchase_id }}</v-chip>
                    </a>
                    <span v-if="a.sheet_ref" class="text-caption text-medium-emphasis">{{ a.sheet_ref }}</span>
                  </div>
                </template>
                <div v-else class="d-flex align-center gap-1">
                  <v-btn
                    size="x-small"
                    variant="tonal"
                    :color="r.is_procurement ? 'primary' : 'grey'"
                    prepend-icon="mdi-link-plus"
                    @click.stop="emit('match', r.id)"
                  >
                    Сматчить
                  </v-btn>
                </div>
              </td>
              <td class="text-caption text-medium-emphasis text-truncate" style="max-width:160px" :title="r.import_file_name || ''">{{ r.import_file_name || '—' }}</td>
            </tr>
          </tbody>
        </v-table>
      </div>
      <div v-if="!filteredRows.length" class="text-caption text-medium-emphasis text-center py-6">
        Нет строк выписки по заданным фильтрам
      </div>
      <div v-else class="text-body-2 mt-2">
        <b>Итог по отфильтрованному:</b> {{ formatCurrency(filteredTotal) }} ({{ filteredRows.length }})
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
// Вкладка «Выписка» окна сверки — таблица строк банковской выписки текущей
// субсидии с натуральной сортировкой по № платежа, проверкой 200/300 и фильтрами.
import { computed, ref, watch, nextTick } from 'vue'
import { useSubsidyStatement, type StatementRow } from '@/composables/subsidies/useSubsidyStatement'
import { formatCurrency } from '@/composables/subsidies/format'
import PaymentPurposeCell from '@/components/subsidies/PaymentPurposeCell.vue'
import ColumnHeaderMenu from '@/components/ColumnHeaderMenu.vue'
import type { FilterValue } from '@/composables/useColumnConfig'
import {
  codeCheckMeta,
  comparePaymentNumbers,
  expectedKindFromCode,
  fmtControlDate,
  getStatementRowValue,
  matchesStatementColumnFilters,
  resolveStatementRowKind,
  statementStatusLabel,
} from '@/utils/paymentNumberSort'

const props = defineProps<{
  subsidyId: number | null | undefined
  highlightNumber?: string | null
}>()

const emit = defineEmits<{
  (e: 'match', bankPaymentId: number): void
}>()

const tableColumns = [
  { key: 'payment_number', title: '№', type: 'enum' as const, width: '90px' },
  { key: 'payment_date', title: 'Дата', type: 'date' as const, width: '120px' },
  { key: 'status', title: 'Статус', type: 'enum' as const, width: '120px' },
  { key: 'payee_name', title: 'Получатель', type: 'enum' as const, width: '180px' },
  { key: 'payee_inn', title: 'ИНН', type: 'enum' as const, width: '120px' },
  { key: 'basis_doc_display', title: 'Документ-основание', type: 'enum' as const, width: '180px' },
  { key: 'amount', title: 'Сумма', type: 'number' as const, width: '130px', align: 'end' as const },
  { key: 'purpose_text', title: 'Назначение', type: 'enum' as const, width: '240px' },
  { key: 'expense_name', title: 'Статья', type: 'enum' as const, width: '160px' },
  { key: 'expense_code_short', title: 'Код расходов', type: 'enum' as const, width: '130px' },
  { key: 'attached', title: 'Закупка', type: 'enum' as const, width: '160px' },
  { key: 'import_file_name', title: 'Файл выгрузки', type: 'enum' as const, width: '160px' },
]

const statement = useSubsidyStatement()
const rows = computed(() => statement.rows.value)
const loading = statement.loading
const loadError = statement.loadError

const search = ref('')
const colorFilter = ref<'all' | 'goods' | 'services' | 'unmatched' | 'code_error'>('all')
const colFilters = ref<Record<string, FilterValue>>({})
const localSort = ref<{ key: string; order: 'asc' | 'desc' } | null>({
  key: 'payment_number',
  order: 'asc',
})

function rowExpectedKind(r: StatementRow): 'goods' | 'services' | null {
  if (r.expected_kind === 'goods' || r.expected_kind === 'services') return r.expected_kind
  return expectedKindFromCode(r.expense_code_short || r.expense_code)
}

function isCodeError(r: StatementRow): boolean {
  return r.code_check_status === 'code_mismatch' || r.code_check_status === 'kind_mismatch'
}

function statementRowClass(r: StatementRow): string {
  const kind = resolveStatementRowKind(r)
  if (kind === 'goods') return 'row-matched-goods'
  if (kind === 'services') return 'row-matched-services'
  return ''
}

const goodsMatchedCount = computed(() => rows.value.filter(r => resolveStatementRowKind(r) === 'goods').length)
const servicesMatchedCount = computed(() => rows.value.filter(r => resolveStatementRowKind(r) === 'services').length)
const unmatchedProcurementCount = computed(() => rows.value.filter(r => (!r.attached || !r.attached.length) && r.is_procurement).length)
const codeErrorCount = computed(() => rows.value.filter(isCodeError).length)

defineExpose({
  reload: () => statement.load(props.subsidyId),
})

function setFilter(key: string, val: FilterValue | null) {
  if (!val) {
    const copy = { ...colFilters.value }
    delete copy[key]
    colFilters.value = copy
  } else {
    colFilters.value = { ...colFilters.value, [key]: val }
  }
}

function clearAllFilters() {
  colFilters.value = {}
  search.value = ''
  colorFilter.value = 'all'
  localSort.value = { key: 'payment_number', order: 'asc' }
}

const activeFilterCount = computed(() => {
  let count = Object.keys(colFilters.value).length
  if (search.value?.trim()) count++
  if (colorFilter.value !== 'all') count++
  return count
})

function getSortBy(k: string): 'asc' | 'desc' | null {
  return localSort.value?.key === k ? localSort.value.order : null
}

function applySort(k: string, dir: 'asc' | 'desc' | null) {
  localSort.value = dir ? { key: k, order: dir } : null
}

function uniqValues(items: StatementRow[], key: string): (string | number | null)[] {
  const set = new Set<any>()
  items.forEach(r => {
    const v = getStatementRowValue(r, key)
    if (v !== null && v !== undefined && v !== '') set.add(v)
  })
  const arr = [...set]
  if (key === 'payment_number') {
    return arr.sort((a, b) => comparePaymentNumbers(String(a ?? ''), String(b ?? '')))
  }
  return arr.sort((a, b) => String(a ?? '').localeCompare(String(b ?? ''), 'ru', { numeric: true }))
}

const filteredRows = computed(() => {
  let list = rows.value.filter(r => matchesStatementColumnFilters(r, colFilters.value))
  if (colorFilter.value === 'goods') {
    list = list.filter(r => resolveStatementRowKind(r) === 'goods')
  } else if (colorFilter.value === 'services') {
    list = list.filter(r => resolveStatementRowKind(r) === 'services')
  } else if (colorFilter.value === 'unmatched') {
    list = list.filter(r => (!r.attached || !r.attached.length) && r.is_procurement)
  } else if (colorFilter.value === 'code_error') {
    list = list.filter(isCodeError)
  }
  const q = search.value?.trim().toLowerCase()
  if (q) {
    const tokens = q.split(/[,;\s|]+/).map(t => t.trim()).filter(Boolean)
    list = list.filter(r => {
      const matchTarget = [
        r.payment_number || '',
        r.payee_name || '',
        r.payee_inn || '',
        r.expense_code || '',
        getStatementRowValue(r, 'expense_code_short') || '',
        r.purpose_text || '',
        r.import_file_name || '',
      ].join(' ').toLowerCase()
      return tokens.some(t => matchTarget.includes(t))
    })
  }
  const sortSpec = localSort.value ?? { key: 'payment_number', order: 'asc' as const }
  return [...list].sort((a, b) => {
    if (sortSpec.key === 'payment_number') {
      const cmp = comparePaymentNumbers(a.payment_number, b.payment_number)
      return sortSpec.order === 'asc' ? cmp : -cmp
    }
    const av = getStatementRowValue(a, sortSpec.key)
    const bv = getStatementRowValue(b, sortSpec.key)
    if (typeof av === 'number' && typeof bv === 'number') {
      return sortSpec.order === 'asc' ? av - bv : bv - av
    }
    const cmp = String(av ?? '').localeCompare(String(bv ?? ''), 'ru', { numeric: true })
    return sortSpec.order === 'asc' ? cmp : -cmp
  })
})

const filteredTotal = computed(() => filteredRows.value.reduce((s, r) => s + (Number(r.amount) || 0), 0))

watch(() => props.subsidyId, (id) => statement.load(id), { immediate: true })

watch(() => props.highlightNumber, async (num) => {
  if (!num) return
  colFilters.value = {}
  search.value = num
  await nextTick()
  const el = document.getElementById(`statement-row-${num}`)
  el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
})
</script>

<style scoped>
.statement-table-scroll { overflow-x: auto; }
.statement-table { min-width: 960px; }
.statement-table th,
.statement-table td { vertical-align: middle; }
.font-mono { font-family: monospace; }
.statement-clickable-row { cursor: pointer; transition: filter 0.12s ease; }
.statement-clickable-row:hover { filter: brightness(0.96); }
.row-matched-goods, .row-matched-goods > td { background-color: #dcfce7 !important; }
.row-matched-goods > td:first-child { border-left: 4px solid #16a34a !important; }
.row-matched-services, .row-matched-services > td { background-color: #f9ecc9 !important; }
.row-matched-services > td:first-child { border-left: 4px solid #d97706 !important; }
.matched-kind-badge { display: inline-block; font-size: 11px; font-weight: 700; padding: 1px 6px; border-radius: 4px; }
.badge-goods { background-color: #16a34a; color: #fff; }
.badge-services { background-color: #b45309; color: #fff; }
.legend-dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; }
.legend-dot-goods { background-color: #16a34a; }
.legend-dot-services { background-color: #d97706; }
.legend-chip-goods { background-color: #dcfce7 !important; color: #14532d !important; border: 1px solid #86efac !important; }
.legend-chip-services { background-color: #f9ecc9 !important; color: #78350f !important; border: 1px solid #fcd34d !important; }
</style>
