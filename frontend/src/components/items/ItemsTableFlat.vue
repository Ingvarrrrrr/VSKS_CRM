<template>
  <!-- Presentational legacy flat items table (wish/simple editor + purchase
       non-stages mode). Holds NO business state — all data comes in via props,
       all mutations leave via emits. The parent owns localItems and every
       handler. Extracted from PurchaseItemsEditor.vue (Layer 3). -->
  <div class="overflow-x-auto">
    <v-table density="compact" class="items-flat-table">
      <thead>
        <tr>
          <th style="width:36px;padding:0 4px;text-align:center">
            <v-checkbox :model-value="allItemsSelected" density="compact" hide-details :rules="[]"
              :indeterminate="selectedItemIdxs.length > 0 && !allItemsSelected"
              @update:model-value="(v: boolean | null) => emit('toggle-select-all', v)" />
          </th>
          <th style="width:36px;text-align:center;color:#888;font-size:12px">№</th>
          <th :style="resizeStyle('name')">Наименование<span class="col-resize-handle" @mousedown="onResizeStart($event, 'name')">&nbsp;</span></th>
          <th :style="resizeStyle('type')">Тип<span class="col-resize-handle" @mousedown="onResizeStart($event, 'type')">&nbsp;</span></th>
          <!-- item-forms-accommodation-transport.md: спец-форма позиции — одна колонка
               полей формы вместо Кол-во/Ед./Цена; обычная форма — три колонки как раньше. -->
          <th v-if="itemForm || (rowItemFormChoices && rowItemFormChoices.length)" colspan="3">{{ itemFormLabel || 'Форма позиции' }}</th>
          <template v-else>
            <th :style="resizeStyle('qty')">Кол-во<span class="col-resize-handle" @mousedown="onResizeStart($event, 'qty')">&nbsp;</span></th>
            <th :style="resizeStyle('unit')">Ед. изм.<span class="col-resize-handle" @mousedown="onResizeStart($event, 'unit')">&nbsp;</span></th>
            <th :style="resizeStyle('price')">Цена ед., ₽<span class="col-resize-handle" @mousedown="onResizeStart($event, 'price')">&nbsp;</span></th>
          </template>
          <th :style="resizeStyle('sum')">{{ (itemForm || (rowItemFormChoices && rowItemFormChoices.length)) ? 'Итого, ₽' : 'Сумма, ₽' }}<span class="col-resize-handle" @mousedown="onResizeStart($event, 'sum')">&nbsp;</span></th>
          <th :style="resizeStyle('country')">Страна происхождения<span class="col-resize-handle" @mousedown="onResizeStart($event, 'country')">&nbsp;</span></th>
          <th v-if="vatMode === 'per_item'" style="min-width:130px">НДС</th>
          <th v-if="showNeededDate" style="min-width:150px">Дата поставки</th>
          <th v-if="events && events.length" style="min-width:220px">Мероприятие</th>
          <th v-if="showContractorColumn" :style="{ ...resizeStyle('contractor'), minWidth: '280px' }">Контрагент<span class="col-resize-handle" @mousedown="onResizeStart($event, 'contractor')">&nbsp;</span></th>
          <th :style="resizeStyle('actions')"><span class="col-resize-handle" @mousedown="onResizeStart($event, 'actions')">&nbsp;</span></th>
        </tr>
      </thead>
      <tbody>
        <!-- Perf: for large lists (> VIRT_THRESHOLD) apply content-visibility:auto so
             the browser skips layout/paint of offscreen rows. Small lists behave
             EXACTLY as before (no class, no style). contain-intrinsic-size reserves
             approximate row height so the scrollbar stays stable. -->
        <template v-for="(row, rPos) in bodyRows" :key="row.header != null ? `gh-${rPos}` : (items[row.idx!]?._uid ?? row.idx)">
        <tr v-if="row.header != null" class="items-group-header" :class="row.level === 2 ? 'items-group-header--type' : ''">
          <td :colspan="totalColCount" :class="row.level === 2 ? 'pl-8' : 'pl-3'" class="py-1">
            <v-icon size="14" class="mr-1">{{ row.level === 2 ? 'mdi-shape-outline' : 'mdi-folder-outline' }}</v-icon>
            <span class="font-weight-bold" style="font-size:12px">{{ row.header }}</span>
            <span class="text-medium-emphasis ml-2" style="font-size:11px">{{ row.count }} поз. · {{ fmtRub(row.sum || 0) }}</span>
          </td>
        </tr>
        <template v-else>
        <template v-for="{ item, idx } in [{ item: items[row.idx!], idx: row.idx! }]" :key="item._uid ?? idx">
        <tr :id="`item-row-${item._uid ?? idx}`" :class="{ 'cv-row': virtualize }">
          <td style="width:36px;padding:0 4px;text-align:center">
            <v-checkbox :model-value="selectedItemIdxs.includes(idx)" density="compact" hide-details :rules="[]"
              @update:model-value="(val: boolean | null) => emit('toggle-item-select', idx, val)" />
          </td>
          <td style="width:36px;text-align:center;color:#888;font-size:12px;font-weight:500">{{ idx + 1 }}</td>
          <td style="min-width:420px">
            <div class="d-flex align-center gap-1">
              <v-tooltip v-if="item._photo_url" location="right">
                <template #activator="{ props: tip }">
                  <v-avatar v-bind="tip" size="36" rounded="sm" class="flex-shrink-0" style="cursor:pointer;overflow:hidden">
                    <img :src="item._photo_url" style="width:36px;height:36px;object-fit:cover;display:block" />
                  </v-avatar>
                </template>
                <img :src="item._photo_url" style="width:200px;height:200px;object-fit:cover;border-radius:8px;display:block" />
              </v-tooltip>
              <v-icon v-else size="28" class="flex-shrink-0 text-medium-emphasis">mdi-package-variant</v-icon>
              <!-- BUG #5: inline catalog matching dropdown (no dialog dive) -->
              <InlineProductMatch
                class="my-1 flex-grow-1 name-match-grow"
                style="min-width:280px"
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
            <!-- Владелец (26.09, закупка PEE-2026-00957 и 27.09, закупка РЕЕ-2026-00912):
                 «в каждом товаре должна быть указана привязка» к категории ФЭО —
                 ПОКАЗЫВАТЬ У КАЖДОЙ позиции с feo_category_id независимо от feoPerItem
                 (в т.ч. когда категория совпадает с шапкой — тогда компактно). Read-only
                 чип (тот же ItemFeoCategoryChip/feoNodes, что и в
                 ItemsTableWish.vue/ItemsTableStages.vue — второе дерево не заводим). При
                 feoPerItem=true категория дополнительно редактируется в feo-attrs-row —
                 дублирования редактирования нет, чип здесь read-only. -->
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
            <!-- Phase 27.1.2: inline contractor убран для не-advance из flat layout. Per-item contractor только в advance_report mode (колонка showContractorColumn справа). -->
          </td>
          <td>
            <!-- food-menu-editor.md: активная спец-форма (food/accommodation/
                 transport) принудительно ставит item_type='услуга' (apply_item_amounts
                 на бэке / applyItemAmounts на фронте) — селектор блокируем, чтобы
                 пользователь не переключил его обратно вручную. -->
            <v-select v-model="item.item_type"
              :items="allowedItemTypes.map(t => ({ value: t, title: t.charAt(0).toUpperCase() + t.slice(1) }))"
              item-title="title" item-value="value" density="compact" variant="outlined"
              hide-details class="my-1" :disabled="readonly || !!itemForm || !!(rowItemFormChoices && rowItemFormChoices.length)"
              @update:model-value="(v: string) => emit('item-type-change', idx, v)" />
          </td>
          <!-- Узкая колонка Кол-во/Ед/Цена заменяется пустой ячейкой-заглушкой
               (сохраняет выравнивание столбцов Итого/Страна/... справа) — сама
               панель формы строки теперь на всю ширину в item-form-row ниже
               (тот же приём, что у feo-attrs-row, см. её комментарий; раньше
               панель жила прямо тут и сжималась до ~220px колонками Кол-во/
               Ед/Цена — владелец, п. С4, 07.10: «странно разбито, непонятно»). -->
          <td v-if="itemForm || (rowItemFormChoices && rowItemFormChoices.length)" colspan="3"></td>
          <template v-else>
          <td>
            <v-tooltip :disabled="!tzFrozen || readonly" :text="tzFrozenTooltip" location="top" max-width="280">
              <template #activator="{ props: tip }">
                <v-text-field v-bind="tip" v-model.number="item.quantity" v-number-only type="number" density="compact"
                  variant="outlined" hide-details class="my-1" :class="{ 'tz-over-plan': planExcessFor?.(item)?.qtyOver }"
                  :disabled="tzDisabled"
                  @update:model-value="emit('calc-item-total', idx)" />
              </template>
            </v-tooltip>
            <div v-if="planForItem?.(item)?.planned_quantity != null" class="text-caption plan-hint"
              :class="planExcessFor?.(item)?.qtyOver ? 'text-error font-weight-bold' : 'text-medium-emphasis'">
              план: {{ formatNumber(planForItem!(item)!.planned_quantity) }}{{ planForItem!(item)!.unit ? ' ' + planForItem!(item)!.unit : '' }}
            </div>
          </td>
          <td>
            <v-select
              v-model="item.unit" :items="unitSelectOptions(item.unit)" density="compact" variant="outlined"
              hide-details class="my-1" :disabled="readonly"
              :error="!isOkeiUnit(item.unit)"
              :title="!isOkeiUnit(item.unit) ? 'Выберите единицу измерения из списка' : undefined"
            />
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
                  density="compact" variant="outlined" hide-details class="my-1"
                  :class="{ 'tz-over-plan': planExcessFor?.(item)?.priceOver }"
                  :disabled="tzDisabled || isItemFeoCategoryLocked(item)"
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
            <AvgPriceHint v-if="item.product_id" :stats="avgPriceFor?.(item) ?? null" :readonly="tzDisabled" @apply="emit('apply-avg-price', idx)" />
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
          </td>
          </template>
          <td>
            <v-text-field :model-value="formatMoneyInput(item.total_price)" readonly density="compact"
              variant="outlined" hide-details bg-color="grey-lighten-4" class="my-1"
              :class="{ 'tz-over-plan': planExcessFor?.(item)?.totalOver }" />
            <template v-if="categoryResidualFor?.(item)?.canViewBudget">
              <div class="text-caption plan-hint text-medium-emphasis">
                Занято по статье: {{ formatNumber(categoryResidualFor(item)!.alreadyPlanned) }} ₽
              </div>
              <div v-if="(categoryResidualFor(item)!.unlinkedActual ?? 0) > 0"
                class="text-caption plan-hint text-medium-emphasis" title="Проверьте, не забыли ли привязать эти позиции к плановым — иначе сумма может задваиваться">
                в том числе не привязано к плану: {{ formatNumber(categoryResidualFor(item)!.unlinkedActual) }} ₽
              </div>
              <!-- Владелец (2026-09-03): база превышения — сколько заложено ПО ФЭО,
                   иначе подсказка «превышение на N ₽» ниже не говорит, от чего. -->
              <div v-if="categoryResidualFor(item)!.feoBudget != null" class="text-caption plan-hint text-medium-emphasis">
                Финансирование по ФЭО: {{ formatNumber(categoryResidualFor(item)!.feoBudget) }} ₽
              </div>
              <div v-if="categoryResidualFor(item)!.residualBeforeItem != null"
                class="text-caption plan-hint"
                :class="categoryPlanResidualDisplay(item)?.cssClass || 'text-medium-emphasis'">
                {{ categoryPlanResidualDisplay(item)?.text }}
              </div>
            </template>
            <!-- Владелец (2026-09-03): у пользователя без права feo_budget.view_leaf —
                 ТОЛЬКО факт и размер превышения, без «занято»/финансирования (из их
                 пары можно вычислить бюджет организации, см. CategoryResidualInfo). -->
            <div v-else-if="categoryExcessOnlyDisplay(item)" class="text-caption plan-hint"
              :class="categoryExcessOnlyDisplay(item)!.cssClass">
              {{ categoryExcessOnlyDisplay(item)!.text }}
            </div>
            <div v-else-if="planForItem?.(item)?.planned_amount != null" class="text-caption plan-hint"
              :class="planExcessFor?.(item)?.totalOver ? 'text-error font-weight-bold' : 'text-medium-emphasis'">
              план: {{ formatNumber(planForItem!(item)!.planned_amount) }} ₽
            </div>
            <div v-if="itemPlanResidualDisplay(item)" class="text-caption plan-hint" :class="itemPlanResidualDisplay(item)!.cssClass">
              {{ itemPlanResidualDisplay(item)!.text }}
            </div>
          </td>
          <td>
            <v-text-field v-model="item.country_origin" density="compact"
              variant="outlined" hide-details class="my-1" placeholder="РФ" :disabled="readonly" />
          </td>
          <td v-if="vatMode === 'per_item'">
            <!-- Дефект «[object Object]» (владелец, закупка РЕЕ-2026-00918, 2026-09-16):
                 v-combobox с v-model="item.vat_rate" ПЛЮС явный @update:model-value на
                 том же событии — v-model компилируется в свой собственный
                 onUpdate:modelValue, оба слушателя сливаются в массив и оба получают
                 «сырое» событие комбобокса; итог зависел от порядка/типа события и мог
                 осесть в поле как объект варианта списка, а не его value. Список ставок
                 теперь фиксированный (0/5/7/10/20/22/Не облагается, см. VAT_RATE_OPTIONS)
                 — свободный ввод (весь смысл v-combobox) не нужен, v-select однозначно
                 отдаёт item-value; ЕДИНСТВЕННЫЙ слушатель — обработчик снаружи
                 (onVatRateChange), который сам пишет item.vat_rate и пересчитывает сумму. -->
            <v-select
              :model-value="item.vat_rate"
              :items="vatRateOptions"
              item-title="title" item-value="value"
              density="compact" variant="outlined" hide-details class="my-1"
              style="min-width:100px" :disabled="readonly"
              placeholder="НДС %"
              @update:model-value="emit('vat-rate-change', idx, $event)" />
            <!-- 2026-10-02: построчный флаг «НДС сверху» (per_item) — effectiveVatOnTop
                 в useVatCalc.ts решает, какая цена перед qty×price: с НДС или без.
                 3 состояния (не checkbox) — путь назад в «как у закупки» (null). -->
            <v-btn-toggle
              :model-value="vatOnTopToTriState(item.vat_on_top)"
              density="compact" rounded="lg" mandatory class="mt-1"
              style="transform:scale(0.8);transform-origin:left"
              :disabled="readonly"
              @update:model-value="(v: string) => emit('vat-on-top-change', idx, triStateToVatOnTop(v as any))"
            >
              <v-btn value="default" size="x-small">как у закупки</v-btn>
              <v-btn value="included" size="x-small">с НДС</v-btn>
              <v-btn value="on_top" size="x-small">сверху</v-btn>
            </v-btn-toggle>
          </td>
          <td v-if="showNeededDate">
            <v-text-field
              :model-value="item.needed_date ?? ''"
              type="date" density="compact" variant="outlined" hide-details class="my-1"
              :disabled="readonly"
              @update:model-value="(e: string) => { item.needed_date = e || null; emit('items-changed') }"
            />
          </td>
          <td v-if="events && events.length" style="min-width:220px">
            <v-autocomplete
              v-if="eventPerItem"
              :model-value="item.event_id ?? null"
              :items="events"
              item-title="name" item-value="id"
              variant="outlined" density="compact" clearable hide-details
              :class="['my-1 full-wrap-autocomplete', { 'has-selection': item.event_id != null }]"
              :placeholder="defaultEventName ? `По умолчанию: ${defaultEventName}` : 'Не выбрано'"
              :disabled="readonly"
              @update:model-value="(v: number | null) => emit('item-event-change', idx, v ?? null)"
            >
              <template #selection="{ item: sel }">
                <span class="full-wrap-selection">{{ sel.raw?.name || sel.title }}</span>
              </template>
            </v-autocomplete>
            <div v-else class="d-flex align-center justify-space-between ga-1 my-1">
              <span class="text-caption text-medium-emphasis" style="white-space:normal;line-height:1.3">
                {{ defaultEventName ? `как в шапке (${defaultEventName})` : 'как в шапке (не выбрано)' }}
              </span>
              <v-btn
                v-if="!readonly"
                size="x-small"
                variant="text"
                color="primary"
                density="compact"
                @click="emit('enable-event-per-item')"
              >
                Выбрать своё
              </v-btn>
            </div>
          </td>
          <td v-if="showContractorColumn" :style="{ ...resizeStyle('contractor'), minWidth: '280px' }">
            <v-autocomplete
              :model-value="item.contractor_id ? contractors.find(c => c.id === item.contractor_id) || null : null"
              :items="contractors" item-title="name" item-value="id" return-object
              variant="outlined" density="compact" clearable auto-select-first hide-details
              :class="['my-1 full-wrap-autocomplete', { 'has-selection': !!item.contractor_id }]"
              :custom-filter="contractorFilter" :loading="contractorLookupLoading[idx] === true"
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
          </td>
          <td>
            <div class="d-flex">
              <!-- Владелец 2026-08-18: разбивка позиции по разным категориям ФЭО
                   (напр. 66 огнетушителей → 41 по одной категории, 25 по другой).
                   Доступно от 2 единиц количества, недоступно в readonly. Замок
                   (владелец, 2026-09-20/21): позиция из заявки/плана — категория
                   меняется только в плане, кнопка disabled с тем же текстом, что
                   и построчный пикер (itemFeoLockTooltip). -->
              <v-tooltip v-if="!readonly && (item.quantity ?? 0) >= 2" :text="itemFeoLockTooltip(item) || 'Разбить по категориям ФЭО'" location="top">
                <template #activator="{ props: tip }">
                  <v-btn v-bind="tip" icon="mdi-call-split" variant="text" size="small" color="primary"
                    data-testid="split-item-btn"
                    :disabled="isItemFeoCategoryLocked(item) || isWishItemCategoryLockedByPlan(item, !!isWishStage)"
                    @click="emit('split-item', idx)" />
                </template>
              </v-tooltip>
              <!-- «Перенести в другую закупку заявки…» (владелец, замечание 2,
                   правка 2026-09-21) — только когда закупка пришла из заявки
                   (purchaseWishId) и есть реальный id закупки-источника. -->
              <v-menu v-if="!readonly && purchaseId != null && purchaseWishId != null" location="end top"
                @update:model-value="(v: boolean) => { if (v) emit('open-move-menu') }">
                <template #activator="{ props: menuProps }">
                  <v-btn v-bind="menuProps" icon="mdi-swap-horizontal" variant="text" size="small" color="primary"
                    title="Перенести в другую закупку заявки" data-testid="move-to-purchase-btn" />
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
              <v-btn icon="mdi-delete-outline" variant="text" size="small" color="error"
                :disabled="readonly" @click="emit('remove-item', idx)" />
            </div>
          </td>
        </tr>
        <!-- Панель формы строки («Проживание»/«Питание» и т.п.) — на всю ширину
             таблицы, той же конструкцией, что ФЭО-подстрока ниже (colspan на
             весь totalColCount, под строкой позиции, без узких колонок
             Кол-во/Ед/Цена). Владелец, п. С4, 07.10: формула должна быть одной
             ровной строкой с полями одинаковой ширины — в колонке ~220px это
             невозможно, поля переносились столбиком. -->
        <tr v-if="itemForm || (rowItemFormChoices && rowItemFormChoices.length)" class="item-form-row" :class="{ 'cv-row': virtualize }">
          <td :colspan="totalColCount">
            <ItemRowFormSwitch
              :row-item-form-choices="rowItemFormChoices"
              :item-form="itemForm"
              :row-form="item.item_form"
              :fields="itemFormFields"
              :model-value="item.extra_attrs"
              :unit-price="item.unit_price"
              :disabled="readonly || tzDisabled"
              @update:row-form="(v) => { item.item_form = v; emit('calc-item-total', idx) }"
              @update:model-value="(v) => { item.extra_attrs = v; emit('calc-item-total', idx) }"
              @update:unit-price="(v) => { item.unit_price = v; emit('calc-item-total', idx) }"
            />
          </td>
        </tr>
        <!-- ФЭО-подстрока на всю ширину таблицы: путь категории ФЭО обычно длинный
             («Родитель › Подкатегория › Конечная категория (уточнение)») и не помещается
             в узкую 90px колонку «Тип» — раньше рендерился внутри неё и переносился по
             одному слову, растягивая строку на ~700-1000px по вертикали («лапша»).
             Вынесено из узкой колонки по аналогии с ItemsTableStages.vue (stage-attrs-row). -->
        <tr v-if="feoPerItem || allowPerItemPlan || hasFeoBinding(item)" class="feo-attrs-row" :class="{ 'cv-row': virtualize }">
          <td></td>
          <td></td>
          <td :colspan="totalColCount - 2">
            <div class="d-flex align-start ga-4 flex-wrap py-1">
              <template v-if="feoPerItem || (item.from_plan && item.feo_category_id != null && item.feo_category_id !== defaultFeoCategoryId)">
                <!-- data-field="item-feo-category-select-<uid>" — цель useWishForm.ts::
                     highlightMissingFeoCategory (kind='item'), wishFeoMissingTarget.ts.
                     Координатор (2026-10-26): id="item-row-<uid>" (строка 49 выше) висит
                     на ВЕРХНЕЙ строке товара (с корзиной удаления) — целиться туда для
                     подсветки ПОЛЯ категории опасно, стрелка утыкалась в иконку корзины.
                     Это поле — в ОТДЕЛЬНОЙ feo-attrs-row строкой ниже, нужен свой узкий id.
                     Владелец (29.10.2026): привязка видна ВСЕГДА, если она есть
                     (hasFeoBinding) — даже когда feoPerItem выключен; в этом случае
                     построчное редактирование запрещено (!feoPerItem в readonly ниже),
                     тот же itemFeoLockTooltip объясняет блокировку, когда она есть. -->
                <div :data-field="`item-feo-category-select-${item._uid ?? idx}`" style="flex:2 1 520px;min-width:320px">
                  <v-tooltip :text="itemFeoLockTooltip(item) || (!feoPerItem ? 'Категория/плановая позиция меняется только в режиме построчного ФЭО' : '')" :disabled="!itemFeoLockTooltip(item) && feoPerItem" location="top">
                    <template #activator="{ props: lockTip }">
                      <div v-bind="lockTip">
                        <FeoTreeSelect
                          :model-value="item.feo_node_id ?? item.feo_category_id"
                          :nodes="feoNodes"
                          :leaves="feoLeaves"
                          :plan-positions="plannedItems || []"
                          :node-amounts="nodeAmounts"
                          :readonly="feoReadonly || isItemFeoCategoryLocked(item) || isWishItemCategoryLockedByPlan(item, !!isWishStage) || !feoPerItem"
                          :error="isFeoMissing(item)"
                          label="Категория ФЭО"
                          required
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
                </div>
                <div v-if="feoPerItem && isOverBudget(item)" class="text-caption text-warning mt-2 d-flex align-center ga-1" style="white-space:nowrap">
                  <v-icon icon="mdi-alert-outline" size="14" />
                  Превышение: {{ fmtRub(overBudgetDelta(item)) }}
                </div>
              </template>
              <!-- F-PLAN: выбор плановой позиции плана закупок (Ур.5 ФЭО) для этой позиции.
                   category-id — узел каскада (лист или промежуточный), НЕ только feo_category_id;
                   владелец 2026-08-17: в общем режиме (без своей категории у строки) падает на
                   defaultFeoCategoryId — категорию, выбранную один раз в шапке заявки/закупки.
                   Владелец (29.10.2026): видна всегда при hasFeoBinding(item), даже вне режима —
                   readonly дополнительно форсируется ниже, когда показана только из-за привязки. -->
              <div
                v-if="feoPlannedPerItem || allowPerItemPlan || hasFeoBinding(item)"
                :data-field="`item-feo-planned-select-${item._uid ?? idx}`"
                style="flex:1 1 320px;min-width:260px"
              >
                <FeoPlannedItemsSelect
                  :readonly="feoReadonly || !(feoPlannedPerItem || allowPerItemPlan)"
                  :model-value="plannedSelectionFor ? plannedSelectionFor(item) : null"
                  :category-id="effectiveCategoryId(item)"
                  :nodes="feoNodes" :items="plannedItems || []"
                  :subsidy-id="subsidyId"
                  :amount="item.total_price" dense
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
              </div>
            </div>
          </td>
        </tr>
        </template>
        </template>
        </template>
        <tr v-if="!items.length">
          <td :colspan="totalColCount" class="text-center text-medium-emphasis py-4">
            Нет позиций. Нажмите «Добавить позицию».
          </td>
        </tr>
      </tbody>
      <tfoot v-if="items.length">
        <tr>
          <td colspan="7" class="text-right pr-3 py-2 text-caption font-weight-bold">НМЦД итого:</td>
          <td class="py-2 font-weight-bold text-blue-darken-2">
            {{ totalNmck.toLocaleString('ru-RU') }} ₽
          </td>
          <td :colspan="totalColCount - 8"></td>
        </tr>
      </tfoot>
    </v-table>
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
import MarketPriceHint from '@/components/items/MarketPriceHint.vue'
import { isSubsidyPlanItem, applyMarketPriceToItem } from '@/composables/useMarketPriceCheck'
import type { AvgPriceStats } from '@/utils/avgPrice'
import type { MatchCandidate } from '@/composables/useItemMatching'
import type { FeoPlanSelection, FeoPlanPosition } from '@/composables/useFeoPlannedResiduals'

