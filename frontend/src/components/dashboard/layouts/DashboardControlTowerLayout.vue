<template>
  <div class="gl-shell">
    <DashboardFocusBanner :focus="focus" :subsidies="subsidies" />

    <!-- 1-row 7-cell KPI ribbon -->
    <section class="ct-ribbon" aria-label="Лента показателей">
      <div
        v-for="cell in ribbonCells"
        :key="cell.stage"
        class="ct-rib-cell gl-dimmable"
        :class="{
          'gl-is-dimmed': focus.isDimmedStage(cell.stage),
          'gl-is-focused': focus.isFocusedStage(cell.stage),
        }"
        @mouseenter="focus.hoveredStage.value = cell.stage"
        @mouseleave="focus.hoveredStage.value = null"
        @click="$emit('navigate', cell.route)"
      >
        <div class="ct-rib-lbl">{{ cell.label }}</div>
        <div class="ct-rib-val gl-tnum" :class="cell.cls">{{ cell.value }}</div>
        <div class="ct-rib-sub gl-tnum">{{ cell.sub }}</div>
      </div>
    </section>

    <!-- 3 Risk / Status columns -->
    <section class="ct-cols">
      <div v-for="col in towerColumns" :key="col.key" class="gl-panel d-flex flex-column ga-2">
        <div class="ct-col-head">
          <span class="d-flex align-center ga-2 font-weight-bold" style="font-size:12.5px">
            <span class="ct-dot" :style="{ background: col.dot }" />
            {{ col.title }}
          </span>
          <span class="gl-badge gl-badge-mute gl-tnum">{{ col.items.length }}</span>
        </div>

        <div v-if="!col.items.length" class="gl-muted text-center py-6" style="font-size:12px">Нет субсидий</div>

        <div
          v-for="s in col.items"
          :key="s.id"
          class="ct-op-card gl-dimmable"
          :class="{
            'gl-is-dimmed': focus.isDimmedSubsidy(s.id),
            'gl-card-focused': focus.isFocusedSubsidy(s.id),
          }"
          @mouseenter="focus.hoveredSubsidyId.value = s.id"
          @mouseleave="focus.hoveredSubsidyId.value = null"
          @click="focus.toggleSelectSubsidy(s.id)"
        >
          <div class="d-flex justify-space-between align-center ga-2 mb-1">
            <span class="font-weight-bold" style="font-size:12.5px">{{ s.name }}</span>
            <span class="gl-badge gl-tnum" :class="col.badgeCls">{{ s.usagePct.toFixed(1) }}% осв.</span>
          </div>
          <div class="ct-op-nums gl-tnum">
            <div><span class="gl-muted">Бюджет</span><b>{{ fmtExact(s.budget) }}</b></div>
            <div><span class="gl-muted">Заказано</span><b>{{ fmtExact(s.ordered) }}</b></div>
            <div><span class="gl-muted">Оплачено</span><b>{{ fmtExact(s.paid) }}</b></div>
          </div>
          <div class="ct-op-bar">
            <div
              class="ct-op-bar-ord gl-dimmable"
              :class="{ 'gl-is-dimmed': focus.isDimmedStage('ordered') }"
              :style="{ width: Math.min(100, s.orderedPct) + '%' }"
            />
            <div
              class="ct-op-bar-paid gl-dimmable"
              :class="{ 'gl-is-dimmed': focus.isDimmedStage('paid') }"
              :style="{ width: Math.min(100, s.usagePct) + '%', background: col.dot }"
            />
          </div>
          <div class="d-flex justify-space-between align-center ga-2 mt-1">
            <span style="font-size:11px;line-height:1.25">
              <strong :class="col.textCls">{{ s.statusTag }}</strong>
              <span class="gl-muted"> · {{ s.statusNote }}</span>
            </span>
            <v-btn
              size="x-small"
              variant="text"
              icon="mdi-open-in-new"
              title="Открыть закупки субсидии"
              @click.stop="$emit('navigate', `/orders?subsidy_id=${s.id}`)"
            />
          </div>
        </div>
      </div>
    </section>

    <!-- Bottom: Treemap + Focused Subsidy Methods -->
    <section class="ct-bottom">
      <div class="gl-panel d-flex flex-column">
        <div class="gl-panel-head">
          <div>
            <div class="gl-panel-title">Treemap объёмов по способам закупки</div>
            <div class="gl-panel-sub">Площадь плитки — доля объёма, наведение подсвечивает субсидии с этим способом</div>
          </div>
          <span v-if="totals.economy != null" class="gl-badge gl-badge-good gl-tnum">
            {{ totals.economy >= 0 ? '+' : '' }}{{ fmtExact(totals.economy) }}
          </span>
        </div>

        <svg viewBox="0 0 820 220" class="ct-tm-svg">
          <g
            v-for="(tile, idx) in treemapTiles"
            :key="tile.item.method + idx"
            class="gl-dimmable"
            style="cursor:pointer"
            :class="{ 'gl-is-dimmed': focus.isDimmedMethod(tile.item.method) }"
            @mouseenter="focus.hoveredMethod.value = tile.item.method"
            @mouseleave="focus.hoveredMethod.value = null"
            @click="$emit('navigate', `/orders?method=${tile.item.method}`)"
          >
            <rect
              :x="tile.rx" :y="tile.ry" :width="tile.rw" :height="tile.rh" rx="6"
              :fill="tile.color" fill-opacity="0.16"
              :stroke="tile.color"
              :stroke-width="focus.isFocusedMethod(tile.item.method) ? 2.4 : 1.3"
            />
            <text :x="tile.rx + 10" :y="tile.ry + 20" fill="currentColor" :font-size="tile.compact ? 11 : 12.5" font-weight="700">
              {{ tile.shortLabel }}
            </text>
            <text v-if="tile.rh > 48" :x="tile.rx + 10" :y="tile.ry + (tile.compact ? 38 : 44)" fill="currentColor" :font-size="tile.compact ? 12 : 15" font-weight="800" class="gl-tnum">
              {{ fmtShort(tile.vol) }} ({{ tile.share }}%)
            </text>
            <text v-if="tile.rh > 68 && tile.rw > 115" :x="tile.rx + 10" :y="tile.ry + tile.rh - 10" :fill="tile.color" font-size="10.5" font-weight="700" class="gl-tnum">
              {{ tile.item.purchases }} зак. · {{ tile.econText }}
            </text>
          </g>
        </svg>
      </div>

      <div class="gl-panel d-flex flex-column">
        <div class="gl-panel-head">
          <div>
            <div class="gl-panel-title">Фокус: {{ activeSub ? activeSub.shortName : 'Все субсидии' }}</div>
            <div class="gl-panel-sub">Наведение на карточку или плитку синхронизирует срез</div>
          </div>
          <span class="gl-badge gl-badge-info gl-tnum">
            {{ activeSub ? activeSub.purchasesCount : totals.purchasesCount }} зак.
          </span>
        </div>

        <div class="gl-tbl-scroll">
          <table class="gl-tbl">
            <thead>
              <tr>
                <th>Способ</th>
                <th class="num">Зак.</th>
                <th class="num">Факт</th>
                <th class="num">Эконом.</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="m in focusMethods"
                :key="m.method"
                class="gl-dimmable"
                :class="{
                  'gl-is-dimmed': focus.isDimmedMethod(m.method),
                  'gl-row-focused': focus.isFocusedMethod(m.method),
                }"
                @mouseenter="focus.hoveredMethod.value = m.method"
                @mouseleave="focus.hoveredMethod.value = null"
                @click="$emit('navigate', activeSub ? `/orders?subsidy_id=${activeSub.id}&method=${m.method}` : `/orders?method=${m.method}`)"
              >
                <td>{{ m.label }}</td>
                <td class="num gl-tnum">{{ m.count }}</td>
                <td class="num gl-tnum">{{ fmtExact(m.fact) }}</td>
                <td class="num gl-tnum">
                  <span v-if="m.economy == null" class="gl-muted">—</span>
                  <span v-else :class="m.economy >= 0 ? 'gl-good' : 'gl-alert'" class="font-weight-bold">
                    {{ m.economy > 0 ? '+' : '' }}{{ fmtExact(m.economy) }}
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
import { computed } from 'vue'
import type { DashboardCrossFocus, FocusStage } from '@/composables/dashboard/useDashboardCrossFocus'
import type { SubsidyMetricItem, MethodAggregateItem } from '@/composables/dashboard/useDashboardLayoutMetrics'
import { formatMoney } from '@/utils/formatMoney'
import { formatCurrencyShort } from '@/composables/dashboard/dashboardFormat'
import DashboardFocusBanner from './DashboardFocusBanner.vue'

