<template>
  <div class="stage-common-panel pa-3 mb-2">
    <!-- Шапка панели: 1 ровная строка -->
    <div class="stage-common-header mb-3">
      <div class="stage-common-header__left">
        <span class="stage-common-title d-inline-flex align-center ga-1">
          <v-icon size="15">mdi-card-text-outline</v-icon>
          Общие реквизиты позиции
        </span>
        <v-chip v-if="item.receipt_id" size="x-small" variant="tonal" color="secondary" prepend-icon="mdi-receipt">
          из чека #{{ item.receipt_id }}
        </v-chip>
        <span v-if="item.needed_date" class="stage-common-muted text-caption d-inline-flex align-center ga-1">
          <v-icon size="13">mdi-calendar-clock</v-icon>
          Дата: {{ item.needed_date }}
        </span>
      </div>

      <div class="stage-common-header__right">
        <div
          v-if="isAdvance && (feoPlannedPerItem || allowPerItemPlan || hasFeoBinding(item))"
          :data-field="`item-feo-planned-select-${item._uid ?? idx}`"
          class="stage-common-plan-inline"
        >
          <FeoPlannedItemsSelect
            :readonly="feoReadonly || !(feoPlannedPerItem || allowPerItemPlan)"
            :model-value="plannedSelection" :category-id="effectiveCategoryId" :nodes="feoNodes"
            :items="plannedItems || []" :subsidy-id="subsidyId" :amount="item.total_price" dense
            :pending-by-planned-item="pendingByPlannedItem" :pending-items-by-planned-item="pendingItemsByPlannedItem"
            :purchase-id="purchaseId" :wish-id="wishId" :candidates="candidates"
            :prefill="{ name: item.item_name, quantity: item.quantity, unit: item.unit, amount: item.total_price, unitPrice: item.unit_price, itemType: item.item_type, productId: item.product_id }"
            :is-advance="isAdvance"
            @update:model-value="(v) => emit('item-planned-change', v)"
            @planned-item-created="emit('planned-item-created')" @planned-item-deleted="emit('planned-item-deleted')"
          />
        </div>

        <span
          v-if="planSummaryText"
          class="text-caption text-no-wrap"
          :class="planExcess?.qtyOver || planExcess?.priceOver ? 'text-error font-weight-bold' : 'stage-common-muted'"
        >
          <template v-if="isAdvance && (feoPlannedPerItem || allowPerItemPlan || hasFeoBinding(item)) && effectiveCategoryId != null">· </template>
          <span class="stage-common-plan-strong">{{ planSummaryText }}</span>
        </span>

        <v-tooltip v-if="categoryResidual?.canViewBudget && categoryPlanResidual" location="top" max-width="380">
          <template #activator="{ props: tip }">
            <v-chip
              v-bind="tip"
              size="x-small"
              variant="tonal"
              :color="(categoryResidual.hasItemTotal ? (categoryResidual.residualWithItem ?? 0) : (categoryResidual.residualBeforeItem ?? 0)) < 0 ? 'error' : 'success'"
            >
              {{ compactResidualBadgeText }}
            </v-chip>
          </template>
          <div class="text-caption">
            <div>Занято по статье: {{ formatNumber(categoryResidual.alreadyPlanned) }} ₽</div>
            <div v-if="(categoryResidual.unlinkedActual ?? 0) > 0">
              в том числе не привязано к плану: {{ formatNumber(categoryResidual.unlinkedActual) }} ₽
            </div>
            <div v-if="categoryResidual.feoBudget != null">
              Финансирование по ФЭО: {{ formatNumber(categoryResidual.feoBudget) }} ₽
            </div>
            <div>{{ categoryPlanResidual.text }}</div>
          </div>
        </v-tooltip>

        <v-chip
          v-else-if="categoryExcessLabel"
          size="x-small"
          variant="tonal"
          color="error"
        >
          {{ categoryExcessLabel.text }}
        </v-chip>
      </div>
    </div>

    <!-- Построчная категория ФЭО (и пикер плана для обычной закупки) -->
    <div
      v-if="showFeoTreeRow || (!isAdvance && (feoPlannedPerItem || allowPerItemPlan || hasFeoBinding(item)))"
      class="d-flex align-start flex-wrap ga-3 mb-3"
    >
      <template v-if="showFeoTreeRow">
        <div style="flex:1 1 320px;min-width:240px">
          <v-tooltip :text="feoLockTooltip || (!feoPerItem ? 'Категория/плановая позиция меняется только в режиме построчного ФЭО' : '')"
            :disabled="!feoLockTooltip && feoPerItem" location="top">
            <template #activator="{ props: lockTip }">
              <div v-bind="lockTip">
                <FeoTreeSelect
                  :model-value="item.feo_node_id ?? item.feo_category_id" :nodes="feoNodes" :leaves="feoLeaves"
                  :plan-positions="plannedItems || []" :node-amounts="nodeAmounts"
                  :readonly="feoReadonly || isItemFeoCategoryLocked(item) || isWishItemCategoryLockedByPlan(item, !!isWishStage) || !feoPerItem"
                  :error="isFeoMissing" horizontal label="ФЭО позиция" required
                  :allow-unallocated="!!subsidyId" :root-label="subsidyName"
                  @update:model-value="(v: number | null) => emit('item-feo-change', v)"
                  @pick-unallocated="(parentId: number | null) => emit('item-pick-unallocated', parentId)"
                />
              </div>
            </template>
          </v-tooltip>
          <v-chip v-if="feoLockChipLabel(item, !!isWishStage)" size="x-small" variant="tonal" color="grey" class="mt-1" prepend-icon="mdi-lock-outline">
            {{ feoLockChipLabel(item, !!isWishStage) }}
          </v-chip>
        </div>
        <div v-if="feoPerItem && isOverBudget" class="text-caption text-warning mt-2 d-flex align-center ga-1" style="white-space:nowrap">
          <v-icon icon="mdi-alert-outline" size="14" /> Превышение: {{ fmtRub(overBudgetDelta) }}
        </div>
      </template>

      <div
        v-if="!isAdvance && (feoPlannedPerItem || allowPerItemPlan || hasFeoBinding(item))"
        :data-field="`item-feo-planned-select-${item._uid ?? idx}`"
        class="stage-common-plan-picker"
      >
        <FeoPlannedItemsSelect
          :readonly="feoReadonly || !(feoPlannedPerItem || allowPerItemPlan)"
          :model-value="plannedSelection" :category-id="effectiveCategoryId" :nodes="feoNodes"
          :items="plannedItems || []" :subsidy-id="subsidyId" :amount="item.total_price" dense
          :pending-by-planned-item="pendingByPlannedItem" :pending-items-by-planned-item="pendingItemsByPlannedItem"
          :purchase-id="purchaseId" :wish-id="wishId" :candidates="candidates"
          :prefill="{ name: item.item_name, quantity: item.quantity, unit: item.unit, amount: item.total_price, unitPrice: item.unit_price, itemType: item.item_type, productId: item.product_id }"
          :is-advance="isAdvance"
          @update:model-value="(v) => emit('item-planned-change', v)"
          @planned-item-created="emit('planned-item-created')" @planned-item-deleted="emit('planned-item-deleted')"
        />
      </div>
    </div>

    <!-- Строка 1: Контрагент (1.5fr) | Мероприятие (1fr) -->
    <div class="stage-common-grid-row1 mb-3">
      <div class="ref-field-group">
        <div class="ref-field-label">Контрагент (организация)</div>
        <v-autocomplete
          v-if="showContractorColumn"
          :model-value="selectedContractor" :items="contractors" item-title="name" item-value="id" return-object
          variant="outlined" density="compact" clearable auto-select-first hide-details
          placeholder="Поставщик. Поиск по названию или ИНН..."
          :class="['full-wrap-autocomplete', { 'has-selection': !!selectedContractor }]"
          :custom-filter="contractorFilter" :loading="contractorLookupLoading"
          :menu-props="{ maxWidth: 640 }" :disabled="readonly"
          @update:search="(s: string) => emit('contractor-search-input', s)"
          @update:model-value="(v: Contractor | null) => emit('item-contractor-select', v)"
        >
          <template #selection="{ item: sel }">
            <span class="full-wrap-selection">{{ sel.raw?.name || sel.title }}</span>
          </template>
          <template #item="{ item: i, props: itemProps }">
            <v-list-item v-bind="itemProps" :title="undefined">
              <template #title><span style="white-space:normal;word-break:break-word;line-height:1.4">{{ i.raw.name }}</span></template>
              <template #subtitle><span v-if="i.raw.inn" class="text-caption">ИНН: {{ i.raw.inn }}</span></template>
            </v-list-item>
          </template>
          <template #append-inner>
            <v-btn icon="mdi-account-plus" size="x-small" variant="text" color="teal"
              title="Добавить контрагента" :disabled="readonly" @click.stop="emit('open-contractor-quick-create')" />
          </template>
          <template #no-data>
            <v-list-item>
              <v-alert type="info" density="compact" variant="tonal" class="text-caption ma-0">
                Введите ИНН (10 или 12 цифр) — данные подтянутся из ФНС автоматически.
              </v-alert>
            </v-list-item>
          </template>
        </v-autocomplete>
        <div v-else class="event-empty-box d-flex align-center ga-2 flex-wrap px-3">
          <v-chip v-if="item.contractor_id && contractorNameById(item.contractor_id)" size="small" color="info" variant="tonal"
            prepend-icon="mdi-store" style="white-space:normal;height:auto;padding:4px 8px">
            {{ contractorNameById(item.contractor_id) }}
          </v-chip>
          <span v-else class="stage-common-muted text-caption">—</span>
        </div>
      </div>

      <div class="ref-field-group">
        <div class="ref-field-label">Мероприятие</div>
        <div v-if="!(events && events.length)" class="event-empty-box d-flex align-center ga-2 px-3">
          <v-icon size="16" color="info" class="flex-shrink-0">mdi-calendar-blank-outline</v-icon>
          <span class="stage-common-muted text-caption text-truncate">Для текущей субсидии разделение на мероприятия не предусмотрено</span>
        </div>
        <div
          v-else-if="!eventPerItem"
          class="event-inherited-box d-flex align-center justify-space-between ga-2"
        >
          <v-tooltip
            :text="defaultEventName ? `Мероприятие: как в шапке (${defaultEventName})` : 'Мероприятие: как в шапке (не выбрано)'"
            location="top"
            max-width="420"
          >
            <template #activator="{ props: tip }">
              <div v-bind="tip" class="event-inherited-text text-caption">
                <span class="font-weight-medium">
                  {{ defaultEventName ? `как в шапке (${defaultEventName})` : 'как в шапке (не выбрано)' }}
                </span>
              </div>
            </template>
          </v-tooltip>
          <v-btn
            v-if="!readonly"
            size="x-small"
            variant="text"
            color="primary"
            density="compact"
            prepend-icon="mdi-pencil-outline"
            class="event-inherited-btn flex-shrink-0"
            @click="emit('enable-event-per-item')"
          >
            Выбрать своё
          </v-btn>
        </div>
        <v-autocomplete
          v-else
          :model-value="item.event_id ?? null" :items="events || []" item-title="name" item-value="id"
          variant="outlined" density="compact" clearable hide-details
          :placeholder="defaultEventName ? `По умолчанию: ${defaultEventName}` : 'Не выбрано'"
          :class="['full-wrap-autocomplete', { 'has-selection': item.event_id != null }]"
          :disabled="readonly" no-data-text="У субсидии нет мероприятий"
          @update:model-value="(v: number | null) => emit('item-event-change', v ?? null)"
        >
          <template #selection="{ item: sel }">
            <span class="full-wrap-selection">{{ sel.raw?.name || sel.title }}</span>
          </template>
        </v-autocomplete>
      </div>
    </div>

    <!-- Строка 2: Тип (150px) | Страна (150px) | Характеристики ТЗ (1fr) -->
    <div class="stage-common-grid-row2">
      <div class="ref-field-group">
        <div class="ref-field-label">Тип</div>
        <v-select
          v-model="item.item_type"
          :items="allowedItemTypes.map(t => ({ value: t, title: t.charAt(0).toUpperCase() + t.slice(1) }))"
          item-title="title" item-value="value" density="compact" variant="outlined" hide-details
          :disabled="readonly || !!itemForm || !!(rowItemFormChoices && rowItemFormChoices.length)"
          @update:model-value="(v: string) => emit('item-type-change', v)"
        />
      </div>
      <div class="ref-field-group">
        <div class="ref-field-label">Страна</div>
        <v-text-field v-model="item.country_origin" density="compact" variant="outlined" hide-details placeholder="РФ" :disabled="readonly" />
      </div>
      <div class="ref-field-group">
        <div class="ref-field-label">Характеристики (ТЗ) этой позиции</div>
        <v-textarea
          v-model="item.tz_description" density="compact" variant="outlined" hide-details rows="1" max-rows="5" auto-grow
          class="tz-compact-textarea"
          :placeholder="item._description || 'Характеристики не заданы'" :disabled="readonly"
        />
        <div
          v-if="isTzFromCatalog(item) || ((item.tz_description || '').trim() && item._description) || (item.product_id && item.id && tzTextsDiffer(item.tz_description, item._description))"
          class="d-flex align-center ga-2 mt-1 flex-wrap"
        >
          <span v-if="isTzFromCatalog(item)" class="stage-common-muted text-caption">показано из каталога товара</span>
          <v-btn v-if="(item.tz_description || '').trim() && item._description" size="x-small" variant="text" color="primary"
            density="compact" prepend-icon="mdi-restore" :disabled="readonly" @click="resetTzToCatalog(item)">
            вернуть из каталога
          </v-btn>
          <v-btn v-if="item.product_id && item.id && tzTextsDiffer(item.tz_description, item._description)" size="x-small"
            variant="text" color="teal" density="compact" prepend-icon="mdi-upload-outline" :disabled="readonly" @click="emit('open-propose-dialog', item)">
            предложить в каталог
          </v-btn>
        </div>
      </div>
    </div>

    <!-- Строка 3 (авансовый отчёт): бухгалтерские коды ОКПД2, КОСГУ, Счёт дебета (АО-1) -->
    <ItemAccountingCodesBar
      v-if="isAdvanceReport || isAdvance"
      :item="item"
      :purchase-id="purchaseId"
      :readonly="readonly"
      :can-edit-codes="canEditAccountingCodes"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import FeoTreeSelect from '@/components/items/FeoTreeSelect.vue'