import type { FeoMatchCandidate } from '@/composables/useFeoPlanMatching'
import type { Contractor, EventOption, ProductLike, ItemsDisplayRow } from '@/components/items/types'
import type { FeoNode } from '@/composables/useFeoLeaves'
import { formatPlanResidual, formatMoneyInput, moneyFieldDisplay, moneyFieldOnInput, moneyFieldOnBlur } from '@/utils/numberFormat'
import { UNIT_PRICE_NOT_FIXED_HINT, PLAN_PRICE_LOCKED_HINT } from '@/constants/planPriceLabels'
import { isItemFeoCategoryLocked, feoLockChipLabel, FEO_CATEGORY_LOCKED_HINT, isWishItemCategoryLockedByPlan, hasFeoBinding } from '@/utils/feoItemLock'
// item-forms-accommodation-transport.md: при спец-форме позиции («Проживание»/
// «Перевозки автобусом») колонки Кол-во/Ед./Цена заменяются полями формы —
// ItemRowFormSwitch.vue (переключатель формы строки + ItemFormFields внутри),
// единственный рендерер (Правило №6), общий для Flat/Stages/Wish/ItemsCardsView.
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
// small lists render identically to before.
const VIRT_THRESHOLD = 40

const props = defineProps<{
  items: EditorItem[]
  readonly: boolean
  // item-forms-accommodation-transport.md: форма позиций текущей закупки (null —
  // обычная закупка, колонки Кол-во/Ед./Цена рендерятся как раньше без изменений).
  itemForm?: ItemFormCode | null
  itemFormFields?: ItemFormField[]
  itemFormLabel?: string
  // «Проживание и питание» (решение владельца): contract_form, допускающие
  // ВЫБОР формы НА СТРОКЕ — непусто только для таких contract_form (item.item_form,
  // переключатель рендерится прямо в строке, fields берутся по эффективной форме
  // ЭТОЙ строки, не по единому itemForm выше). null/undefined — поведение как раньше.
  rowItemFormChoices?: ItemFormCode[] | null
  // Владелец (2026-08-19): согласующий заявки видит состав заблокированным
  // (readonly=true), но должен иметь возможность перераспределить категорию/
  // плановую позицию ФЭО построчно — см. одноимённый проп в PurchaseItemsEditor.vue.
  // Действует ТОЛЬКО на FeoTreeSelect/FeoPlannedItemsSelect ниже (см. feoReadonly),
  // остальные поля строки остаются readonly как есть.
  feoAttrsEditable?: boolean
  // Владелец (пакет 2, 22.10.2026, заявка №209): редактор общий с закупкой —
  // isWishStage=true (прокинуто из PurchaseItemsEditor.vue::isWishStage) включает
  // ДОПОЛНИТЕЛЬНЫЙ замок построчной категории ФЭО у ЛЮБОЙ позиции заявки с
  // feo_planned_item_id (см. utils/feoItemLock.ts::isWishItemCategoryLockedByPlan),
  // не только from_plan — для закупки (isWishStage не передан/false) поведение
  // не меняется.
  isWishStage?: boolean
  // Шаг 2 «план ≠ факт» (сессия 2026-08-06): закупка объявлена (статус «Ведётся
  // работа» и далее) — кол-во/цена ТЗ заморожены. Считается в родителе
  // (PurchaseItemsEditor.vue::tzFrozen) по purchaseStatus.
  tzFrozen?: boolean
  allowedItemTypes: string[]
  vatMode: 'uniform' | 'per_item'
  feoPerItem: boolean
  // F-PLAN: разные плановые позиции плана закупок (Ур.5 ФЭО) для каждого товара
  feoPlannedPerItem?: boolean
  // Владелец (сессия 2026-08-17): показать построчный пикер/кнопку «Создать в плане
  // закупок» ДАЖЕ когда feoPerItem=false (общая категория ФЭО на всю закупку) — см.
  // комментарий у одноимённого пропа в PurchaseItemsEditor.vue.
  allowPerItemPlan?: boolean
  // Фолбэк категории для построчного FeoPlannedItemsSelect, когда у самой позиции
  // своей feo_node_id/feo_category_id нет (обычный случай в общем режиме — категория
  // выбирается один раз в шапке, а не на каждой строке).
  defaultFeoCategoryId?: number | null
  plannedItems?: any[]
  // F-PLAN2: производный выбор { kind, id } | null для FeoPlannedItemsSelect по
  // фактическим полям позиции (feo_planned_item_id / feo_category_id / over_plan) —
  // см. plannedSelectionFor() в PurchaseItemsEditor.vue (общая логика для всех 3 таблиц).
  plannedSelectionFor?: (item: EditorItem) => FeoPlanSelection | null
  // Дефект 2/4 (владелец, 2026-09-16): «раньше кнопка предлагала подходящие плановые
  // позиции сама» — восстановлено через уже существующий бэкенд/UI-блок «похожие
  // плановые позиции» (FeoPlannedMatchSuggestions.vue, был построен, но нигде не
  // вызывался для позиций закупки/заявки, см. useItemsPlanSuggest.ts в
  // PurchaseItemsEditor.vue). Функция-проп по тому же паттерну, что и
  // plannedSelectionFor выше — без пропа блок просто не рендерится (back-compat).
  itemCandidates?: (item: EditorItem) => FeoMatchCandidate[]
  // Авансовый отчёт (владелец, 30.09.2026) — см. одноимённый проп в
  // FeoPlannedItemsSelect.vue/PurchaseItemsEditor.vue: пикер плановой позиции
  // заменяется коротким статусом «План: авто (из чека)».
  isAdvance?: boolean
  // Жалоба владельца (сессия 2026-08-19): «выбрано»/«остаток» не учитывали переключатели,
  // включённые ПРЯМО СЕЙЧАС в этой форме — только серверные числа. Карта
  // feo_planned_item_id → сумма позиций ЭТОЙ формы (см. pendingByPlannedItem в
  // PurchaseItemsEditor.vue), прокидывается как есть в FeoPlannedItemsSelect.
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
  // 2026-09-21) — id заявки, ИЗ КОТОРОЙ пришла ЭТА закупка (НЕ путать с wishId
  // выше — тот про форму заявки). null → пункт меню «→ В другую закупку заявки…»
  // не рендерится. siblingPurchases/siblingPurchasesLoading — состояние из
  // composables/purchase/useMoveToSiblingPurchase.ts, ЕДИНСТВЕННЫЙ источник
  // (Правило №6), живёт в родителе (PurchaseItemsEditor.vue), сюда приходит готовым.
  purchaseWishId?: number | null
  siblingPurchases?: { id: number; label: string; disabled: boolean; disabledReason: string | null }[]
  siblingPurchasesLoading?: boolean
  // Шаг 5 «ТЗ не дороже и не больше плана» (владелец, 2026-08-07): найти плановую
  // строку позиции (для подписи «план: N шт / N ₽») и проверить превышение
  // (для подсветки) — обе считаются один раз в родителе (см. planForItem/
  // planExcessFor в PurchaseItemsEditor.vue), тот же источник, что и
  // plannedSelectionFor выше.
  planForItem?: (item: EditorItem) => FeoPlanPosition | null
  planExcessFor?: (item: EditorItem) => { plan: FeoPlanPosition; qtyOver: boolean; priceOver: boolean; totalOver: boolean } | null
  // Владелец (2026-08-26, заявка №45/Минтруд_2026): «уже запланировано по статье» +
  // «остаток на статье (с учётом данной закупки)» под суммой позиции — ТОЛЬКО для
  // фолбэка plannedAggregateForCategory (нет конкретной выбранной плановой позиции).
  // Не путать с planForItem/planExcessFor — те продолжают работать по-старому для
  // настоящей выбранной плановой позиции (kind='planned_item'). См. одноимённую
  // функцию в PurchaseItemsEditor.vue.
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
  resizeStyle: (key: string) => Record<string, string>
  onResizeStart: (e: MouseEvent, key: string) => void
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
  // rows render in natural items[] order exactly as before.
  displayRows?: ItemsDisplayRow[] | null
}>()

