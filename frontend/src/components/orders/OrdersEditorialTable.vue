<template>
  <div class="ed-wrap">
    <div v-if="loading" class="ed-loading-bar">
      <v-progress-linear indeterminate color="primary" height="2" />
    </div>

    <div class="ed-scroll">
      <table class="ed-table">
        <thead>
          <tr>
            <th class="ed-th ed-col-check">
              <input
                type="checkbox"
                class="ed-checkbox"
                :checked="allPageSelected"
                :indeterminate="somePageSelected && !allPageSelected"
                aria-label="Выбрать все на странице"
                @change="toggleSelectPage"
              />
            </th>
            <th class="ed-th ed-col-num ed-sortable" @click="cycleSort('registry_number')">
              <span>№ / Тип</span>
              <v-icon v-if="getSortBy('registry_number')" :icon="sortIcon('registry_number')" size="13" class="ed-sort-icon" />
            </th>
            <th class="ed-th ed-col-subject ed-sortable" @click="cycleSort('subject')">
              <span>Предмет и контрагент</span>
              <v-icon v-if="getSortBy('subject')" :icon="sortIcon('subject')" size="13" class="ed-sort-icon" />
            </th>
            <th class="ed-th ed-col-article ed-sortable" @click="cycleSort('feo_category_name')">
              <span>Статья</span>
              <v-icon v-if="getSortBy('feo_category_name')" :icon="sortIcon('feo_category_name')" size="13" class="ed-sort-icon" />
            </th>
            <th class="ed-th ed-col-stages ed-sortable" @click="cycleSort('status')">
              <span>Этапы</span>
              <v-icon v-if="getSortBy('status')" :icon="sortIcon('status')" size="13" class="ed-sort-icon" />
            </th>
            <th class="ed-th ed-col-sum ed-num-right ed-sortable" @click="cycleSort('effective_price')">
              <span>Сумма</span>
              <v-icon v-if="getSortBy('effective_price')" :icon="sortIcon('effective_price')" size="13" class="ed-sort-icon" />
            </th>
            <th class="ed-th ed-col-status">
              <span>Статус и контроль</span>
            </th>
            <th class="ed-th ed-col-actions ed-num-right">
              <span>Действия</span>
            </th>
          </tr>
        </thead>

        <tbody>
          <tr v-if="!pagedItems.length">
            <td colspan="8" class="ed-empty">
              <v-icon icon="mdi-clipboard-text-outline" size="36" class="mb-2 opacity-40" />
              <div>Закупки не найдены</div>
            </td>
          </tr>

          <tr
            v-for="item in pagedItems"
            :key="item.id"
            class="ed-row"
            :class="{ 'ed-row--selected': isSelected(item) }"
            :data-gala-focus="`purchase:${item.id}`"
            @click="router.push(`/orders/${item.id}/edit`)"
            @contextmenu.prevent="openOrderCellMenu($event, item, 'subject', 'Предмет договора', item.subject || item.item_name)"
          >
            <td class="ed-td ed-col-check" @click.stop>
              <input
                type="checkbox"
                class="ed-checkbox"
                :checked="isSelected(item)"
                :aria-label="`Выбрать ${item.registry_number || item.id}`"
                @change="toggleRow(item)"
              />
            </td>

            <td class="ed-td ed-col-num">
              <div class="ed-reg-num ed-tabular">{{ item.registry_number || ('#' + item.id) }}</div>
              <div class="ed-subline">
                {{ purchaseTypeLabel(item) }}<template v-if="item.contract_number"> · {{ item.contract_number }}</template>
              </div>
            </td>

            <td class="ed-td ed-col-subject">
              <div class="ed-subject">
                <span>{{ item.subject || item.item_name || '—' }}</span>
                <span v-if="item.unseen_changes_count > 0" class="ed-unseen" :title="`${item.unseen_changes_count} чужих правок с последнего просмотра`">+{{ item.unseen_changes_count }}</span>
              </div>
              <div class="ed-subline">
                <span :class="{ 'ed-alert-text': !item.contractor_name }">{{ item.contractor_name || 'Контрагент не указан' }}</span>
                <template v-if="item.subsidy_name">
                  · {{ item.subsidy_name }}
                  <span v-if="item.subsidy_is_sandbox" class="ed-muted-tag">[копия]</span>
                </template>
                <v-tooltip v-if="dupGroupFor(item)" location="top" max-width="340">
                  <template #activator="{ props: dupTp }">
                    <span v-bind="dupTp" class="ed-dup-note"> · возможный дубль</span>
                  </template>
                  <div class="text-caption">Та же субсидия, контрагент и сумма ({{ dupGroupFor(item)?.contractor_name || '—' }}). Проверьте дубликаты.</div>
                </v-tooltip>
              </div>
            </td>

            <td class="ed-td ed-col-article">
              <div class="ed-article-plan" :class="{ 'ed-muted': !plannedArticleText(item) }">{{ plannedArticleText(item) || '—' }}</div>
              <v-tooltip v-if="item.statement_article_mismatch" location="top" max-width="400">
                <template #activator="{ props: samTp }">
                  <div v-bind="samTp" class="ed-article-fact">
                    Факт Scroller: {{ item.statement_article_mismatch.statement_code_short || item.statement_article_mismatch.statement_code || '—' }}
                  </div>
                </template>
                <div class="text-caption font-weight-bold mb-1">
                  Несоответствие статьи расходов ({{ item.statement_article_mismatch.status === 'kind_mismatch' ? '200 ↔ 300' : 'код статьи' }})
                </div>
                <div class="text-caption mb-1">{{ item.statement_article_mismatch.message }}</div>
                <div class="text-caption">
                  <b>План:</b> {{ item.statement_article_mismatch.plan_code || 'не указан' }}
                  <template v-if="item.statement_article_mismatch.plan_feo_name"> — {{ item.statement_article_mismatch.plan_feo_name }}</template>
                </div>
                <div class="text-caption">
                  <b>Выписка Scroller:</b> {{ item.statement_article_mismatch.statement_code_short || item.statement_article_mismatch.statement_code || '—' }}
                  <template v-if="item.statement_article_mismatch.statement_expense_name"> — {{ item.statement_article_mismatch.statement_expense_name }}</template>
                </div>
                <div v-if="item.statement_article_mismatch.payment_number" class="text-caption mt-1">
                  П/п №{{ item.statement_article_mismatch.payment_number }}
                  <template v-if="item.statement_article_mismatch.payment_date"> от {{ fmtControlDate(item.statement_article_mismatch.payment_date) }}</template>
                </div>
              </v-tooltip>
            </td>

            <td class="ed-td ed-col-stages">
              <v-tooltip location="top" max-width="320">
                <template #activator="{ props: stTp }">
                  <div v-bind="stTp" class="ed-stage-cell">
                    <div class="ed-stage-bar" role="img" :aria-label="`Этап ${stageMeta(item).stepText}`">
                      <span
                        v-for="(seg, idx) in stageMeta(item).segments"
                        :key="seg.key"
                        class="ed-stage-seg"
                        :class="{
                          'is-done': idx < stageMeta(item).currentIdx,
                          'is-current': idx === stageMeta(item).currentIdx && !stageMeta(item).hasCritical,
                          'is-critical': idx === stageMeta(item).currentIdx && stageMeta(item).hasCritical,
                        }"
                      />
                    </div>
                    <div class="ed-stage-caption">
                      <span>{{ statusLabelFor(item) }}</span>
                      <span class="ed-tabular ed-muted">{{ stageMeta(item).stepText }}</span>
                    </div>
                  </div>
                </template>
                <div class="text-caption font-weight-bold mb-1">Этапы {{ item.purchase_method === 'advance' ? '(авансовый отчёт)' : '(закупка)' }}</div>
                <div v-for="(seg, idx) in stageMeta(item).segments" :key="seg.key" class="text-caption d-flex align-center ga-1">
                  <span>{{ idx < stageMeta(item).currentIdx ? '✓' : idx === stageMeta(item).currentIdx ? (stageMeta(item).hasCritical ? '!' : '●') : '○' }}</span>
                  <span :class="{ 'font-weight-bold': idx === stageMeta(item).currentIdx }">{{ seg.label }}</span>
                </div>
              </v-tooltip>
            </td>

            <td class="ed-td ed-col-sum ed-num-right">
              <div class="ed-amount ed-tabular">{{ formatMoney(effectivePrice(item)) }}</div>
              <div v-if="item.contract_date" class="ed-subline ed-tabular">дог. {{ formatDate(item.contract_date) }}</div>
              <div v-else-if="item.payment_amount != null && item.status !== 'paid'" class="ed-subline ed-tabular">опл. {{ formatMoney(Number(item.payment_amount)) }}</div>
            </td>

            <td class="ed-td ed-col-status">
              <div v-if="!controlProblems(item).length" class="ed-status-normal">
                <span class="ed-dot" :class="{ 'ed-dot--paid': item.status === 'paid' }" />
                <span class="ed-status-text">
                  {{ statusLabelFor(item) }}
                  <span v-if="item.substatus" class="ed-muted"> · {{ purchaseSubstatusLabel(item.substatus) || item.substatus }}</span>
                </span>
              </div>
              <div v-else class="ed-problems">
                <v-tooltip v-for="prob in controlProblems(item)" :key="prob.key" location="top" max-width="380">
                  <template #activator="{ props: pTp }">
                    <div
                      v-bind="pTp"
                      class="ed-problem-item"
                      :class="{ 'ed-clickable': prob.clickable }"
                      @click="prob.onClick ? ($event.stopPropagation(), prob.onClick()) : undefined"
                    >
                      <span class="ed-dot ed-dot--alert" />
                      <span class="ed-alert-text">{{ prob.text }}</span>
                    </div>
                  </template>
                  <div class="text-caption">{{ prob.tooltip }}</div>
                </v-tooltip>
              </div>
              <div v-if="item.feo_excess && item.feo_excess_state === 'approved'" class="ed-subline">Превышение ФЭО согласовано</div>
            </td>

            <td class="ed-td ed-col-actions ed-num-right" @click.stop>
              <div class="ed-actions">
                <v-btn
                  v-if="!isAdmin && nextStatus(item.status, item.purchase_method === 'advance')"
                  size="x-small"
                  variant="outlined"
                  class="ed-action-btn"
                  :loading="transitioning === item.id"
                  @click.stop="emit('transition', item)"
                >
                  → {{ statusLabelFor(item, nextStatus(item.status, item.purchase_method === 'advance')!) }}
                </v-btn>
                <v-menu v-if="isAdmin">
                  <template #activator="{ props: menuProps }">
                    <v-btn v-bind="menuProps" size="x-small" variant="outlined" class="ed-action-btn" :loading="transitioning === item.id" append-icon="mdi-chevron-down">Этап</v-btn>
                  </template>
                  <v-list density="compact">
                    <v-list-item v-for="s in statusItems" :key="s.value" :title="s.label" :active="item.status === s.value" @click="emit('force-status', item, s.value)" />
                  </v-list>
                </v-menu>
                <v-btn v-if="linkTaskId" size="x-small" variant="text" icon="mdi-link-variant" title="Привязать к задаче" @click.stop="emit('link-task', item.id)" />
                <v-btn v-if="(item.files_count ?? 0) > 0" size="x-small" variant="text" class="ed-files-btn ed-tabular" :title="`${item.files_count} файл(ов)`" @click.stop="emit('open-files', item)">
                  <v-icon icon="mdi-paperclip" size="14" class="mr-1" />{{ item.files_count }}
                </v-btn>
                <v-btn v-if="item.stopped_at" icon="mdi-play-circle-outline" variant="text" size="x-small" title="Возобновить закупку" @click.stop="emit('resume-purchase', item)" />
                <v-tooltip v-else location="top" :text="stopButtonTooltipFor(item)">
                  <template #activator="{ props: stopProps }">
                    <span v-bind="stopProps">
                      <v-btn :icon="stopButtonIconFor(item)" variant="text" size="x-small" :disabled="!canStopPurchase(item).allowed" @click.stop="emit('stop-purchase', item)" />
                    </span>
                  </template>
                </v-tooltip>
                <v-btn v-if="isAdmin" icon="mdi-delete-outline" variant="text" size="x-small" @click.stop="emit('delete-one', item)" />
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="displayItems.length > 0" class="ed-footer">
      <div class="ed-footer-info ed-tabular">Показано {{ rangeStart }}–{{ rangeEnd }} из {{ displayItems.length }}</div>
      <div class="ed-footer-controls">
        <label class="ed-per-page">
          <span>На странице:</span>
          <select v-model.number="pageSize" class="ed-select ed-tabular">
            <option :value="25">25</option>
            <option :value="50">50</option>
            <option :value="100">100</option>
          </select>
        </label>
        <v-pagination v-if="totalPages > 1" v-model="page" :length="totalPages" density="compact" total-visible="7" size="small" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { formatMoney } from '@/utils/formatMoney'
