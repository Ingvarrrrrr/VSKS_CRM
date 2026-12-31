<template>
  <!-- Presentational large-card view — editable drop-in alternative to
       ItemsTableFlat for the flat/simple (wish + purchase non-stages) shape.
       Holds NO business state: all data comes in via props, all mutations leave
       via emits with the SAME names/payloads as ItemsTableFlat so the parent's
       handlers work unchanged. Used on mobile (forced) and via the desktop toggle. -->
  <div class="items-cards-view">
    <!-- Select-all header strip (mirrors the table's header checkbox) -->
    <div v-if="items.length" class="d-flex align-center ga-2 mb-2 px-1">
      <v-checkbox :model-value="allItemsSelected" density="compact" hide-details :rules="[]"
        :indeterminate="selectedItemIdxs.length > 0 && !allItemsSelected"
        :disabled="readonly"
        @update:model-value="(v: boolean | null) => emit('toggle-select-all', v)" />
      <span class="text-caption text-medium-emphasis">Выбрать все</span>
    </div>

    <template v-for="(row, rPos) in bodyRows" :key="row.header != null ? `gh-${rPos}` : (items[row.idx!]?._uid ?? row.idx)">
    <div v-if="row.header != null" class="items-group-header-card d-flex align-center ga-1 px-2 py-1 mb-2"
      :class="row.level === 2 ? 'items-group-header-card--type ml-4' : ''">
      <v-icon size="14">{{ row.level === 2 ? 'mdi-shape-outline' : 'mdi-folder-outline' }}</v-icon>
      <span class="font-weight-bold" style="font-size:12px">{{ row.header }}</span>
      <span class="text-medium-emphasis" style="font-size:11px">{{ row.count }} поз. · {{ fmtRub(row.sum || 0) }}</span>
    </div>
    <template v-else>
    <v-card
      v-for="{ item, idx } in [{ item: items[row.idx!], idx: row.idx! }]"
      :key="item._uid ?? idx"
      :id="`item-row-${item._uid ?? idx}`"
      variant="outlined"
      class="mb-3 item-card"
      :class="{ 'cv-card': virtualize }"
    >
      <!-- Split (top-right, absolute, next to delete) — владелец 2026-08-18:
           разбивка позиции по разным категориям ФЭО. Только для закупок
           (supportsSplit), не для заявок (wish), от 2 единиц количества. Замок
           (владелец, 2026-09-20/21): позиция из заявки/плана — disabled с
           текстом itemFeoLockTooltip, как построчный пикер. -->
      <v-tooltip v-if="supportsSplit && !readonly && (item.quantity ?? 0) >= 2" :text="itemFeoLockTooltip(item) || 'Разбить по категориям ФЭО'" location="top">
        <template #activator="{ props: tip }">
          <v-btn v-bind="tip" icon="mdi-call-split" variant="text" size="small" color="primary"
            class="item-card-split" data-testid="split-item-btn"
            :disabled="isItemFeoCategoryLocked(item)"
            @click="emit('split-item', idx)" />
        </template>
      </v-tooltip>
      <!-- «Перенести в другую закупку заявки…» (владелец, замечание 2, правка
           2026-09-21) — см. докстринг в ItemsTableFlat.vue. -->
      <v-menu v-if="supportsSplit && !readonly && purchaseId != null && purchaseWishId != null" location="end top"
        @update:model-value="(v: boolean) => { if (v) emit('open-move-menu') }">
        <template #activator="{ props: menuProps }">
          <v-btn v-bind="menuProps" icon="mdi-swap-horizontal" variant="text" size="small" color="primary"
            class="item-card-move" title="Перенести в другую закупку заявки" data-testid="move-to-purchase-btn" />
        </template>
        <v-list density="compact" min-width="260">
          <v-list-item v-if="siblingPurchasesLoading" title="Загрузка…" disabled>
            <template #prepend><v-progress-circular indeterminate size="16" width="2" class="mr-2" /></template>
          </v-list-item>
          <template v-else>
            <v-list-item v-if="!(siblingPurchases || []).length" title="Других закупок в заявке нет" disabled />
            <v-list-item
              v-for="sp in siblingPurchases" :key="sp.id"
              :title="sp.label"
              :subtitle="sp.disabledReason || undefined"
              :disabled="sp.disabled"
              @click="emit('move-item-to-purchase', idx, sp.id)"
            />
          </template>
        </v-list>
      </v-menu>
      <!-- Delete (top-right, absolute) -->
      <v-btn v-if="!readonly" icon="mdi-delete-outline" variant="text" size="small" color="error"
        class="item-card-delete" @click="emit('remove-item', idx)" />

      <v-row no-gutters>
        <!-- LEFT: big photo + № + select -->
        <v-col cols="12" sm="4" md="3" class="pa-3 d-flex flex-column align-center">
          <div class="d-flex align-center justify-space-between w-100 mb-2">
            <v-chip size="x-small" variant="tonal" color="grey">№ {{ idx + 1 }}</v-chip>
            <v-checkbox :model-value="selectedItemIdxs.includes(idx)" density="compact" hide-details :rules="[]"
              :disabled="readonly"
              @update:model-value="(val: boolean | null) => emit('toggle-item-select', idx, val)" />
          </div>
          <v-img :src="item._photo_url" height="200" width="100%" :cover="false" rounded="lg" class="item-card-photo">
            <template #error>
              <div class="d-flex align-center justify-center fill-height bg-grey-lighten-4">
                <v-icon size="64" class="text-medium-emphasis">mdi-package-variant</v-icon>
              </div>
            </template>
            <template #placeholder>
              <div class="d-flex align-center justify-center fill-height bg-grey-lighten-4">
                <v-icon size="64" class="text-medium-emphasis">mdi-package-variant</v-icon>
              </div>
            </template>
          </v-img>
        </v-col>

        <!-- RIGHT: editable fields -->
        <v-col cols="12" sm="8" md="9" class="pa-3">
          <v-row dense>
            <!-- Name: InlineProductMatch + edit-product + confirm-match -->
            <v-col cols="12">
              <div class="d-flex align-center gap-1 pr-10">
                <InlineProductMatch
                  class="flex-grow-1"
                  style="min-width:240px"
                  :item-name="item.item_name"
                  :product-id="item.product_id"
                  :match-confirmed="item.match_confirmed"
                  :disabled="readonly"
                  @pick="(c: MatchCandidate) => emit('inline-match-pick', idx, c)"
                  @create-new="emit('inline-match-create-new', idx)"
                  @clear="emit('inline-match-clear', idx)"
                  @store-search="(q: string) => emit('inline-match-store-search', idx, q)"
                  @update:search-text="(txt: string) => emit('inline-match-search-text', idx, txt)"
                />
                <v-tooltip v-if="item.item_name" :text="item.product_id ? 'Редактировать товар в каталоге' : 'Создать товар в каталоге из этой позиции'" location="top">
                  <template #activator="{ props: tip }">
                    <v-btn v-bind="tip" icon="mdi-pencil-outline" size="x-small" variant="tonal"
                      color="teal" class="flex-shrink-0 ml-1" :disabled="readonly"
                      @click.stop="emit('open-quick-product-edit', item)" />
                  </template>
                </v-tooltip>
                <v-tooltip v-if="item.match_confirmed === false && item.product_id" text="Подтвердить, что товар из каталога определён правильно" location="top">
                  <template #activator="{ props: tip }">
                    <v-btn v-bind="tip" icon="mdi-check-bold" size="x-small" variant="tonal"
                      color="warning" class="flex-shrink-0 ml-1" :disabled="readonly"
                      @click.stop="emit('confirm-match', idx)" />
                  </template>
                </v-tooltip>
              </div>
            </v-col>

            <!-- Тип (+ ФЭО позиция under it, like the flat table) -->
            <v-col cols="12" sm="6">
              <!-- food-menu-editor.md: спец-форма принудительно ставит
                   item_type='услуга' — селектор блокируем. -->
              <v-select v-model="item.item_type"
                :items="allowedItemTypes.map(t => ({ value: t, title: t.charAt(0).toUpperCase() + t.slice(1) }))"
                item-title="title" item-value="value" density="compact" variant="outlined"
                :label="feoPerItem ? 'Тип / ФЭО *' : 'Тип'"
                hide-details :disabled="readonly || !!itemForm || !!(rowItemFormChoices && rowItemFormChoices.length)"
                @update:model-value="(v: string) => emit('item-type-change', idx, v)" />
              <!-- Владелец (26.09, закупка PEE-2026-00957 и 27.09, закупка РЕЕ-2026-00912):
                   «в каждом товаре должна быть указана привязка» к категории ФЭО —
                   ПОКАЗЫВАТЬ У КАЖДОЙ позиции с feo_category_id независимо от feoPerItem
                   (в т.ч. когда категория совпадает с шапкой — тогда компактно). Read-only
                   чип (тот же ItemFeoCategoryChip/feoNodes, что и
                   ItemsTableWish.vue/ItemsTableStages.vue/ItemsTableFlat.vue — второе
                   дерево не заводим). При feoPerItem=true ниже уже редактируемый
                   FeoTreeSelect — дублирования редактирования нет, чип здесь read-only. -->
              <div class="d-flex align-center flex-wrap ga-1 mt-1">
                <ItemFeoCategoryChip
                  v-if="item.feo_category_id != null"
                  :category-id="item.feo_category_id"
                  :nodes="feoNodes || []"
                  :locked="isItemFeoCategoryLocked(item) || isWishItemCategoryLockedByPlan(item, !!isWishStage)"
                />
                <ItemVehicleChipPicker
                  v-if="supportsVehicleBinding"
                  :vehicle-id="item.vehicle_id ?? null"
                  :vehicles="vehicles || []"
                  :loading="vehiclesLoading"
                  :readonly="readonly"
                  @open="emit('load-vehicles')"
                  @search="q => emit('search-vehicles', q)"
                  @change="vid => emit('item-vehicle-change', idx, vid)"
                />
              </div>
              <template v-if="feoPerItem">
                <v-tooltip :text="itemFeoLockTooltip(item) || ''" :disabled="!itemFeoLockTooltip(item)" location="top">
                  <template #activator="{ props: lockTip }">
                    <div v-bind="lockTip">
                      <FeoTreeSelect
                        :model-value="item.feo_node_id ?? item.feo_category_id"
                        :nodes="feoNodes"
                        :leaves="feoLeaves"
                        :plan-positions="plannedItems || []"
                        :node-amounts="nodeAmounts"
                        :readonly="feoReadonly || isItemFeoCategoryLocked(item) || isWishItemCategoryLockedByPlan(item, !!isWishStage)"
                        :error="isFeoMissing(item)"
                        class="mt-2"
                        :allow-unallocated="!!subsidyId"
                        :root-label="subsidyName"
                        @update:model-value="(v: number | null) => emit('item-feo-change', idx, v)"
                        @pick-unallocated="(parentId: number | null) => emit('item-pick-unallocated', idx, parentId)"
                      />
                    </div>
                  </template>
                </v-tooltip>
                <v-chip v-if="feoLockChipLabel(item, !!isWishStage)" size="x-small" variant="tonal" color="grey" class="mt-1" prepend-icon="mdi-lock-outline">
                  {{ feoLockChipLabel(item, !!isWishStage) }}
                </v-chip>
                <div v-if="isOverBudget(item)" class="text-caption text-warning d-flex align-center ga-1 mt-1">
                  <v-icon icon="mdi-alert-outline" size="12" />
                  <span style="font-size:11px">Превышение: {{ fmtRub(overBudgetDelta(item)) }}</span>
                </div>
              </template>
              <!-- F-PLAN: выбор плановой позиции плана закупок (Ур.5 ФЭО) для этой позиции.
                   category-id — узел каскада (лист или промежуточный), НЕ только feo_category_id;
                   владелец 2026-08-17: в общем режиме падает на defaultFeoCategoryId — категорию,
                   выбранную один раз в шапке заявки/закупки. -->
              <!-- Владелец (29.10.2026): видна всегда при hasFeoBinding(item), не только
                   в режиме feoPlannedPerItem/allowPerItemPlan — см. тот же предикат в
                   ItemsTableFlat.vue/ItemsTableStages.vue (ПРАВИЛО №6). -->
              <FeoPlannedItemsSelect
                v-if="feoPlannedPerItem || allowPerItemPlan || hasFeoBinding(item)"
                :readonly="feoReadonly || !(feoPlannedPerItem || allowPerItemPlan)"
                :model-value="plannedSelectionFor ? plannedSelectionFor(item) : null"
                :category-id="effectiveCategoryId(item)"
                :nodes="feoNodes" :items="plannedItems || []"
                :subsidy-id="subsidyId"
                :amount="item.total_price" dense class="mt-1"
                :pending-by-planned-item="pendingByPlannedItem"
                :pending-items-by-planned-item="pendingItemsByPlannedItem"
                :purchase-id="purchaseId"
                :wish-id="wishId"
                :candidates="itemCandidates ? itemCandidates(item) : undefined"
                :prefill="{ name: item.item_name, quantity: item.quantity, unit: item.unit, amount: item.total_price, unitPrice: item.unit_price, itemType: item.item_type, productId: item.product_id }"
                :is-advance="isAdvance"
                @update:model-value="(v) => emit('item-planned-change', idx, v)"
                @planned-item-created="emit('planned-item-created')"
                @planned-item-deleted="emit('planned-item-deleted')" />
            </v-col>

            <!-- item-forms-accommodation-transport.md: спец-форма позиции — переключатель
                 формы строки + поля формы вместо Кол-во/Ед./Цена ед. (Правило №5/№6,
                 ItemRowFormSwitch.vue, общий для Flat/Stages/Wish/ItemsCardsView). -->
            <v-col v-if="itemForm || (rowItemFormChoices && rowItemFormChoices.length)" cols="12">
              <div v-if="itemFormLabel" class="text-caption text-medium-emphasis mb-1">{{ itemFormLabel }}</div>
              <ItemRowFormSwitch
                :row-item-form-choices="rowItemFormChoices"
                :item-form="itemForm"
                :row-form="item.item_form"
                :fields="itemFormFields"
                :model-value="item.extra_attrs"
                :unit-price="item.unit_price"
                :disabled="readonly"
                @update:row-form="(v) => { item.item_form = v; emit('calc-item-total', idx) }"
                @update:model-value="(v) => { item.extra_attrs = v; emit('calc-item-total', idx) }"
                @update:unit-price="(v) => { item.unit_price = v; emit('calc-item-total', idx) }"
              />
            </v-col>
            <template v-else>
            <!-- Кол-во -->
            <v-col cols="6" sm="3">
              <v-text-field v-model.number="item.quantity" v-number-only type="number" density="compact"
                variant="outlined" label="Кол-во" hide-details :disabled="readonly"
                :class="{ 'tz-over-plan': planExcessFor?.(item)?.qtyOver }"
                @update:model-value="emit('calc-item-total', idx)" />
              <!-- Шаг 5 «ТЗ не дороже и не больше плана» (владелец, 2026-08-07) — раньше
                   этой подсказки на карточках не было вовсе (только в ItemsTableFlat/
                   ItemsTableStages), задача владельца 2026-08-21 «на мобильном подсветки
                   нет вовсе» устранена прокидыванием plan-for-item/plan-excess-for. -->
              <div v-if="planForItem?.(item)?.planned_quantity != null" class="text-caption plan-hint"
                :class="planExcessFor?.(item)?.qtyOver ? 'text-error font-weight-bold' : 'text-medium-emphasis'">
                план: {{ formatNumber(planForItem!(item)!.planned_quantity) }}{{ planForItem!(item)!.unit ? ' ' + planForItem!(item)!.unit : '' }}
              </div>
            </v-col>

            <!-- Ед. изм. -->
            <v-col cols="6" sm="3">
              <v-select
                v-model="item.unit" :items="unitSelectOptions(item.unit)" density="compact" variant="outlined"
                label="Ед. изм." hide-details :disabled="readonly"
                :error="!isOkeiUnit(item.unit)"
                :title="!isOkeiUnit(item.unit) ? 'Выберите единицу измерения из списка' : undefined"
              />
            </v-col>

            <!-- Цена ед. -->
            <v-col cols="6" sm="4">
              <!-- Владелец (14.10.2026), решение (в): цена позиции, ЗАГРУЖЕННОЙ
                   из плана (from_plan), — плановая, здесь тоже readonly с тем же
                   текстом/условием, что в ItemsTableFlat.vue/ItemsTableStages.vue
                   (isItemFeoCategoryLocked, ПРАВИЛО №6 — не копия условия). -->
              <v-tooltip :disabled="!isItemFeoCategoryLocked(item)" :text="PLAN_PRICE_LOCKED_HINT" location="top" max-width="280">
                <template #activator="{ props: tip }">
                  <v-text-field
                    v-bind="tip"
                    v-number-only
                    :model-value="moneyFieldDisplay(item, 'unit_price')"
                    density="compact" variant="outlined" label="Цена ед., ₽" hide-details
                    :disabled="readonly || isItemFeoCategoryLocked(item)"
                    :class="{ 'tz-over-plan': planExcessFor?.(item)?.priceOver }"
                    @update:model-value="(v: string) => { item.unit_price = moneyFieldOnInput(item, 'unit_price', v) as any; emit('calc-item-total', idx) }"
                    @blur="moneyFieldOnBlur(item, 'unit_price')"
                  />
                </template>
              </v-tooltip>
              <div v-if="planForItem?.(item)?.unit_price != null" class="text-caption plan-hint"
                :class="planExcessFor?.(item)?.priceOver ? 'text-error font-weight-bold' : 'text-medium-emphasis'">
                план: {{ formatMoneyInput(planForItem!(item)!.unit_price) }} ₽
              </div>
              <div v-else-if="planForItem?.(item)" class="text-caption plan-hint text-medium-emphasis">
                {{ UNIT_PRICE_NOT_FIXED_HINT }}
              </div>
              <PriceFreshnessStamp :price-meta="item._price_meta" />
              <AvgPriceHint v-if="item.product_id" :stats="avgPriceFor?.(item) ?? null" :readonly="readonly" @apply="emit('apply-avg-price', idx)" />
            </v-col>
            </template>

            <!-- Сумма (readonly) -->
            <v-col cols="6" sm="4">
              <v-text-field :model-value="formatMoneyInput(item.total_price)" readonly density="compact"
                variant="outlined" label="Сумма, ₽" hide-details bg-color="grey-lighten-4"
                :class="{ 'tz-over-plan': planExcessFor?.(item)?.totalOver }" />
              <template v-if="categoryResidualFor?.(item)?.canViewBudget">
                <div class="text-caption plan-hint text-medium-emphasis">
                  Занято по статье: {{ formatNumber(categoryResidualFor(item)!.alreadyPlanned) }} ₽
                </div>
                <div v-if="(categoryResidualFor(item)!.unlinkedActual ?? 0) > 0" class="text-caption plan-hint text-medium-emphasis"
                  title="Проверьте, не забыли ли привязать эти позиции к плановым — иначе сумма может задваиваться">
                  в том числе не привязано к плану: {{ formatNumber(categoryResidualFor(item)!.unlinkedActual) }} ₽
                </div>
                <!-- Владелец (2026-09-03): база превышения — сколько заложено ПО ФЭО. -->
                <div v-if="categoryResidualFor(item)!.feoBudget != null" class="text-caption plan-hint text-medium-emphasis">
                  Финансирование по ФЭО: {{ formatNumber(categoryResidualFor(item)!.feoBudget) }} ₽
                </div>
                <div v-if="categoryResidualFor(item)!.residualBeforeItem != null"
                  class="text-caption plan-hint"
                  :class="categoryPlanResidualDisplay(item)?.cssClass || 'text-medium-emphasis'">
                  {{ categoryPlanResidualDisplay(item)?.text }}
                </div>
              </template>
              <!-- Владелец (2026-09-03): без права feo_budget.view_leaf — только факт
                   и размер превышения (см. ItemsTableFlat.vue). -->
              <div v-else-if="categoryExcessOnlyDisplay(item)" class="text-caption plan-hint"
                :class="categoryExcessOnlyDisplay(item)!.cssClass">
                {{ categoryExcessOnlyDisplay(item)!.text }}
              </div>
              <div v-else-if="planForItem?.(item)?.planned_amount != null" class="text-caption plan-hint"
                :class="planExcessFor?.(item)?.totalOver ? 'text-error font-weight-bold' : 'text-medium-emphasis'">
                план: {{ formatNumber(planForItem!(item)!.planned_amount) }} ₽
              </div>
              <!-- Задача владельца (сессия 2026-08-21): plan_residual с сервера
                   (GET /api/purchases/{id}, контракт backend-агента) — показываем
                   только когда отрицательный (реальное превышение), тем же хелпером,
                   что и остальные места «остаток/превышение». -->
              <div v-if="itemPlanResidualDisplay(item)" class="text-caption plan-hint mt-1" :class="itemPlanResidualDisplay(item)!.cssClass">
                {{ itemPlanResidualDisplay(item)!.text }}
              </div>
            </v-col>

            <!-- Страна -->
            <v-col cols="12" sm="4">
              <v-text-field v-model="item.country_origin" density="compact"
                variant="outlined" label="Страна происхождения" hide-details placeholder="РФ" :disabled="readonly" />
            </v-col>

            <!-- Дата поставки (per-item, только при showNeededDate) -->
            <v-col v-if="showNeededDate" cols="12" sm="4">
              <v-text-field
                :model-value="item.needed_date ?? ''"
                type="date" density="compact" variant="outlined" label="Дата поставки" hide-details
                :disabled="readonly"
                @update:model-value="(e: string) => { item.needed_date = e || null; emit('items-changed') }"
              />
            </v-col>

            <!-- НДС (per_item only) — v-select, не v-combobox: см. комментарий про
                 «[object Object]» в ItemsTableFlat.vue (тот же дефект, тот же фикс). -->
            <v-col v-if="vatMode === 'per_item'" cols="6" sm="4">
              <v-select
                :model-value="item.vat_rate"
                :items="vatRateOptions"
                item-title="title" item-value="value"
                density="compact" variant="outlined" hide-details
                label="НДС" placeholder="НДС %" :disabled="readonly"
                @update:model-value="emit('vat-rate-change', idx, $event)" />
            </v-col>
            <!-- 2026-10-02: построчный флаг «НДС сверху» (per_item), см. ItemsTableFlat.vue.
                 3 состояния — путь назад в «как у закупки» (null). -->
            <v-col v-if="vatMode === 'per_item'" cols="12" sm="4" class="d-flex align-center">
              <v-btn-toggle
                :model-value="vatOnTopToTriState(item.vat_on_top)"
                density="compact" rounded="lg" mandatory
                :disabled="readonly"
                @update:model-value="(v: string) => emit('vat-on-top-change', idx, triStateToVatOnTop(v as any))"
              >
                <v-btn value="default" size="x-small">как у закупки</v-btn>
                <v-btn value="included" size="x-small">с НДС</v-btn>
                <v-btn value="on_top" size="x-small">сверху</v-btn>
              </v-btn-toggle>
            </v-col>

            <!-- Мероприятие (если у субсидии есть мероприятия) -->
            <v-col v-if="events && events.length" cols="12" sm="6">
              <v-autocomplete
                v-if="eventPerItem"
                :model-value="item.event_id ?? null"
                :items="events"
                item-title="name" item-value="id"
                variant="outlined" density="compact" clearable hide-details
                label="Мероприятие"
                :placeholder="defaultEventName ? `По умолчанию: ${defaultEventName}` : 'Не выбрано'"
                :class="['full-wrap-autocomplete', { 'has-selection': item.event_id != null }]"
                :disabled="readonly"
                @update:model-value="(v: number | null) => emit('item-event-change', idx, v ?? null)"
              >
                <template #selection="{ item: sel }">
                  <span class="full-wrap-selection">{{ sel.raw?.name || sel.title }}</span>
                </template>
              </v-autocomplete>
              <div
                v-else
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
            </v-col>

            <!-- Контрагент (advance_report mode only) -->
            <v-col v-if="showContractorColumn" cols="12">
              <v-autocomplete
                :model-value="item.contractor_id ? contractors.find(c => c.id === item.contractor_id) || null : null"
                :items="contractors" item-title="name" item-value="id" return-object
                variant="outlined" density="compact" clearable auto-select-first hide-details
                label="Контрагент" :custom-filter="contractorFilter" :loading="contractorLookupLoading[idx] === true"
                :class="['full-wrap-autocomplete', { 'has-selection': !!item.contractor_id }]"
                :menu-props="{ maxWidth: 640 }" placeholder="Поставщик. Поиск по названию или ИНН..."
                :disabled="readonly"
                @update:search="(s: string) => emit('contractor-search-input', idx, s)"
                @update:model-value="(v: Contractor | null) => emit('item-contractor-select', idx, v)"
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
                    title="Добавить контрагента" :disabled="readonly"
                    @click.stop="emit('open-contractor-quick-create', idx)" />
                </template>
                <template #no-data>
                  <v-list-item>
                    <v-alert type="info" density="compact" variant="tonal" class="text-caption ma-0">Введите ИНН (10 или 12 цифр) — данные подтянутся из ФНС автоматически.</v-alert>
                  </v-list-item>
                </template>
              </v-autocomplete>
              <div v-if="item.receipt_id" class="text-caption text-medium-emphasis mt-1 d-flex align-center gap-1">
                <v-icon size="12">mdi-receipt</v-icon>
                <span>из чека #{{ item.receipt_id }}</span>
              </div>
            </v-col>
          </v-row>
        </v-col>
      </v-row>
    </v-card>
    </template>
    </template>

    <div v-if="!items.length" class="text-center text-medium-emphasis py-6">
      Нет позиций. Нажмите «Добавить позицию».
    </div>

    <div v-if="items.length" class="d-flex justify-end pa-2 text-caption font-weight-bold">
      <span>НМЦД итого:&nbsp;</span>
      <span class="text-blue-darken-2">{{ totalNmck.toLocaleString('ru-RU') }} ₽</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useOkeiUnits } from '@/composables/useOkeiUnits'