import FeoPlannedItemsSelect from '@/components/items/FeoPlannedItemsSelect.vue'
import ItemAccountingCodesBar from '@/components/items/ItemAccountingCodesBar.vue'
import type { Contractor, EventOption } from '@/components/items/types'
import type { FeoNode } from '@/composables/useFeoLeaves'
import type { FeoPlanSelection, FeoPlanPosition } from '@/composables/useFeoPlannedResiduals'
import type { FeoMatchCandidate } from '@/composables/useFeoPlanMatching'
import type { ItemFormCode } from '@/utils/itemAmounts'
import { formatMoneyInput, formatPlanResidual } from '@/utils/numberFormat'
import { isItemFeoCategoryLocked, feoLockChipLabel, FEO_CATEGORY_LOCKED_HINT, isWishItemCategoryLockedByPlan, hasFeoBinding } from '@/utils/feoItemLock'
import { isTzFromCatalog, resetTzToCatalog, tzTextsDiffer } from '@/utils/itemTz'

const props = defineProps<{
  item: any
  idx: number
  readonly: boolean
  feoReadonly: boolean
  tzDisabled: boolean
  isAdvance: boolean
  isAdvanceReport?: boolean
  canEditAccountingCodes?: boolean
  showContractorColumn: boolean
  contractors: Contractor[]
  contractorLookupLoading: boolean
  contractorFilter: (value: string, query: string, item?: any) => boolean
  contractorNameById: (cid: number | null | undefined) => string
  events?: EventOption[]
  defaultEventId?: number | null
  eventPerItem?: boolean
  allowedItemTypes: string[]
  itemForm?: ItemFormCode | null
  rowItemFormChoices?: ItemFormCode[] | null
  feoNodes: FeoNode[]
  feoLeaves: any[]
  nodeAmounts?: Record<number, { budget: number; free: number }> | null
  feoPerItem?: boolean
  feoPlannedPerItem?: boolean
  allowPerItemPlan?: boolean
  defaultFeoCategoryId?: number | null
  effectiveCategoryId: number | null
  isWishStage?: boolean
  isOverBudget: boolean
  overBudgetDelta: number
  isFeoMissing: boolean
  plannedItems?: any[]
  plannedSelection: FeoPlanSelection | null
  candidates?: FeoMatchCandidate[]
  pendingByPlannedItem?: Record<number, number> | null
  pendingItemsByPlannedItem?: Record<number, { name: string; quantity: number | null; unit: string | null; amount: number }[]> | null
  purchaseId?: number | null
  wishId?: number | null
  subsidyId?: number | null
  subsidyName?: string | null
  plan?: FeoPlanPosition | null
  planExcess?: { plan: FeoPlanPosition; qtyOver: boolean; priceOver: boolean; totalOver: boolean } | null
  categoryResidual?: { canViewBudget: boolean; alreadyPlanned: number | null; unlinkedActual: number | null; feoBudget: number | null; residualBeforeItem: number | null; residualWithItem: number | null; hasItemTotal: boolean; excessAmount: number | null } | null
  fmtRub: (v: number | null | undefined) => string
  formatNumber: (v: number | null | undefined) => string
}>()

