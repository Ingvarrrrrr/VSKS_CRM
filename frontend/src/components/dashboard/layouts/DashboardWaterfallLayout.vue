<template>
  <div class="gl-shell">
    <DashboardFocusBanner :focus="focus" :subsidies="subsidies" />

    <section class="wf-top-grid">
      <!-- Interactive Waterfall SVG -->
      <div class="gl-panel">
        <div class="gl-panel-head">
          <div>
            <div class="gl-panel-title">
              Водопад исполнения бюджета ФЭО
              <span v-if="activeSub" class="gl-badge gl-badge-info ml-2">{{ activeSub.shortName }}</span>
            </div>
            <div class="gl-panel-sub">
              Поэтапная конверсия {{ fmtExact(wfScope.budget) }}: от утверждённого ФЭО до кассовых оплат
            </div>
          </div>
          <span class="gl-badge gl-badge-good gl-tnum">
            Освоение {{ wfUsagePct }}%
            <template v-if="wfScope.economy !== null">
              · Экономия {{ wfScope.economy >= 0 ? '+' : '' }}{{ fmtShort(wfScope.economy) }}
            </template>
          </span>
        </div>

        <div class="wf-svg-wrap" @mouseleave="tooltip = null">
          <svg viewBox="0 0 840 272" class="wf-svg">
            <g v-for="tick in yTicks" :key="tick.val">
              <line
                x1="52" :y1="tick.y" x2="824" :y2="tick.y"
                stroke="currentColor" stroke-opacity="0.10"
                :stroke-dasharray="tick.val === 0 ? '' : '3 3'"
              />
              <text x="46" :y="tick.y + 3.5" text-anchor="end" class="wf-axis-lbl">
                {{ fmtShort(tick.val) }}
              </text>
            </g>

            <g v-for="(st, idx) in wfSteps" :key="st.stage + idx">
              <line
                v-if="idx > 0 && idx < wfSteps.length - 1"
                :x1="st.prevX" :y1="st.linkY" :x2="st.x" :y2="st.linkY"
                stroke="currentColor" stroke-opacity="0.30" stroke-dasharray="3 2"
              />
              <g
                class="gl-dimmable wf-bar-group"
                :class="{ 'gl-is-dimmed': focus.isDimmedStage(st.stage) }"
                @mouseenter="onBarEnter($event, st)"
                @mousemove="moveTooltip($event)"
                @mouseleave="onBarLeave"
                @click="$emit('navigate', st.route)"
              >
                <rect
                  :x="st.x" :y="st.yTop" :width="st.bw" :height="st.bh" rx="4"
                  :fill="st.color"
                  :fill-opacity="st.type === 'drop' ? 0.78 : st.type === 'bonus' ? 0.24 : 0.90"
                  :stroke="st.type === 'bonus' ? st.color : 'none'"
                  :stroke-width="st.type === 'bonus' ? 1.5 : 0"
                  :stroke-dasharray="st.type === 'bonus' ? '4 2' : ''"
                />
                <text :x="st.cx" :y="st.yTop - 7" text-anchor="middle" class="wf-val-lbl gl-tnum" :fill="st.type === 'drop' ? 'rgba(var(--v-theme-on-surface),0.65)' : 'currentColor'">
                  {{ st.valShort }}
                </text>
                <text :x="st.cx" y="246" text-anchor="middle" class="wf-step-lbl">{{ st.label }}</text>
                <text :x="st.cx" y="260" text-anchor="middle" class="wf-sub-lbl">{{ st.sub }}</text>
              </g>
            </g>
          </svg>

          <div v-if="tooltip" class="wf-tooltip gl-tnum" :style="{ left: tooltip.x + 'px', top: tooltip.y + 'px' }">
            <div class="font-weight-bold">{{ tooltip.title }}</div>
            <div>{{ tooltip.value }}</div>
            <div class="gl-muted">{{ tooltip.sub }}</div>
          </div>
        </div>
      </div>

      <!-- Attention / Risks panel -->
      <div class="gl-panel d-flex flex-column">
        <div class="gl-panel-head">
          <div>
            <div class="gl-panel-title">Зона внимания (Риски)</div>
            <div class="gl-panel-sub">Наведение — подсветка в водопаде и таблице · клик — переход</div>
          </div>
          <span class="gl-badge gl-badge-mute gl-tnum">{{ risks.length }}</span>
        </div>

        <div v-if="!risks.length" class="gl-muted text-center py-8" style="font-size:12.5px">
          Критических рисков не выявлено
        </div>

        <div class="wf-risks-list">
          <div
            v-for="r in risks"
            :key="r.key"
            class="wf-risk-item gl-dimmable"
            :class="[
              `sev-${r.severity}`,
              { 'gl-is-dimmed': focus.isDimmedRisk(r.key, r.subsidyId) },
            ]"
            @mouseenter="focus.hoveredRisk.value = r.key"
            @mouseleave="focus.hoveredRisk.value = null"
            @click="$emit('navigate', r.route)"
          >
            <div class="d-flex justify-space-between align-center ga-2">
              <span class="font-weight-bold" style="font-size:12px">{{ r.title }}</span>
              <span
                class="gl-tnum font-weight-bold"
                style="font-size:11.5px;white-space:nowrap"
                :class="r.severity === 'danger' ? 'gl-alert' : r.severity === 'warning' ? 'gl-warn' : 'gl-acc'"
              >
                {{ r.metricText }}
              </span>
            </div>
            <div class="gl-muted mt-1" style="font-size:11px;line-height:1.3">{{ r.desc }}</div>
          </div>
        </div>
      </div>
    </section>

    <!-- Bullet table -->
    <section class="gl-panel mt-3">
      <div class="gl-panel-head">
        <div>
          <div class="gl-panel-title">Субсидии с пулевыми диаграммами (Bullet Charts)</div>
          <div class="gl-panel-sub">
            Серый фон = Бюджет ФЭО · Риска = План ФЭО · Синий = Заказано · Цветная полоса = Оплачено
          </div>
        </div>
      </div>

      <div class="gl-tbl-scroll">
        <table class="gl-tbl">
          <thead>
            <tr>
              <th>Субсидия</th>
              <th class="num">Бюджет</th>
              <th class="num">Заказано</th>
              <th class="num">Оплачено (%)</th>
              <th>План / Заказ / Оплата</th>
              <th class="num">Экономия</th>
              <th class="num">Пост., не опл.</th>
              <th class="num">Δ ФЭО</th>
              <th>Статус</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="s in subsidies"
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
                <div class="gl-muted gl-tnum" style="font-size:11px">{{ s.purchasesCount }} зак.</div>
              </td>
              <td class="num gl-tnum">{{ fmtExact(s.budget) }}</td>
              <td class="num gl-tnum">{{ fmtExact(s.ordered) }}</td>
              <td class="num gl-tnum">
                <strong>{{ fmtExact(s.paid) }}</strong>
                <span class="gl-muted ml-1">({{ s.usagePct.toFixed(1) }}%)</span>
              </td>
              <td>
                <svg viewBox="0 0 176 20" width="176" height="20" style="display:block">
                  <rect
                    x="0" y="3" :width="bx(s, s.budget)" height="14" rx="2"
                    fill="currentColor" fill-opacity="0.14"
                    class="gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('budget') }"
                  />
                  <rect
                    x="0" y="5" :width="bx(s, s.ordered)" height="10" rx="2"
                    fill="#2563EB" fill-opacity="0.38"
                    class="gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('ordered') }"
                  />
                  <rect
                    x="0" y="7" :width="bx(s, s.paid)" height="6" rx="1.5"
                    :fill="s.riskLevel === 'danger' ? '#C23B22' : s.riskLevel === 'warning' ? '#D97706' : '#059669'"
                    class="gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('paid') }"
                  />
                  <line
                    :x1="bx(s, s.planSchedule)" y1="1" :x2="bx(s, s.planSchedule)" y2="19"
                    stroke="currentColor" stroke-width="1.8"
                    class="gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('plan') }"
                  />
                </svg>
              </td>
              <td class="num gl-tnum">
                <span v-if="s.economy === null" class="gl-muted">—</span>
                <span v-else :class="s.economy >= 0 ? 'gl-good' : 'gl-alert'" class="font-weight-medium">
                  {{ s.economy > 0 ? '+' : '' }}{{ fmtExact(s.economy) }}
                </span>
              </td>
              <td class="num gl-tnum" :class="s.deliveredUnpaid > 0 ? 'gl-alert' : 'gl-muted'">
                {{ fmtExact(s.deliveredUnpaid) }}
              </td>
              <td class="num gl-tnum" :class="Math.abs(s.discrepancy) > 0.01 ? 'gl-warn' : 'gl-muted'">
                {{ Math.abs(s.discrepancy) <= 0.01 ? '0,00 ₽' : fmtExact(s.discrepancy) }}
              </td>
              <td @click.stop>
                <v-chip
                  size="x-small"
                  variant="tonal"
                  :color="s.riskLevel === 'danger' ? 'error' : s.riskLevel === 'warning' ? 'warning' : 'success'"
                  @click="$emit('navigate', `/orders?subsidy_id=${s.id}`)"
                >
                  {{ s.statusTag }}
                </v-chip>
              </td>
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
import type { SubsidyMetricItem, DashboardRiskItem } from '@/composables/dashboard/useDashboardLayoutMetrics'
import { formatMoney } from '@/utils/formatMoney'
import { formatCurrencyShort } from '@/composables/dashboard/dashboardFormat'
import DashboardFocusBanner from './DashboardFocusBanner.vue'