const virtualize = computed(() => props.items.length > VIRT_THRESHOLD)

// Шаг 2 «план ≠ факт»: кол-во/цена ТЗ недоступны для правки, если закупка уже
// объявлена (см. ItemsTableStages.vue — тот же паттерн).
const tzDisabled = computed(() => props.readonly || !!props.tzFrozen)
const tzFrozenTooltip = 'Закупка объявлена — кол-во и цена ТЗ зафиксированы. Итоговую цену по результатам закупки внесите в договоре закупки.'
// См. feoAttrsEditable выше — построчные ФЭО-контролы остаются кликабельными
// даже при readonly=true, если родитель явно это разрешил.
const feoReadonly = computed(() => props.readonly && !props.feoAttrsEditable)

// Замок категории (владелец, 2026-09-20): позиция, пришедшая из заявки
// (wish_item_id) или привязанная к плановой позиции (feo_planned_item_id) —
// её собственная категория ФЭО меняется только в плане закупок, построчный
// пикер здесь заблокирован (utils/feoItemLock.ts, ПРАВИЛО №6 — тот же текст,
// что и в шапке закупки CreateOrderView.vue). Бэкенд отклоняет попытку 422
// ITEM_FEO_CATEGORY_LOCKED_FROM_PLAN — это лишь UX-подсказка ДО отправки.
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