const emit = defineEmits<{
  'contractor-search-input': [search: string]
  'item-contractor-select': [val: Contractor | null]
  'open-contractor-quick-create': []
  'item-event-change': [val: number | null]
  'enable-event-per-item': []
  'item-type-change': [val: string]
  'item-feo-change': [val: number | null]
  'item-planned-change': [val: FeoPlanSelection | null]
  'item-pick-unallocated': [parentId: number | null]
  'planned-item-created': []
  'planned-item-deleted': []
  'open-propose-dialog': [item: any]
}>()

const selectedContractor = computed(() =>
  props.item.contractor_id ? props.contractors.find(c => c.id === props.item.contractor_id) || null : null
)
const defaultEventName = computed(() =>
  props.defaultEventId != null ? (props.events || []).find(e => e.id === props.defaultEventId)?.name || '' : ''
)
const showFeoTreeRow = computed(() =>
  !!(props.feoPerItem || (props.item.from_plan && props.item.feo_category_id != null && props.item.feo_category_id !== props.defaultFeoCategoryId))
)
const feoLockTooltip = computed(() =>
  (isItemFeoCategoryLocked(props.item) || isWishItemCategoryLockedByPlan(props.item, !!props.isWishStage)) ? FEO_CATEGORY_LOCKED_HINT : null
)
const planSummaryText = computed(() => {
  const p = props.plan
  if (!p) return ''
  const parts: string[] = []
  if (p.planned_quantity != null) parts.push(`${props.formatNumber(p.planned_quantity)}${p.unit ? ' ' + p.unit : ''}`)
  if (p.unit_price != null) parts.push(`${formatMoneyInput(p.unit_price)} ₽`)
  return parts.length ? `План: ${parts.join(' · ')}` : ''
})
const compactResidualBadgeText = computed(() => {
  const info = props.categoryResidual
  if (!info || !info.canViewBudget) return ''
  const val = info.hasItemTotal ? info.residualWithItem : info.residualBeforeItem
  if (val == null) return ''
  return val < 0
    ? `Превышение ФЭО: ${props.fmtRub(Math.abs(val))}`
    : `Остаток ФЭО: ${props.fmtRub(val)}`
})
const categoryPlanResidual = computed(() => {
  const info = props.categoryResidual
  if (!info || info.residualBeforeItem == null) return null
  if (info.hasItemTotal) {
    return formatPlanResidual(info.residualWithItem, { label: 'Остаток от финансирования по ФЭО с учётом этой закупки', negativeLabel: 'Превышение над финансированием по ФЭО с учётом этой закупки' })
  }
  return formatPlanResidual(info.residualBeforeItem, { label: 'Остаток от финансирования по ФЭО', negativeLabel: 'Превышение над финансированием по ФЭО' })
})
const categoryExcessLabel = computed(() => {
  const info = props.categoryResidual
  if (!info || info.canViewBudget || info.excessAmount == null) return null
  return formatPlanResidual(-info.excessAmount, { negativeLabel: 'Эта позиция выходит за статью на' })
})
</script>

