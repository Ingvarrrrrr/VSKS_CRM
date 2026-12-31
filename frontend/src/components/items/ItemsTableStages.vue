<template>
  <!-- Presentational purchase-shape STAGES table (expand-row: ТЗ / Договор / Поставка).
       Holds NO business state — props in, events out. Parent owns localItems,
       localContractItems, expanded, every helper and every computed. The ТЗ sub-row
       mutates shared `item.*` objects directly via v-model (same pattern as Flat/Wish);
       contract (Договор) and delivery (Поставка) data is read via getContractItemFor()
       and written back via update-contract-field / contract-vat-change emits, so no
       contract-item state lives in this child.
       Extracted from PurchaseItemsEditor.vue (Layer 3). -->
  <div>
    <v-table density="compact">
      <thead>
        <tr>
          <th style="width:36px"></th>
          <th style="width:36px;padding:0 4px;text-align:center">
            <v-checkbox :model-value="allItemsSelected" density="compact" hide-details :rules="[]"
              :indeterminate="selectedItemIdxs.length > 0 && !allItemsSelected"
              @update:model-value="(v: boolean | null) => emit('toggle-select-all', v)" />
          </th>
          <th style="width:36px;text-align:center;font-size:12px" class="text-medium-emphasis">№</th>
          <th>Наименование</th>
          <th v-if="itemForm || (rowItemFormChoices && rowItemFormChoices.length)" colspan="2">{{ itemFormLabel || 'Форма позиции' }}</th>
          <template v-else>
            <th style="width:90px">Кол-во</th>
            <th style="width:110px">Цена, ₽</th>
          </template>
          <th style="width:120px">{{ (itemForm || (rowItemFormChoices && rowItemFormChoices.length)) ? 'Итого, ₽' : 'Сумма, ₽' }}</th>
          <th style="min-width:220px">Суммы стадий</th>
          <th style="width:48px">Матч</th>
          <th style="width:80px"></th>
        </tr>
      </thead>
      <tbody>
        <template v-for="(item, idx) in items" :key="item._uid ?? idx">
          <!-- Summary row -->
          <tr :id="`item-row-${item._uid ?? idx}`" class="summary-row" style="cursor:pointer" @click="emit('toggle-expand', idx)">
            <td style="width:36px;text-align:center">
              <div class="summary-cell-top justify-center">
                <v-btn
                  :icon="expanded[idx] ? 'mdi-chevron-up' : 'mdi-chevron-down'"
                  size="small" variant="text" density="compact"
                  @click.stop="emit('toggle-expand', idx)"
                />
              </div>
            </td>
            <td style="width:36px;padding:0 4px;text-align:center" @click.stop>
              <div class="summary-cell-top justify-center">
                <v-checkbox :model-value="selectedItemIdxs.includes(idx)" density="compact" hide-details :rules="[]"
                  @update:model-value="(val: boolean | null) => emit('toggle-item-select', idx, val)" />
              </div>
            </td>
            <td style="width:36px;text-align:center;font-size:12px;font-weight:500" class="text-medium-emphasis">
              <div class="summary-cell-top justify-center">{{ idx + 1 }}</div>
            </td>
            <td>
              <div class="summary-cell-top gap-1">
                <v-tooltip v-if="item._photo_url" location="right">
                  <template #activator="{ props: tip }">
                    <v-avatar v-bind="tip" size="28" rounded="sm" class="flex-shrink-0" style="overflow:hidden">
                      <img :src="item._photo_url" style="width:28px;height:28px;object-fit:cover;display:block" />
                    </v-avatar>
                  </template>
                  <img :src="item._photo_url" style="width:160px;height:160px;object-fit:cover;border-radius:8px;display:block" />
                </v-tooltip>
                <v-icon v-else size="20" class="flex-shrink-0 text-medium-emphasis">mdi-package-variant</v-icon>
                <span class="text-body-2" style="white-space:normal;line-height:1.3;word-break:break-word">{{ summaryName(idx) || '—' }}</span>
              </div>
              <!-- Владелец (26.09, закупка PEE-2026-00957 и 27.09, закупка РЕЕ-2026-00912):
                   «в каждом товаре должна быть указана привязка» к категории ФЭО —
                   ПОКАЗЫВАТЬ У КАЖДОЙ позиции с feo_category_id, в свёрнутой строке,
                   независимо от feoPerItem (в т.ч. когда категория совпадает с шапкой —
                   тогда компактно). При feoPerItem=true категория дополнительно
                   редактируется в развёрнутой строке — чип здесь read-only, дублирования
                   редактирования нет (см. ItemsTableWish.vue — тот же ItemFeoCategoryChip,
                   то же feoNodes, второе дерево не заводим). -->
              <div class="d-flex align-center flex-wrap ga-1">
                <ItemFeoCategoryChip
                  v-if="item.feo_category_id != null"
                  :category-id="item.feo_category_id"
                  :nodes="feoNodes || []"
                  :locked="isItemFeoCategoryLocked(item) || isWishItemCategoryLockedByPlan(item, !!isWishStage)"
                  class="mt-1"
                />
                <v-chip
                  v-if="item.item_type"
                  size="x-small"
                  variant="tonal"
                  :color="item.item_type === 'услуга' ? 'teal' : item.item_type === 'работа' ? 'indigo' : 'primary'"
                  class="mt-1"
                >
                  {{ item.item_type.charAt(0).toUpperCase() + item.item_type.slice(1) }}
                </v-chip>
                <v-tooltip v-if="eventNameFor(item)" :text="`Мероприятие: ${eventNameFor(item)}`" location="top" max-width="340">
                  <template #activator="{ props: tip }">
                    <v-chip
                      v-bind="tip"
                      size="x-small"
                      variant="tonal"
                      color="deep-purple"
                      prepend-icon="mdi-calendar-outline"
                      class="mt-1"
                      style="max-width:220px"
                    >
                      <span class="text-truncate">{{ eventNameFor(item) }}</span>
                    </v-chip>
                  </template>
                </v-tooltip>
                <ItemVehicleChipPicker
                  v-if="supportsVehicleBinding"
                  class="mt-1"
                  :vehicle-id="item.vehicle_id ?? null"
                  :vehicles="vehicles || []"
                  :loading="vehiclesLoading"
                  :readonly="readonly"
                  @open="emit('load-vehicles')"
                  @search="q => emit('search-vehicles', q)"
                  @change="vid => emit('item-vehicle-change', idx, vid)"
                />
              </div>
            </td>
            <!-- Баг 2026-10-01 (QA): эта ячейка — ЧИСТО текстовая (никаких интерактивных
                 детей, в отличие от соседних @click.stop колонок с v-text-field/чекбоксом),
                 но раньше несла @click.stop и тем самым «глотала» клик по строке — клик
                 именно по этой (широкой, colspan=2, визуально центральной) колонке НЕ
                 переключал expanded[idx], а остальная строка переключала. Пользователь,
                 кликая по этой колонке, чтобы свернуть строку перед переходом к следующей,
                 получал молчаливый no-op: строка оставалась развёрнутой, и следующий клик
                 по строке №2 ошибочно читался как клик «внутри всё ещё открытой» строки №1
                 — оттуда и баг «данные Питания попали в обе строки, Проживание пропало».
                 Клик здесь должен вести себя как клик по остальной части summary-row. -->
            <td v-if="itemForm || (rowItemFormChoices && rowItemFormChoices.length)" colspan="2" class="text-caption text-medium-emphasis" style="max-width:220px">
              <div class="summary-cell-top">{{ specSummary(item) || 'Разверните строку, чтобы заполнить' }}</div>
            </td>
            <template v-else>
            <td @click.stop>
              <v-tooltip :disabled="!tzFrozen || readonly" :text="tzFrozenTooltip" location="top" max-width="280">
                <template #activator="{ props: tip }">
                  <v-text-field v-bind="tip" v-model.number="item.quantity" v-number-only type="number" density="compact"
                    variant="outlined" hide-details class="summary-num-input"
                    :class="{ 'tz-over-plan': planExcessFor?.(item)?.qtyOver }"
                    :disabled="tzDisabled"
                    @update:model-value="emit('calc-item-total', idx)" />
                </template>
              </v-tooltip>
            </td>
            <td @click.stop>
              <v-tooltip
                :disabled="!(tzFrozen || isItemFeoCategoryLocked(item)) || readonly"
                :text="isItemFeoCategoryLocked(item) ? PLAN_PRICE_LOCKED_HINT : tzFrozenTooltip"
                location="top" max-width="280"
              >
                <template #activator="{ props: tip }">
                  <v-text-field
                    v-bind="tip"
                    v-number-only
                    :model-value="moneyFieldDisplay(item, 'unit_price')"
                    density="compact" variant="outlined" hide-details class="summary-num-input"
                    :class="{ 'tz-over-plan': planExcessFor?.(item)?.priceOver }"
                    :disabled="tzDisabled || isItemFeoCategoryLocked(item)"
                    @update:model-value="(v: string) => { item.unit_price = moneyFieldOnInput(item, 'unit_price', v) as any; emit('calc-item-total', idx) }"
                    @blur="moneyFieldOnBlur(item, 'unit_price')"
                  />
                </template>
              </v-tooltip>
              <v-tooltip v-if="compactMarketBadge(item)" :text="compactMarketBadge(item)!.tooltip" location="top" max-width="340">
                <template #activator="{ props: tip }">
                  <div v-bind="tip" class="text-caption text-medium-emphasis text-no-wrap mt-1" style="font-size:11px;line-height:1.2">
                    ≈ рын. {{ compactMarketBadge(item)!.priceText }}
                  </div>
                </template>
              </v-tooltip>
            </td>
            </template>
            <td class="font-weight-medium" style="font-size:12px;white-space:nowrap">
              <div class="summary-cell-top">
                {{ fmtRub(totalWithVat(item)) }}
                <v-tooltip v-if="planExcessFor?.(item)" location="top" max-width="280">
                  <template #activator="{ props: tip }">
                    <v-icon v-bind="tip" icon="mdi-alert-circle" color="error" size="14" class="ml-1" />
                  </template>
                  <span>ТЗ превышает план: {{ tzPlanExcessLabel(item) }}</span>
                </v-tooltip>
              </div>
            </td>
            <td>
              <div class="summary-cell-top d-flex ga-1 flex-wrap align-center">
                <span class="summary-stage-chip summary-stage-chip--tz">ТЗ: {{ stageTotals(idx).tz > 0 ? stageTotals(idx).tz.toLocaleString('ru-RU') + ' ₽' : '—' }}</span>
                <span class="summary-stage-chip summary-stage-chip--contract">Дог: {{ stageTotals(idx).dog > 0 ? stageTotals(idx).dog.toLocaleString('ru-RU') + ' ₽' : '—' }}</span>
                <span class="summary-stage-chip summary-stage-chip--delivery">Пост: {{ stageTotals(idx).delivery > 0 ? stageTotals(idx).delivery.toLocaleString('ru-RU') + ' ₽' : '—' }}</span>
              </div>
            </td>
            <td style="text-align:center">
              <div class="summary-cell-top justify-center">
                <v-tooltip v-if="item.match_confirmed === false && item.product_id" text="Fuzzy-match — требует подтверждения" location="top">
                  <template #activator="{ props: tip }">
                    <v-icon v-bind="tip" color="warning" icon="mdi-alert" size="small" />
                  </template>
                </v-tooltip>
                <v-icon v-else-if="item.product_id" color="success" icon="mdi-check" size="small" />
                <v-tooltip v-else-if="item.item_name" text="Позиция не привязана к каталогу — выберите товар или создайте новый" location="top">
                  <template #activator="{ props: tip }">
                    <v-icon v-bind="tip" color="warning" icon="mdi-alert" size="small" />
                  </template>
                </v-tooltip>
                <v-icon v-else color="grey" icon="mdi-minus" size="small" />
              </div>
            </td>
            <td @click.stop>
              <div class="summary-cell-top d-flex">
                <v-tooltip v-if="item.match_confirmed === false && item.product_id" text="Подтвердить матч" location="top">
                  <template #activator="{ props: tip }">
                    <v-btn v-bind="tip" icon="mdi-check-bold" size="x-small" variant="tonal"
                      color="warning" :disabled="readonly"
                      @click.stop="emit('confirm-match', idx)" />
                  </template>
                </v-tooltip>
                <!-- P1-B: кнопка перепривязки к каталогу -->
                <v-tooltip text="Изменить привязку к каталогу" location="top">
                  <template #activator="{ props: tip }">
                    <v-btn v-bind="tip" icon="mdi-link-variant-plus" size="x-small" variant="text"
                      color="teal" :disabled="readonly"
                      @click.stop="emit('open-repick-dialog', idx)" />
                  </template>
                </v-tooltip>
                <!-- Владелец 2026-08-18: разбивка позиции по разным категориям ФЭО.
                     Замок (владелец, 2026-09-20/21): позиция из заявки/плана —
                     disabled с текстом itemFeoLockTooltip, как построчный пикер. -->
                <v-tooltip v-if="!readonly && (item.quantity ?? 0) >= 2" :text="itemFeoLockTooltip(item) || 'Разбить по категориям ФЭО'" location="top">
                  <template #activator="{ props: tip }">
                    <v-btn v-bind="tip" icon="mdi-call-split" size="x-small" variant="text"
                      color="primary" data-testid="split-item-btn"
                      :disabled="isItemFeoCategoryLocked(item)"
                      @click.stop="emit('split-item', idx)" />
                  </template>
                </v-tooltip>
                <!-- «Перенести в другую закупку заявки…» (владелец, замечание 2,
                     правка 2026-09-21) — см. докстринг в ItemsTableFlat.vue. -->
                <v-menu v-if="!readonly && purchaseId != null && purchaseWishId != null" location="end top"
                  @update:model-value="(v: boolean) => { if (v) emit('open-move-menu') }">
                  <template #activator="{ props: menuProps }">
                    <v-btn v-bind="menuProps" icon="mdi-swap-horizontal" size="x-small" variant="text" color="primary"
                      title="Перенести в другую закупку заявки" data-testid="move-to-purchase-btn"
                      @click.stop />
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
                        @click.stop="emit('move-item-to-purchase', idx, sp.id)"
                      />
                    </template>
                  </v-list>
                </v-menu>
                <v-btn icon="mdi-delete-outline" variant="text" size="small" color="error"
                  :disabled="readonly"
                  @click.stop="emit('remove-item', idx)" />
              </div>
            </td>
          </tr>
          <!-- Expanded sub-rows (Вариант А: 3 логических блока) -->
          <tr v-if="expanded[idx]" class="stage-row-wrapper">
            <td colspan="10" style="padding:6px 10px 10px 48px">
              <!-- Блок 1: Общие реквизиты позиции -->
              <ItemStageCommonPanel
                :item="item"
                :idx="idx"
                :readonly="readonly"
                :feo-readonly="feoReadonly"
                :tz-disabled="tzDisabled"
                :is-advance="isAdvance"
                :is-advance-report="isAdvanceReport ?? isAdvance"
                :can-edit-accounting-codes="canEditAccountingCodes"
                :show-contractor-column="showContractorColumn"
                :contractors="contractors"
                :contractor-lookup-loading="contractorLookupLoading[idx] === true"
                :contractor-filter="contractorFilter"
                :contractor-name-by-id="contractorNameById"
                :events="events"
                :default-event-id="defaultEventId"
                :event-per-item="eventPerItem"
                :allowed-item-types="allowedItemTypes"
                :item-form="itemForm"
                :row-item-form-choices="rowItemFormChoices"
                :feo-nodes="feoNodes"
                :feo-leaves="feoLeaves"
                :node-amounts="nodeAmounts"
                :feo-per-item="feoPerItem"
                :feo-planned-per-item="feoPlannedPerItem"
                :allow-per-item-plan="allowPerItemPlan"
                :default-feo-category-id="defaultFeoCategoryId"
                :effective-category-id="effectiveCategoryId(item)"
                :is-wish-stage="isWishStage"
                :is-over-budget="isOverBudget(item)"
                :over-budget-delta="overBudgetDelta(item)"
                :is-feo-missing="isFeoMissing(item)"
                :planned-items="plannedItems"
                :planned-selection="plannedSelectionFor ? plannedSelectionFor(item) : null"
                :candidates="itemCandidates ? itemCandidates(item) : undefined"
                :pending-by-planned-item="pendingByPlannedItem"
                :pending-items-by-planned-item="pendingItemsByPlannedItem"
                :purchase-id="purchaseId"
                :wish-id="wishId"
                :subsidy-id="subsidyId"
                :subsidy-name="subsidyName"
                :plan="planForItem?.(item) ?? null"
                :plan-excess="planExcessFor?.(item) ?? null"
                :category-residual="categoryResidualFor?.(item) ?? null"
                :fmt-rub="fmtRub"
                :format-number="formatNumber"
                @contractor-search-input="(s) => emit('contractor-search-input', idx, s)"
                @item-contractor-select="(v) => emit('item-contractor-select', idx, v)"
                @open-contractor-quick-create="emit('open-contractor-quick-create', idx)"
                @item-event-change="(v) => emit('item-event-change', idx, v)"
                @enable-event-per-item="emit('enable-event-per-item')"
                @item-type-change="(v) => emit('item-type-change', idx, v)"
                @item-feo-change="(v) => emit('item-feo-change', idx, v)"
                @item-planned-change="(v) => emit('item-planned-change', idx, v)"
                @item-pick-unallocated="(pid) => emit('item-pick-unallocated', idx, pid)"
                @planned-item-created="emit('planned-item-created')"
                @planned-item-deleted="emit('planned-item-deleted')"
                @open-propose-dialog="openProposeDialog"
              />

              <!-- Блок 2: Таблица стадий ТЗ / Дог / Пост (6 просторных колонок) -->
              <v-table density="compact" class="nested-stages-table">
                <colgroup>
                  <col style="width:96px" />
                  <col />
                  <col style="width:220px" />
                  <col style="width:140px" />
                  <col v-if="showVatColumnsInExpandRow" style="width:255px" />
                  <col style="width:140px" />
                </colgroup>
                <thead>
                  <tr>
                    <th class="stage-col-stage">Стадия</th>
                    <th class="stage-col-name">Наименование</th>
                    <th class="stage-col-qty">Кол-во и Ед.</th>
                    <th class="stage-col-price">Цена ед., ₽</th>
                    <th v-if="showVatColumnsInExpandRow" class="stage-col-vat">НДС</th>
                    <th class="stage-col-total">{{ showVatColumnsInExpandRow ? 'Сумма с НДС, ₽' : 'Сумма, ₽' }}</th>
                  </tr>
                </thead>
                <tbody>
                  <!-- ТЗ sub-row -->
                  <tr class="stage-tz-row">
                    <td><span class="stage-badge stage-badge--tz">ТЗ</span></td>
                    <td>
                      <div class="stage-name-cell">
                        <div
                          class="feo-name-display stage-name-field"
                          :class="{ 'is-empty': !item.item_name, 'is-readonly': readonly }"
                          :title="item.item_name || ''"
                          @click="!readonly && emit('open-product-picker', idx)"
                        >{{ item.item_name || 'Нажмите для выбора...' }}</div>
                        <div class="stage-name-actions">
                          <v-btn v-if="item.item_name && !readonly" icon="mdi-close" size="x-small" variant="text"
                            class="flex-shrink-0" @click.stop="emit('clear-item', idx)" />
                          <v-tooltip v-if="item.item_name" :text="item.product_id ? 'Редактировать товар в каталоге' : 'Создать товар в каталоге из этой позиции'" location="top">
                            <template #activator="{ props: tip }">
                              <v-btn v-bind="tip" icon="mdi-pencil-outline" size="x-small" variant="tonal"
                                color="teal" class="flex-shrink-0" :disabled="readonly"
                                @click.stop="emit('open-quick-product-edit', item)" />
                            </template>
                          </v-tooltip>
                        </div>
                      </div>
                    </td>
                    <td v-if="itemForm || (rowItemFormChoices && rowItemFormChoices.length)" colspan="2"></td>
                    <template v-else>
                    <td>
                      <div class="stage-qty-unit-group">
                        <v-tooltip :disabled="!tzFrozen || readonly" :text="tzFrozenTooltip" location="top" max-width="280">
                          <template #activator="{ props: tip }">
                            <v-text-field v-bind="tip" v-model.number="item.quantity" v-number-only type="number" density="compact"
                              variant="outlined" hide-details class="stage-qty-input"
                              :class="{ 'tz-over-plan': planExcessFor?.(item)?.qtyOver }"
                              :disabled="tzDisabled"
                              @update:model-value="emit('calc-item-total', idx)" />
                          </template>
                        </v-tooltip>
                        <v-select
                          v-model="item.unit" :items="unitSelectOptions(item.unit)" density="compact" variant="outlined"
                          hide-details class="unit-select stage-unit-input" :disabled="readonly"
                          :error="!isOkeiUnit(item.unit)"
                          :title="!isOkeiUnit(item.unit) ? 'Выберите единицу измерения из списка' : (item.unit || undefined)"
                        />
                      </div>
                    </td>
                    <td>
                      <v-tooltip
                        :disabled="!(tzFrozen || isItemFeoCategoryLocked(item)) || readonly"
                        :text="isItemFeoCategoryLocked(item) ? PLAN_PRICE_LOCKED_HINT : tzFrozenTooltip"
                        location="top" max-width="280"
                      >
                        <template #activator="{ props: tip }">
                          <v-text-field
                            v-bind="tip"
                            v-number-only
                            :model-value="moneyFieldDisplay(item, 'unit_price')"
                            density="compact" variant="outlined" hide-details
                            class="stage-price-input"
                            :class="{ 'tz-over-plan': planExcessFor?.(item)?.priceOver }"
                            :disabled="tzDisabled || isItemFeoCategoryLocked(item)"
                            @update:model-value="(v: string) => { item.unit_price = moneyFieldOnInput(item, 'unit_price', v) as any; emit('calc-item-total', idx) }"
                            @blur="moneyFieldOnBlur(item, 'unit_price')"
                          />
                        </template>
                      </v-tooltip>
                    </td>
                    </template>
                    <!-- Колонка НДС: ставка + режим (в per_item) + сумма НДС -->
                    <td v-if="showVatColumnsInExpandRow">
                      <div class="d-flex align-center ga-2">
                        <v-select
                          :model-value="item.vat_rate"
                          :items="vatRateOptions"
                          item-title="title" item-value="value"
                          density="compact" variant="outlined" hide-details
                          class="vat-rate-select" style="min-width:118px;max-width:140px;flex:0 1 128px" :disabled="readonly"
                          placeholder="НДС %"
                          @update:model-value="emit('vat-rate-change', idx, $event)"
                        />
                        <span class="text-caption text-no-wrap flex-shrink-0 text-medium-emphasis mono-num">{{ fmtRub(vatAmount(item)) }}</span>
                      </div>
                      <v-btn-toggle
                        v-if="(vatMode || 'uniform') === 'per_item'"
                        :model-value="vatOnTopToTriState(item.vat_on_top)"
                        density="compact" mandatory class="vat-tri-toggle mt-1"
                        :disabled="readonly"
                        @update:model-value="(v: string) => emit('vat-on-top-change', idx, triStateToVatOnTop(v as any))"
                      >
                        <v-btn value="default" size="x-small">как у закупки</v-btn>
                        <v-btn value="included" size="x-small">с НДС</v-btn>
                        <v-btn value="on_top" size="x-small">сверху</v-btn>
                      </v-btn-toggle>
                    </td>
                    <td class="stage-col-total text-caption font-weight-semibold mono-num">{{ fmtRub(totalWithVat(item)) }}</td>
                  </tr>
                  <tr v-if="itemForm || (rowItemFormChoices && rowItemFormChoices.length)" class="stage-tz-row item-form-row">
                    <td></td>
                    <td :colspan="(showVatColumnsInExpandRow ? 6 : 5) - 1">
                      <ItemRowFormSwitch
                        :row-item-form-choices="rowItemFormChoices"
                        :item-form="itemForm"
                        :row-form="item.item_form"
                        :fields="itemFormFields"
                        :model-value="cleanExtra(item.extra_attrs)"
                        :unit-price="item.unit_price"
                        :total-price="item.total_price"
                        :disabled="tzDisabled"
                        @update:row-form="(v) => { item.item_form = v; emit('calc-item-total', idx) }"
                        @update:model-value="(v) => onUpdateTzExtra(item, idx, v)"
                        @update:unit-price="(v) => { item.unit_price = v; emit('calc-item-total', idx) }"
                      />
                    </td>
                  </tr>
                  <!-- Договор sub-row -->
                  <tr class="stage-contract-row">
                    <td><span class="stage-badge stage-badge--contract">Договор</span></td>
                    <td>
                      <div class="stage-name-cell">
                        <v-textarea
                          :model-value="getContractItemFor(idx)?.name ?? (isAdvance ? (items[idx] as any)?.item_name ?? '' : '')"
                          density="compact" variant="outlined" hide-details placeholder="Наименование по договору"
                          rows="1" auto-grow class="stage-name-textarea stage-name-field"
                          :disabled="readonly"
                          @update:model-value="(v: string) => emit('update-contract-field', idx, 'name', v)"
                        />
                        <div class="stage-name-actions" />
                      </div>
                    </td>
                    <td v-if="hasItemForm" colspan="2"></td>
                    <template v-else>
                    <td>
                      <div class="stage-qty-unit-group">
                        <v-text-field
                          :model-value="contractFieldNumber(getContractItemFor(idx)?.quantity ?? (isAdvance ? (items[idx] as any)?.quantity : null))"
                          type="number" density="compact" variant="outlined" hide-details
                          class="stage-qty-input"
                          :disabled="readonly"
                          @update:model-value="(v: string) => emit('update-contract-field', idx, 'quantity', Number(v))"
                        />
                        <v-text-field
                          :model-value="getContractItemFor(idx)?.unit ?? (isAdvance ? (items[idx] as any)?.unit ?? '' : '')"
                          density="compact" variant="outlined" hide-details
                          class="stage-unit-input"
                          :disabled="readonly"
                          @update:model-value="(v: string) => emit('update-contract-field', idx, 'unit', v)"
                        />
                      </div>
                    </td>
                    <td>
                      <v-text-field
                        :model-value="contractPriceDisplay(idx)"
                        density="compact" variant="outlined" hide-details
                        class="stage-price-input"
                        :disabled="readonly"
                        @update:model-value="(v: string) => contractPriceInput(idx, v)"
                        @blur="contractPriceBlur(idx)"
                      />
                    </td>
                    </template>
                    <td v-if="showVatColumnsInExpandRow">
                      <div class="d-flex align-center ga-2">
                        <v-select
                          :model-value="getContractItemFor(idx)?.vat_rate ?? items[idx]?.vat_rate ?? null"
                          :items="vatRateOptions"
                          item-title="title" item-value="value"
                          density="compact" variant="outlined" hide-details
                          class="vat-rate-select" style="min-width:118px;max-width:140px;flex:0 1 128px" :disabled="readonly"
                          placeholder="НДС %"
                          @update:model-value="(v: any) => emit('contract-vat-change', idx, v)"
                        />
                        <span class="text-caption text-no-wrap flex-shrink-0 text-medium-emphasis mono-num">{{ fmtRub(vatAmountForStage(idx, 'contract')) }}</span>
                      </div>
                      <v-btn-toggle
                        v-if="(vatMode || 'uniform') === 'per_item'"
                        :model-value="vatOnTopToTriState(getContractItemFor(idx)?.vat_on_top)"
                        density="compact" mandatory class="vat-tri-toggle mt-1"
                        :disabled="readonly"
                        @update:model-value="(v: string) => emit('update-contract-field', idx, 'vat_on_top', triStateToVatOnTop(v as any))"
                      >
                        <v-btn value="default" size="x-small">как у закупки</v-btn>
                        <v-btn value="included" size="x-small">с НДС</v-btn>
                        <v-btn value="on_top" size="x-small">сверху</v-btn>
                      </v-btn-toggle>
                    </td>
                    <td class="stage-col-total text-caption font-weight-semibold mono-num">{{ fmtRub(totalWithVatForStage(idx, 'contract')) }}</td>
                  </tr>
                  <tr v-if="hasItemForm" class="stage-contract-row item-form-row">
                    <td></td>
                    <td :colspan="(showVatColumnsInExpandRow ? 6 : 5) - 1">
                      <ItemRowFormSwitch
                        :row-item-form-choices="rowItemFormChoices"
                        :item-form="itemForm"
                        :row-form="contractRowForm(idx)"
                        :fields="itemFormFields"
                        :model-value="contractExtraAttrs(idx)"
                        :unit-price="contractUnitPriceNum(idx)"
                        :total-price="contractTotalNum(idx)"
                        :disabled="readonly"
                        @update:row-form="(v) => emit('update-contract-field', idx, 'item_form', v)"
                        @update:model-value="(v) => emit('update-contract-field', idx, 'extra_attrs', v)"
                        @update:unit-price="(v) => emit('update-contract-field', idx, 'unit_price', v)"
                      />
                    </td>
                  </tr>
                  <!-- Поставка sub-row (D-01.1.1) — «Приняли»: редактируется на delivered/paid -->
                  <tr class="stage-delivery-row" :class="{ 'stage-delivery-empty': !isDeliveryFilled(idx) }">
                    <td><span class="stage-badge stage-badge--delivery">Поставка</span></td>
                    <template v-if="isDelivered(idx)">
                      <td>
                        <div class="stage-name-cell">
                          <v-textarea
                            :model-value="(items[idx] as any)?.accepted_name ?? ''"
                            density="compact" variant="outlined" hide-details placeholder="Наименование по приёмке"
                            rows="1" auto-grow class="stage-name-textarea stage-name-field"
                            :disabled="readonly"
                            @update:model-value="(v: string) => emit('update-accepted-field', idx, 'accepted_name', v)"
                          />
                          <div class="stage-name-actions" />
                        </div>
                      </td>
                      <td v-if="hasItemForm" colspan="2"></td>
                      <template v-else>
                      <td>
                        <div class="stage-qty-unit-group">
                          <v-text-field
                            :model-value="contractFieldNumber((items[idx] as any)?.accepted_quantity)"
                            type="number" density="compact" variant="outlined" hide-details
                            class="stage-qty-input"
                            :disabled="readonly"
                            @update:model-value="(v: string) => emit('update-accepted-field', idx, 'accepted_quantity', v === '' ? null : Number(v))"
                          />
                          <v-combobox
                            :model-value="(items[idx] as any)?.accepted_unit ?? ''"
                            :items="unitOptions" density="compact" variant="outlined" hide-details
                            class="stage-unit-input"
                            :disabled="readonly"
                            @update:model-value="(v: string) => emit('update-accepted-field', idx, 'accepted_unit', v)"
                          />
                        </div>
                      </td>
                      <td class="text-caption stage-readonly-cell mono-num">
                        <div class="stage-readonly-box stage-price-input">
                          {{ formatMoneyInput(getContractItemFor(idx)?.unit_price) || '—' }}
                        </div>
                      </td>
                      </template>
                      <td v-if="showVatColumnsInExpandRow" class="stage-readonly-cell">
                        <div class="d-flex align-center ga-2">
                          <div class="stage-readonly-box" style="min-width:118px;max-width:140px;flex:0 1 128px">{{ deliveryVatRateLabel(idx) }}</div>
                          <span class="text-caption text-no-wrap text-medium-emphasis mono-num flex-shrink-0">{{ fmtRub(vatAmountForStage(idx, 'delivery')) }}</span>
                        </div>
                        <div v-if="(vatMode || 'uniform') === 'per_item'" class="vat-tri-toggle vat-tri-readonly mt-1">
                          <span v-for="opt in vatTriOptions" :key="opt.value" class="vat-tri-readonly__item"
                            :class="{ 'is-active': deliveryVatTriState(idx) === opt.value }">{{ opt.label }}</span>
                        </div>
                      </td>
                      <td class="stage-col-total text-caption stage-readonly-cell font-weight-semibold mono-num">
                        {{ fmtRub(totalWithVatForStage(idx, 'delivery')) }}
                      </td>
                    </template>
                    <template v-else-if="isAdvance">
                      <td>
                        <div class="stage-name-cell">
                          <div
                            class="feo-name-display is-static stage-name-field"
                            :title="(items[idx] as any)?.item_name || ''"
                          >{{ (items[idx] as any)?.item_name || '—' }}</div>
                          <div class="stage-name-actions" />
                        </div>
                      </td>
                      <td v-if="hasItemForm" colspan="2"></td>
                      <template v-else>
                      <td>
                        <div class="stage-qty-unit-group stage-readonly-cell text-caption">
                          <div class="stage-readonly-box stage-qty-input justify-center mono-num">
                            {{ formatNumber((items[idx] as any)?.quantity) || '—' }}
                          </div>
                          <div
                            class="stage-readonly-box stage-unit-input"
                            :title="(items[idx] as any)?.unit || undefined"
                          >
                            <span class="text-truncate">{{ (items[idx] as any)?.unit || '—' }}</span>
                          </div>
                        </div>
                      </td>
                      <td class="text-caption stage-readonly-cell mono-num">
                        <div class="stage-readonly-box stage-price-input">
                          {{ formatMoneyInput((items[idx] as any)?.unit_price) || '—' }}
                        </div>
                      </td>
                      </template>
                      <td v-if="showVatColumnsInExpandRow" class="stage-readonly-cell">
                        <div class="d-flex align-center ga-2">
                          <div class="stage-readonly-box" style="min-width:118px;max-width:140px;flex:0 1 128px">{{ deliveryVatRateLabel(idx) }}</div>
                          <span class="text-caption text-no-wrap text-medium-emphasis mono-num flex-shrink-0">{{ fmtRub(vatAmount((items[idx] as any) ?? {})) }}</span>
                        </div>
                        <div v-if="(vatMode || 'uniform') === 'per_item'" class="vat-tri-toggle vat-tri-readonly mt-1">
                          <span v-for="opt in vatTriOptions" :key="opt.value" class="vat-tri-readonly__item"
                            :class="{ 'is-active': deliveryVatTriState(idx) === opt.value }">{{ opt.label }}</span>
                        </div>
                      </td>
                      <td class="stage-col-total text-caption stage-readonly-cell font-weight-semibold mono-num">{{ fmtRub(Number((items[idx] as any)?.total_price ?? 0)) }}</td>
                    </template>
                    <template v-else>
                      <td :colspan="(showVatColumnsInExpandRow ? 6 : 5) - 1" class="text-caption text-medium-emphasis text-center py-2">
                        Появится после перевода закупки в статус «Поставлено»
                      </td>
                    </template>
                  </tr>
                  <tr v-if="isDelivered(idx) && hasItemForm && acceptedDeliveryFor" class="stage-delivery-row item-form-row">
                    <td></td>
                    <td :colspan="(showVatColumnsInExpandRow ? 6 : 5) - 1">
                      <ItemRowFormSwitch
                        :row-item-form-choices="rowItemFormChoices"
                        :item-form="itemForm"
                        :row-form="acceptedDeliveryFor(idx).item_form"
                        :fields="itemFormFields"
                        :model-value="acceptedDeliveryFor(idx).extra_attrs"
                        :unit-price="acceptedDeliveryFor(idx).unit_price"
                        :total-price="acceptedDeliveryFor(idx).total"
                        :disabled="readonly"
                        @update:row-form="(v) => emit('update-accepted-form', idx, { item_form: v })"
                        @update:model-value="(v) => emit('update-accepted-form', idx, { extra_attrs: v })"
                        @update:unit-price="(v) => emit('update-accepted-form', idx, { unit_price: v })"
                      />
                    </td>
                  </tr>
                  <tr v-else-if="isAdvance && !isDelivered(idx) && hasItemForm" class="stage-delivery-row item-form-row">
                    <td></td>
                    <td :colspan="(showVatColumnsInExpandRow ? 6 : 5) - 1">
                      <ItemRowFormSwitch
                        :row-item-form-choices="rowItemFormChoices"
                        :item-form="itemForm"
                        :row-form="items[idx]?.item_form"
                        :fields="itemFormFields"
                        :model-value="cleanExtra(items[idx]?.extra_attrs)"
                        :unit-price="items[idx]?.unit_price"
                        :total-price="items[idx]?.total_price"
                        :disabled="true"
                      />
                    </td>
                  </tr>
                </tbody>
              </v-table>

              <!-- Блок 3: Полоса рыночной цены под стадиями -->
              <div
                v-if="item.product_id || (item.item_name || '').trim() || item._price_meta"
                class="market-bar mt-2"
              >
                <div class="market-bar__left">
                  <PriceFreshnessStamp :price-meta="item._price_meta" />
                  <AvgPriceHint v-if="item.product_id" :stats="avgPriceFor?.(item) ?? null" :readonly="tzDisabled" @apply="emit('apply-avg-price', idx)" />
                </div>
                <div class="market-bar__right">
                  <MarketPriceHint
                    :product-id="item.product_id"
                    :item-name="item.item_name"
                    :quantity="item.quantity"
                    :unit="item.unit"
                    :unit-price="item.unit_price"
                    :is-from-subsidy-plan="isSubsidyPlanItem(item, planForItem?.(item))"
                    :readonly="tzDisabled || isItemFeoCategoryLocked(item)"
                    @apply-price="(p) => { applyMarketPriceToItem(item, p); emit('calc-item-total', idx) }"
                  />
                </div>
              </div>
            </td>
          </tr>
        </template>
        <tr v-if="!items.length">
          <td colspan="10" class="text-center text-medium-emphasis py-4">
            Нет позиций. Нажмите «Добавить позицию».
          </td>
        </tr>
      </tbody>
      <tfoot v-if="items.length">
        <tr>
          <td colspan="3" class="text-right pr-3 py-2 text-caption font-weight-bold">НМЦД итого:</td>
          <td colspan="7" class="py-2 font-weight-bold text-primary">
            {{ totalNmck.toLocaleString('ru-RU') }} ₽
          </td>
        </tr>
      </tfoot>
    </v-table>

    <!-- Savings badge under the expand-row table -->
    <div v-if="contractItemsTotal > 0" class="mt-3 d-flex ga-2 flex-wrap align-center">
      <v-chip color="primary" variant="tonal" size="small">
        Сумма позиций договора: {{ contractItemsTotal.toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) }} ₽
      </v-chip>
      <v-chip color="info" variant="tonal" size="small">
        НМЦД заявки: {{ purchasePlannedTotal.toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) }} ₽
      </v-chip>
      <v-chip
        v-if="contractSavings != null"
        :color="Number(contractSavings) >= 0 ? 'success' : 'error'"
        variant="tonal" size="small"
      >
        Экономия: {{ contractSavings.toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) }} ₽ ({{ contractSavingsPercent }}%)
      </v-chip>
    </div>

    <!-- «Предложить в каталог» (план item-tz-description.md, Этап В, п.4) —
         один диалог на таблицу, та же карточка, что и в WishTzSection.vue
         (ПРАВИЛО №6, ProposeToCatalogDialog сам шлёт предложение и тост). -->
    <ProposeToCatalogDialog
      v-if="proposeTarget"
      v-model="proposeDialogShow"
      :product-id="(proposeTarget as any).product_id"
      :catalog-value="(proposeTarget as any)._description || null"
      :own-value="(proposeTarget as any).tz_description || ''"
      field="description"
      :purchase-item-id="(proposeTarget as any).id"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useOkeiUnits } from '@/composables/useOkeiUnits'