import { fmtControlDate } from '@/utils/paymentNumberSort'
import { purchaseSubstatusLabel } from '@/constants/purchaseStatus'
import {
  effectivePrice, formatDate, statusLabelFor, purchaseTypeLabel,
  nextStatus, canStopPurchase, stopButtonIconFor, stopButtonTooltipFor,
} from '@/composables/orders/ordersLabels'
import {
  plannedArticleText, buildEditorialStageMeta, buildEditorialProblems,
} from '@/composables/orders/ordersEditorialHelpers'
import type { Purchase } from '@/composables/orders/ordersTypes'
import { useFundingSources } from '@/composables/subsidies/useFundingSources'
import { useOrdersTableMarks } from '@/components/orders/useOrdersTableMarks'

const props = defineProps<{
  items: any[]
  ceilingBadges: Map<number, number>
  loading: boolean
  selectedOrders: Purchase[]
  getSortBy: (k: string) => 'asc' | 'desc' | null
  applySort: (k: string, dir: 'asc' | 'desc' | null) => void
  dupGroupFor: (item: any) => any
  isAdmin: boolean
  transitioning: number | null
  linkTaskId: number | null
  statusItems: { value: string; label: string; color: string }[]
}>()

const emit = defineEmits<{
  'update:selectedOrders': [v: Purchase[]]
  transition: [item: Purchase]
  'force-status': [item: Purchase, status: string]
  'link-task': [id: number]
  'delete-one': [item: Purchase]
  'open-files': [item: Purchase]
  'stop-purchase': [item: Purchase]
  'resume-purchase': [item: Purchase]
}>()