import InlineProductMatch from '@/components/items/InlineProductMatch.vue'
import FeoTreeSelect from '@/components/items/FeoTreeSelect.vue'
import FeoPlannedItemsSelect from '@/components/items/FeoPlannedItemsSelect.vue'
import PriceFreshnessStamp from '@/components/items/PriceFreshnessStamp.vue'
import AvgPriceHint from '@/components/items/AvgPriceHint.vue'
import type { AvgPriceStats } from '@/utils/avgPrice'
import type { MatchCandidate } from '@/composables/useItemMatching'
import type { Contractor, EventOption, ProductLike, ItemsDisplayRow } from '@/components/items/types'
import type { FeoNode } from '@/composables/useFeoLeaves'
import type { FeoPlanSelection, FeoPlanPosition } from '@/composables/useFeoPlannedResiduals'
import type { FeoMatchCandidate } from '@/composables/useFeoPlanMatching'
import { formatPlanResidual, formatMoneyInput, moneyFieldDisplay, moneyFieldOnInput, moneyFieldOnBlur } from '@/utils/numberFormat'
import { UNIT_PRICE_NOT_FIXED_HINT, PLAN_PRICE_LOCKED_HINT } from '@/constants/planPriceLabels'
import { isItemFeoCategoryLocked, feoLockChipLabel, FEO_CATEGORY_LOCKED_HINT, isWishItemCategoryLockedByPlan, hasFeoBinding } from '@/utils/feoItemLock'
import ItemRowFormSwitch from '@/components/items/ItemRowFormSwitch.vue'
import ItemFeoCategoryChip from '@/components/purchase/ItemFeoCategoryChip.vue'
import ItemVehicleChipPicker, { type VehicleOptionItem } from '@/components/items/ItemVehicleChipPicker.vue'
import type { ItemFormCode, ItemFormField } from '@/utils/itemAmounts'
import { vatOnTopToTriState, triStateToVatOnTop } from '@/composables/useVatCalc'