const bodyRows = computed<ItemsDisplayRow[]>(() =>
  props.displayRows ?? props.items.map((_, i) => ({ idx: i }))
)

const totalColCount = computed(() =>
  10 + (props.vatMode === 'per_item' ? 1 : 0) + (props.showNeededDate ? 1 : 0) + (props.events && props.events.length ? 1 : 0) + (props.showContractorColumn ? 1 : 0)
)
const defaultEventName = computed(() =>
  props.defaultEventId != null ? (props.events || []).find(e => e.id === props.defaultEventId)?.name || '' : ''
)

// Задача владельца (сессия 2026-08-21): GET /api/purchases/{id} отдаёт на каждой
// позиции plan_residual (её собственный остаток плановой позиции, посчитанный
// сервером — контракт backend-агента) — показываем ТОЛЬКО когда он отрицательный
// (реальное превышение), тем же хелпером formatPlanResidual, что и остальные места
// «остаток/превышение». item.plan_residual необязателен: у новых, ещё не
// сохранённых позиций его нет — блок тихо не рендерится (без заглушек).
function itemPlanResidualDisplay(item: EditorItem) {
  const r = (item as any)?.plan_residual
  if (r == null) return null
  const d = formatPlanResidual(r)
  return d.negative ? d : null
}

// Владелец (2026-08-26): «Остаток на статье» (ФЭО − уже запланировано) до ввода
// суммы позиции, «Остаток на статье с учётом данной закупки» (тот же остаток минус
// сумма ЭТОЙ позиции) — как только она введена. Тем же хелпером formatPlanResidual,
// что и остальные места «остаток/превышение» в проекте (отрицательное — красным).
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
// статью его хотелка», НЕ состояние статьи целиком): у пользователя БЕЗ
// feo_budget.view_leaf categoryResidualFor отдаёт ТОЛЬКО excessAmount — уже
// клипованный суммой ЭТОЙ позиции (см. CategoryResidualInfo.excessAmount в
// PurchaseItemsEditor.vue) — единственная цифра, которую можно показать.
// Подпись сознательно называет «эту позицию», а не статью, — человек не должен
// принять число за состояние статьи целиком.
function categoryExcessOnlyDisplay(item: EditorItem) {
  const info = props.categoryResidualFor?.(item)
  if (!info || info.canViewBudget || info.excessAmount == null) return null
  return formatPlanResidual(-info.excessAmount, { negativeLabel: 'Эта позиция выходит за статью на' })
}

