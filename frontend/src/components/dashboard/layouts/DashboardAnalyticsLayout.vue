<template>
  <div class="gl-shell">
    <DashboardFocusBanner :focus="focus" :subsidies="subsidies" />

    <section class="an-grid">
      <!-- 1. Cumulative Monthly Execution -->
      <div class="gl-panel d-flex flex-column">
        <div class="gl-panel-head">
          <div>
            <div class="gl-panel-title">
              Нарастающий итог исполнения бюджета
              <span v-if="activeSub" class="gl-badge gl-badge-info ml-2">{{ activeSub.shortName }}</span>
            </div>
            <div class="gl-panel-sub">План ФЭО, заказы и кассовые оплаты по месяцам</div>
          </div>
          <div class="d-flex ga-3" style="font-size:11px">
            <span
              class="an-leg gl-dimmable"
              :class="{ 'gl-is-dimmed': focus.isDimmedStage('plan') }"
              @mouseenter="focus.hoveredStage.value = 'plan'"
              @mouseleave="focus.hoveredStage.value = null"
            ><i style="background:#94A3B8" />План</span>
            <span
              class="an-leg gl-dimmable"
              :class="{ 'gl-is-dimmed': focus.isDimmedStage('ordered') }"
              @mouseenter="focus.hoveredStage.value = 'ordered'"
              @mouseleave="focus.hoveredStage.value = null"
            ><i style="background:#2563EB" />Заказ</span>
            <span
              class="an-leg gl-dimmable"
              :class="{ 'gl-is-dimmed': focus.isDimmedStage('paid') }"
              @mouseenter="focus.hoveredStage.value = 'paid'"
              @mouseleave="focus.hoveredStage.value = null"
            ><i style="background:#059669" />Оплата</span>
          </div>
        </div>

        <svg viewBox="0 0 680 250" class="an-svg">
          <g v-for="t in cumTicks" :key="t.val">
            <line x1="48" :y1="t.y" x2="604" :y2="t.y" stroke="currentColor" stroke-opacity="0.10" :stroke-dasharray="t.val === 0 ? '' : '3 3'" />
            <text x="42" :y="t.y + 3" text-anchor="end" font-size="9.5" fill="rgba(var(--v-theme-on-surface),0.55)">{{ fmtShort(t.val) }}</text>
          </g>
          <polygon :points="cumPaidPoly" fill="#059669" fill-opacity="0.12" class="gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('paid') }" />
          <polyline :points="cumPts('plan')" fill="none" stroke="#94A3B8" stroke-width="1.8" stroke-dasharray="5 4" class="gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('plan') }" />
          <polyline :points="cumPts('ordered')" fill="none" stroke="#2563EB" stroke-width="2.3" class="gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('ordered') }" />
          <polyline :points="cumPts('paid')" fill="none" stroke="#059669" stroke-width="2.5" class="gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('paid') }" />

          <g v-if="lastCum">
            <text x="610" :y="cy(lastCum.ordered) + 3" fill="#2563EB" font-size="10" font-weight="700" class="gl-tnum">{{ fmtShort(lastCum.ordered) }}</text>
            <text x="610" :y="cy(lastCum.paid) + 4" fill="#059669" font-size="10" font-weight="700" class="gl-tnum">{{ fmtShort(lastCum.paid) }}</text>
          </g>

          <g
            v-for="(pt, idx) in cumSeries"
            :key="pt.month"
            class="gl-dimmable"
            style="cursor:pointer"
            :class="{ 'gl-is-dimmed': focus.isDimmedMonth(pt.month) }"
            @mouseenter="focus.hoveredMonth.value = pt.month"
            @mouseleave="focus.hoveredMonth.value = null"
          >
            <rect :x="cx(idx) - 18" y="14" width="36" height="212" fill="transparent" />
            <circle :cx="cx(idx)" :cy="cy(pt.ordered)" r="3" fill="#2563EB" />
            <circle :cx="cx(idx)" :cy="cy(pt.paid)" r="3.2" fill="#059669" />
            <text :x="cx(idx)" y="242" text-anchor="middle" font-size="10" fill="rgba(var(--v-theme-on-surface),0.60)">{{ pt.label }}</text>
          </g>
        </svg>
      </div>

      <!-- 2. Diverging Lollipop -->
      <div class="gl-panel d-flex flex-column">
        <div class="gl-panel-head">
          <div>
            <div class="gl-panel-title">Отклонения по субсидиям</div>
            <div class="gl-panel-sub">Вправо — профицит/экономия · влево — переплата/дефицит</div>
          </div>
          <div class="an-seg">
            <button type="button" :class="{ active: lolMetric === 'economy' }" @click="lolMetric = 'economy'">Экономия</button>
            <button type="button" :class="{ active: lolMetric === 'discrepancy' }" @click="lolMetric = 'discrepancy'">Δ ФЭО</button>
          </div>
        </div>

        <div class="an-lol-list">
          <div
            v-for="item in lollipopItems"
            :key="item.id"
            class="an-lol-row gl-dimmable"
            :class="{
              'gl-is-dimmed': focus.isDimmedSubsidy(item.id),
              'gl-row-focused': focus.isFocusedSubsidy(item.id),
            }"
            @mouseenter="focus.hoveredSubsidyId.value = item.id"
            @mouseleave="focus.hoveredSubsidyId.value = null"
            @click="focus.toggleSelectSubsidy(item.id)"
          >
            <span class="an-lol-name" :title="item.name">{{ item.shortName }}</span>
            <div class="an-lol-track">
              <div class="an-lol-zero" />
              <div
                class="an-lol-stem"
                :style="{
                  left: item.val >= 0 ? '40%' : (40 - item.pctNeg) + '%',
                  width: (item.val >= 0 ? item.pctPos : item.pctNeg) + '%',
                  background: item.color,
                }"
              />
              <div
                class="an-lol-dot"
                :style="{
                  left: (item.val >= 0 ? 40 + item.pctPos : 40 - item.pctNeg) + '%',
                  background: item.color,
                }"
              />
            </div>
            <span class="an-lol-val gl-tnum" :style="{ color: item.color }">
              {{ item.raw === null ? '—' : (item.raw > 0 ? '+' : '') + fmtExact(item.raw) }}
            </span>
          </div>
        </div>
      </div>

      <!-- 3. Heatmap Subsidies × Months -->
      <div class="gl-panel d-flex flex-column">
        <div class="gl-panel-head">
          <div>
            <div class="gl-panel-title">Тепловая карта оплат: Субсидии × Месяцы</div>
            <div class="gl-panel-sub">Наведение на ячейку подсвечивает субсидию и месяц на всех графиках</div>
          </div>
        </div>

        <div class="hm-scroll">
          <div class="hm-grid">
            <div />
            <div
              v-for="(mLbl, idx) in MONTH_LABELS_SHORT"
              :key="mLbl"
              class="hm-head gl-dimmable"
              :class="{ 'gl-is-dimmed': focus.isDimmedMonth(idx + 1) }"
              @mouseenter="focus.hoveredMonth.value = idx + 1"
              @mouseleave="focus.hoveredMonth.value = null"
            >
              {{ mLbl }}
            </div>

            <template v-for="s in subsidies" :key="s.id">
              <div
                class="hm-lbl gl-dimmable"
                :class="{ 'gl-is-dimmed': focus.isDimmedSubsidy(s.id) }"
                :title="s.name"
                @mouseenter="focus.hoveredSubsidyId.value = s.id"
                @mouseleave="focus.hoveredSubsidyId.value = null"
                @click="focus.toggleSelectSubsidy(s.id)"
              >
                {{ s.shortName }}
              </div>
              <div
                v-for="pt in s.monthly12"
                :key="`${s.id}-${pt.month}`"
                class="hm-cell gl-tnum gl-dimmable"
                :class="{ 'gl-is-dimmed': focus.isDimmedSubsidy(s.id) || focus.isDimmedMonth(pt.month) }"
                :style="{ background: hmBg(pt.paid), color: hmText(pt.paid) }"
                :title="`${s.name} · ${pt.label}: ${fmtExact(pt.paid)}`"
                @mouseenter="onCellEnter(s.id, pt.month)"
                @mouseleave="onCellLeave"
                @click="$emit('navigate', `/orders?subsidy_id=${s.id}`)"
              >
                {{ pt.paid > 0 ? fmtCell(pt.paid) : '·' }}
              </div>
            </template>
          </div>
        </div>
      </div>

      <!-- 4. Purchase Methods Table -->
      <div class="gl-panel d-flex flex-column">
        <div class="gl-panel-head">
          <div>
            <div class="gl-panel-title">Способы закупки: доли, объёмы и экономия</div>
            <div class="gl-panel-sub">Наведение на способ подсвечивает связанные субсидии · клик — переход</div>
          </div>
        </div>

        <div class="gl-tbl-scroll">
          <table class="gl-tbl">
            <thead>
              <tr>
                <th>Способ закупки</th>
                <th class="num">Зак.</th>
                <th class="num">Доля</th>
                <th class="num">План</th>
                <th class="num">Договор</th>
                <th class="num">Экономия (%)</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="m in methodTotals"
                :key="m.method"
                class="gl-dimmable"
                :class="{
                  'gl-is-dimmed': focus.isDimmedMethod(m.method),
                  'gl-row-focused': focus.isFocusedMethod(m.method),
                }"
                @mouseenter="focus.hoveredMethod.value = m.method"
                @mouseleave="focus.hoveredMethod.value = null"
                @click="$emit('navigate', `/orders?method=${m.method}`)"
              >
                <td class="font-weight-bold">{{ m.label }}</td>
                <td class="num gl-tnum">{{ m.purchases }}</td>
                <td class="num gl-tnum gl-muted">{{ methodShare(m) }}%</td>
                <td class="num gl-tnum">{{ m.plan == null ? '—' : fmtExact(m.plan) }}</td>
                <td class="num gl-tnum">{{ m.fact == null ? '—' : fmtExact(m.fact) }}</td>
                <td class="num gl-tnum">
                  <span v-if="m.economy == null" class="gl-muted">—</span>
                  <span v-else :class="m.economy >= 0 ? 'gl-good' : 'gl-alert'" class="font-weight-bold">
                    {{ m.economy > 0 ? '+' : '' }}{{ fmtExact(m.economy) }}
                    <span v-if="m.economyPct != null" class="gl-muted">({{ m.economyPct.toFixed(1) }}%)</span>
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { useTheme } from 'vuetify'
import type { DashboardCrossFocus } from '@/composables/dashboard/useDashboardCrossFocus'
import {
  MONTH_LABELS_SHORT,
  type SubsidyMetricItem,
  type MethodAggregateItem,
  type MonthlyAggregatePoint,
} from '@/composables/dashboard/useDashboardLayoutMetrics'
import { formatMoney } from '@/utils/formatMoney'
import { formatCurrencyShort } from '@/composables/dashboard/dashboardFormat'
import DashboardFocusBanner from './DashboardFocusBanner.vue'