const { isOkeiUnit, unitSelectOptions } = useOkeiUnits()

// EditorItem is structurally identical to the parent's; kept loose here since the
// parent owns the canonical definition and passes its own objects through.
type EditorItem = any

// Perf: only enable content-visibility virtualization above this row count so
// small lists render identically to before. Mirrors ItemsTableFlat's threshold.
const VIRT_THRESHOLD = 40

const props = defineProps<{
  items: EditorItem[]
  readonly: boolean
  // item-forms-accommodation-transport.md: форма позиций текущей закупки (null —
  // обычная закупка/заявка, поведение без изменений).
  itemForm?: ItemFormCode | null
  itemFormFields?: ItemFormField[]
  itemFormLabel?: string
  // «Проживание и питание» — см. ItemRowFormSwitch.vue.
  rowItemFormChoices?: ItemFormCode[] | null
  // Владелец (2026-08-19): согласующий заявки — состав заблокирован, но построчная
  // категория/плановая позиция ФЭО остаётся редактируемой. См. одноимённый проп в
  // PurchaseItemsEditor.vue и feoReadonly ниже.
  feoAttrsEditable?: boolean
  // Владелец (пакет 2, 22.10.2026, заявка №209) — см. одноимённый проп в
  // ItemsTableFlat.vue/PurchaseItemsEditor.vue: isWishStage=true расширяет
  // замок построчной категории ФЭО на ЛЮБУЮ позицию с feo_planned_item_id
  // (не только from_plan); для закупки поведение не меняется.
  isWishStage?: boolean
  allowedItemTypes: string[]
  vatMode: 'uniform' | 'per_item'
  feoPerItem: boolean
  // F-PLAN: разные плановые позиции плана закупок (Ур.5 ФЭО) для каждого товара
  feoPlannedPerItem?: boolean
  // Владелец (сессия 2026-08-17): показать построчный пикер/кнопку «Создать в плане
  // закупок» ДАЖЕ когда feoPerItem=false — см. PurchaseItemsEditor.vue.
  allowPerItemPlan?: boolean
  // Фолбэк категории для построчного FeoPlannedItemsSelect, когда у самой позиции
  // своей feo_node_id/feo_category_id нет (обычный случай в общем режиме).
  defaultFeoCategoryId?: number | null
  plannedItems?: any[]
  // F-PLAN2: производный выбор { kind, id } | null для FeoPlannedItemsSelect по
  // фактическим полям позиции — см. plannedSelectionFor() в PurchaseItemsEditor.vue.
  plannedSelectionFor?: (item: EditorItem) => FeoPlanSelection | null
  // Дефект 2/4 (владелец, 2026-09-16) — см. одноимённый проп в ItemsTableFlat.vue.
  itemCandidates?: (item: EditorItem) => FeoMatchCandidate[]
  // Авансовый отчёт (владелец, 30.09.2026) — см. одноимённый проп в
  // FeoPlannedItemsSelect.vue/PurchaseItemsEditor.vue.
  isAdvance?: boolean
  // Шаг 5 «ТЗ не дороже и не больше плана» (владелец, 2026-08-07) + задача владельца
  // (сессия 2026-08-21: «на мобильном подсветки "ТЗ дороже плана" нет вовсе») —
  // те же function-props, что уже прокинуты в ItemsTableFlat.vue/ItemsTableStages.vue
  // (см. одноимённые пропы + planForItem/planExcessFor в PurchaseItemsEditor.vue),
  // раньше сюда не передавались вовсе.
  planForItem?: (item: EditorItem) => FeoPlanPosition | null
  planExcessFor?: (item: EditorItem) => { plan: FeoPlanPosition; qtyOver: boolean; priceOver: boolean; totalOver: boolean } | null
  // Владелец (2026-08-26, заявка №45/Минтруд_2026) — см. одноимённый проп в
  // ItemsTableFlat.vue / categoryResidualFor в PurchaseItemsEditor.vue.
  categoryResidualFor?: (item: EditorItem) => {
    canViewBudget: boolean
    alreadyPlanned: number | null
    unlinkedActual: number | null
    feoBudget: number | null
    residualBeforeItem: number | null
    residualWithItem: number | null
    hasItemTotal: boolean
    excessAmount: number | null
  } | null
  // Жалоба владельца (сессия 2026-08-19): «выбрано/остаток» должны учитывать переключатели,
  // включённые ПРЯМО СЕЙЧАС в этой форме — см. pendingByPlannedItem в
  // PurchaseItemsEditor.vue / одноимённый проп в ItemsTableFlat.vue.
  pendingByPlannedItem?: Record<number, number> | null
  // Расшифровка «Кто расходует план» (владелец, 2026-08-20): та же карта, но со списком
  // самих позиций формы (имя/кол-во/сумма), не только суммой — см. одноимённый проп в
  // PurchaseItemsEditor.vue / FeoPlannedItemsSelect.vue.
  pendingItemsByPlannedItem?: Record<number, { name: string; quantity: number | null; unit: string | null; amount: number }[]> | null
  // Владелец (сессия 2026-08-19): «где эта корзиночка?» — корзинка построчного удаления
  // плановой позиции (FeoPlannedItemsSelect) нужна знать, «откуда удаляют», см. одноимённый
  // проп в FeoPlannedItemsSelect.vue / PurchaseItemsEditor.vue.
  purchaseId?: number | null
  // Дефект 2 (владелец, 2026-08-20): та же роль, что purchaseId выше, для формы заявки
  // (закупки ещё нет) — см. одноимённый проп в FeoPlannedItemsSelect.vue / PurchaseItemsEditor.vue.
  wishId?: number | null
  // «Перенести позиции в другую закупку заявки» (владелец, замечание 2, правка
  // 2026-09-21) — см. одноимённый проп в ItemsTableFlat.vue.
  purchaseWishId?: number | null
  siblingPurchases?: { id: number; label: string; disabled: boolean; disabledReason: string | null }[]
  siblingPurchasesLoading?: boolean
  // Владелец 2026-08-18: показать кнопку «Разбить» на карточке — только у закупок
  // (POST /purchases/{pid}/items/{item_id}/split не существует для заявок/wish-позиций).
  supportsSplit?: boolean
  showContractorColumn: boolean
  showNeededDate?: boolean
  events?: EventOption[]
  defaultEventId?: number | null
  eventPerItem?: boolean
  supportsVehicleBinding?: boolean
  vehicles?: VehicleOptionItem[]
  vehiclesLoading?: boolean
  contractors: Contractor[]
  contractorLookupLoading: Record<number, boolean>
  selectedItemIdxs: number[]
  allItemsSelected: boolean
  totalNmck: number
  feoLeaves: any[]
  feoNodes: FeoNode[]
  // Задача владельца 2026-08-06: остаток по каждому узлу дерева ФЭО — считается один
  // раз в родителе (см. composables/useFeoNodeAmounts), прокидывается в FeoTreeSelect.
  nodeAmounts?: Record<number, { budget: number; free: number }> | null
  subsidyId?: number | null
  subsidyName?: string | null
  unitOptions: string[]
  vatRateOptions: any[]
  // Pure helper / computed-bound function props supplied by the parent:
  isOverBudget: (item: EditorItem) => boolean
  overBudgetDelta: (item: EditorItem) => number
  isFeoMissing: (item: EditorItem) => boolean
  fmtRub: (v: number) => string
  formatNumber: (v: number | null | undefined) => string
  parseNumber: (v: string) => number | null
  contractorFilter: (value: string, query: string, item?: any) => boolean
  // См. ItemsTableStages.vue::avgPriceFor — тот же проп, тот же источник (Правило №6).
  avgPriceFor?: (item: EditorItem) => AvgPriceStats | null
  productPhotoSrc?: (p: ProductLike | null | undefined) => string | undefined
  // Optional grouped/filtered render order (see ItemsDisplayRow). When absent,
  // cards render in natural items[] order exactly as before.
  displayRows?: ItemsDisplayRow[] | null
}>()

