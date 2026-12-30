<template>
  <div class="gl-shell">
    <DashboardFocusBanner :focus="focus" :subsidies="subsidies" />

    <!-- KPI strip on 1px hairlines -->
    <section class="gl-kpi-strip" aria-label="Ключевые показатели">
      <div
        v-for="cell in kpiCells"
        :key="cell.stage"
        class="gl-kpi-cell gl-dimmable"
        :class="{
          'gl-is-dimmed': focus.isDimmedStage(cell.stage),
          'gl-is-focused': focus.isFocusedStage(cell.stage),
        }"
        @mouseenter="focus.hoveredStage.value = cell.stage"
        @mouseleave="focus.hoveredStage.value = null"
        @click="$emit('navigate', cell.route)"
      >
        <div class="gl-kpi-lbl">{{ cell.label }}</div>
        <div class="gl-kpi-val gl-tnum" :class="cell.cls">{{ cell.value }}</div>
        <div class="gl-kpi-meta gl-tnum">{{ cell.meta }}</div>
      </div>
    </section>

    <!-- Main Pulse table panel -->
    <section class="gl-panel">
      <div class="gl-toolbar">
        <div>
          <div class="gl-panel-title">Пульт субсидий и контроль исполнения</div>
          <div class="gl-panel-sub">
            Наведите на строку или показатель KPI для перекрёстной подсветки · клик по строке закрепляет фокус
          </div>
        </div>
        <div class="d-flex align-center ga-2 flex-wrap">
          <div class="gl-chips">
            <button
              v-for="f in filterDefs"
              :key="f.key"
              type="button"
              class="gl-chip"
              :class="{ active: riskFilter === f.key }"
              @click="riskFilter = f.key"
            >
              {{ f.label }}
            </button>
          </div>
          <input
            v-model="search"
            type="search"
            class="gl-search"
            placeholder="Поиск субсидии..."
            aria-label="Поиск субсидии"
          />
        </div>
      </div>

      <div class="gl-tbl-scroll">
        <table class="gl-tbl">
          <thead>
            <tr>
              <th class="sortable" @click="toggleSort('name')">Субсидия {{ sortArrow('name') }}</th>
              <th class="num sortable" @click="toggleSort('budget')">Бюджет {{ sortArrow('budget') }}</th>
              <th class="num sortable" @click="toggleSort('ordered')">Заказано {{ sortArrow('ordered') }}</th>
              <th class="num sortable" @click="toggleSort('paid')">Оплачено {{ sortArrow('paid') }}</th>
              <th class="num sortable" @click="toggleSort('deliveredUnpaid')">Пост., не опл. {{ sortArrow('deliveredUnpaid') }}</th>
              <th class="num sortable" @click="toggleSort('remaining')">Остаток {{ sortArrow('remaining') }}</th>
              <th class="num sortable" @click="toggleSort('redistributable')">Перераспр. {{ sortArrow('redistributable') }}</th>
              <th class="num sortable" @click="toggleSort('economy')">Экономия {{ sortArrow('economy') }}</th>
              <th>Контроль</th>
              <th class="num sortable" style="min-width:155px" @click="toggleSort('usagePct')">Освоение {{ sortArrow('usagePct') }}</th>
              <th class="num">Переход</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!sortedRows.length">
              <td colspan="11" class="text-center py-6 gl-muted">Нет субсидий по заданному фильтру</td>
            </tr>
            <tr
              v-for="s in sortedRows"
              :key="s.id"
              class="gl-dimmable"
              :class="{
                'gl-is-dimmed': focus.isDimmedSubsidy(s.id),
                'gl-row-focused': focus.isFocusedSubsidy(s.id),
              }"
              @mouseenter="focus.hoveredSubsidyId.value = s.id"
              @mouseleave="focus.hoveredSubsidyId.value = null"
              @click="focus.toggleSelectSubsidy(s.id)"
            >
              <td>
                <div class="font-weight-bold">{{ s.name }}</div>
                <div class="gl-muted gl-tnum" style="font-size:11px">
                  {{ s.purchasesCount }} зак.
                  <template v-if="s.goodsSharePct !== null"> · товары {{ s.goodsSharePct }}%</template>
                </div>
              </td>
              <td class="num gl-tnum">{{ fmtExact(s.budget) }}</td>
              <td class="num gl-tnum">{{ fmtExact(s.ordered) }}</td>
              <td class="num gl-tnum gl-good font-weight-medium">{{ fmtExact(s.paid) }}</td>
              <td class="num gl-tnum" :class="s.deliveredUnpaid > 0 ? 'gl-alert font-weight-medium' : 'gl-muted'">
                {{ fmtExact(s.deliveredUnpaid) }}
              </td>
              <td class="num gl-tnum" :class="s.remaining < 0 ? 'gl-alert' : ''">{{ fmtExact(s.remaining) }}</td>
              <td class="num gl-tnum">{{ fmtExact(s.redistributable) }}</td>
              <td class="num gl-tnum">
                <span v-if="s.economy === null" class="gl-muted">—</span>
                <span v-else :class="s.economy >= 0 ? 'gl-good' : 'gl-alert'" class="font-weight-medium">
                  {{ s.economy > 0 ? '+' : '' }}{{ fmtExact(s.economy) }}
                </span>
              </td>
              <td>
                <div class="d-flex align-center ga-1 flex-wrap">
                  <span
                    class="gl-badge"
                    :class="s.riskLevel === 'danger' ? 'gl-badge-bad' : s.riskLevel === 'warning' ? 'gl-badge-warn' : 'gl-badge-good'"
                  >
                    {{ s.statusTag }}
                  </span>
                  <span v-if="Math.abs(s.discrepancy) > 0.01" class="gl-badge gl-badge-warn gl-tnum">
                    Δ {{ fmtShort(s.discrepancy) }}
                  </span>
                </div>
              </td>
              <td class="num gl-tnum">
                <div class="d-flex align-center justify-end ga-2">
                  <div class="pulse-bar-track" :title="`Заказано ${s.orderedPct}% · Оплачено ${s.usagePct}%`">
                    <div
                      class="pulse-bar-ordered gl-dimmable"
                      :class="{ 'gl-is-dimmed': focus.isDimmedStage('ordered') }"
                      :style="{ width: Math.min(100, s.orderedPct) + '%' }"
                    />
                    <div
                      class="pulse-bar-paid gl-dimmable"
                      :class="{ 'gl-is-dimmed': focus.isDimmedStage('paid') }"
                      :style="{
                        width: Math.min(100, s.usagePct) + '%',
                        backgroundColor: s.riskLevel === 'danger' ? '#C23B22' : s.riskLevel === 'warning' ? '#D97706' : '#059669',
                      }"
                    />
                  </div>
                  <strong style="min-width:42px;text-align:right">{{ s.usagePct.toFixed(1) }}%</strong>
                </div>
              </td>
              <td class="num" @click.stop>
                <div class="d-inline-flex ga-1">
                  <v-btn
                    size="x-small"
                    variant="text"
                    icon="mdi-clipboard-list-outline"
                    title="Открыть закупки субсидии"
                    @click="$emit('navigate', `/orders?subsidy_id=${s.id}`)"
                  />
                  <v-btn
                    size="x-small"
                    variant="text"
                    icon="mdi-cash-multiple"
                    title="Открыть субсидию в ФЭО"
                    @click="$emit('navigate', `/subsidies?sid=${s.id}`)"
                  />
                </div>
              </td>
            </tr>
            <tr v-if="sortedRows.length" class="gl-total-row">
              <td>ИТОГО ({{ sortedRows.length }})</td>
              <td class="num gl-tnum">{{ fmtExact(scopedSum(r => r.budget)) }}</td>
              <td class="num gl-tnum">{{ fmtExact(scopedSum(r => r.ordered)) }}</td>
              <td class="num gl-tnum gl-good">{{ fmtExact(scopedSum(r => r.paid)) }}</td>
              <td class="num gl-tnum gl-alert">{{ fmtExact(scopedSum(r => r.deliveredUnpaid)) }}</td>
              <td class="num gl-tnum">{{ fmtExact(scopedSum(r => r.remaining)) }}</td>
              <td class="num gl-tnum">{{ fmtExact(scopedSum(r => r.redistributable)) }}</td>
              <td class="num gl-tnum gl-good">{{ scopedEconomy }}</td>
              <td></td>
              <td class="num gl-tnum">{{ scopedUsagePct }}%</td>
              <td></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import type { DashboardCrossFocus, FocusStage } from '@/composables/dashboard/useDashboardCrossFocus'