<style scoped>
.stage-common-panel { background: rgb(var(--v-theme-surface)); color: rgba(var(--v-theme-on-surface), 0.87); border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity)); border-radius: 4px; }
.v-theme--dark .stage-common-panel { background: #141820; color: #e5e7eb; border-color: rgba(255, 255, 255, 0.12); }
.stage-common-panel :deep(.v-field) { border-radius: 4px !important; }
.stage-common-panel :deep(.v-field__outline__start) { border-radius: 4px 0 0 4px !important; }
.stage-common-panel :deep(.v-field__outline__end) { border-radius: 0 4px 4px 0 !important; }
.v-theme--dark .stage-common-panel :deep(.v-field) { background: #0f131a; }
.v-theme--dark .stage-common-panel :deep(.v-field:not(.v-field--focused):not(.v-field--error) .v-field__outline) { color: rgba(255, 255, 255, 0.12); --v-field-border-opacity: 1; }
.stage-common-header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px 16px; }
.stage-common-header__left, .stage-common-header__right { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 10px; }
.stage-common-title { font-size: 12px; font-weight: 700; letter-spacing: 0.02em; text-transform: uppercase; color: rgba(var(--v-theme-on-surface), 0.87); }
.v-theme--dark .stage-common-title { color: #e5e7eb; }
.stage-common-muted { color: rgba(var(--v-theme-on-surface), 0.6); }
.v-theme--dark .stage-common-muted { color: #94a3b8; }
.stage-common-plan-strong { color: rgba(var(--v-theme-on-surface), 0.87); font-weight: 600; }
.v-theme--dark .stage-common-plan-strong { color: #e5e7eb; }
.stage-common-plan-inline :deep(.feo-planned-select) { margin-top: 0; }
.stage-common-plan-inline :deep(.feo-tree-row) { padding: 0; min-height: 0; background: transparent; }
.stage-common-plan-picker { min-width: 240px; max-width: 420px; }
.stage-common-grid-row1 { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); gap: 12px; align-items: start; }
.stage-common-grid-row2 { display: grid; grid-template-columns: 150px 150px minmax(0, 1fr); gap: 12px; align-items: start; }
@media (max-width: 959.98px) {
  .stage-common-grid-row1, .stage-common-grid-row2 { grid-template-columns: 1fr; }
}
.ref-field-label { font-size: 11px; line-height: 1.2; margin-bottom: 4px; color: rgba(var(--v-theme-on-surface), 0.62); }
.v-theme--dark .ref-field-label { color: #94a3b8; }
.ref-field-group :deep(.v-input:not(.v-textarea)) { --v-input-control-height: 36px; --v-field-padding-top: 0px; --v-field-padding-bottom: 0px; }
.ref-field-group :deep(.v-input:not(.v-textarea) .v-field) { min-height: 36px !important; }
.ref-field-group :deep(.v-input:not(.v-textarea):not(.full-wrap-autocomplete) .v-field) { height: 36px !important; }
.ref-field-group :deep(.v-input:not(.v-textarea):not(.full-wrap-autocomplete) .v-field__input) { min-height: 36px !important; height: 36px !important; padding-top: 0 !important; padding-bottom: 0 !important; align-items: center; font-size: 13px; }
.ref-field-group :deep(.v-select .v-select__selection-text), .ref-field-group :deep(.v-input:not(.v-textarea) input) { font-size: 13px; }
.event-empty-box, .event-inherited-box { min-height: 36px; height: 36px; padding: 0 10px 0 12px; border-radius: 4px; background: rgba(var(--v-theme-on-surface), 0.03); border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity)); color: rgba(var(--v-theme-on-surface), 0.87); }
.v-theme--dark .event-empty-box, .v-theme--dark .event-inherited-box { background: #0f131a; border-color: rgba(255, 255, 255, 0.12); color: #e5e7eb; }
.event-inherited-text { min-width: 0; flex: 1 1 auto; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.event-inherited-btn { flex-shrink: 0; border-radius: 3px !important; }
.tz-compact-textarea { --v-input-padding-top: 0px; }
.tz-compact-textarea :deep(.v-field) { --v-input-control-height: 36px; --v-field-padding-top: 8px; --v-field-padding-bottom: 8px; --v-field-padding-start: 10px; --v-field-padding-end: 10px; --v-field-input-padding-top: 0; --v-field-input-padding-bottom: 0; min-height: 36px !important; }
.tz-compact-textarea :deep(.v-field__input) { min-height: 36px !important; padding: 8px 10px !important; font-size: 13px !important; line-height: 1.35 !important; -webkit-mask-image: none; mask-image: none; }
.tz-compact-textarea :deep(textarea) { min-height: 36px !important; padding: 8px 10px !important; font-size: 13px !important; line-height: 1.35 !important; overflow: hidden !important; resize: none !important; }
.full-wrap-autocomplete :deep(.v-field__input) { flex-wrap: wrap; height: auto; min-height: 36px !important; padding-top: 4px !important; padding-bottom: 4px !important; align-items: center; font-size: 13px; }
.full-wrap-autocomplete.has-selection :deep(.v-field:not(.v-field--focused) input) { flex: 0 0 2px; width: 2px; min-width: 2px; opacity: 0; padding: 0; }
.full-wrap-autocomplete :deep(.v-autocomplete__selection) { max-width: 100%; margin: 2px 0; }
.full-wrap-selection { white-space: normal; word-break: break-word; line-height: 1.3; font-size: 12px; }
</style>