import ItemStageCommonPanel from '@/components/items/ItemStageCommonPanel.vue'
import PriceFreshnessStamp from '@/components/items/PriceFreshnessStamp.vue'
import AvgPriceHint from '@/components/items/AvgPriceHint.vue'
import MarketPriceHint from '@/components/items/MarketPriceHint.vue'
import { isSubsidyPlanItem, applyMarketPriceToItem, useMarketPriceCheck } from '@/composables/useMarketPriceCheck'
import { formatAvgPriceLabel, type AvgPriceStats } from '@/utils/avgPrice'
import type { Contractor, EventOption } from '@/components/items/types'
import type { FeoNode } from '@/composables/useFeoLeaves'
import type { FeoPlanSelection, FeoPlanPosition } from '@/composables/useFeoPlannedResiduals'
import type { FeoMatchCandidate } from '@/composables/useFeoPlanMatching'
import { formatMoneyInput, moneyFieldDisplay, moneyFieldOnInput, moneyFieldOnBlur, parseNumber as parseNumberUtil } from '@/utils/numberFormat'
import { PLAN_PRICE_LOCKED_HINT } from '@/constants/planPriceLabels'
import { isItemFeoCategoryLocked, isWishItemCategoryLockedByPlan, FEO_CATEGORY_LOCKED_HINT } from '@/utils/feoItemLock'
import ItemRowFormSwitch from '@/components/items/ItemRowFormSwitch.vue'
import ItemFeoCategoryChip from '@/components/purchase/ItemFeoCategoryChip.vue'
import ItemVehicleChipPicker, { type VehicleOptionItem } from '@/components/items/ItemVehicleChipPicker.vue'
import type { ItemFormCode, ItemFormField } from '@/utils/itemAmounts'
import { formatExtraAttrsSummary } from '@/utils/itemAmounts'
import { vatOnTopToTriState, triStateToVatOnTop } from '@/composables/useVatCalc'
import { itemFormDescriptor } from '@/composables/items/useItemForm'
import ProposeToCatalogDialog from '@/components/products/ProposeToCatalogDialog.vue'