import type { SubsidyMetricItem } from '@/composables/dashboard/useDashboardLayoutMetrics'
import { formatMoney } from '@/utils/formatMoney'
import { formatCurrencyShort } from '@/composables/dashboard/dashboardFormat'
import DashboardFocusBanner from './DashboardFocusBanner.vue'

const props = defineProps<{
  subsidies: SubsidyMetricItem[]
  totals: {
    budget: number
    planSchedule: number
    ordered: number
    paid: number
    deliveredUnpaid: number
    redistributable: number
    economy: number | null
    purchasesCount: number
    usagePct: number
  }
  focus: DashboardCrossFocus
}>()

defineEmits<{
  (e: 'navigate', route: string): void
}>()

const fmtExact = (v: number | null | undefined) => formatMoney(v)
const fmtShort = formatCurrencyShort

const riskFilter = ref<'all' | 'risk' | 'economy' | 'overrun'>('all')
const search = ref('')
const sortKey = ref<keyof SubsidyMetricItem>('budget')
const sortDir = ref<'asc' | 'desc'>('desc')

const filterDefs = computed(() => [
  { key: 'all' as const, label: `Все (${props.subsidies.length})` },
  { key: 'risk' as const, label: 'Зона внимания' },
  { key: 'economy' as const, label: 'Есть экономия' },
  { key: 'overrun' as const, label: 'Отклонение / Переплата' },
])