const props = defineProps<{
  subsidies: SubsidyMetricItem[]
  methodTotals: MethodAggregateItem[]
  monthlySeries: MonthlyAggregatePoint[]
  focus: DashboardCrossFocus
}>()

defineEmits<{
  (e: 'navigate', route: string): void
}>()

const theme = useTheme()
const isDark = computed(() => theme.global.name.value === 'dark')
const fmtExact = (v: number | null | undefined) => formatMoney(v)
const fmtShort = formatCurrencyShort

const lolMetric = ref<'economy' | 'discrepancy'>('economy')

const activeSub = computed(() =>
  props.focus.activeSubsidyId.value != null
    ? props.subsidies.find(s => s.id === props.focus.activeSubsidyId.value) ?? null
    : null
)

const cumSeries = computed(() => {
  const s = activeSub.value
  if (!s) return props.monthlySeries
  let cp = 0, co = 0, cpaid = 0
  const planPerMonth = s.planSchedule / 12
  return s.monthly12.map((m) => {
    cp += planPerMonth
    co += m.ordered
    cpaid += m.paid
    return { month: m.month, label: m.label, cumPlan: cp, cumOrdered: co, cumPaid: cpaid }
  })
})

const maxCum = computed(() =>
  Math.max(...cumSeries.value.map(d => Math.max(d.cumPlan, d.cumOrdered, d.cumPaid)), 1) * 1.1
)
const cx = (idx: number) => 54 + (idx / Math.max(1, cumSeries.value.length - 1)) * 542
const cy = (v: number) => 220 - (Math.max(0, v) / maxCum.value) * 196
const cumTicks = computed(() => [0, maxCum.value * 0.5, maxCum.value].map(val => ({ val, y: cy(val) })))
const cumPts = (k: 'cumPlan' | 'cumOrdered' | 'cumPaid' | 'plan' | 'ordered' | 'paid') => {
  const key = k === 'plan' ? 'cumPlan' : k === 'ordered' ? 'cumOrdered' : k === 'paid' ? 'cumPaid' : k
  return cumSeries.value.map((d, i) => `${cx(i).toFixed(1)},${cy(d[key]).toFixed(1)}`).join(' ')
}
const cumPaidPoly = computed(() => {
  const pts = cumSeries.value
  if (!pts.length) return ''
  return pts.map((d, i) => `${cx(i).toFixed(1)},${cy(d.cumPaid).toFixed(1)}`).join(' ') +
    ` ${cx(pts.length - 1).toFixed(1)},${cy(0).toFixed(1)} ${cx(0).toFixed(1)},${cy(0).toFixed(1)}`
})
const lastCum = computed(() => {
  const last = cumSeries.value[cumSeries.value.length - 1]
  return last ? { ordered: last.cumOrdered, paid: last.cumPaid } : null
})