const { isOkeiUnit, unitSelectOptions } = useOkeiUnits()

type EditorItem = any
type StageTotals = { tz: number; dog: number; delivery: number }

// «Предложить в каталог» (Этап В, п.4) — один диалог на таблицу, цель —
// текущая строка (см. шаблон выше).
const proposeDialogShow = ref(false)
const proposeTarget = ref<EditorItem | null>(null)
function openProposeDialog(item: EditorItem) {
  proposeTarget.value = item
  proposeDialogShow.value = true
}

const props = defineProps<{
  items: EditorItem[]
  readonly: boolean
  itemForm?: ItemFormCode | null
  itemFormFields?: ItemFormField[]
  itemFormLabel?: string
  // «Проживание и питание» — см. ItemRowFormSwitch.vue.
  rowItemFormChoices?: ItemFormCode[] | null
  // Владелец (2026-08-19): согласующий заявки — состав заблокирован, построчная
  // категория/плановая позиция ФЭО остаётся редактируемой. См. PurchaseItemsEditor.vue
  // и feoReadonly ниже.
  feoAttrsEditable?: boolean
  // Владелец (пакет 2, 22.10.2026, заявка №209) — см. одноимённый проп в
  // ItemsTableFlat.vue/PurchaseItemsEditor.vue.
  isWishStage?: boolean
  // Шаг 2 «план ≠ факт» (сессия 2026-08-06): закупка объявлена (статус «Ведётся
  // работа» и далее) — кол-во/цена ТЗ заморожены, редактируется только «Договор».
  // Считается в родителе (PurchaseItemsEditor.vue::tzFrozen) по purchaseStatus.
  tzFrozen?: boolean
  allowedItemTypes: string[]
  contractors: Contractor[]
  events?: EventOption[]
  defaultEventId?: number | null
  eventPerItem?: boolean
  supportsVehicleBinding?: boolean
  vehicles?: VehicleOptionItem[]
  vehiclesLoading?: boolean
  contractorLookupLoading: Record<number, boolean>
  selectedItemIdxs: number[]
  allItemsSelected: boolean
  totalNmck: number
  unitOptions: string[]
  vatRateOptions: any[]
  feoLeaves: any[]
  feoNodes: FeoNode[]
  // Задача владельца 2026-08-06: остаток по каждому узлу дерева ФЭО — считается один
  // раз в родителе (см. composables/useFeoNodeAmounts), прокидывается в FeoTreeSelect.
  nodeAmounts?: Record<number, { budget: number; free: number }> | null
  feoPerItem?: boolean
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
  // 2026-09-21) — см. одноимённый проп в ItemsTableFlat.vue (тот же смысл, тот
  // же источник состояния — composables/purchase/useMoveToSiblingPurchase.ts).
  purchaseWishId?: number | null
  siblingPurchases?: { id: number; label: string; disabled: boolean; disabledReason: string | null }[]
  siblingPurchasesLoading?: boolean
  // Шаг 5 «ТЗ не дороже и не больше плана» (владелец, 2026-08-07) — см. тот же
  // проп в ItemsTableFlat.vue.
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
  subsidyId?: number | null
  subsidyName?: string | null
  // mode flags (computed in parent)
  showVatColumnsInExpandRow: boolean
  showContractorColumn: boolean
  // 2026-10-02 (НДС «в цене»/«сверху»): режим + заголовочные флаги закупки, нужны
  // только чтобы показать построчный переключатель в per_item и подпись «как у
  // закупки» — сама логика эффективного флага (effectiveVatOnTop) живёт в
  // useVatCalc.ts, здесь только отображение. См. PLAN.md 2026-10-02-vat-on-top.
  vatMode?: string | null
  tzVatOnTop?: boolean
  contractVatOnTop?: boolean
  isAdvance: boolean
  isAdvanceReport?: boolean
  canEditAccountingCodes?: boolean
  // expand state (parent-owned)
  expanded: Record<number, boolean>
  // savings badge computeds
  contractItemsTotal: number
  purchasePlannedTotal: number
  contractSavings: number | null
  contractSavingsPercent: number | string
  // function props — parent helpers (read-only computations)
  summaryName: (idx: number) => string
  stageTotals: (idx: number) => StageTotals
  isDelivered: (idx: number) => boolean
  isDeliveryFilled: (idx: number) => boolean
  effectiveVatRate: (idx: number, stage: 'contract' | 'delivery') => string | null
  vatAmount: (row: EditorItem) => number
  vatAmountForStage: (idx: number, stage: 'tz' | 'contract' | 'delivery') => number
  totalWithVat: (row: EditorItem) => number
  totalWithVatForStage: (idx: number, stage: 'contract' | 'delivery') => number
  getContractItemFor: (idx: number) => any
  acceptedDeliveryFor?: (idx: number) => { extra_attrs: Record<string, any>; unit_price: number | null; total: number | null; item_form: string | null }
  contractorNameById: (cid: number | null | undefined) => string
  contractStageContractorName: (idx: number) => string
  deliveryStageContractorName: (idx: number) => string
  isOverBudget: (row: EditorItem) => boolean
  overBudgetDelta: (row: EditorItem) => number
  isFeoMissing: (row: EditorItem) => boolean
  fmtRub: (v: number | null | undefined) => string
  formatNumber: (v: number | null | undefined) => string
  parseNumber: (v: string) => number | null
  contractorFilter: (value: string, query: string, item?: any) => boolean
  // Подсказка «Средняя цена» у поля «Цена ед.» (план clever-bouncing-lantern.md,
  // Часть 2, п.7) — считает PurchaseItemsEditor.vue::avgPriceFor через один
  // useAvgPrice на весь редактор (Правило №6), здесь только отображение.
  avgPriceFor?: (item: EditorItem) => AvgPriceStats | null
}>()