const activeSub = computed(() =>
  props.focus.activeSubsidyId.value != null
    ? props.subsidies.find(s => s.id === props.focus.activeSubsidyId.value) ?? null
    : null
)

const kpiCells = computed(() => {
  const s = activeSub.value
  const budget = s ? s.budget : props.totals.budget
  const plan = s ? s.planSchedule : props.totals.planSchedule
  const ordered = s ? s.ordered : props.totals.ordered
  const paid = s ? s.paid : props.totals.paid
  const unpaid = s ? s.deliveredUnpaid : props.totals.deliveredUnpaid
  const econ = s ? s.economy : props.totals.economy
  const redist = s ? s.redistributable : props.totals.redistributable
  const count = s ? s.purchasesCount : props.totals.purchasesCount
  const p = (a: number, b: number) => (b > 0 ? ((a / b) * 100).toFixed(1).replace('.', ',') + '%' : '0%')

  return [
    {
      stage: 'budget' as FocusStage,
      label: s ? `Бюджет · ${s.shortName}` : 'Бюджет ФЭО',
      value: fmtExact(budget),
      meta: s ? `${s.year} · ${count} зак.` : `${props.subsidies.length} субс.`,
      cls: '',
      route: s ? `/subsidies?sid=${s.id}` : '/subsidies',
    },
    {
      stage: 'plan' as FocusStage,
      label: 'План-График',
      value: fmtExact(plan),
      meta: `${p(plan, budget)} бюджета`,
      cls: '',
      route: s ? `/orders?subsidy_id=${s.id}&status=plan_schedule` : '/orders?status=plan_schedule',
    },
    {
      stage: 'ordered' as FocusStage,
      label: 'Заказано',
      value: fmtExact(ordered),
      meta: `${p(ordered, budget)} · ${count} зак.`,
      cls: 'gl-acc',
      route: s ? `/orders?subsidy_id=${s.id}&status=contracted` : '/orders?status=contracted',
    },
    {
      stage: 'paid' as FocusStage,
      label: 'Оплачено',
      value: fmtExact(paid),
      meta: `${p(paid, budget)} освоения`,
      cls: 'gl-good',
      route: s ? `/orders?subsidy_id=${s.id}&status=paid` : '/orders?status=paid',
    },
    {
      stage: 'unpaid' as FocusStage,
      label: 'Поставлено, не опл.',
      value: fmtExact(unpaid),
      meta: unpaid > 0 ? 'Требует оплаты' : 'Долгов нет',
      cls: unpaid > 0 ? 'gl-alert' : 'gl-muted',
      route: s ? `/orders?subsidy_id=${s.id}&status=delivered` : '/orders?status=delivered',
    },
    {
      stage: 'economy' as FocusStage,
      label: 'Экономия / Перераспр.',
      value: econ == null ? '—' : `${econ > 0 ? '+' : ''}${fmtExact(econ)}`,
      meta: `Перераспр.: ${fmtExact(redist)}`,
      cls: econ == null ? 'gl-muted' : econ >= 0 ? 'gl-good' : 'gl-alert',
      route: s ? `/subsidies?sid=${s.id}` : '/subsidies',
    },
  ]
})