const props = defineProps<{
  subsidies: SubsidyMetricItem[]
  methodTotals: MethodAggregateItem[]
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

const activeSub = computed(() =>
  props.focus.activeSubsidyId.value != null
    ? props.subsidies.find(s => s.id === props.focus.activeSubsidyId.value) ?? null
    : null
)

const ribbonCells = computed(() => {
  const t = props.totals
  const p = (a: number, b: number) => (b > 0 ? ((a / b) * 100).toFixed(1) + '%' : '0%')
  return [
    { stage: 'budget' as FocusStage, label: 'Бюджет ФЭО', value: fmtExact(t.budget), sub: `${props.subsidies.length} субс.`, cls: '', route: '/subsidies' },
    { stage: 'plan' as FocusStage, label: 'План-График', value: fmtExact(t.planSchedule), sub: `${p(t.planSchedule, t.budget)} от ФЭО`, cls: '', route: '/orders?status=plan_schedule' },
    { stage: 'ordered' as FocusStage, label: 'Заказано', value: fmtExact(t.ordered), sub: `${t.purchasesCount} зак.`, cls: 'gl-acc', route: '/orders?status=contracted' },
    { stage: 'paid' as FocusStage, label: 'Оплачено', value: fmtExact(t.paid), sub: `${t.usagePct.toFixed(1)}% осв.`, cls: 'gl-good', route: '/orders?status=paid' },
    { stage: 'unpaid' as FocusStage, label: 'Долг по актам', value: fmtExact(t.deliveredUnpaid), sub: 'пост., не опл.', cls: t.deliveredUnpaid > 0 ? 'gl-alert' : 'gl-muted', route: '/orders?status=delivered' },
    { stage: 'economy' as FocusStage, label: 'Экономия торгов', value: t.economy == null ? '—' : `${t.economy > 0 ? '+' : ''}${fmtExact(t.economy)}`, sub: 'по позициям', cls: t.economy == null ? 'gl-muted' : t.economy >= 0 ? 'gl-good' : 'gl-alert', route: '/orders' },
    { stage: 'redistributable' as FocusStage, label: 'К перераспр.', value: fmtExact(t.redistributable), sub: 'резерв', cls: 'gl-warn', route: '/subsidies' },
  ]
})

const towerColumns = computed(() => [
  {
    key: 'attention' as const,
    title: 'Требуют внимания',
    dot: '#C23B22',
    badgeCls: 'gl-badge-bad',
    textCls: 'gl-alert',
    items: props.subsidies.filter(s => s.towerGroup === 'attention'),
  },
  {
    key: 'progress' as const,
    title: 'В работе / контрактация',
    dot: '#D97706',
    badgeCls: 'gl-badge-warn',
    textCls: 'gl-warn',
    items: props.subsidies.filter(s => s.towerGroup === 'progress'),
  },
  {
    key: 'normal' as const,
    title: 'В норме / экономия',
    dot: '#059669',
    badgeCls: 'gl-badge-good',
    textCls: 'gl-good',
    items: props.subsidies.filter(s => s.towerGroup === 'normal'),
  },
])

const treemapTiles = computed(() => {
  const list = props.methodTotals.filter(m => (m.plan ?? m.fact ?? 0) > 0)
  if (!list.length) return []
  const sorted = list.slice().sort((a, b) => (b.plan ?? b.fact ?? 0) - (a.plan ?? a.fact ?? 0))
  const total = sorted.reduce((a, m) => a + (m.plan ?? m.fact ?? 0), 0) || 1

  interface RectNode { item: MethodAggregateItem; x: number; y: number; w: number; h: number }
  function split(items: MethodAggregateItem[], x: number, y: number, w: number, h: number): RectNode[] {
    if (items.length === 1) return [{ item: items[0]!, x, y, w, h }]
    const sum = items.reduce((a, i) => a + (i.plan ?? i.fact ?? 0), 0) || 1
    let acc = 0, idx = 1
    for (let i = 0; i < items.length - 1; i++) {
      acc += items[i]!.plan ?? items[i]!.fact ?? 0
      if (acc >= sum * 0.40) { idx = i + 1; break }
    }
    const left = items.slice(0, idx), right = items.slice(idx)
    const ratio = (left.reduce((a, i) => a + (i.plan ?? i.fact ?? 0), 0)) / sum
    if (w >= h * 1.45) {
      return [...split(left, x, y, w * ratio, h), ...split(right, x + w * ratio, y, w * (1 - ratio), h)]
    }
    return [...split(left, x, y, w, h * ratio), ...split(right, x, y + h * ratio, w, h * (1 - ratio))]
  }

  return split(sorted, 0, 0, 820, 220).map((t) => {
    const m = t.item
    const vol = m.plan ?? m.fact ?? 0
    const rx = t.x + 3, ry = t.y + 3
    const rw = Math.max(24, t.w - 6), rh = Math.max(24, t.h - 6)
    const color = m.economy == null ? '#64748B' : m.economy < 0 ? '#C23B22' : (m.economyPct ?? 0) >= 4 ? '#059669' : '#2563EB'
    const share = ((vol / total) * 100).toFixed(1)
    const econText = m.economy == null ? 'без экономии' : `${m.economy > 0 ? '+' : ''}${fmtShort(m.economy)}`
    return {
      item: m, rx, ry, rw, rh, vol, share, color, econText,
      compact: rw < 190 || rh < 82,
      shortLabel: rw < 110 ? m.label.slice(0, 12) + (m.label.length > 12 ? '…' : '') : m.label,
    }
  })
})

const focusMethods = computed(() => {
  if (activeSub.value) {
    return activeSub.value.methods.map(m => ({
      method: m.method, label: m.label, count: m.count, fact: m.fact, economy: m.economy,
    }))
  }
  return props.methodTotals.map(m => ({
    method: m.method, label: m.label, count: m.purchases, fact: m.fact ?? m.plan ?? 0, economy: m.economy,
  }))
})
</script>

<style scoped>
@import './dashboardLayouts.css';

.ct-ribbon {
  display: grid; grid-template-columns: repeat(7, minmax(0, 1fr));
  border-top: 1px solid rgba(var(--v-theme-on-surface), 0.14);
  border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.14);
  margin-bottom: 12px;
}
.ct-rib-cell { padding: 8px 11px; border-right: 1px solid rgba(var(--v-theme-on-surface), 0.10); cursor: pointer; }
.ct-rib-cell:last-child { border-right: none; }
.ct-rib-lbl { font-size: 10.5px; font-weight: 600; color: rgba(var(--v-theme-on-surface), 0.62); }
.ct-rib-val { font-size: 14.5px; font-weight: 700; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ct-rib-sub { font-size: 10.5px; color: rgba(var(--v-theme-on-surface), 0.56); }

.ct-cols { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-bottom: 12px; }
.ct-col-head { display: flex; justify-content: space-between; align-items: center; padding-bottom: 6px; border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.12); }
.ct-dot { width: 8px; height: 8px; border-radius: 50%; }
.ct-op-card {
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  border-radius: 7px; padding: 8px 10px; cursor: pointer;
}
.ct-op-nums { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; font-size: 11px; margin-bottom: 5px; }
.ct-op-nums span { display: block; font-size: 10px; }
.ct-op-bar { position: relative; height: 6px; border-radius: 99px; background: rgba(var(--v-theme-on-surface), 0.12); overflow: hidden; }
.ct-op-bar-ord { position: absolute; left: 0; top: 0; bottom: 0; background: rgba(var(--v-theme-primary), 0.35); }
.ct-op-bar-paid { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 99px; }

.ct-bottom { display: grid; grid-template-columns: 1.6fr 1fr; gap: 12px; }
.ct-tm-svg { width: 100%; height: 220px; display: block; }

@media (max-width: 1180px) {
  .ct-ribbon { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .ct-cols, .ct-bottom { grid-template-columns: 1fr; }
}
@media (max-width: 640px) {
  .ct-ribbon { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