const virtualize = computed(() => props.items.length > VIRT_THRESHOLD)
// См. feoAttrsEditable в defineProps выше — построчные ФЭО-контролы остаются
// кликабельными даже при readonly=true, если родитель явно это разрешил.
const feoReadonly = computed(() => props.readonly && !props.feoAttrsEditable)

// Замок категории (владелец, 2026-09-20) — см. докстринг в ItemsTableFlat.vue,
// тот же предикат/текст (utils/feoItemLock.ts, ПРАВИЛО №6).
function itemFeoLockTooltip(item: EditorItem): string | null {
  if (isItemFeoCategoryLocked(item) || isWishItemCategoryLockedByPlan(item, !!props.isWishStage)) {
    return FEO_CATEGORY_LOCKED_HINT
  }
  return null
}

// Дефект «РЕЕ-2026-00904» (владелец, 2026-09-02): протухший собственный feo_node_id
// позиции (от старой категории ФЭО) при ВЫКЛЮЧЕННОМ feoPerItem скоупил дерево
// плановых позиций на мёртвую категорию и закрывал единственный путь исправить
// расхождение. Правило обязано совпадать с _effectiveFeoCategoryId в
// PurchaseItemsEditor.vue: feoPerItem выключен → категория ШАПКИ, включён → своя
// категория позиции (с фолбэком на шапку).
function effectiveCategoryId(item: EditorItem): number | null {
  if (!props.feoPerItem) return props.defaultFeoCategoryId ?? null
  return item.feo_node_id ?? item.feo_category_id ?? props.defaultFeoCategoryId ?? null
}