const router = useRouter()
const funding = useFundingSources()
const { displayItems, openOrderCellMenu } = useOrdersTableMarks(props)

const page = ref(1)
const pageSize = ref(25)
const totalPages = computed(() => Math.max(1, Math.ceil(displayItems.value.length / pageSize.value)))
watch([() => displayItems.value.length, pageSize], () => {
  if (page.value > totalPages.value) page.value = totalPages.value
})
const pagedItems = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return displayItems.value.slice(start, start + pageSize.value)
})
const rangeStart = computed(() => (displayItems.value.length ? (page.value - 1) * pageSize.value + 1 : 0))
const rangeEnd = computed(() => Math.min(displayItems.value.length, page.value * pageSize.value))

function cycleSort(key: string) {
  const cur = props.getSortBy(key)
  props.applySort(key, cur === null ? 'asc' : cur === 'asc' ? 'desc' : null)
}
function sortIcon(key: string) {
  return props.getSortBy(key) === 'asc' ? 'mdi-arrow-up' : 'mdi-arrow-down'
}

const selectedIds = computed(() => new Set(props.selectedOrders.map(o => o.id)))
const isSelected = (item: Purchase) => selectedIds.value.has(item.id)
const allPageSelected = computed(() => pagedItems.value.length > 0 && pagedItems.value.every(i => selectedIds.value.has(i.id)))
const somePageSelected = computed(() => pagedItems.value.some(i => selectedIds.value.has(i.id)))

