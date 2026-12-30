<template>
  <div class="gl-shell">
    <DashboardFocusBanner :focus="focus" :subsidies="subsidies" />

    <section class="ck-grid">
      <!-- Master (60%) -->
      <div class="gl-panel d-flex flex-column ck-master">
        <div class="gl-toolbar">
          <div>
            <div class="gl-panel-title">Реестр субсидий (клик — выбор в кокпит)</div>
            <div class="gl-panel-sub gl-tnum">Показано {{ filteredList.length }} из {{ subsidies.length }} субсидий</div>
          </div>
          <div class="d-flex align-center ga-2 flex-wrap">
            <div class="gl-chips">
              <button type="button" class="gl-chip" :class="{ active: filterMode === 'all' }" @click="filterMode = 'all'">Все</button>
              <button type="button" class="gl-chip" :class="{ active: filterMode === 'risk' }" @click="filterMode = 'risk'">Риски / Долг</button>
              <button type="button" class="gl-chip" :class="{ active: filterMode === 'economy' }" @click="filterMode = 'economy'">Экономия</button>
            </div>
            <input v-model="search" type="search" class="gl-search" placeholder="Поиск субсидии..." />
          </div>
        </div>

        <div class="ck-table-scroll">
          <table class="gl-tbl">
            <thead>
              <tr>
                <th class="sortable" @click="toggleSort('name')">Субсидия {{ sortArrow('name') }}</th>
                <th class="num sortable" @click="toggleSort('budget')">Бюджет {{ sortArrow('budget') }}</th>
                <th class="num sortable" @click="toggleSort('ordered')">Заказано {{ sortArrow('ordered') }}</th>
                <th class="num sortable" @click="toggleSort('paid')">Оплачено {{ sortArrow('paid') }}</th>
                <th class="num sortable" @click="toggleSort('economy')">Экономия {{ sortArrow('economy') }}</th>
                <th>Статус</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!filteredList.length">
                <td colspan="6" class="text-center py-6 gl-muted">Нет совпадений по фильтру</td>
              </tr>
              <tr
                v-for="s in filteredList"
                :key="s.id"
                class="gl-dimmable"
                :class="{
                  'gl-is-dimmed': focus.isDimmedSubsidy(s.id),
                  'gl-row-focused': detailSub?.id === s.id || focus.isFocusedSubsidy(s.id),
                }"
                @mouseenter="focus.hoveredSubsidyId.value = s.id"
                @mouseleave="focus.hoveredSubsidyId.value = null"
                @click="onRowClick(s.id)"
              >
                <td>
                  <div class="font-weight-bold">{{ s.name }}</div>
                  <div class="gl-muted gl-tnum" style="font-size:11px">{{ s.purchasesCount }} зак.</div>
                </td>
                <td class="num gl-tnum">{{ fmtExact(s.budget) }}</td>
                <td class="num gl-tnum">{{ fmtExact(s.ordered) }}</td>
                <td class="num gl-tnum">
                  <strong>{{ fmtExact(s.paid) }}</strong>
                  <span class="gl-muted ml-1">({{ s.usagePct.toFixed(0) }}%)</span>
                </td>
                <td class="num gl-tnum">
                  <span v-if="s.economy === null" class="gl-muted">—</span>
                  <span v-else :class="s.economy >= 0 ? 'gl-good' : 'gl-alert'" class="font-weight-bold">
                    {{ s.economy > 0 ? '+' : '' }}{{ fmtExact(s.economy) }}
                  </span>
                </td>
                <td>
                  <span
                    class="gl-badge"
                    :class="s.riskLevel === 'danger' ? 'gl-badge-bad' : s.riskLevel === 'warning' ? 'gl-badge-warn' : 'gl-badge-good'"
                  >
                    {{ s.statusTag }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="ck-mini-stats">
          <div class="ck-mstat gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('budget') }">
            <div class="ck-mstat-lbl">Бюджет выборки</div>
            <div class="ck-mstat-val gl-tnum">{{ fmtExact(scopedSum(r => r.budget)) }}</div>
          </div>
          <div class="ck-mstat gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('ordered') }">
            <div class="ck-mstat-lbl">Заказано</div>
            <div class="ck-mstat-val gl-tnum gl-acc">{{ fmtExact(scopedSum(r => r.ordered)) }}</div>
          </div>
          <div class="ck-mstat gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('paid') }">
            <div class="ck-mstat-lbl">Оплачено</div>
            <div class="ck-mstat-val gl-tnum gl-good">{{ fmtExact(scopedSum(r => r.paid)) }}</div>
          </div>
          <div class="ck-mstat gl-dimmable" :class="{ 'gl-is-dimmed': focus.isDimmedStage('unpaid') }">
            <div class="ck-mstat-lbl">Долг по поставкам</div>
            <div class="ck-mstat-val gl-tnum gl-alert">{{ fmtExact(scopedSum(r => r.deliveredUnpaid)) }}</div>
          </div>
        </div>
      </div>

      <!-- Detail (40%) -->
      <aside v-if="detailSub" class="gl-panel d-flex flex-column ga-3 ck-detail">
        <div class="ck-det-head">
          <div>
            <div class="ck-det-title">{{ detailSub.name }}</div>
            <div class="gl-muted gl-tnum" style="font-size:11.5px">
              {{ detailSub.year }} · {{ detailSub.purchasesCount }} закупок
              <template v-if="detailSub.goodsSharePct !== null"> · Товары {{ detailSub.goodsSharePct }}%</template>
            </div>
          </div>
          <div class="d-flex ga-1">
            <v-btn size="x-small" variant="tonal" color="primary" @click="$emit('navigate', `/orders?subsidy_id=${detailSub.id}`)">
              Закупки
            </v-btn>
            <v-btn size="x-small" variant="outlined" @click="$emit('navigate', `/subsidies?sid=${detailSub.id}`)">
              ФЭО
            </v-btn>
          </div>
        </div>

        <!-- Donut + Legend -->
        <div class="ck-donut-row">
          <svg viewBox="0 0 148 148" width="144" height="144">
            <circle
              v-for="seg in donutSegments"
              :key="seg.stage"
              cx="74" cy="74" r="54"
              fill="none"
              :stroke="seg.color"
              stroke-width="18"
              :stroke-dasharray="seg.dashArray"
              :stroke-dashoffset="seg.dashOffset"
              transform="rotate(-90 74 74)"
              class="gl-dimmable"
              style="cursor:pointer"
              :class="{ 'gl-is-dimmed': focus.isDimmedStage(seg.stage) }"
              @mouseenter="focus.hoveredStage.value = seg.stage"
              @mouseleave="focus.hoveredStage.value = null"
              @click="$emit('navigate', seg.route)"
            />
            <text x="74" y="74" text-anchor="middle" fill="currentColor" font-size="18" font-weight="800" class="gl-tnum">
              {{ detailSub.usagePct.toFixed(1) }}%
            </text>
            <text x="74" y="90" text-anchor="middle" fill="rgba(var(--v-theme-on-surface), 0.58)" font-size="10">
              освоено
            </text>
          </svg>

          <div class="ck-donut-legend">
            <div
              v-for="seg in donutSegments"
              :key="seg.stage"
              class="ck-leg-item gl-dimmable"
              :class="{
                'gl-is-dimmed': focus.isDimmedStage(seg.stage),
                'gl-card-focused': focus.isFocusedStage(seg.stage),
              }"
              @mouseenter="focus.hoveredStage.value = seg.stage"
              @mouseleave="focus.hoveredStage.value = null"
              @click="$emit('navigate', seg.route)"
            >
              <div class="ck-leg-lbl">
                <span class="ck-leg-dot" :style="{ background: seg.color }" />
                {{ seg.label }}
              </div>
              <div class="ck-leg-val gl-tnum">{{ fmtExact(seg.val) }}</div>
            </div>
          </div>
        </div>

        <!-- Monthly ordered vs paid -->
        <div class="ck-box">
          <div class="d-flex justify-space-between align-center mb-1">
            <span style="font-size:12px;font-weight:700">Помесячная динамика: Заказано vs Оплачено</span>
            <span class="gl-muted" style="font-size:11px">Наведение подсвечивает месяц</span>
          </div>
          <svg viewBox="0 0 490 140" class="ck-subchart-svg">
            <g
              v-for="(m, idx) in detailSub.monthly12"
              :key="m.month"
              class="gl-dimmable"
              style="cursor:pointer"
              :class="{ 'gl-is-dimmed': focus.isDimmedMonth(m.month) }"
              @mouseenter="focus.hoveredMonth.value = m.month"
              @mouseleave="focus.hoveredMonth.value = null"
            >
              <rect :x="26 + idx * 38" y="8" width="34" height="106" fill="transparent" />
              <rect
                :x="30 + idx * 38"
                :y="112 - barH(m.ordered)"
                width="11"
                :height="barH(m.ordered)"
                rx="2"
                fill="currentColor"
                fill-opacity="0.22"
              />
              <rect
                :x="43 + idx * 38"
                :y="112 - barH(m.paid)"
                width="11"
                :height="barH(m.paid)"
                rx="2"
                fill="rgb(var(--v-theme-primary))"
              />
              <text :x="43 + idx * 38" y="129" text-anchor="middle" font-size="9.5" fill="rgba(var(--v-theme-on-surface), 0.60)">
                {{ m.label }}
              </text>
            </g>
          </svg>
        </div>

        <!-- Methods & Control -->
        <div class="ck-bottom-split">
          <div class="ck-box">
            <div style="font-size:12px;font-weight:700;margin-bottom:4px">Способы закупки</div>
            <div v-if="!detailSub.methods.length" class="gl-muted" style="font-size:11.5px">Нет закупок</div>
            <div
              v-for="m in detailSub.methods"
              :key="m.method"
              class="ck-meth-row gl-dimmable"
              :class="{ 'gl-is-dimmed': focus.isDimmedMethod(m.method) }"
              @mouseenter="focus.hoveredMethod.value = m.method"
              @mouseleave="focus.hoveredMethod.value = null"
              @click="$emit('navigate', `/orders?subsidy_id=${detailSub.id}&method=${m.method}`)"
            >
              <div class="d-flex justify-space-between" style="font-size:11px">
                <span><strong>{{ m.label }}</strong> <span class="gl-muted">({{ m.count }})</span></span>
                <span class="gl-tnum">{{ fmtShort(m.fact) }}</span>
              </div>
              <div class="ck-meth-track">
                <div
                  class="ck-meth-fill"
                  :style="{
                    width: methodBarPct(m.fact) + '%',
                    background: m.economy != null && m.economy < 0 ? '#C23B22' : 'rgb(var(--v-theme-primary))',
                  }"
                />
              </div>
            </div>
          </div>

          <div class="ck-box">
            <div style="font-size:12px;font-weight:700;margin-bottom:4px">Контроль отклонений</div>
            <div class="ck-ctrl-row">
              <span>Δ ФЭО</span>
              <strong class="gl-tnum" :class="Math.abs(detailSub.discrepancy) > 0.01 ? 'gl-warn' : 'gl-good'">
                {{ fmtExact(detailSub.discrepancy) }}
              </strong>
            </div>
            <div class="ck-ctrl-row">
              <span>Экономия</span>
              <strong class="gl-tnum" :class="detailSub.economy == null ? 'gl-muted' : detailSub.economy >= 0 ? 'gl-good' : 'gl-alert'">
                {{ detailSub.economy == null ? '—' : fmtExact(detailSub.economy) }}
              </strong>
            </div>
            <div class="ck-ctrl-row">
              <span>Перераспр.</span>
              <strong class="gl-tnum">{{ fmtExact(detailSub.redistributable) }}</strong>
            </div>
            <div class="gl-muted mt-auto pt-2" style="font-size:11px;line-height:1.35">
              {{ detailSub.statusNote }}
            </div>
          </div>
        </div>
      </aside>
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
  focus: DashboardCrossFocus
}>()