// Задача владельца (сессия 2026-08-21): GET /api/purchases/{id} отдаёт на каждой
// позиции plan_residual (её собственный остаток плановой позиции, посчитанный
// сервером) — показываем ТОЛЬКО когда он отрицательный (реальное превышение), тем
// же хелпером formatPlanResidual, что и остальные места «остаток/превышение».
// item.plan_residual необязателен — у новых, ещё не сохранённых позиций его нет,
// блок тихо не рендерится (без заглушек).
function itemPlanResidualDisplay(item: EditorItem) {
  const r = (item as any)?.plan_residual
  if (r == null) return null
  const d = formatPlanResidual(r)
  return d.negative ? d : null
}

// Владелец (2026-08-26): та же логика, что categoryPlanResidualDisplay в
// ItemsTableFlat.vue/ItemsTableStages.vue — «Остаток на статье» до ввода суммы
// позиции, «Остаток на статье с учётом данной закупки» после.
function categoryPlanResidualDisplay(item: EditorItem) {
  const info = props.categoryResidualFor?.(item)
  if (!info || info.residualBeforeItem == null) return null
  if (info.hasItemTotal) {
    return formatPlanResidual(info.residualWithItem, {
      label: 'Остаток от финансирования по ФЭО с учётом этой закупки',
      negativeLabel: 'Превышение над финансированием по ФЭО с учётом этой закупки',
    })
  }
  return formatPlanResidual(info.residualBeforeItem, {
    label: 'Остаток от финансирования по ФЭО',
    negativeLabel: 'Превышение над финансированием по ФЭО',
  })
}