const emit = defineEmits<{
  'toggle-select-all': [val: boolean | null]
  'toggle-item-select': [idx: number, val: boolean | null]
  'inline-match-pick': [idx: number, candidate: MatchCandidate]
  'inline-match-create-new': [idx: number]
  'inline-match-clear': [idx: number]
  'inline-match-search-text': [idx: number, text: string]
  /** Пункт «Искать «…» в магазинах» из InlineProductMatch.vue (владелец,
   *  29.10.2026) — ДЕФЕКТ приёмки 29.10.2026: этого emit'а здесь не было
   *  вовсе (добавлен только в InlineProductMatch.vue и в "wish shape" ветке
   *  PurchaseItemsEditor.vue/ItemsTableWish.vue, которую WishFormDialog.vue
   *  НЕ использует — он передаёт item-shape="purchase", поэтому реально
   *  рендерится ЭТА таблица), клик по пункту просто терялся — ни один
   *  родитель его не слушал, PurchaseItemsEditor.vue тоже это получил. */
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
.col-resize-handle {
  position: absolute;
  top: 0; right: 0; bottom: 0;
  width: 6px;
  cursor: col-resize;
  user-select: none;
}
.col-resize-handle:hover {
  background: rgba(var(--v-theme-primary), 0.3);
}
th { position: relative; }

/* Владелец (2026-08-31): «чем ты сумму сместил выше? было нормально, когда они в
   один ряд с остальными значениями. Комментарии смести ниже, а не пол суммы
   поднимай». Подписи под суммой («Уже запланировано по статье», «Остаток на
   статье…») делают ячейку выше, а при вертикальном центрировании по умолчанию
   поле ввода суммы уезжало вверх относительно «Кол-во»/«Цена ед.»/«Страна».
   Выравниваем содержимое ячеек по верху — поля всех колонок встают на одну
   линию, а подписи просто уходят вниз. Служебные узкие колонки (чекбокс, №)
   остаются по центру: там подписей нет, а по верху они смотрелись бы криво. */
tbody td { vertical-align: top; }
tbody td:first-child,
tbody td:nth-child(2) { vertical-align: middle; }

/* F-PIF2: soft-warning при превышении FEO плана */
.feo-over-budget :deep(.v-field) {
  background: rgba(255, 193, 7, 0.08);
  border-color: rgba(255, 193, 7, 0.5);
}
.feo-missing :deep(.v-field) {
  background: rgba(244, 67, 54, 0.06);
  border-color: rgba(244, 67, 54, 0.5);
}

/* Шаг 5 «ТЗ не дороже и не больше плана» (владелец, 2026-08-07): подсветка
   ДО отправки — зеркалит backend-гейт assert_tz_not_over_plan, чтобы 409
   не был первым, что видит пользователь. */
.tz-over-plan :deep(.v-field) {
  background: rgba(244, 67, 54, 0.08);
  border-color: rgb(244, 67, 54);
}
.plan-hint {
  line-height: 1.3;
  margin-top: 2px;
}

/* Perf: content-visibility virtualization for large lists (> VIRT_THRESHOLD).
   Browser skips layout/paint of offscreen rows; contain-intrinsic-size reserves
   an approximate row height so scroll position / scrollbar stay stable. Applied
   only via the cv-row class which is toggled on when items.length > threshold. */
.cv-row {
  content-visibility: auto;
  contain-intrinsic-size: auto 88px;
}

/* ФЭО-подстрока (полная ширина, под строкой позиции) — визуально примыкает к
   родительской строке, без собственной верхней границы/фона. */
.feo-attrs-row td {
  border-top: none;
  padding-top: 0;
}

/* Панель формы строки (Проживание/Питание) — тот же приём, что у
   feo-attrs-row выше: примыкает к родительской строке без своей границы. */
.item-form-row td {
  border-top: none;
  padding-top: 0;
  padding-bottom: 8px;
}

/* Группировка позиций по категориям/видам: строки-заголовки групп */
.items-group-header td {
  background: rgba(var(--v-theme-primary), 0.06);
  border-top: 1px solid rgba(var(--v-theme-primary), 0.2);
}
.items-group-header--type td {
  background: rgba(var(--v-theme-primary), 0.03);
  border-top: 1px dashed rgba(var(--v-theme-primary), 0.15);
}

/* SN-UX: шрифт 12px во всех inline-полях flat-таблицы позиций */
.items-flat-table :deep(.v-field__input) { font-size: 12px !important; }
.items-flat-table :deep(.v-field__field) { font-size: 12px; }
.items-flat-table :deep(.v-select__selection) { font-size: 12px; }
.items-flat-table :deep(.v-autocomplete .v-field__input) { font-size: 12px !important; }
.items-flat-table :deep(.v-textarea .v-field__input) { font-size: 12px !important; }
.full-wrap-autocomplete :deep(.v-field__input) { flex-wrap: wrap; height: auto; min-height: 36px; padding-top: 5px; padding-bottom: 5px; }
.full-wrap-autocomplete.has-selection :deep(.v-field:not(.v-field--focused) input) { flex: 0 0 2px; width: 2px; min-width: 2px; opacity: 0; padding: 0; }
.full-wrap-autocomplete :deep(.v-autocomplete__selection) { max-width: 100%; margin: 2px 0; }
.full-wrap-selection { white-space: normal; word-break: break-word; line-height: 1.3; font-size: 12px; }
</style>