const lollipopItems = computed(() => {
  const rawList = props.subsidies.map(s => ({
    id: s.id,
    name: s.name,
    shortName: s.shortName,
    raw: lolMetric.value === 'economy' ? s.economy : s.discrepancy,
    val: lolMetric.value === 'economy' ? (s.economy ?? 0) : s.discrepancy,
  }))
  const maxAbs = Math.max(...rawList.map(i => Math.abs(i.val)), 1)
  return rawList
    .sort((a, b) => b.val - a.val)
    .map(i => ({
      ...i,
      pctPos: i.val > 0 ? Math.min(54, (i.val / maxAbs) * 54) : 0,
      pctNeg: i.val < 0 ? Math.min(36, (Math.abs(i.val) / maxAbs) * 36) : 0,
      color: i.val > 0.01 ? '#059669' : i.val < -0.01 ? '#C23B22' : '#94A3B8',
    }))
})

const maxCellPaid = computed(() =>
  Math.max(...props.subsidies.flatMap(s => s.monthly12.map(m => m.paid)), 1)
)
function hmBg(v: number): string {
  if (v <= 0) return isDark.value ? 'rgba(255,255,255,0.04)' : 'rgba(15,23,42,0.04)'
  const r = Math.min(1, v / (maxCellPaid.value * 0.78))
  const a = (0.14 + r * 0.78).toFixed(2)
  return isDark.value ? `rgba(52, 211, 153, ${a})` : `rgba(5, 150, 105, ${a})`
}
function hmText(v: number): string {
  if (v <= 0) return 'rgba(var(--v-theme-on-surface), 0.35)'
  const r = Math.min(1, v / (maxCellPaid.value * 0.78))
  if (r > 0.52) return isDark.value ? '#061510' : '#FFFFFF'
  return 'rgb(var(--v-theme-on-surface))'
}
function fmtCell(v: number): string {
  if (v >= 1_000_000) return (v / 1_000_000).toFixed(1) + 'М'
  if (v >= 1_000) return Math.round(v / 1_000) + 'к'
  return String(Math.round(v))
}