// Владелец (2026-09-03, повторно — «без прав видит только на сколько превысило
// статью его хотелка», НЕ состояние статьи целиком): та же логика, что
// categoryExcessOnlyDisplay в ItemsTableFlat.vue/ItemsTableStages.vue — excessAmount
// уже клипован суммой ЭТОЙ позиции, подпись явно называет «эту позицию».
function categoryExcessOnlyDisplay(item: EditorItem) {
  const info = props.categoryResidualFor?.(item)
  if (!info || info.canViewBudget || info.excessAmount == null) return null
  return formatPlanResidual(-info.excessAmount, { negativeLabel: 'Эта позиция выходит за статью на' })
}

const bodyRows = computed<ItemsDisplayRow[]>(() =>
  props.displayRows ?? props.items.map((_, i) => ({ idx: i }))
)
const defaultEventName = computed(() =>
  props.defaultEventId != null ? (props.events || []).find(e => e.id === props.defaultEventId)?.name || '' : ''
)

// Identical contract to ItemsTableFlat — same emit names & payload shapes so the
// parent handlers are wired unchanged.
const emit = defineEmits<{
  'toggle-select-all': [val: boolean | null]
  'toggle-item-select': [idx: number, val: boolean | null]
  'inline-match-pick': [idx: number, candidate: MatchCandidate]
  'inline-match-create-new': [idx: number]
  'inline-match-clear': [idx: number]
  'inline-match-search-text': [idx: number, text: string]
  'inline-match-store-search': [idx: number, query: string]
  'open-quick-product-edit': [item: EditorItem]
  'confirm-match': [idx: number]
  'calc-item-total': [idx: number]
  'vat-rate-change': [idx: number, v: any]
  'vat-on-top-change': [idx: number, v: boolean | null]
  'remove-item': [idx: number]
  'split-item': [idx: number]
  'open-move-menu': []
  'move-item-to-purchase': [idx: number, targetPurchaseId: number]
  'contractor-search-input': [idx: number, search: string]
  'item-contractor-select': [idx: number, val: Contractor | null]
  'open-contractor-quick-create': [idx: number]
  'item-feo-change': [idx: number, val: number | null]
  'item-planned-change': [idx: number, val: FeoPlanSelection | null]
  'item-pick-unallocated': [idx: number, parentId: number | null]
  'item-type-change': [idx: number, val: string]
  'item-event-change': [idx: number, val: number | null]
  'item-vehicle-change': [idx: number, val: number | null]
  'load-vehicles': []
  'search-vehicles': [q: string]
  'enable-event-per-item': []
  'items-changed': []
  'planned-item-created': []
  'planned-item-deleted': []
  'apply-avg-price': [idx: number]
}>()
</script>