// Шаг 2 «план ≠ факт»: кол-во/цена ТЗ недоступны для правки, если закупка уже
// объявлена — либо потому что вся таблица readonly, либо потому что план
// заморожен статусом закупки. Отдельный от `readonly` флаг — чтобы в тултипе
// показать ИМЕННО причину заморозки, а не общий «нет доступа».
// Владелец (чек-лист, пункт 22, 2026-10-13): «в ТЗ Кол-во = 2, а после
// переноса в договорные уже 2,000». ТЗ-поля (quantity: v-model.number,
// unit_price: formatMoneyInput — обе ветки правлены руками, значение всегда
// нормальный JS number) против полей Договор/Поставка ниже — те читают
// contract_items.quantity/unit_price ПРЯМО из ответа API, а Decimal(15,4)
// сериализуется pydantic'ом как ТЕКСТОВАЯ строка («2.0000», не число 2) —
// именно эта строка и попадала в type="number"-поле как есть. Единственное
// место приведения к обычному number для этих двух полей — не плодить
// копию в каждом :model-value по отдельности.
function contractFieldNumber(v: unknown): number | null {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

// Доработка пункта 22 (владелец, 2026-10-13, вторая приёмка): цена строки
// «Договор» реформатировалась НА КАЖДОЕ нажатие клавиши (formatMoneyInput от
// текущего getContractItemFor(idx)?.unit_price, пересчитываемого на каждый
// рендер) — воспроизведено в приёмке: набор «123.45» в поле сохранялся как
// «1,00». moneyFieldDisplay/OnInput/OnBlur (numberFormat.ts) чинят это для
// объекта с собственным `_unit_price_display` — но Договор-строка берётся
// через getContractItemFor(idx), с фолбэком на props.items при isAdvance без
// ещё созданной ContractItem; эти три обёртки решают, с каким объектом
// работать, остальное делегируют общим хелперам (ПРАВИЛО №6).
function contractPriceDisplay(idx: number): string {
  const ci = props.getContractItemFor(idx)
  if (ci) return moneyFieldDisplay(ci, 'unit_price')
  const fallback = props.isAdvance ? (props.items[idx] as any)?.unit_price : null
  return formatMoneyInput(fallback)
}
function contractPriceInput(idx: number, v: string): void {
  const ci = props.getContractItemFor(idx)
  if (ci) {
    const n = moneyFieldOnInput(ci, 'unit_price', v)
    emit('update-contract-field', idx, 'unit_price', n)
    return
  }
  emit('update-contract-field', idx, 'unit_price', parseNumberUtil(v))
}
function contractPriceBlur(idx: number): void {
  const ci = props.getContractItemFor(idx)
  if (ci) moneyFieldOnBlur(ci, 'unit_price')
}

const tzDisabled = computed(() => props.readonly || !!props.tzFrozen)
const tzFrozenTooltip = 'Закупка объявлена — кол-во и цена ТЗ зафиксированы. Итоговую цену по результатам закупки внесите в подстроке «Договор» ниже.'
const hasItemForm = computed(() => Boolean(props.itemForm || (props.rowItemFormChoices && props.rowItemFormChoices.length)))

function cleanExtra(raw: any): Record<string, any> {
  if (!raw || typeof raw !== 'object') return {}
  if (!('_accepted' in raw)) return raw
  const copy = { ...raw }
  delete copy._accepted
  return copy
}

function onUpdateTzExtra(item: any, idx: number, nextExtra: Record<string, any>) {
  const prevAccepted = item?.extra_attrs && typeof item.extra_attrs === 'object' ? item.extra_attrs._accepted : undefined
  const merged: Record<string, any> = { ...nextExtra }
  if (prevAccepted !== undefined) merged._accepted = prevAccepted
  item.extra_attrs = merged
  emit('calc-item-total', idx)
}

function contractRowForm(idx: number): string | null {
  const ci = props.getContractItemFor(idx)
  return ci?.item_form ?? props.items[idx]?.item_form ?? null
}

function contractExtraAttrs(idx: number): Record<string, any> {
  const ci = props.getContractItemFor(idx)
  if (ci) return cleanExtra(ci.extra_attrs)
  return props.isAdvance ? cleanExtra(props.items[idx]?.extra_attrs) : {}
}

function contractUnitPriceNum(idx: number): number | null {
  const ci = props.getContractItemFor(idx)
  if (ci) return ci.unit_price != null ? Number(ci.unit_price) : null
  const fb = props.isAdvance ? (props.items[idx] as any)?.unit_price : null
  return fb != null ? Number(fb) : null
}

function contractTotalNum(idx: number): number | null {
  const ci = props.getContractItemFor(idx)
  if (ci) return ci.total != null ? Number(ci.total) : null
  const fb = props.isAdvance ? (props.items[idx] as any)?.total_price : null
  return fb != null ? Number(fb) : null
}

// item-forms-accommodation-transport.md: компактная расшифровка extra_attrs для
// свёрнутой сводной строки (полное редактирование — в развёрнутой ТЗ-подстроке,
// см. ItemRowFormSwitch выше). formatExtraAttrsSummary — utils/itemAmounts.ts, тот
// же helper, никакой второй копии форматирования. «Проживание и питание»:
// fields берутся по ЭФФЕКТИВНОЙ форме этой строки (item.item_form), не по
// единому props.itemFormFields — иначе свёрнутая строка «Питание» показала бы
// подписи полей «Проживания» и наоборот.
function specSummary(item: EditorItem): string {
  const choices = props.rowItemFormChoices
  if (choices && choices.length) {
    const form = (item?.item_form && (choices as string[]).includes(item.item_form)) ? item.item_form : choices[0]
    return formatExtraAttrsSummary(item.extra_attrs, itemFormDescriptor(form)?.fields ?? [])
  }
  return formatExtraAttrsSummary(item.extra_attrs, props.itemFormFields)
}
// См. feoAttrsEditable в defineProps выше — построчные ФЭО-контролы остаются
// кликабельными даже при readonly=true, если родитель явно это разрешил.
const feoReadonly = computed(() => props.readonly && !props.feoAttrsEditable)
const { cachedFor } = useMarketPriceCheck()

function eventNameFor(item: EditorItem): string {
  if (item?.event_id == null) return ''
  return (props.events || []).find(e => e.id === item.event_id)?.name || ''
}

function itemFeoLockTooltip(item: EditorItem): string | null {
  if (isItemFeoCategoryLocked(item) || isWishItemCategoryLockedByPlan(item, !!props.isWishStage)) {
    return FEO_CATEGORY_LOCKED_HINT
  }
  return null
}

function tzPlanExcessLabel(item: EditorItem): string {
  const exc = props.planExcessFor?.(item)
  if (!exc) return ''
  const parts: string[] = []
  if (exc.qtyOver) parts.push(`кол-во (план ${props.formatNumber(exc.plan.planned_quantity)})`)
  if (exc.priceOver) parts.push(`цена (план ${props.formatNumber(exc.plan.unit_price)} ₽)`)
  if (exc.totalOver) parts.push(`сумма (план ${props.formatNumber(exc.plan.planned_amount)} ₽)`)
  return parts.join(', ')
}

function compactMarketBadge(item: EditorItem): { priceText: string; tooltip: string } | null {
  const avg = props.avgPriceFor?.(item)
  if (avg?.avg_price != null) {
    return {
      priceText: Number(avg.avg_price).toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' ₽',
      tooltip: formatAvgPriceLabel(avg),
    }
  }
  const mkt = cachedFor({ productId: item.product_id, itemName: item.item_name, quantity: item.quantity })
  const refPrice = mkt?.volume_price ?? mkt?.retail_price
  if (refPrice != null && refPrice > 0) {
    const text = Number(refPrice).toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' ₽'
    return { priceText: text, tooltip: `Рыночная цена: ${text}` }
  }
  return null
}

function effectiveCategoryId(item: EditorItem): number | null {
  if (!props.feoPerItem) return props.defaultFeoCategoryId ?? null
  return item.feo_node_id ?? item.feo_category_id ?? props.defaultFeoCategoryId ?? null
}

const vatTriOptions = [
  { value: 'default', label: 'как у закупки' },
  { value: 'included', label: 'с НДС' },
  { value: 'on_top', label: 'сверху' },
] as const

function deliveryVatRateLabel(idx: number): string {
  const raw = props.isDelivered(idx)
    ? props.effectiveVatRate(idx, 'delivery')
    : ((props.items[idx] as any)?.vat_rate ?? props.effectiveVatRate(idx, 'delivery'))
  if (!raw) return '—'
  const opt = (props.vatRateOptions || []).find((o: any) => o?.value === raw)
  return opt?.title || String(raw)
}

function deliveryVatTriState(idx: number) {
  const raw = props.isDelivered(idx)
    ? (props.getContractItemFor(idx)?.vat_on_top ?? props.items[idx]?.vat_on_top)
    : props.items[idx]?.vat_on_top
  return vatOnTopToTriState(raw)
}

const emit = defineEmits<{
  'toggle-select-all': [val: boolean | null]
  'toggle-item-select': [idx: number, val: boolean | null]
  'toggle-expand': [idx: number]
  'confirm-match': [idx: number]
  'open-repick-dialog': [idx: number]
  'remove-item': [idx: number]
  'split-item': [idx: number]
  'open-move-menu': []
  'move-item-to-purchase': [idx: number, targetPurchaseId: number]
  'open-product-picker': [idx: number]
  'clear-item': [idx: number]
  'open-quick-product-edit': [item: EditorItem]
  'calc-item-total': [idx: number]
  'vat-rate-change': [idx: number, val: any]
  'vat-on-top-change': [idx: number, val: boolean | null]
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
  'contractor-search-input': [idx: number, search: string]
  'item-contractor-select': [idx: number, val: Contractor | null]
  'open-contractor-quick-create': [idx: number]
  'update-contract-field': [idx: number, field: string, val: unknown]
  'contract-vat-change': [idx: number, val: any]
  'update-accepted-field': [idx: number, field: 'accepted_name' | 'accepted_quantity' | 'accepted_unit', val: unknown]
  'update-accepted-form': [idx: number, patch: { extra_attrs?: Record<string, any>; unit_price?: number | null; item_form?: string | null }]
  'apply-avg-price': [idx: number]
}>()
</script>

<style scoped>
/* ISSUE-4: full-name display field (replaces clipping readonly v-textarea) */
.feo-name-display {
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 4px;
  padding: 6px 10px !important;
  min-width: 220px;
  cursor: pointer;
  white-space: normal;
  word-break: break-word;
  line-height: 1.35;
  font-size: 13px;
  min-height: 34px;
  display: flex;
  align-items: center;
  background: rgb(var(--v-theme-surface));
  color: rgba(var(--v-theme-on-surface), 0.87);
}
.feo-name-display.stage-name-field {
  min-width: 0;
}
.v-theme--dark .feo-name-display {
  border-color: rgba(255, 255, 255, 0.12);
  background: #0f131a;
  color: #e5e7eb;
}
.feo-name-display.is-empty {
  color: rgba(var(--v-theme-on-surface), 0.5);
}
.v-theme--dark .feo-name-display.is-empty {
  color: #94a3b8;
}
.feo-name-display.is-readonly,
.feo-name-display.is-static {
  cursor: default;
}
.feo-name-display.is-static {
  background: rgba(var(--v-theme-on-surface), 0.04);
}
.v-theme--dark .feo-name-display.is-static {
  background: #0f131a;
  border-color: rgba(255, 255, 255, 0.12);
  color: #cbd5e1;
}

.summary-row > td {
  vertical-align: top !important;
  padding-top: 12px !important;
  padding-bottom: 10px !important;
  height: auto !important;
}
.summary-cell-top {
  min-height: 34px;
  display: flex;
  align-items: center;
}
.summary-row:hover {
  background: rgba(var(--v-theme-on-surface), 0.03);
}
.summary-num-input :deep(.v-field) {
  --v-input-control-height: 34px;
  --v-field-padding-top: 0px;
  --v-field-padding-bottom: 0px;
  height: 34px !important;
  min-height: 34px !important;
}
.summary-num-input :deep(.v-text-field input),
.summary-num-input :deep(.v-field__input) {
  font-size: 12px !important;
  padding-top: 0 !important;
  padding-bottom: 0 !important;
  min-height: 34px !important;
  height: 34px !important;
}
.summary-num-input :deep(.v-field),
.nested-stages-table :deep(.v-field) {
  --v-field-padding-start: 8px;
  --v-field-padding-end: 8px;
  border-radius: 4px !important;
}
.summary-num-input :deep(.v-field__outline__start),
.nested-stages-table :deep(.v-field__outline__start) {
  border-radius: 4px 0 0 4px !important;
}
.summary-num-input :deep(.v-field__outline__end),
.nested-stages-table :deep(.v-field__outline__end) {
  border-radius: 0 4px 4px 0 !important;
}
.v-theme--dark .summary-num-input :deep(.v-field),
.v-theme--dark .nested-stages-table :deep(.v-field) {
  background: #0f131a;
}
.v-theme--dark .summary-num-input :deep(.v-field:not(.v-field--focused):not(.v-field--error) .v-field__outline),
.v-theme--dark .nested-stages-table :deep(.v-field:not(.v-field--focused):not(.v-field--error) .v-field__outline) {
  color: rgba(255, 255, 255, 0.12);
  --v-field-border-opacity: 1;
}

.stage-row-wrapper td {
  background: rgba(var(--v-theme-on-surface), 0.025);
}
.v-theme--dark .stage-row-wrapper td {
  background: #0f131a;
}

.nested-stages-table {
  background: rgb(var(--v-theme-surface));
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 4px;
  overflow: hidden;
}
.v-theme--dark .nested-stages-table {
  background: #141820 !important;
  border-color: rgba(255, 255, 255, 0.12);
}
.nested-stages-table :deep(table) {
  table-layout: fixed;
  width: 100%;
  min-width: 960px;
}
.nested-stages-table :deep(thead th) {
  background: rgba(var(--v-theme-on-surface), 0.03);
  color: rgba(var(--v-theme-on-surface), 0.65);
  border-bottom: 1px solid rgba(var(--v-border-color), var(--v-border-opacity)) !important;
  font-size: 12px;
  font-weight: 600;
  vertical-align: middle;
  padding: 8px 10px !important;
  white-space: nowrap;
}
.v-theme--dark .nested-stages-table :deep(thead th) {
  background: rgba(255, 255, 255, 0.03);
  color: #94a3b8;
  border-bottom-color: rgba(255, 255, 255, 0.10) !important;
}
.nested-stages-table :deep(tbody tr) {
  height: auto;
}
.nested-stages-table :deep(tbody td) {
  vertical-align: top !important;
  padding: 12px 10px !important;
  border-bottom: 1px solid rgba(var(--v-border-color), var(--v-border-opacity)) !important;
}
.v-theme--dark .nested-stages-table :deep(tbody td) {
  border-bottom-color: rgba(255, 255, 255, 0.08) !important;
}
.nested-stages-table :deep(tbody tr:last-child td) {
  border-bottom: none !important;
}

.stage-name-cell {
  display: flex;
  align-items: flex-start;
  gap: 6px;
}
.stage-name-field {
  flex: 1;
  min-width: 0;
}
.stage-name-actions {
  width: 52px;
  height: 34px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
}
.stage-name-actions :deep(.v-btn) {
  width: 24px;
  height: 24px;
}

.stage-col-total {
  text-align: right !important;
  white-space: nowrap !important;
}
.nested-stages-table :deep(tbody td.stage-col-total) {
  line-height: 34px !important;
}
.stage-qty-unit-group {
  display: flex;
  align-items: center;
  gap: 8px;
}
.stage-qty-input {
  width: 60px;
  flex: 0 0 60px;
  flex-shrink: 0;
}
.stage-unit-input {
  width: 104px;
  flex: 0 0 104px;
  flex-shrink: 0;
}
.stage-price-input {
  width: 112px;
  flex-shrink: 0;
}
.stage-price-input :deep(.v-field) {
  --v-field-padding-start: 12px;
  --v-field-padding-end: 12px;
}
.stage-price-input :deep(input) {
  text-align: right;
  font-variant-numeric: tabular-nums;
  font-family: inherit;
  font-size: 13px !important;
}
.stage-readonly-box {
  height: 34px;
  padding: 0 12px;
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 4px;
  display: flex;
  align-items: center;
  font-size: 12px;
}
.stage-readonly-box.stage-qty-input {
  padding: 0 6px;
}
.stage-readonly-box.stage-unit-input {
  padding: 0 8px;
}
.stage-readonly-box.stage-price-input {
  justify-content: flex-end;
  font-variant-numeric: tabular-nums;
  font-family: inherit;
  font-size: 13px;
}
.v-theme--dark .stage-readonly-box {
  border-color: rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.02);
}