function onCellEnter(subId: number, month: number) {
  props.focus.hoveredSubsidyId.value = subId
  props.focus.hoveredMonth.value = month
}
function onCellLeave() {
  props.focus.hoveredSubsidyId.value = null
  props.focus.hoveredMonth.value = null
}

const totalMethPlan = computed(() =>
  props.methodTotals.reduce((a, m) => a + (m.plan ?? m.fact ?? 0), 0) || 1
)
function methodShare(m: MethodAggregateItem): string {
  return (((m.plan ?? m.fact ?? 0) / totalMethPlan.value) * 100).toFixed(1)
}
</script>

<style scoped>
@import './dashboardLayouts.css';

.an-grid { display: grid; grid-template-columns: 1.15fr 1fr; gap: 12px; }
.an-svg { width: 100%; height: 245px; display: block; }
.an-leg { display: inline-flex; align-items: center; gap: 5px; cursor: pointer; font-weight: 600; }
.an-leg i { width: 9px; height: 9px; border-radius: 2px; display: inline-block; }

.an-seg { display: inline-flex; border: 1px solid rgba(var(--v-theme-on-surface), 0.16); border-radius: 6px; padding: 2px; }
.an-seg button { border: none; background: transparent; color: rgba(var(--v-theme-on-surface), 0.65); padding: 3px 9px; font-size: 11px; font-weight: 600; border-radius: 4px; cursor: pointer; }
.an-seg button.active { background: rgb(var(--v-theme-primary)); color: #fff; }

.an-lol-list { display: flex; flex-direction: column; gap: 6px; max-height: 245px; overflow-y: auto; }
.an-lol-row { display: grid; grid-template-columns: 130px 1fr 115px; align-items: center; gap: 8px; padding: 4px 6px; border-radius: 5px; cursor: pointer; }
.an-lol-name { font-size: 11.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.an-lol-track { position: relative; height: 14px; }
.an-lol-zero { position: absolute; left: 40%; top: 0; bottom: 0; width: 1.5px; background: rgba(var(--v-theme-on-surface), 0.45); }
.an-lol-stem { position: absolute; top: 5px; height: 4px; border-radius: 2px; }
.an-lol-dot { position: absolute; top: 2px; width: 10px; height: 10px; margin-left: -5px; border-radius: 50%; border: 1.5px solid rgb(var(--v-theme-surface)); }
.an-lol-val { font-size: 11px; font-weight: 700; text-align: right; white-space: nowrap; }

.hm-scroll { overflow-x: auto; }
.hm-grid { display: grid; grid-template-columns: 130px repeat(12, minmax(36px, 1fr)); gap: 3px; align-items: center; }
.hm-head { font-size: 10px; font-weight: 600; text-align: center; color: rgba(var(--v-theme-on-surface), 0.60); cursor: pointer; padding-bottom: 2px; }
.hm-lbl { font-size: 11px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: pointer; padding-right: 4px; }
.hm-cell { height: 32px; border-radius: 4px; display: flex; align-items: center; justify-content: center; font-size: 10px; font-weight: 600; cursor: pointer; }

@media (max-width: 1120px) {
  .an-grid { grid-template-columns: 1fr; }
}
</style>