<style scoped>
.item-card { position: relative; }
.item-card-delete {
  position: absolute;
  top: 4px;
  right: 4px;
  z-index: 2;
}
.item-card-split {
  position: absolute;
  top: 4px;
  right: 44px;
  z-index: 2;
}
.item-card-move {
  position: absolute;
  top: 4px;
  right: 84px;
  z-index: 2;
}
.item-card-photo { background: rgb(var(--v-theme-surface)); }

/* F-PIF2: soft-warning при превышении FEO плана */
.feo-over-budget :deep(.v-field) {
  background: rgba(255, 193, 7, 0.08);
  border-color: rgba(255, 193, 7, 0.5);
}
.feo-missing :deep(.v-field) {
  background: rgba(244, 67, 54, 0.06);
  border-color: rgba(244, 67, 54, 0.5);
}

/* Шаг 5 «ТЗ не дороже и не больше плана» (владелец, 2026-08-07) — та же подсветка,
   что ItemsTableFlat.vue/ItemsTableStages.vue; задача владельца (сессия 2026-08-21):
   «на мобильном подсветки "ТЗ дороже плана" нет вовсе», устранено прокидыванием
   plan-for-item/plan-excess-for сюда (см. PurchaseItemsEditor.vue). */
.tz-over-plan :deep(.v-field) {
  background: rgba(244, 67, 54, 0.08);
  border-color: rgb(244, 67, 54);
}
.plan-hint {
  line-height: 1.3;
  margin-top: 2px;
}

