<template>
  <div class="stage-common-panel pa-3 mb-2 rounded border bg-white">
    <!-- Верхняя мини-строка -->
    <div class="d-flex align-center justify-space-between flex-wrap ga-2 mb-2">
      <div class="d-flex align-center flex-wrap ga-2">
        <span class="text-caption font-weight-bold text-medium-emphasis text-uppercase d-inline-flex align-center ga-1">
          <v-icon size="14">mdi-card-text-outline</v-icon>
          Общие реквизиты позиции
        </span>
        <v-chip v-if="item.receipt_id" size="x-small" variant="tonal" color="secondary" prepend-icon="mdi-receipt">
          из чека #{{ item.receipt_id }}
        </v-chip>
        <span v-if="item.needed_date" class="text-caption text-medium-emphasis d-inline-flex align-center ga-1">
          <v-icon size="13">mdi-calendar-clock</v-icon>
          {{ item.needed_date }}
        </span>
      </div>

      <div class="d-flex align-center flex-wrap ga-3">
        <div v-if="planSummaryText" class="text-caption"
          :class="planExcess?.qtyOver || planExcess?.priceOver ? 'text-error font-weight-bold' : 'text-medium-emphasis'">
          {{ planSummaryText }}
        </div>
        <div v-if="feoPlannedPerItem || allowPerItemPlan || hasFeoBinding(item)"
          :data-field="`item-feo-planned-select-${item._uid ?? idx}`" class="stage-common-plan-picker">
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
    </div>

    <!-- Построчная категория ФЭО и подсказки по статье -->
    <div v-if="showFeoTreeRow || categoryResidual?.canViewBudget || categoryExcessLabel" class="d-flex align-start flex-wrap ga-3 mb-2">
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
      <div v-if="categoryResidual?.canViewBudget" class="text-caption plan-hint" style="min-width:240px">
        <div class="text-medium-emphasis">Занято по статье: {{ formatNumber(categoryResidual.alreadyPlanned) }} ₽</div>
        <div v-if="(categoryResidual.unlinkedActual ?? 0) > 0" class="text-medium-emphasis"
          title="Проверьте, не забыли ли привязать эти позиции к плановым — иначе сумма может задваиваться">
          в том числе не привязано к плану: {{ formatNumber(categoryResidual.unlinkedActual) }} ₽
        </div>
        <div v-if="categoryResidual.feoBudget != null" class="text-medium-emphasis">Финансирование по ФЭО: {{ formatNumber(categoryResidual.feoBudget) }} ₽</div>
        <div v-if="categoryPlanResidual" :class="categoryPlanResidual.cssClass || 'text-medium-emphasis'">{{ categoryPlanResidual.text }}</div>
      </div>
      <div v-else-if="categoryExcessLabel" class="text-caption plan-hint" :class="categoryExcessLabel.cssClass">{{ categoryExcessLabel.text }}</div>
    </div>

    <!-- Ряд 1: Контрагент (~60%) + Мероприятие (~40%) -->
    <v-row dense class="mb-1">
      <v-col cols="12" md="7">
        <v-autocomplete
          v-if="showContractorColumn"
          :model-value="selectedContractor" :items="contractors" item-title="name" item-value="id" return-object
          variant="outlined" density="compact" clearable auto-select-first hide-details
          label="Контрагент (организация)" placeholder="Поставщик. Поиск по названию или ИНН..."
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
        <div v-else class="d-flex align-center ga-2 flex-wrap py-1">
          <span class="text-caption text-medium-emphasis">Контрагент:</span>
          <v-chip v-if="item.contractor_id && contractorNameById(item.contractor_id)" size="small" color="info" variant="tonal"
            prepend-icon="mdi-store" style="white-space:normal;height:auto;padding:4px 8px">
            {{ contractorNameById(item.contractor_id) }}
          </v-chip>
          <span v-else class="text-caption text-medium-emphasis">—</span>
        </div>
      </v-col>

      <v-col cols="12" md="5">
        <div v-if="!(events && events.length)" class="d-flex align-center ga-2 py-2 text-medium-emphasis">
          <v-icon size="16" color="info">mdi-calendar-blank-outline</v-icon>
          <span class="text-caption">Для текущей субсидии разделение на мероприятия не предусмотрено</span>
        </div>
        <div
          v-else-if="!eventPerItem"
          class="d-flex align-center justify-space-between ga-2 px-3 py-2 rounded border bg-grey-lighten-5"
        >
          <div class="text-caption">
            <span class="text-medium-emphasis">Мероприятие: </span>
            <span class="font-weight-medium">
              {{ defaultEventName ? `как в шапке (${defaultEventName})` : 'как в шапке (не выбрано)' }}
            </span>
          </div>
          <v-btn
            v-if="!readonly"
            size="x-small"
            variant="text"
            color="primary"
            density="compact"
            prepend-icon="mdi-pencil-outline"
            @click="emit('enable-event-per-item')"
          >
            Выбрать своё
          </v-btn>
        </div>
        <v-autocomplete
          v-else
          :model-value="item.event_id ?? null" :items="events || []" item-title="name" item-value="id"
          variant="outlined" density="compact" clearable hide-details label="Мероприятие"
          :placeholder="defaultEventName ? `По умолчанию: ${defaultEventName}` : 'Не выбрано'"
          :class="['full-wrap-autocomplete', { 'has-selection': item.event_id != null }]"
          :disabled="readonly" no-data-text="У субсидии нет мероприятий"
          @update:model-value="(v: number | null) => emit('item-event-change', v ?? null)"
        >
          <template #selection="{ item: sel }">
            <span class="full-wrap-selection">{{ sel.raw?.name || sel.title }}</span>
          </template>
        </v-autocomplete>
      </v-col>
    </v-row>

    <!-- Ряд 2: Тип (2) + Страна (2) + Характеристики ТЗ (8) -->
    <v-row dense class="mt-1">
      <v-col cols="12" md="2">
        <v-select
          v-model="item.item_type"
          :items="allowedItemTypes.map(t => ({ value: t, title: t.charAt(0).toUpperCase() + t.slice(1) }))"
          item-title="title" item-value="value" density="compact" variant="outlined" label="Тип" hide-details
          :disabled="readonly || !!itemForm || !!(rowItemFormChoices && rowItemFormChoices.length)"
          @update:model-value="(v: string) => emit('item-type-change', v)"
        />
      </v-col>
      <v-col cols="12" md="2">
        <v-text-field v-model="item.country_origin" density="compact" variant="outlined" hide-details label="Страна" placeholder="РФ" :disabled="readonly" />
      </v-col>
      <v-col cols="12" md="8">
        <v-textarea
          v-model="item.tz_description" density="compact" variant="outlined" hide-details rows="2" max-rows="6" auto-grow
          label="Характеристики (ТЗ) этой позиции" :placeholder="item._description || 'Характеристики не заданы'" :disabled="readonly"
        />
        <div class="d-flex align-center ga-2 mt-1 flex-wrap">
          <span v-if="isTzFromCatalog(item)" class="text-caption text-medium-emphasis">показано из каталога товара</span>
          <v-btn v-if="(item.tz_description || '').trim() && item._description" size="x-small" variant="text" color="primary"
            density="compact" prepend-icon="mdi-restore" :disabled="readonly" @click="resetTzToCatalog(item)">
            вернуть из каталога
          </v-btn>
          <v-btn v-if="item.product_id && item.id && tzTextsDiffer(item.tz_description, item._description)" size="x-small"
            variant="text" color="teal" density="compact" prepend-icon="mdi-upload-outline" :disabled="readonly" @click="emit('open-propose-dialog', item)">
            предложить в каталог
          </v-btn>
        </div>
      </v-col>
    </v-row>

    <!-- Ряд 3 (авансовый отчёт): бухгалтерские коды ОКПД2, КОСГУ, Счёт дебета (АО-1) -->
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
  return parts.length ? `план: ${parts.join(' · ')}` : ''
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
.stage-common-panel { border-color: rgba(0, 0, 0, 0.14) !important; }
.stage-common-plan-picker { min-width: 240px; max-width: 420px; }
.full-wrap-autocomplete :deep(.v-field__input) { flex-wrap: wrap; height: auto; min-height: 36px; padding-top: 5px; padding-bottom: 5px; }
.full-wrap-autocomplete.has-selection :deep(.v-field:not(.v-field--focused) input) { flex: 0 0 2px; width: 2px; min-width: 2px; opacity: 0; padding: 0; }
.full-wrap-autocomplete :deep(.v-autocomplete__selection) { max-width: 100%; margin: 2px 0; }
.full-wrap-selection { white-space: normal; word-break: break-word; line-height: 1.3; font-size: 12px; }
</style>