.stage-name-textarea {
  --v-input-padding-top: 0px;
}
.stage-name-textarea :deep(.v-field) {
  --v-input-control-height: 34px;
  --v-field-padding-top: 8px;
  --v-field-padding-bottom: 8px;
  --v-field-padding-start: 10px;
  --v-field-padding-end: 10px;
  --v-field-input-padding-top: 0;
  --v-field-input-padding-bottom: 0;
  min-height: 34px !important;
}
.stage-name-textarea :deep(.v-field__input:not(.v-textarea__sizer)) {
  min-height: 34px !important;
  padding: 8px 10px !important;
  font-size: 13px !important;
  line-height: 1.35 !important;
  -webkit-mask-image: none;
  mask-image: none;
}
.stage-name-textarea :deep(textarea:not(.v-textarea__sizer)) {
  min-height: 34px !important;
  padding: 8px 10px !important;
  font-size: 13px !important;
  line-height: 1.35 !important;
  overflow: hidden !important;
  resize: none !important;
}

.nested-stages-table :deep(.v-input:not(.v-textarea)) {
  --v-input-control-height: 34px;
  --v-field-padding-top: 0px;
  --v-field-padding-bottom: 0px;
}
.nested-stages-table :deep(.v-input:not(.v-textarea) .v-field) {
  height: 34px !important;
  min-height: 34px !important;
}
.nested-stages-table :deep(.v-input:not(.v-textarea) input),
.nested-stages-table :deep(.v-input:not(.v-textarea) .v-field__input),
.nested-stages-table :deep(.v-select .v-select__selection-text) {
  font-size: 12px !important;
}
.nested-stages-table :deep(.v-input:not(.v-textarea) .v-field__input) {
  padding-top: 0 !important;
  padding-bottom: 0 !important;
  min-height: 34px !important;
  height: 34px !important;
  align-items: center;
}
.unit-select :deep(.v-select__selection) {
  max-width: 100%;
  overflow: hidden;
}
.unit-select :deep(.v-select__selection-text) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: block;
  max-width: 100%;
}
.vat-rate-select :deep(.v-select__selection-text) {
  white-space: nowrap;
  overflow: visible;
  text-overflow: unset;
}