function toggleRow(item: Purchase) {
  const next = [...props.selectedOrders]
  const idx = next.findIndex(o => o.id === item.id)
  if (idx >= 0) next.splice(idx, 1)
  else next.push(item)
  emit('update:selectedOrders', next)
}
function toggleSelectPage() {
  const next = [...props.selectedOrders]
  if (allPageSelected.value) {
    const pageIdSet = new Set(pagedItems.value.map(i => i.id))
    emit('update:selectedOrders', next.filter(o => !pageIdSet.has(o.id)))
  } else {
    for (const item of pagedItems.value) {
      if (!selectedIds.value.has(item.id)) next.push(item)
    }
    emit('update:selectedOrders', next)
  }
}

function openCeilingFunding(item: Purchase) {
  if (!item.subsidy_id) return
  funding.openFundingSources({
    subsidyId: item.subsidy_id,
    amount: props.ceilingBadges.get(item.id) ?? item.ceiling_over_amount ?? null,
  })
}
const stageMeta = (item: Purchase) => buildEditorialStageMeta(item, props.ceilingBadges)
const controlProblems = (item: Purchase) => buildEditorialProblems(item, props.ceilingBadges, openCeilingFunding)
</script>

<style scoped>
.ed-wrap { background-color: rgb(var(--v-theme-surface)); color: rgb(var(--v-theme-on-surface)); border-top: 1px solid rgba(var(--v-theme-on-surface), 0.12); }
.ed-loading-bar { position: relative; height: 2px; }
.ed-scroll { overflow-x: auto; }
.ed-table { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 13px; line-height: 1.4; }
.ed-th { padding: 11px 12px; text-align: left; font-size: 11px; font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase; color: rgba(var(--v-theme-on-surface), 0.62); border-bottom: 1.5px solid rgba(var(--v-theme-on-surface), 0.78); white-space: nowrap; user-select: none; }
.ed-sortable { cursor: pointer; }
.ed-sortable:hover { color: rgb(var(--v-theme-on-surface)); }
.ed-sort-icon { margin-left: 3px; vertical-align: middle; }
.ed-td { padding: 12px; vertical-align: top; border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.10); }
.ed-row { cursor: pointer; transition: background-color 0.12s ease; }
.ed-row:hover { background-color: rgba(var(--v-theme-on-surface), 0.03); }
.ed-row--selected { background-color: rgba(var(--v-theme-primary), 0.06); }
.ed-col-check { width: 40px; text-align: center; }
.ed-col-num { width: 145px; }
.ed-col-subject { width: auto; min-width: 220px; }
.ed-col-article { width: 205px; }
.ed-col-stages { width: 170px; }
.ed-col-sum { width: 145px; }
.ed-col-status { width: 195px; }
.ed-col-actions { width: 165px; }
.ed-num-right { text-align: right; }
.ed-tabular { font-variant-numeric: tabular-nums; }
.ed-checkbox { width: 15px; height: 15px; accent-color: rgb(var(--v-theme-primary)); cursor: pointer; margin-top: 2px; }
.ed-reg-num { font-weight: 600; color: rgb(var(--v-theme-on-surface)); }
.ed-subject { font-weight: 500; color: rgb(var(--v-theme-on-surface)); overflow-wrap: anywhere; }
.ed-subline { margin-top: 3px; font-size: 11.5px; color: rgba(var(--v-theme-on-surface), 0.58); overflow-wrap: anywhere; }
.ed-muted { color: rgba(var(--v-theme-on-surface), 0.55); }
.ed-muted-tag { font-size: 11px; color: rgba(var(--v-theme-on-surface), 0.65); }
.ed-unseen { display: inline-block; margin-left: 6px; font-size: 11px; font-weight: 600; color: rgb(var(--v-theme-primary)); }
.ed-dup-note { color: rgba(var(--v-theme-on-surface), 0.72); text-decoration: underline dotted; }
.ed-article-plan { font-size: 12.5px; overflow-wrap: anywhere; }
.ed-article-fact { margin-top: 3px; font-size: 11.5px; font-weight: 600; color: #C23B22; }
.ed-stage-cell { display: flex; flex-direction: column; gap: 5px; }
.ed-stage-bar { display: flex; gap: 2px; width: 100%; align-items: center; }
.ed-stage-seg { flex: 1 1 0; height: 5px; border-radius: 1px; background-color: rgba(var(--v-theme-on-surface), 0.14); }
.ed-stage-seg.is-done { background-color: rgba(var(--v-theme-on-surface), 0.68); }
.ed-stage-seg.is-current { background-color: rgba(var(--v-theme-on-surface), 0.92); }
.ed-stage-seg.is-critical { background-color: #C23B22; }
.ed-stage-caption { display: flex; justify-content: space-between; gap: 6px; font-size: 11.5px; color: rgba(var(--v-theme-on-surface), 0.72); }
.ed-amount { font-weight: 600; color: rgb(var(--v-theme-on-surface)); white-space: nowrap; }
.ed-status-normal { display: flex; align-items: flex-start; gap: 7px; }
.ed-status-text { font-size: 12.5px; line-height: 1.35; }
.ed-problems { display: flex; flex-direction: column; gap: 4px; }
.ed-problem-item { display: flex; align-items: flex-start; gap: 7px; font-size: 12px; font-weight: 500; line-height: 1.35; }
.ed-clickable { cursor: pointer; text-decoration: underline dotted; }
.ed-dot { flex: 0 0 6px; width: 6px; height: 6px; border-radius: 50%; margin-top: 5px; background-color: rgba(var(--v-theme-on-surface), 0.36); }
.ed-dot--paid { background-color: rgba(var(--v-theme-on-surface), 0.85); }
.ed-dot--alert { background-color: #C23B22; }
.ed-alert-text { color: #C23B22; }
.ed-actions { display: inline-flex; align-items: center; justify-content: flex-end; gap: 2px; flex-wrap: wrap; }
.ed-action-btn { text-transform: none; letter-spacing: 0; font-size: 11.5px; }
.ed-files-btn { min-width: 0; padding: 0 6px; font-size: 11.5px; }
.ed-empty { padding: 48px 16px; text-align: center; color: rgba(var(--v-theme-on-surface), 0.55); }
.ed-footer { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; padding: 10px 12px; border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.12); font-size: 12px; color: rgba(var(--v-theme-on-surface), 0.65); }
.ed-footer-controls { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.ed-per-page { display: inline-flex; align-items: center; gap: 6px; }
.ed-select { border: 1px solid rgba(var(--v-theme-on-surface), 0.22); border-radius: 4px; padding: 2px 6px; background: transparent; color: inherit; }
</style>