/* Perf: content-visibility virtualization for large lists (> VIRT_THRESHOLD),
   mirroring ItemsTableFlat. Browser skips layout/paint of offscreen cards;
   contain-intrinsic-size reserves an approximate card height so scroll stays
   stable. Applied only when items.length > threshold. */
.cv-card {
  content-visibility: auto;
  contain-intrinsic-size: auto 240px;
}

/* Группировка позиций по категориям/видам: полоски-заголовки групп */
.items-group-header-card {
  background: rgba(var(--v-theme-primary), 0.06);
  border-left: 3px solid rgba(var(--v-theme-primary), 0.5);
  border-radius: 4px;
}
.items-group-header-card--type {
  background: rgba(var(--v-theme-primary), 0.03);
  border-left-style: dashed;
}
.full-wrap-autocomplete :deep(.v-field__input) { flex-wrap: wrap; height: auto; min-height: 36px; padding-top: 5px; padding-bottom: 5px; }
.full-wrap-autocomplete.has-selection :deep(.v-field:not(.v-field--focused) input) { flex: 0 0 2px; width: 2px; min-width: 2px; opacity: 0; padding: 0; }
.full-wrap-autocomplete :deep(.v-autocomplete__selection) { max-width: 100%; margin: 2px 0; }
.full-wrap-selection { white-space: normal; word-break: break-word; line-height: 1.3; font-size: 12px; }
</style>