const props = defineProps<{
  subsidies: SubsidyMetricItem[]
  risks: DashboardRiskItem[]
  totals: {
    budget: number
    planSchedule: number
    ordered: number
    paid: number
    deliveredUnpaid: number
    economy: number | null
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

const wfScope = computed(() => {
  const s = activeSub.value
  return {
    budget: s ? s.budget : props.totals.budget,
    plan: s ? s.planSchedule : props.totals.planSchedule,
    ordered: s ? s.ordered : props.totals.ordered,
    paid: s ? s.paid : props.totals.paid,
    unpaid: s ? s.deliveredUnpaid : props.totals.deliveredUnpaid,
    economy: s ? s.economy : props.totals.economy,
    subId: s?.id ?? null,
  }
})

const wfUsagePct = computed(() =>
  wfScope.value.budget > 0 ? ((wfScope.value.paid / wfScope.value.budget) * 100).toFixed(1).replace('.', ',') : '0,0'
)

const maxWfVal = computed(() =>
  Math.max(wfScope.value.budget, wfScope.value.plan, wfScope.value.ordered, 1) * 1.14
)

const yCoord = (v: number) => 222 - (Math.max(0, v) / maxWfVal.value) * 194

const yTicks = computed(() => {
  const top = maxWfVal.value
  return [0, top * 0.33, top * 0.66, top].map(val => ({ val, y: yCoord(val) }))
})

interface WfStep {
  stage: FocusStage
  label: string
  sub: string
  x: number
  cx: number
  bw: number
  yTop: number
  bh: number
  linkY: number
  prevX: number
  valExact: number
  valShort: string
  color: string
  type: 'total' | 'sub' | 'drop' | 'bonus'
  route: string
}

const wfSteps = computed<WfStep[]>(() => {
  const sc = wfScope.value
  const b = Math.max(sc.budget, 1)
  const pctStr = (v: number) => ((v / b) * 100).toFixed(1).replace('.', ',') + '%'
  const econVal = sc.economy ?? 0
  const subQs = sc.subId ? `subsidy_id=${sc.subId}&` : ''
  const raw = [
    { stage: 'budget' as FocusStage, label: 'Бюджет ФЭО', sub: '100%', from: 0, to: sc.budget, real: sc.budget, type: 'total' as const, color: '#334155', route: sc.subId ? `/subsidies?sid=${sc.subId}` : '/subsidies' },
    { stage: 'free' as FocusStage, label: 'Резерв ПГ', sub: 'вне ПГ', from: Math.min(sc.plan, sc.budget), to: sc.budget, real: sc.budget - sc.plan, type: 'drop' as const, color: '#94A3B8', route: '/subsidies' },
    { stage: 'plan' as FocusStage, label: 'План-График', sub: pctStr(sc.plan), from: 0, to: sc.plan, real: sc.plan, type: 'sub' as const, color: '#60A5FA', route: `/orders?${subQs}status=plan_schedule` },
    { stage: 'redistributable' as FocusStage, label: 'Свободно', sub: 'к контр.', from: Math.min(sc.ordered, sc.plan), to: sc.plan, real: sc.plan - sc.ordered, type: 'drop' as const, color: '#D97706', route: '/subsidies' },
    { stage: 'ordered' as FocusStage, label: 'Заказано', sub: pctStr(sc.ordered), from: 0, to: sc.ordered, real: sc.ordered, type: 'sub' as const, color: '#2563EB', route: `/orders?${subQs}status=contracted` },
    { stage: 'unpaid' as FocusStage, label: 'В пути / долг', sub: 'неопл.', from: Math.min(sc.paid, sc.ordered), to: sc.ordered, real: sc.ordered - sc.paid, type: 'drop' as const, color: '#C23B22', route: `/orders?${subQs}status=delivered` },
    { stage: 'paid' as FocusStage, label: 'Оплачено', sub: pctStr(sc.paid), from: 0, to: sc.paid, real: sc.paid, type: 'total' as const, color: '#059669', route: `/orders?${subQs}status=paid` },
    { stage: 'economy' as FocusStage, label: 'Экономия', sub: 'торги', from: 0, to: Math.min(sc.budget, Math.abs(econVal) * 3.5), real: econVal, type: 'bonus' as const, color: econVal >= 0 ? '#059669' : '#C23B22', route: `/orders?${subQs}` },
  ]
  const padL = 56, padR = 16
  const colW = (840 - padL - padR) / raw.length
  const bw = Math.min(58, colW * 0.64)

  return raw.map((st, i) => {
    const cx = padL + i * colW + colW / 2
    const x = cx - bw / 2
    const yTop = yCoord(Math.max(st.from, st.to))
    const yBot = yCoord(Math.min(st.from, st.to))
    const prevCx = padL + (i - 1) * colW + colW / 2
    return {
      ...st,
      x, cx, bw, yTop,
      bh: Math.max(4, yBot - yTop),
      linkY: yCoord(st.to),
      prevX: prevCx + bw / 2,
      valExact: st.real,
      valShort: (st.type === 'bonus' && st.real > 0 ? '+' : '') + fmtShort(st.real),
    }
  })
})

function bx(s: SubsidyMetricItem, v: number): number {
  const maxV = Math.max(s.budget, s.planSchedule, s.ordered, 1)
  return Math.min(176, Math.max(0, (v / maxV) * 176))
}

const tooltip = ref<{ x: number; y: number; title: string; value: string; sub: string } | null>(null)
function onBarEnter(e: MouseEvent, st: WfStep) {
  props.focus.hoveredStage.value = st.stage
  tooltip.value = { x: e.clientX + 12, y: e.clientY - 12, title: st.label, value: fmtExact(st.valExact), sub: st.sub }
}
function moveTooltip(e: MouseEvent) {
  if (tooltip.value) { tooltip.value.x = e.clientX + 12; tooltip.value.y = e.clientY - 12 }
}
function onBarLeave() {
  props.focus.hoveredStage.value = null
  tooltip.value = null
}
</script>

<style scoped>
@import './dashboardLayouts.css';

.wf-top-grid {
  display: grid;
  grid-template-columns: 1.85fr 1fr;
  gap: 12px;
}
.wf-svg-wrap { position: relative; }
.wf-svg { width: 100%; height: 272px; display: block; }
.wf-bar-group { cursor: pointer; }
.wf-axis-lbl { font-size: 9.5px; fill: rgba(var(--v-theme-on-surface), 0.55); }
.wf-val-lbl { font-size: 10.5px; font-weight: 700; }
.wf-step-lbl { font-size: 10px; font-weight: 600; fill: rgb(var(--v-theme-on-surface)); }
.wf-sub-lbl { font-size: 9px; fill: rgba(var(--v-theme-on-surface), 0.55); }

.wf-tooltip {
  position: fixed;
  z-index: 120;
  pointer-events: none;
  background: rgb(var(--v-theme-surface));
  color: rgb(var(--v-theme-on-surface));
  border: 1px solid rgba(var(--v-theme-on-surface), 0.22);
  padding: 6px 10px;
  border-radius: 6px;
  font-size: 11.5px;
  box-shadow: 0 6px 18px rgba(0,0,0,0.16);
}

.wf-risks-list { display: flex; flex-direction: column; gap: 7px; max-height: 272px; overflow-y: auto; }
.wf-risk-item {
  padding: 8px 10px;
  border-radius: 6px;
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  border-left-width: 3px;
  cursor: pointer;
}
.wf-risk-item.sev-danger { border-left-color: #C23B22; }
.wf-risk-item.sev-warning { border-left-color: #D97706; }
.wf-risk-item.sev-info { border-left-color: rgb(var(--v-theme-primary)); }

@media (max-width: 1080px) {
  .wf-top-grid { grid-template-columns: 1fr; }
}
</style>