/* Четкие контрастные бейджи стадий (сводная строка + таблица) */
.summary-stage-chip,
.stage-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 2px 8px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
  border: 1px solid transparent;
  line-height: 1.35;
}
.stage-badge {
  padding: 2px 10px;
  margin-top: 5px;
}
.summary-stage-chip--tz,
.stage-badge--tz {
  border-color: #0284c7;
  background: rgba(56, 189, 248, 0.10);
  color: #0369a1;
}
.summary-stage-chip--contract,
.stage-badge--contract {
  border-color: rgba(202, 138, 4, 0.70);
  background: rgba(234, 179, 8, 0.10);
  color: #a16207;
}
.summary-stage-chip--delivery,
.stage-badge--delivery {
  border-color: rgba(168, 85, 247, 0.65);
  background: rgba(168, 85, 247, 0.10);
  color: #7e22ce;
}
.v-theme--dark .summary-stage-chip--tz,
.v-theme--dark .stage-badge--tz {
  border-color: rgba(56, 189, 248, 0.75);
  background: rgba(56, 189, 248, 0.12);
  color: #60a5fa;
}
.v-theme--dark .summary-stage-chip--contract,
.v-theme--dark .stage-badge--contract {
  border-color: rgba(234, 179, 8, 0.75);
  background: rgba(234, 179, 8, 0.12);
  color: #eab308;
}
.v-theme--dark .summary-stage-chip--delivery,
.v-theme--dark .stage-badge--delivery {
  border-color: rgba(192, 132, 252, 0.75);
  background: rgba(168, 85, 247, 0.14);
  color: #c084fc;
}