const sortedRows = computed(() => {
  const q = search.value.trim().toLowerCase()
  const filtered = props.subsidies.filter((r) => {
    if (q && !r.name.toLowerCase().includes(q)) return false
    if (riskFilter.value === 'risk' && r.riskLevel === 'normal') return false
    if (riskFilter.value === 'economy' && !(r.economy != null && r.economy > 0)) return false
    if (riskFilter.value === 'overrun' && r.riskLevel !== 'danger' && Math.abs(r.discrepancy) <= 0.01) return false
    return true
  })
  return filtered.slice().sort((a, b) => {
    const va = a[sortKey.value] ?? -Infinity
    const vb = b[sortKey.value] ?? -Infinity
    if (typeof va === 'string' && typeof vb === 'string') {
      return sortDir.value === 'asc' ? va.localeCompare(vb, 'ru') : vb.localeCompare(va, 'ru')
    }
    return sortDir.value === 'asc' ? Number(va) - Number(vb) : Number(vb) - Number(va)
  })
})

function toggleSort(key: keyof SubsidyMetricItem) {
  if (sortKey.value === key) sortDir.value = sortDir.value === 'asc' ? 'desc' : 'asc'
  else { sortKey.value = key; sortDir.value = 'desc' }
}
const sortArrow = (key: keyof SubsidyMetricItem) => (sortKey.value === key ? (sortDir.value === 'asc' ? '↑' : '↓') : '')

const scopedSum = (fn: (r: SubsidyMetricItem) => number) => sortedRows.value.reduce((a, r) => a + fn(r), 0)
const scopedEconomy = computed(() => {
  if (!sortedRows.value.some(r => r.economy != null)) return '—'
  const v = scopedSum(r => r.economy ?? 0)
  return `${v > 0 ? '+' : ''}${fmtExact(v)}`
})
const scopedUsagePct = computed(() => {
  const b = scopedSum(r => r.budget)
  return b > 0 ? ((scopedSum(r => r.paid) / b) * 100).toFixed(1) : '0.0'
})
</script>

<style scoped>
@import './dashboardLayouts.css';

.pulse-bar-track {
  position: relative;
  width: 96px;
  height: 7px;
  border-radius: 99px;
  background: rgba(var(--v-theme-on-surface), 0.10);
  overflow: hidden;
  flex-shrink: 0;
}
.pulse-bar-ordered {
  position: absolute;
  left: 0; top: 0; bottom: 0;
  background: rgba(var(--v-theme-primary), 0.32);
}
.pulse-bar-paid {
  position: absolute;
  left: 0; top: 0; bottom: 0;
  border-radius: 99px;
}
</style>