defineEmits<{
  (e: 'navigate', route: string): void
}>()

const fmtExact = (v: number | null | undefined) => formatMoney(v)
const fmtShort = formatCurrencyShort

const filterMode = ref<'all' | 'risk' | 'economy'>('all')
const search = ref('')
const sortKey = ref<keyof SubsidyMetricItem>('budget')
const sortDir = ref<'asc' | 'desc'>('desc')
const pinnedDetailId = ref<number | null>(null)

const filteredList = computed(() => {
  const q = search.value.trim().toLowerCase()
  return props.subsidies
    .filter((s) => {
      if (filterMode.value === 'risk' && s.riskLevel === 'normal' && s.deliveredUnpaid <= 0) return false
      if (filterMode.value === 'economy' && !(s.economy != null && s.economy > 0)) return false
      if (q && !s.name.toLowerCase().includes(q)) return false
      return true
    })
    .slice()
    .sort((a, b) => {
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

function onRowClick(id: number) {
  pinnedDetailId.value = id
  props.focus.toggleSelectSubsidy(id)
}

const detailSub = computed<SubsidyMetricItem | null>(() => {
  const id = props.focus.activeSubsidyId.value ?? pinnedDetailId.value
  if (id != null) {
    const found = props.subsidies.find(s => s.id === id)
    if (found) return found
  }
  return filteredList.value[0] ?? props.subsidies[0] ?? null
})

const scopedSum = (fn: (r: SubsidyMetricItem) => number) => filteredList.value.reduce((a, r) => a + fn(r), 0)

const donutSegments = computed(() => {
  const s = detailSub.value
  if (!s) return []
  const total = Math.max(s.budget, s.ordered, 1)
  const unpaid = s.deliveredUnpaid
  const inWay = Math.max(0, s.ordered - s.paid - unpaid)
  const free = Math.max(0, total - s.ordered)
  const defs = [
    { stage: 'paid' as FocusStage, label: 'Оплачено', val: s.paid, color: '#059669', route: `/orders?subsidy_id=${s.id}&status=paid` },
    { stage: 'unpaid' as FocusStage, label: 'Пост., не опл.', val: unpaid, color: '#C23B22', route: `/orders?subsidy_id=${s.id}&status=delivered` },
    { stage: 'ordered' as FocusStage, label: 'В поставке', val: inWay, color: '#2563EB', route: `/orders?subsidy_id=${s.id}&status=ordered` },
    { stage: 'free' as FocusStage, label: 'Свободно', val: free, color: '#94A3B8', route: `/subsidies?sid=${s.id}` },
  ]
  const circ = 2 * Math.PI * 54
  let offset = 0
  return defs.map((d) => {
    const len = (Math.max(0, d.val) / total) * circ
    const out = {
      ...d,
      dashArray: `${len.toFixed(2)} ${Math.max(0, circ - len).toFixed(2)}`,
      dashOffset: (-offset).toFixed(2),
    }
    offset += len
    return out
  })
})

const maxMonthVal = computed(() => {
  const s = detailSub.value
  if (!s) return 1
  return Math.max(...s.monthly12.map(m => Math.max(m.ordered, m.paid)), 1)
})
const barH = (v: number) => Math.max(2, (v / maxMonthVal.value) * 96)

const maxMethVal = computed(() => {
  const s = detailSub.value
  if (!s || !s.methods.length) return 1
  return Math.max(...s.methods.map(m => m.fact), 1)
})
const methodBarPct = (v: number) => Math.min(100, (v / maxMethVal.value) * 100)
</script>

<style scoped>
@import './dashboardLayouts.css';

.ck-grid { display: grid; grid-template-columns: 1.45fr 1fr; gap: 12px; align-items: stretch; }
.ck-master { min-height: 540px; }
.ck-table-scroll { flex: 1; max-height: 430px; overflow-y: auto; }
.ck-mini-stats {
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px;
  padding-top: 10px; margin-top: 10px; border-top: 1px solid rgba(var(--v-theme-on-surface), 0.12);
}
.ck-mstat {
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  border-radius: 6px; padding: 7px 9px;
}
.ck-mstat-lbl { font-size: 10.5px; color: rgba(var(--v-theme-on-surface), 0.60); }
.ck-mstat-val { font-size: 13.5px; font-weight: 700; margin-top: 2px; }

.ck-det-head {
  display: flex; justify-content: space-between; align-items: flex-start; gap: 8px;
  border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.12); padding-bottom: 8px;
}
.ck-det-title { font-size: 15px; font-weight: 700; }
.ck-donut-row { display: grid; grid-template-columns: 148px 1fr; gap: 10px; align-items: center; }
.ck-donut-legend { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.ck-leg-item {
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  border-radius: 6px; padding: 5px 8px; cursor: pointer;
}
.ck-leg-lbl { font-size: 10.5px; color: rgba(var(--v-theme-on-surface), 0.62); display: flex; align-items: center; gap: 5px; }
.ck-leg-dot { width: 7px; height: 7px; border-radius: 2px; display: inline-block; }
.ck-leg-val { font-size: 12px; font-weight: 700; margin-top: 2px; }

.ck-box {
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  border-radius: 7px; padding: 9px 11px; display: flex; flex-direction: column; gap: 5px;
}
.ck-subchart-svg { width: 100%; height: 140px; display: block; }
.ck-bottom-split { display: grid; grid-template-columns: 1.15fr 0.85fr; gap: 10px; flex: 1; }
.ck-meth-row { display: flex; flex-direction: column; gap: 2px; cursor: pointer; padding: 2px 0; }
.ck-meth-track { height: 5px; border-radius: 99px; background: rgba(var(--v-theme-on-surface), 0.12); overflow: hidden; }
.ck-meth-fill { height: 100%; border-radius: 99px; }
.ck-ctrl-row {
  display: flex; justify-content: space-between; align-items: center; font-size: 11.5px;
  padding: 3px 0; border-bottom: 1px dashed rgba(var(--v-theme-on-surface), 0.12);
}

@media (max-width: 1140px) {
  .ck-grid { grid-template-columns: 1fr; }
  .ck-mini-stats { grid-template-columns: repeat(2, 1fr); }
}
@media (max-width: 640px) {
  .ck-donut-row, .ck-bottom-split { grid-template-columns: 1fr; }
}
</style>