/* Переключатель режима НДС с четким голубым акцентом */
.vat-tri-toggle {
  height: 24px !important;
  border-radius: 3px !important;
  overflow: hidden;
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}
.v-theme--dark .vat-tri-toggle {
  border-color: rgba(255, 255, 255, 0.12);
}
.vat-tri-toggle :deep(.v-btn) {
  font-size: 10px;
  padding: 0 7px;
  min-width: 0;
  height: 22px !important;
  border-radius: 3px !important;
  background: rgba(var(--v-theme-on-surface), 0.04);
  color: rgba(var(--v-theme-on-surface), 0.72);
  text-transform: uppercase;
  letter-spacing: 0.02em;
}
.v-theme--dark .vat-tri-toggle :deep(.v-btn) {
  background: #0f131a;
  color: #94a3b8;
}
.vat-tri-toggle :deep(.v-btn.v-btn--active) {
  background: #0284c7 !important;
  color: #ffffff !important;
  font-weight: 600;
  border-radius: 3px !important;
}
.v-theme--dark .vat-tri-toggle :deep(.v-btn.v-btn--active) {
  background: #38bdf8 !important;
  color: #0b1120 !important;
  font-weight: 700;
}
.vat-tri-readonly {
  display: inline-flex;
  align-items: stretch;
  pointer-events: none;
}
.vat-tri-readonly__item {
  display: inline-flex;
  align-items: center;
  font-size: 10px;
  padding: 0 7px;
  height: 22px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  color: rgba(var(--v-theme-on-surface), 0.72);
  text-transform: uppercase;
  letter-spacing: 0.02em;
  white-space: nowrap;
}
.v-theme--dark .vat-tri-readonly__item {
  background: #0f131a;
  color: #94a3b8;
}
.vat-tri-readonly__item.is-active {
  background: #0284c7;
  color: #ffffff;
  font-weight: 600;
  border-radius: 2px;
}
.v-theme--dark .vat-tri-readonly__item.is-active {
  background: #38bdf8;
  color: #0b1120;
  font-weight: 700;
}

.stage-readonly-cell {
  color: rgba(var(--v-theme-on-surface), 0.75);
}
.v-theme--dark .stage-readonly-cell {
  color: #cbd5e1;
}

/* Полоса рыночной цены */
.market-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 16px;
  padding: 8px 14px;
  min-height: 40px;
  overflow: visible;
  border-radius: 4px;
  background: rgb(var(--v-theme-surface));
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  color: rgba(var(--v-theme-on-surface), 0.87);
}
.v-theme--dark .market-bar {
  background: #141820;
  border-color: rgba(255, 255, 255, 0.12);
  color: #e5e7eb;
}
.market-bar__left,
.market-bar__right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  overflow: visible;
}
.market-bar__left > *,
.market-bar__right > * {
  margin-top: 0 !important;
}
.market-bar__right :deep(.v-btn) {
  height: auto !important;
  min-height: 28px !important;
  padding: 4px 10px !important;
  line-height: 1.3 !important;
  border-radius: 3px !important;
  overflow: visible !important;
  background: rgba(217, 119, 6, 0.12) !important;
  color: #b45309 !important;
  border: 1px solid rgba(217, 119, 6, 0.30) !important;
}
.v-theme--dark .market-bar__right :deep(.v-btn) {
  background: rgba(245, 158, 11, 0.14) !important;
  color: #fbbf24 !important;
  border: 1px solid rgba(245, 158, 11, 0.32) !important;
}

.stage-tz-row td {
  background: rgba(56, 189, 248, 0.03);
}
.stage-contract-row td {
  background: rgba(234, 179, 8, 0.03);
}
.stage-delivery-row td {
  background: rgba(168, 85, 247, 0.03);
}
.v-theme--dark .stage-tz-row td {
  background: rgba(56, 189, 248, 0.04);
}
.v-theme--dark .stage-contract-row td {
  background: rgba(234, 179, 8, 0.04);
}
.v-theme--dark .stage-delivery-row td {
  background: rgba(192, 132, 252, 0.04);
}
.stage-delivery-empty td {
  opacity: 0.65;
}
/* F-PIF2: soft-warning при превышении FEO плана */
.feo-over-budget :deep(.v-field) {
  background: rgba(255, 193, 7, 0.08);
  border-color: rgba(255, 193, 7, 0.5);
}
/* F-PIF2: hard-error при отсутствии FEO позиции в режиме feoPerItem */
.feo-missing :deep(.v-field) {
  background: rgba(244, 67, 54, 0.06);
  border-color: rgba(244, 67, 54, 0.5);
}
/* Шаг 5 «ТЗ не дороже и не больше плана» */
.tz-over-plan :deep(.v-field) {
  background: rgba(244, 67, 54, 0.08);
  border-color: rgb(244, 67, 54);
}
</style>
