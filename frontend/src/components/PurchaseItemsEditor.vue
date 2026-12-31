<template>
  <div class="purchase-items-editor">
    <!-- Header row -->
    <div class="d-flex align-center justify-space-between mb-2 flex-wrap ga-2">
      <span class="text-subtitle-1 font-weight-bold">
        {{ props.itemsTitle ?? (itemShape === 'purchase' ? 'Позиции закупки' : 'Позиции') }}
      </span>
      <div class="d-flex align-center ga-2 flex-wrap">
        <!-- View-mode toggle (hidden on mobile, which is forced to cards) -->
        <v-btn-toggle v-if="!mobile && !isFoodForm" v-model="viewMode" density="compact" mandatory variant="outlined">
          <v-tooltip text="Таблица" location="top">
            <template #activator="{ props: tip }">
              <v-btn v-bind="tip" value="table" size="small" icon="mdi-table" />
            </template>
          </v-tooltip>
          <v-tooltip text="Карточки" location="top">
            <template #activator="{ props: tip }">
              <v-btn v-bind="tip" value="cards" size="small" icon="mdi-view-grid" />
            </template>
          </v-tooltip>
        </v-btn-toggle>
        <!-- Владелец 2026-08-18: «сделать кнопку, чтобы разворачивались все позиции сразу» —
             видна только когда есть строки с раскрытием (stagesEnabled → ItemsTableStages,
             единственное представление с expand-row ТЗ/Договор/Поставка; у Flat/Cards
             раскрытия нет вовсе). -->
        <v-btn v-if="stagesEnabled && localItems.length > 0"
          variant="tonal" size="small"
          :prepend-icon="allExpanded ? 'mdi-unfold-less-horizontal' : 'mdi-unfold-more-horizontal'"
          @click="toggleExpandAll">
          {{ allExpanded ? 'Свернуть всё' : 'Развернуть всё' }}
        </v-btn>
        <v-btn v-if="selectedItemIdxs.length > 0 && !props.readonly"
          variant="tonal" prepend-icon="mdi-delete-sweep-outline" size="small" color="error"
          @click="removeSelectedItems">
          Удалить ({{ selectedItemIdxs.length }})
        </v-btn>
        <!-- ISSUE-3 PART B: bulk-assign FEO level to selected items -->
        <v-btn v-if="props.feoPerItem && selectedItemIdxs.length > 0 && !props.readonly"
          variant="tonal" prepend-icon="mdi-format-list-bulleted-type" size="small" color="primary"
          @click="openBulkFeoDialog">
          Назначить ФЭО для выбранных ({{ selectedItemIdxs.length }})
        </v-btn>
        <!-- Владелец 2026-08-06: «если делаются разные категории ФЭО... должна быть общая
             кнопка "Создать в плане закупок" — при нажатии на неё все позиции, которые не
             привязались к плановым, надо создать будут в соответствующих категориях, как
             плановые, которые для них выбраны». Видна в режиме «Разные плановые позиции
             для каждого товара» (feoPlannedPerItem) — ИЛИ allowPerItemPlan (Дефект 2,
             владелец 2026-08-20): заявка передаёт feoPlannedPerItem=false всегда (проп
             ещё управляет автозаполнением), но построчный выбор плановой позиции и эта
             кнопка должны быть доступны и там — см. allow-per-item-plan у ItemsTableFlat/
             ItemsCardsView/ItemsTableStages, тот же паттерн. Видна, когда есть хоть одна
             непривязанная к плановой позиция (с категорией или без — без категории кнопка
             ниже просто заблокирована с объяснением, а не спрятана молча).
             Владелец (2026-09-04, заявка №55): «согласующий может создавать плановые
             позиции, куда делась общая кнопка "создать плановые для всех позиций сразу"?» —
             у заявки readonly=true (состав закупки не его дело), но feoAttrsEditable=true
             (право wish.edit_feo + он в цепочке согласования) даёт ему ФЭО-распределение,
             а кнопка проверяла только !props.readonly и гасла. Условие теперь пускает по
             readonly ИЛИ feoAttrsEditable — тот же режим, что уже разрешён построчным
             FeoTreeSelect/FeoPlannedItemsSelect (см. комментарий у feoAttrsEditable в
             defineProps ниже). -->
        <!-- Авансовый отчёт (владелец, 30.09.2026, решение повторное и жёсткое): «не
             сопоставляем» — обе кнопки ниже предполагают ЛИБО ручной поиск существующей
             плановой позиции (Привязать к плану), ЛИБО ручное решение завести новую
             (Создать в плане закупок). Для авансового позиция получает свою плановую
             позицию сама при сохранении (app/services/advance_auto_plan.py) — обе кнопки
             скрыты целиком, не просто заблокированы. -->
        <v-tooltip :disabled="itemsMissingCategoryForPlan.length === 0" location="top" max-width="360">
          <template #activator="{ props: tip }">
            <span v-bind="tip">
              <v-btn v-if="(!props.readonly || props.feoAttrsEditable) && !isAdvance && (props.feoPlannedPerItem || props.allowPerItemPlan) && (needPlanCount > 0 || itemsMissingCategoryForPlan.length > 0)"
                variant="tonal" prepend-icon="mdi-clipboard-plus-outline" size="small" color="primary"
                :class="{ 'plan-bulk-btn-blocked': itemsMissingCategoryForPlan.length > 0 }"
                @click="itemsMissingCategoryForPlan.length > 0 ? highlightMissingCategoryForPlan() : openCreatePlannedBulkDialog()">
                Создать в плане закупок ({{ needPlanCount }})
              </v-btn>
            </span>
          </template>
          У {{ itemsMissingCategoryForPlan.length }} {{ itemsMissingCategoryForPlan.length === 1 ? 'позиции' : 'позиций' }}
          не выбрана конечная категория ФЭО — заполните её, иначе для этих строк нельзя создать плановую позицию:
          {{ itemsMissingCategoryForPlan.slice(0, 5).map(r => `№${r.idx + 1} «${r.name}»`).join(', ') }}{{ itemsMissingCategoryForPlan.length > 5 ? `, …и ещё ${itemsMissingCategoryForPlan.length - 5}` : '' }}
        </v-tooltip>
        <!-- Дефект 2 (владелец, 2026-09-16): «была возможность привязать ВСЕ позиции к
             ИМЕЮЩИМСЯ плановым одной кнопкой» — рядом с «Создать в плане закупок» (та
             всегда заводит НОВУЮ плановую позицию), эта сначала ищет среди уже
             существующих (POST /feo-planned-items/match, тот же матчер) и предлагает
             привязку с чекбоксами (useFeoPlannedBulkMatch.ts). Видна при тех же условиях
             доступа, что и «Создать в плане закупок», плюс нужна субсидия (матчер ищет
             по её плановым позициям) и хоть одна непривязанная строка. -->
        <v-btn
          v-if="(!props.readonly || props.feoAttrsEditable) && props.subsidyId && !isAdvance && bulkMatch.canOpenBulkMatch.value"
          variant="tonal" prepend-icon="mdi-link-variant" size="small" color="primary"
          @click="bulkMatch.openBulkMatchDialog()">
          Привязать к плану ({{ bulkMatch.unlinkedForMatch.value.length }})
        </v-btn>
        <v-btn
          v-if="selectedItemIdxs.length > 0 && hasUncatalogedSelected && !props.readonly"
          size="small" variant="tonal" color="teal"
          prepend-icon="mdi-database-plus"
          @click="startBulkAddToCatalog">
          Добавить в каталог ({{ uncatalogedSelectedCount }})
        </v-btn>
        <slot name="toolbar-actions" />
        <v-btn v-if="!props.readonly"
          variant="tonal" prepend-icon="mdi-plus" size="small"
          @click="addItem(true)">
          Добавить позицию
        </v-btn>
        <v-btn v-if="(props.supportsExcelImport || props.supportsSmartImport) && !props.readonly"
          variant="outlined" prepend-icon="mdi-file-upload-outline" size="small" color="success"
          @click="openSmartImportDialog">
          Импорт (файл / ссылка)
        </v-btn>
      </div>
    </div>

    <!-- Phase 27.1 D-01 / Волна 4 п.22: Contract items toolbar (only when stagesEnabled).
         Владелец: прежняя кнопка «Скопировать из заявки» была неочевидна — непонятно,
         что она копирует ВСЁ (включая количество/цену) и СТИРАЕТ уже введённые
         позиции договора. Разделена на две: полный перенос (с подтверждением, что
         сотрёт N позиций) и точечная подстановка только названий (без подтверждения —
         количество/цена/сумма/товар не трогаются, стирать нечего). -->
    <div v-if="stagesEnabled && !props.readonly" class="d-flex ga-2 mb-2 flex-wrap">
      <v-btn
        variant="tonal" prepend-icon="mdi-content-copy" size="small" color="success"
        :loading="contractItemCopying"
        :disabled="localContractItems.length > 0 && localItems.length === 0"
        @click="handleCopyFromPurchase"
      >
        Перенести все позиции из ТЗ в договор
      </v-btn>
      <v-btn
        v-if="!isFoodForm"
        variant="tonal" prepend-icon="mdi-form-textbox" size="small" color="primary"
        :loading="contractNamesCopying"
        :disabled="localContractItems.length === 0"
        @click="handleCopyNamesFromPurchase"
      >
        Подставить названия из ТЗ
      </v-btn>
      <v-btn
        v-if="!isFoodForm"
        variant="tonal" prepend-icon="mdi-file-import" size="small" color="primary"
        @click="openContractImportDialog"
      >
        Импорт из файла/QR
      </v-btn>
      <!-- Владелец, чек-лист п.22 (2026-10-13): «в Поставку тоже должна быть возможность
           перенести все позиции из Договора» — тот же механизм, что кнопка выше, одна
           стадия дальше. Видна только когда «Поставка» вообще редактируется
           (isDelivered — delivered/paid, см. ItemsTableStages.vue::isDelivered тот же
           флаг), до этого переносить в Поставку нечего показывать. -->
      <v-btn
        v-if="purchaseStatus === 'delivered' || purchaseStatus === 'paid'"
        variant="tonal" prepend-icon="mdi-content-copy" size="small" color="purple"
        :loading="deliveryItemCopying"
        :disabled="localContractItems.length === 0"
        @click="handleCopyContractToDelivery"
      >
        Перенести все позиции из договора в поставку
      </v-btn>
    </div>

    <!-- Единый блок НДС (владелец, закупка РЕЕ-2026-00918, 2026-09-16): «НДС должно
         быть в ОДНОМ месте, в панели "Позиции закупки"» — раньше здесь был только
         переключатель режима, а сама ставка/статья НК РФ вводились в отдельной
         секции «Параметры договора» (PurchaseContractParamsSection.vue), которую
         пришлось искать. Извлечено в components/purchase/PurchaseVatBlock.vue —
         единственный источник значений: props.vatApplicable/vatRate/
         vatExemptionArticle/vatMode, мутируются только через emit наверх. -->
    <PurchaseVatBlock
      v-if="itemShape === 'purchase' && !isFoodForm"
      :mobile="mobile"
      :readonly="props.readonly"
      :vat-mode="props.vatMode || 'uniform'"
      :vat-applicable="props.vatApplicable"
      :vat-rate="props.vatRate"
      :vat-exemption-article="props.vatExemptionArticle"
      :vat-exemption-auto-basis="props.vatExemptionAutoBasis"
      :tz-vat-on-top="!!props.tzVatOnTop"
      :contract-vat-on-top="!!props.contractVatOnTop"
      :show-contract-toggle="!props.isWishStage"
      :pointer-target="props.pointerTarget"
      :require-article="!props.isWishStage"
      class="mb-2"
      @update:vat-mode="(v: string) => emit('update:vatMode', v)"
      @update:vat-applicable="(v: boolean | null) => emit('update:vatApplicable', v)"
      @update:vat-rate="(v: number | null) => emit('update:vatRate', v)"
      @update:vat-exemption-article="(v: string | null) => emit('update:vatExemptionArticle', v)"
      @update:tz-vat-on-top="onTzVatOnTopToggle"
      @update:contract-vat-on-top="onContractVatOnTopToggle"
    />

    <!-- Группировка и фильтр позиций по категориям/видам товаров из каталога -->
    <div v-if="itemShape === 'purchase' && !stagesEnabled && localItems.length > 1 && !isFoodForm"
      class="d-flex ga-2 mb-2 align-center flex-wrap">
      <span class="text-caption text-medium-emphasis">Группировка:</span>
      <v-btn-toggle v-model="itemsGroupBy" density="compact" rounded="lg" color="primary" border mandatory
        :class="{ 'mobile-toggle-wrap': mobile }">
        <v-btn value="none" size="x-small">Нет</v-btn>
        <v-btn value="category" size="x-small">По категориям</v-btn>
        <v-btn value="category_type" size="x-small">Категории + виды</v-btn>
      </v-btn-toggle>
      <v-select v-model="itemsFilterCats" :items="itemCategoryOptions" label="Фильтр: категория"
        multiple clearable chips closable-chips density="compact" variant="outlined" hide-details
        style="max-width:240px;min-width:170px" />
      <v-select v-model="itemsFilterTypes" :items="itemTypeOptions" label="Фильтр: вид"
        multiple clearable chips closable-chips density="compact" variant="outlined" hide-details
        style="max-width:240px;min-width:170px" />
      <template v-if="itemsFilterActive">
        <span class="text-caption text-medium-emphasis">Показано {{ visibleItemsCount }} из {{ localItems.length }}</span>
        <v-btn size="x-small" variant="text" color="primary"
          @click="itemsFilterCats = []; itemsFilterTypes = []">Сбросить</v-btn>
      </template>
    </div>

    <!-- Владелец 2026-08-18: «У меня в закупке имеются позиции, не привязанные к плановым.
         Это косяк, об этом надо сообщать!» — плашка над таблицей, исчезает сама, когда
         непривязанных нет (пока позиции ещё грузятся, localItems пуст — плашка не появляется). -->
    <!-- Владелец (2026-08-31): «одна позиция в ФЭО не привязана к плановой» и «одна позиция
         внутри закупки не привязана к плановой» — РАЗНЫЕ вещи, и раньше обе назывались
         одинаково. Здесь речь именно про позиции ЭТОГО документа: человек ещё в процессе
         привязки. Про непривязанные строки самого плана говорит отдельный блок «Не привязаны
         к плану — требуется действие» на экране субсидии (SubsidiesView.vue). -->
    <v-alert v-if="itemsMissingPlan.length > 0 && !isAdvance" type="warning" variant="tonal" density="compact" class="mb-2">
      {{ itemsMissingPlanWord === 'позиция' ? 'Позиция' : 'Позиции' }} этой закупки пока не
      {{ itemsMissingPlanWord === 'позиция' ? 'привязана' : 'привязаны' }} к плановой позиции:
      {{ itemsMissingPlanSummary }}. Пока привязки нет, {{ itemsMissingPlanWord === 'позиция' ? 'она не расходует' : 'они не расходуют' }}
      план и не {{ itemsMissingPlanWord === 'позиция' ? 'видна' : 'видны' }} в плане закупок — выберите плановую позицию в строке или создайте новую.
    </v-alert>
    <v-alert v-if="isAdvance && itemsMissingCategoryForPlan.length > 0" type="info" variant="tonal" density="compact" class="mb-2">
      Выберите конечную категорию ФЭО — плановая позиция создастся автоматически при сохранении.
    </v-alert>

    <!-- food-menu-editor.md (владелец, 2026-09-15, «даже мне не читаемо»): форма
         «Питание» полностью обходит стороной таблицы позиций (Flat/Stages/Cards/
         Wish — их построчный layout заточен под каталожные товары: имя+тип+
         страна+фото, что для еды «явно лишнее») — вместо этого одна широкая
         панель на позицию (обычно она одна, item_name — «Организация питания»,
         не показывается полем). Не зависит от itemShape (и заявка, и закупка
         могут получить contract_form='services_food', см. useItemForm.ts) и от
         stagesEnabled (у отредактированной закупки canShowContractColumns=true
         независимо от формы договора — см. CreateOrderView.vue). -->
    <template v-if="isFoodForm">
      <FoodStagesPanel
        v-if="stagesEnabled"
        :items="localItems"
        :readonly="props.readonly"
        :tz-disabled="props.readonly || tzFrozen"
        :item-form-fields="itemFormFields || []"
        :is-advance="isAdvance"
        :contract-items-total="contractItemsTotal"
        :purchase-planned-total="purchasePlannedTotal"
        :contract-savings="contractSavings"
        :contract-savings-percent="contractSavingsPercent"
        :get-contract-item-for="getContractItemFor"
        :stage-totals="stageTotals"
        :is-delivered="isDelivered"
        :accepted-delivery-for="acceptedDeliveryFor"
        :fmt-rub="fmtRub"
        @remove-item="removeItem"
        @calc-item-total="calcItemTotal"
        @update-contract-field="(idx, field, val) => updateContractField(idx, field as any, val)"
        @update-accepted-form="updateAcceptedForm"
      />
      <div v-else class="food-items-panels">
        <v-sheet
          v-for="(item, fIdx) in localItems" :key="item._uid ?? fIdx"
          class="food-item-panel pa-3 mb-3" variant="outlined" rounded
        >
          <div v-if="localItems.length > 1" class="d-flex align-center justify-space-between mb-2">
            <span class="text-caption text-medium-emphasis">Позиция {{ fIdx + 1 }}</span>
            <v-btn v-if="!props.readonly" icon="mdi-delete-outline" size="small" variant="text" color="error"
              title="Удалить позицию" @click="removeItem(fIdx)" />
          </div>
          <ItemFormFields
            item-form="food"
            :fields="itemFormFields || []"
            :model-value="item.extra_attrs"
            :unit-price="item.unit_price"
            :total-price="item.total_price"
            :disabled="props.readonly"
            @update:model-value="(v) => { item.extra_attrs = v; calcItemTotal(fIdx) }"
            @update:unit-price="(v) => { item.unit_price = v; calcItemTotal(fIdx) }"
          />
        </v-sheet>
      </div>
    </template>

    <!-- Purchase shape table -->
    <template v-else-if="itemShape === 'purchase'">
      <!-- Phase 27.1.1: expand-row layout (3 sub-rows per position: ТЗ / Договор / Поставка) — Layer 3: extracted -->
      <template v-if="stagesEnabled">
        <ItemsTableStages
          :items="localItems"
          :readonly="props.readonly"
          :item-form="itemForm"
          :item-form-fields="itemFormFields"
          :item-form-label="itemFormLabel"
          :row-item-form-choices="itemFormRowChoices"
          :feo-attrs-editable="props.feoAttrsEditable"
          :is-wish-stage="props.isWishStage"
          :tz-frozen="tzFrozen"
          :allowed-item-types="props.allowedItemTypes"
          :contractors="contractors"
          :contractor-lookup-loading="contractorLookupLoading"
          :selected-item-idxs="selectedItemIdxs"
          :all-items-selected="allItemsSelected"
          :total-nmck="internalTotalNmck"
          :unit-options="UNIT_OPTIONS"
          :vat-rate-options="VAT_RATE_OPTIONS"
          :feo-leaves="feoLeaves"
          :feo-nodes="feoNodes"
          :node-amounts="nodeAmounts"
          :feo-per-item="props.feoPerItem"
          :feo-planned-per-item="props.feoPlannedPerItem"
          :allow-per-item-plan="props.allowPerItemPlan"
          :default-feo-category-id="props.defaultFeoCategoryId"
          :planned-items="props.plannedItems"
          :planned-selection-for="plannedSelectionFor"
          :item-candidates="planSuggest.candidatesFor"
          :pending-by-planned-item="pendingByPlannedItem"
          :pending-items-by-planned-item="pendingItemsByPlannedItem"
          :purchase-id="props.purchaseId"
          :purchase-wish-id="props.purchaseWishId"
          :sibling-purchases="siblingPurchases"
          :sibling-purchases-loading="siblingPurchasesLoading"
          :wish-id="props.wishId"
          :plan-for-item="planForItem"
          :plan-excess-for="planExcessFor"
          :category-residual-for="categoryResidualFor"
          :subsidy-id="props.subsidyId"
          :subsidy-name="props.subsidyName"
          :events="props.events"
          :default-event-id="props.defaultEventId"
          :event-per-item="props.eventPerItem"
          :supports-vehicle-binding="true"
          :vehicles="props.vehicles"
          :vehicles-loading="props.vehiclesLoading"
          :show-vat-columns-in-expand-row="showVatColumnsInExpandRow"
          :show-contractor-column="showContractorColumn"
          :vat-mode="props.vatMode || 'uniform'"
          :tz-vat-on-top="!!props.tzVatOnTop"
          :contract-vat-on-top="!!props.contractVatOnTop"
          :is-advance="isAdvance"
          :is-advance-report="isAdvance"
          :can-edit-accounting-codes="props.canEditAccountingCodes"
          :expanded="expanded"
          :contract-items-total="contractItemsTotal"
          :purchase-planned-total="purchasePlannedTotal"
          :contract-savings="contractSavings"
          :contract-savings-percent="contractSavingsPercent"
          :summary-name="summaryName"
          :stage-totals="stageTotals"
          :is-delivered="isDelivered"
          :is-delivery-filled="isDeliveryFilled"
          :effective-vat-rate="effectiveVatRate"
          :vat-amount="vatAmount"
          :vat-amount-for-stage="vatAmountForStage"
          :total-with-vat="totalWithVat"
          :total-with-vat-for-stage="totalWithVatForStage"
          :get-contract-item-for="getContractItemFor"
          :accepted-delivery-for="acceptedDeliveryFor"
          :contractor-name-by-id="contractorNameById"
          :contract-stage-contractor-name="contractStageContractorName"
          :delivery-stage-contractor-name="deliveryStageContractorName"
          :is-over-budget="isOverBudget"
          :over-budget-delta="overBudgetDelta"
          :is-feo-missing="isFeoMissing"
          :fmt-rub="fmtRub"
          :format-number="formatNumber"
          :parse-number="parseNumber"
          :contractor-filter="contractorFilter"
          :avg-price-for="avgPriceFor"
          @apply-avg-price="applyAvgPrice"
          @toggle-select-all="toggleSelectAll"
          @toggle-item-select="toggleItemSelect"
          @toggle-expand="toggleExpand"
          @confirm-match="confirmMatch"
          @open-repick-dialog="openRepickDialog"
          @remove-item="removeItem"
          @split-item="openSplitDialog"
          @open-move-menu="ensureSiblingPurchasesLoaded"
          @move-item-to-purchase="onMoveItemToPurchase"
          @open-product-picker="openProductPicker"
          @clear-item="clearItem"
          @open-quick-product-edit="openQuickProductEdit"
          @calc-item-total="calcItemTotal"
          @vat-rate-change="onVatRateChange"
          @vat-on-top-change="onVatOnTopChange"
          @items-changed="emit('items-changed')"
          @contractor-search-input="onContractorSearchInput"
          @item-contractor-select="onItemContractorSelect"
          @open-contractor-quick-create="openContractorQuickCreate"
          @item-feo-change="onItemFeoChange"
          @item-planned-change="onItemPlannedChange"
          @item-pick-unallocated="pickUnallocatedForItem"
          @item-type-change="onItemTypeChange"
          @item-event-change="onItemEventChange"
          @item-vehicle-change="onItemVehicleChange"
          @load-vehicles="emit('load-vehicles')"
          @search-vehicles="q => emit('search-vehicles', q)"
          @enable-event-per-item="emit('enable-event-per-item')"
          @update-contract-field="updateContractField"
          @contract-vat-change="onContractVatRateChange"
          @update-accepted-field="updateAcceptedField"
          @update-accepted-form="updateAcceptedForm"
          @planned-item-created="emit('planned-item-created')"
          @planned-item-deleted="emit('planned-item-deleted')"
        />
      </template>


      <!-- Legacy flat table (when stagesEnabled is false) — Layer 3: extracted.
           View-mode: cards (mobile-forced or desktop toggle) vs compact table. -->
      <template v-else>
        <ItemsCardsView
          v-if="effectiveView === 'cards'"
          :items="localItems"
          :display-rows="itemsDisplayRows"
          :readonly="props.readonly"
          :item-form="itemForm"
          :item-form-fields="itemFormFields"
          :item-form-label="itemFormLabel"
          :row-item-form-choices="itemFormRowChoices"
          :feo-attrs-editable="props.feoAttrsEditable"
          :is-wish-stage="props.isWishStage"
          :supports-split="true"
          :is-advance="isAdvance"
          :allowed-item-types="props.allowedItemTypes"
          :vat-mode="props.vatMode || 'uniform'"
          :feo-per-item="props.feoPerItem"
          :feo-planned-per-item="props.feoPlannedPerItem"
          :allow-per-item-plan="props.allowPerItemPlan"
          :default-feo-category-id="props.defaultFeoCategoryId"
          :planned-items="props.plannedItems"
          :planned-selection-for="plannedSelectionFor"
          :item-candidates="planSuggest.candidatesFor"
          :pending-by-planned-item="pendingByPlannedItem"
          :pending-items-by-planned-item="pendingItemsByPlannedItem"
          :purchase-id="props.purchaseId"
          :purchase-wish-id="props.purchaseWishId"
          :sibling-purchases="siblingPurchases"
          :sibling-purchases-loading="siblingPurchasesLoading"
          :wish-id="props.wishId"
          :plan-for-item="planForItem"
          :plan-excess-for="planExcessFor"
          :category-residual-for="categoryResidualFor"
          :show-contractor-column="showContractorColumn"
          :show-needed-date="props.showNeededDate"
          :contractors="contractors"
          :contractor-lookup-loading="contractorLookupLoading"
          :selected-item-idxs="selectedItemIdxs"
          :all-items-selected="allItemsSelected"
          :total-nmck="internalTotalNmck"
          :feo-leaves="feoLeaves"
          :feo-nodes="feoNodes"
          :node-amounts="nodeAmounts"
          :subsidy-id="props.subsidyId"
          :subsidy-name="props.subsidyName"
          :events="props.events"
          :default-event-id="props.defaultEventId"
          :event-per-item="props.eventPerItem"
          :supports-vehicle-binding="true"
          :vehicles="props.vehicles"
          :vehicles-loading="props.vehiclesLoading"
          :unit-options="UNIT_OPTIONS"
          :vat-rate-options="VAT_RATE_OPTIONS"
          :is-over-budget="isOverBudget"
          :over-budget-delta="overBudgetDelta"
          :is-feo-missing="isFeoMissing"
          :fmt-rub="fmtRub"
          :format-number="formatNumber"
          :parse-number="parseNumber"
          :contractor-filter="contractorFilter"
          :product-photo-src="productPhotoSrc"
          :avg-price-for="avgPriceFor"
          @apply-avg-price="applyAvgPrice"
          @toggle-select-all="toggleSelectAll"
          @toggle-item-select="toggleItemSelect"
          @inline-match-pick="onInlineMatchPick"
          @inline-match-create-new="onInlineMatchCreateNew"
          @inline-match-clear="onInlineMatchClear"
          @inline-match-store-search="onInlineMatchStoreSearch"
          @inline-match-search-text="onInlineMatchSearchText"
          @open-quick-product-edit="openQuickProductEdit"
          @confirm-match="confirmMatch"
          @calc-item-total="calcItemTotal"
          @vat-rate-change="onVatRateChange"
          @vat-on-top-change="onVatOnTopChange"
          @remove-item="removeItem"
          @split-item="openSplitDialog"
          @open-move-menu="ensureSiblingPurchasesLoaded"
          @move-item-to-purchase="onMoveItemToPurchase"
          @contractor-search-input="onContractorSearchInput"
          @item-contractor-select="onItemContractorSelect"
          @open-contractor-quick-create="openContractorQuickCreate"
          @item-feo-change="onItemFeoChange"
          @item-planned-change="onItemPlannedChange"
          @item-pick-unallocated="pickUnallocatedForItem"
          @item-type-change="onItemTypeChange"
          @item-event-change="onItemEventChange"
          @item-vehicle-change="onItemVehicleChange"
          @load-vehicles="emit('load-vehicles')"
          @search-vehicles="q => emit('search-vehicles', q)"
          @enable-event-per-item="emit('enable-event-per-item')"
          @items-changed="emitUpdate"
          @planned-item-created="emit('planned-item-created')"
          @planned-item-deleted="emit('planned-item-deleted')"
        />
        <ItemsTableFlat
          v-else
          :items="localItems"
          :display-rows="itemsDisplayRows"
          :readonly="props.readonly"
          :item-form="itemForm"
          :item-form-fields="itemFormFields"
          :item-form-label="itemFormLabel"
          :row-item-form-choices="itemFormRowChoices"
          :feo-attrs-editable="props.feoAttrsEditable"
          :is-wish-stage="props.isWishStage"
          :tz-frozen="tzFrozen"
          :is-advance="isAdvance"
          :allowed-item-types="props.allowedItemTypes"
          :vat-mode="props.vatMode || 'uniform'"
          :feo-per-item="props.feoPerItem"
          :feo-planned-per-item="props.feoPlannedPerItem"
          :allow-per-item-plan="props.allowPerItemPlan"
          :default-feo-category-id="props.defaultFeoCategoryId"
          :planned-items="props.plannedItems"
          :planned-selection-for="plannedSelectionFor"
          :item-candidates="planSuggest.candidatesFor"
          :pending-by-planned-item="pendingByPlannedItem"
          :pending-items-by-planned-item="pendingItemsByPlannedItem"
          :purchase-id="props.purchaseId"
          :purchase-wish-id="props.purchaseWishId"
          :sibling-purchases="siblingPurchases"
          :sibling-purchases-loading="siblingPurchasesLoading"
          :wish-id="props.wishId"
          :plan-for-item="planForItem"
          :plan-excess-for="planExcessFor"
          :category-residual-for="categoryResidualFor"
          :show-contractor-column="showContractorColumn"
          :show-needed-date="props.showNeededDate"
          :contractors="contractors"
          :contractor-lookup-loading="contractorLookupLoading"
          :selected-item-idxs="selectedItemIdxs"
          :all-items-selected="allItemsSelected"
          :total-nmck="internalTotalNmck"
          :feo-leaves="feoLeaves"
          :feo-nodes="feoNodes"
          :node-amounts="nodeAmounts"
          :subsidy-id="props.subsidyId"
          :subsidy-name="props.subsidyName"
          :events="props.events"
          :default-event-id="props.defaultEventId"
          :event-per-item="props.eventPerItem"
          :supports-vehicle-binding="true"
          :vehicles="props.vehicles"
          :vehicles-loading="props.vehiclesLoading"
          :unit-options="UNIT_OPTIONS"
          :vat-rate-options="VAT_RATE_OPTIONS"
          :resize-style="resizeStyle"
          :on-resize-start="onResizeStart"
          :is-over-budget="isOverBudget"
          :over-budget-delta="overBudgetDelta"
          :is-feo-missing="isFeoMissing"
          :fmt-rub="fmtRub"
          :format-number="formatNumber"
          :parse-number="parseNumber"
          :contractor-filter="contractorFilter"
          :product-photo-src="productPhotoSrc"
          :avg-price-for="avgPriceFor"
          @apply-avg-price="applyAvgPrice"
          @toggle-select-all="toggleSelectAll"
          @toggle-item-select="toggleItemSelect"
          @inline-match-pick="onInlineMatchPick"
          @inline-match-create-new="onInlineMatchCreateNew"
          @inline-match-clear="onInlineMatchClear"
          @inline-match-store-search="onInlineMatchStoreSearch"
          @inline-match-search-text="onInlineMatchSearchText"
          @open-quick-product-edit="openQuickProductEdit"
          @confirm-match="confirmMatch"
          @calc-item-total="calcItemTotal"
          @vat-rate-change="onVatRateChange"
          @vat-on-top-change="onVatOnTopChange"
          @remove-item="removeItem"
          @split-item="openSplitDialog"
          @open-move-menu="ensureSiblingPurchasesLoaded"
          @move-item-to-purchase="onMoveItemToPurchase"
          @contractor-search-input="onContractorSearchInput"
          @item-contractor-select="onItemContractorSelect"
          @open-contractor-quick-create="openContractorQuickCreate"
          @item-feo-change="onItemFeoChange"
          @item-planned-change="onItemPlannedChange"
          @item-pick-unallocated="pickUnallocatedForItem"
          @item-type-change="onItemTypeChange"
          @item-event-change="onItemEventChange"
          @item-vehicle-change="onItemVehicleChange"
          @load-vehicles="emit('load-vehicles')"
          @search-vehicles="q => emit('search-vehicles', q)"
          @enable-event-per-item="emit('enable-event-per-item')"
          @items-changed="emitUpdate"
          @planned-item-created="emit('planned-item-created')"
          @planned-item-deleted="emit('planned-item-deleted')"
        />
      </template>
    </template>

    <!-- Wish shape — Layer 3: extracted. Card view applies here too (mobile-forced
         or desktop toggle); table otherwise. -->
    <template v-else>
      <ItemsCardsView
        v-if="effectiveView === 'cards'"
        :items="localItems"
        :readonly="props.readonly"
        :allowed-item-types="props.allowedItemTypes"
        :vat-mode="'uniform'"
        :feo-per-item="false"
        :show-contractor-column="false"
        :contractors="contractors"
        :contractor-lookup-loading="contractorLookupLoading"
        :selected-item-idxs="selectedItemIdxs"
        :all-items-selected="allItemsSelected"
        :total-nmck="internalTotalNmck"
        :feo-leaves="feoLeaves"
        :feo-nodes="feoNodes"
        :unit-options="UNIT_OPTIONS"
        :vat-rate-options="VAT_RATE_OPTIONS"
        :is-over-budget="isOverBudget"
        :over-budget-delta="overBudgetDelta"
        :is-feo-missing="isFeoMissing"
        :fmt-rub="fmtRub"
        :format-number="formatNumber"
        :parse-number="parseNumber"
        :contractor-filter="contractorFilter"
        :product-photo-src="productPhotoSrc"
        :avg-price-for="avgPriceFor"
        @apply-avg-price="applyAvgPrice"
        @toggle-select-all="toggleSelectAll"
        @toggle-item-select="toggleItemSelect"
        @inline-match-pick="onInlineMatchPick"
        @inline-match-create-new="onInlineMatchCreateNew"
        @inline-match-clear="onInlineMatchClear"
        @inline-match-store-search="onInlineMatchStoreSearch"
        @inline-match-search-text="onInlineMatchSearchText"
        @open-quick-product-edit="openQuickProductEdit"
        @confirm-match="confirmMatch"
        @calc-item-total="calcItemTotal"
        @vat-rate-change="onVatRateChange"
        @remove-item="removeItem"
        @contractor-search-input="onContractorSearchInput"
        @item-contractor-select="onItemContractorSelect"
        @open-contractor-quick-create="openContractorQuickCreate"
        @items-changed="emitUpdate"
      />
      <ItemsTableWish
        v-else
        :items="localItems"
        :readonly="props.readonly"
        :item-form="itemForm"
        :item-form-fields="itemFormFields"
        :item-form-label="itemFormLabel"
        :row-item-form-choices="itemFormRowChoices"
        :allowed-item-types="props.allowedItemTypes"
        :feo-nodes="feoNodes"
        :contractors="contractors"
        :selected-item-idxs="selectedItemIdxs"
        :all-items-selected="allItemsSelected"
        :total-nmck="internalTotalNmck"
        :unit-options="UNIT_OPTIONS"
        :format-number="formatNumber"
        :parse-number="parseNumber"
        :contractor-filter="contractorFilter"
        :avg-price-for="avgPriceFor"
        @apply-avg-price="applyAvgPrice"
        @toggle-select-all="toggleSelectAll"
        @toggle-item-select="toggleItemSelect"
        @inline-match-pick="onInlineMatchPick"
        @inline-match-create-new="onInlineMatchCreateNew"
        @inline-match-clear="onInlineMatchClear"
        @inline-match-store-search="onInlineMatchStoreSearch"
        @inline-match-search-text="onInlineMatchSearchText"
        @open-quick-product-edit="openQuickProductEdit"
        @calc-item-total="calcItemTotal"
        @remove-item="removeItem"
        @contractor-search-input="onContractorSearchInput"
        @item-contractor-select="onItemContractorSelect"
        @open-contractor-quick-create="openContractorQuickCreate"
      />
    </template>

    <!-- Bottom action buttons -->
    <div v-if="!props.readonly" class="d-flex gap-2 mt-3 flex-wrap">
      <v-btn variant="tonal" prepend-icon="mdi-plus" size="small" @click="addItem()">
        Добавить позицию
      </v-btn>
      <v-btn v-if="props.supportsFullProductDialog && !isFoodForm"
        variant="outlined" prepend-icon="mdi-package-variant-plus" size="small" color="primary"
        @click="openProductEditor(-1)">
        Добавить товар в каталог
      </v-btn>
    </div>

    <!-- ===== Product picker dialog (Layer 2: extracted) ===== -->
    <ProductPickerDialog
      v-model="productPickerDialog"
      :search="productPickerSearch"
      :results="productPickerResults"
      :query-specific="productPickerQuerySpecific"
      :auto-store-search="productPickerAutoStoreSearch"
      :supports-full-product-dialog="props.supportsFullProductDialog"
      :title="pickerTitle"
      :photo-src="productPhotoSrc"
      @update:search="(v: string) => productPickerSearch = v"
      @pick="selectFromPicker"
      @create-new="createProductFromPicker"
    />

    <!-- ===== Единое окно товара (ProductEditorDialog.vue, ПРАВИЛО №6,
         владелец 14.10) — заменяет урезанную копию FullProductDialog.vue.
         Открывается программно (ref + .open()), сама форма/валидация/
         дубликаты — в ProductFormDialog.vue + useProductsForm.ts, как на
         странице «Товары». ===== -->
    <ProductEditorDialog
      v-if="props.supportsFullProductDialog"
      ref="productEditorRef"
      :queue-label="bulkQueue.queueLabel.value"
      :show-skip="bulkQueue.active.value"
      @saved="onProductEditorSaved"
      @skip="onProductEditorSkip"
      @closed="onProductEditorClosed"
    />

    <!-- ===== Items import dialog (Excel 2-step + Smart import) — Layer 2: extracted ===== -->
    <ItemsImportWizard
      v-model="itemsImportDialog"
      :state="importWizardState"
      :import-preview-data="importPreviewData"
      :items-import-result="itemsImportResult"
      :items-import-loading="itemsImportLoading"
      :import-error="importError"
      :current-sheet-data="currentSheetData"
      :current-sheet-headers="currentSheetHeaders"
      :mapping-has-name="mappingHasName"
      :unmapped-count="unmappedCount"
      :target-fields="TARGET_FIELDS"
      :smart-import-preview="smartImportPreview"
      :smart-import-columns="smartImportColumns"
      :smart-import-result="smartImportResult"
      :smart-import-loading="smartImportLoading"
      :import-total-in-file="importTotalInFile"
      :import-truncated="importTruncated"
      :column-mapping-applied="columnMappingApplied"
      :crm-mapping-fields="CRM_MAPPING_FIELDS"
      :crm-field-select-items="crmFieldSelectItems"
      :is-mapped="isMapped"
      :is-ignored="isIgnored"
      :is-target-filled="isTargetFilled"
      :get-column-label="getColumnLabel"
      :get-samples="getSamples"
      @switch-mode="switchImportMode"
      @close="closeImportDialog"
      @import-preview="doImportPreview"
      @mapped-import="doMappedImport"
      @import-all-tables="doImportAllTables"
      @smart-preview="doSmartPreview"
      @smart-import="doSmartImport"
      @apply-column-mapping="applyColumnMapping"
      @download-debug-report="downloadDebugReport"
      @drop-to-target="onDropToTarget"
      @drop-to-unresolved="onDropToUnresolved"
      @drag-start="onDragStart"
      @unmap-target="unmapTarget"
      @ignore-column="ignoreColumn"
      @sheet-changed="onItemsSheetSelected"
      @apply-header-row="applyItemsHeaderRow"
      @smart-sheet-changed="onSmartSheetSelected"
      @apply-smart-header-row="applySmartHeaderRow"
    />

    <!-- ===== Contractor quick-create dialog (Phase 26-X) — Layer 2: extracted ===== -->
    <ContractorQuickCreate
      v-model="contractorPickerDialog"
      :form="contractorPickerForm"
      :saving="contractorPickerSaving"
      @save="saveContractorQuickCreate"
    />

    <!-- ===== Product Match Review Dialog ===== -->
    <ProductMatchReviewDialog
      v-model="matchReviewShow"
      :rows="matchReviewRows"
      @confirm="onMatchConfirm"
      @cancel="onMatchCancel"
    />

    <!-- ===== Duplicate Merge Dialog ===== -->
    <DuplicateMergeDialog
      v-if="dupMergeShow"
      v-model="dupMergeShow"
      :groups="dupMergeGroups"
      @confirm="onDupMergeConfirm"
    />

    <!-- ===== Sum-mismatch Dialog (Дефект 2, владелец 2026-09-14): кол-во × цена ≠ сумма ===== -->
    <SumMismatchDialog
      v-if="sumMismatchShow"
      v-model="sumMismatchShow"
      :warnings="sumMismatchWarnings"
      @confirm="onSumMismatchConfirm"
    />

    <!-- ===== Окно сравнения ТЗ при импорте (план item-tz-description.md, Этап Б) ===== -->
    <ItemTzCompareDialog
      v-if="tzCompareShow"
      v-model="tzCompareShow"
      :rows="tzCompareRows"
      @confirm="onTzCompareConfirm"
      @cancel="onTzCompareCancel"
    />

    <!-- ===== ISSUE-3 PART B: Bulk FEO assignment dialog — extracted ===== -->
    <BulkFeoAssignDialog
      v-model="bulkFeoDialog"
      v-model:category-id="bulkFeoId"
      v-model:planned-selection="bulkPlannedSelection"
      :loading="unallocatedLoading"
      :selected-count="selectedItemIdxs.length"
      :feo-nodes="feoNodes"
      :feo-leaves="feoLeaves"
      :planned-items="effectivePlannedItems"
      :node-amounts="nodeAmounts"
      :allow-unallocated="!!props.subsidyId"
      :subsidy-name="props.subsidyName"
      :subsidy-id="props.subsidyId"
      :feo-planned-per-item="props.feoPlannedPerItem"
      :purchase-id="props.purchaseId"
      :planned-prefill="bulkPlannedPrefill"
      @pick-unallocated="(parentId: number | null) => applyBulkUnallocated(parentId)"
      @apply="applyBulkFeo"
      @cancel="closeBulkFeoDialog"
      @planned-item-created="emit('planned-item-created')"
      @planned-item-deleted="emit('planned-item-deleted')"
    />

    <!-- ===== Общая кнопка «Создать в плане закупок» (владелец 2026-08-06) — создаёт плановые
         позиции (Ур.5 FeoPlannedItem) сразу для ВСЕХ позиций, у которых заполнена категория ФЭО,
         но нет привязки к плановой позиции, каждую в своей категории. Extracted. ===== -->
    <CreatePlannedBulkDialog
      v-model="createPlannedBulkDialog"
      :loading="createPlannedBulkLoading"
      :rows="needPlanRows"
      :no-category-count="noCategoryCount"
      :progress="createPlannedBulkProgress"
      :failures="createPlannedBulkFailures"
      @confirm="runCreatePlannedBulk"
      @cancel="closeCreatePlannedBulkDialog"
      @set-row-type="(idx, value) => setRowItemType(idx, value)"
      @set-all-type="(value) => setAllItemType(value)"
      @show-missing-type="highlightMissingTypeRow"
    />

    <!-- Дефект 2 (владелец, 2026-09-16): «Привязать к плану» — общий диалог для
         закупки и заявки, см. useFeoPlannedBulkMatch.ts. -->
    <FeoPlannedBulkMatchDialog
      v-model="bulkMatch.bulkMatchDialog.value"
      :rows="bulkMatch.bulkMatchRows.value"
      :loading="bulkMatch.bulkMatchLoading.value"
      :fmt="fmtRub"
      @toggle="bulkMatch.toggleBulkMatchRow"
      @confirm="bulkMatch.runBulkMatchApply"
      @cancel="bulkMatch.closeBulkMatchDialog"
    />

    <!-- ===== Разбивка позиции по категориям ФЭО (владелец 2026-08-18): закупка
         в статусе «Заказано» с заморозкой ТЗ (добавлять НОВЫЕ позиции нельзя), но
         владельцу нужно разложить уже существующую позицию (напр. 66 огнетушителей)
         по нескольким категориям ФЭО/плановым позициям — количество и сумма НЕ
         меняются, меняется только распределение. См. POST
         /purchases/{pid}/items/{item_id}/split в backend/app/routers/purchases.py.
         Extracted. ===== -->
    <SplitItemDialog
      v-model="splitDialog.show"
      :saving="splitDialog.saving"
      :mobile="mobile"
      :dialog-width="splitDialogWidth"
      :item="splitItem"
      :parts="splitParts"
      :feo-nodes="feoNodes"
      :feo-leaves="feoLeaves"
      :planned-items="effectivePlannedItems"
      :node-amounts="nodeAmounts"
      :allow-unallocated="!!props.subsidyId"
      :subsidy-name="props.subsidyName"
      :subsidy-id="props.subsidyId"
      :show-planned-select="props.feoPlannedPerItem || props.allowPerItemPlan"
      :purchase-id="props.purchaseId"
      :part-amount="splitPartAmount"
      :planned-selection-for="splitPartPlannedSelection"
      :distributed="splitDistributed"
      :remaining="splitRemaining"
      :balanced="splitBalanced"
      :can-save="splitCanSave"
      @remove-part="removeSplitPart"
      @add-part="addSplitPart"
      @feo-change="onSplitPartFeoChange"
      @planned-change="onSplitPartPlannedChange"
      @create-planned-change="onSplitPartCreatePlannedChange"
      @planned-item-created="emit('planned-item-created')"
      @planned-item-deleted="emit('planned-item-deleted')"
      @save="saveSplit"
      @cancel="closeSplitDialog"
    />

    <!-- Phase 27: Физические поставки по накладным (delivery_items) -->
    <DeliveryItemsPanel
      v-if="itemShape === 'purchase' && props.purchaseId"
      :purchase-id="props.purchaseId"
      :readonly="props.readonly"
      :contract-items="localContractItems"
    />

  </div>
</template>

<script setup lang="ts">
import DeliveryItemsPanel from '@/components/delivery/DeliveryItemsPanel.vue'
import { ref, computed, watch, reactive, onMounted } from 'vue'
import { useDisplay } from 'vuetify'
import { apiFetch } from '@/api'
import { useOkeiUnits } from '@/composables/useOkeiUnits'
import FileDropZone from '@/components/FileDropZone.vue'
import ProductMatchReviewDialog from '@/components/ProductMatchReviewDialog.vue'
import DuplicateMergeDialog from '@/components/DuplicateMergeDialog.vue'
import SumMismatchDialog from '@/components/items/SumMismatchDialog.vue'
import ProductPickerDialog from '@/components/items/ProductPickerDialog.vue'
import ProductEditorDialog from '@/components/products/ProductEditorDialog.vue'
import { useBulkProductCreateQueue } from '@/composables/items/useBulkProductCreateQueue'
import ItemsImportWizard from '@/components/items/ItemsImportWizard.vue'
import ItemTzCompareDialog from '@/components/items/ItemTzCompareDialog.vue'
import ContractorQuickCreate from '@/components/items/ContractorQuickCreate.vue'
import ItemsTableFlat from '@/components/items/ItemsTableFlat.vue'
import ItemsCardsView from '@/components/items/ItemsCardsView.vue'
import ItemsTableWish from '@/components/items/ItemsTableWish.vue'
import ItemsTableStages from '@/components/items/ItemsTableStages.vue'
// food-menu-editor.md: форма «Питание» рендерит ItemFormFields напрямую (широкая
// панель на всю ширину) вместо делегирования в одну из 4 таблиц выше — см.
// `v-if="isFoodForm"` в шаблоне.
import ItemFormFields from '@/components/items/ItemFormFields.vue'
import FoodStagesPanel, { type AcceptedDeliverySnapshot } from '@/components/items/FoodStagesPanel.vue'
import { applyItemAmounts } from '@/utils/itemAmounts'
import PurchaseVatBlock from '@/components/purchase/PurchaseVatBlock.vue'
import BulkFeoAssignDialog from '@/components/items/BulkFeoAssignDialog.vue'
import CreatePlannedBulkDialog from '@/components/items/CreatePlannedBulkDialog.vue'
import FeoPlannedBulkMatchDialog from '@/components/items/feo-planned/FeoPlannedBulkMatchDialog.vue'
import SplitItemDialog from '@/components/items/SplitItemDialog.vue'
import type { ContractItem } from '@/types/contractItem'
import type { EventOption } from '@/components/items/types'
import {
  copyFromPurchase as apiCopyFromPurchase,
  copyNamesFromPurchase as apiCopyNamesFromPurchase,
  copyContractToDelivery as apiCopyContractToDelivery,
} from '@/api/contractItems'
import { useResizableColumns } from '@/composables/useResizableColumns'
import { formatNumber, parseNumber, fmtRub, moneyFieldOnBlur } from '@/utils/numberFormat'
import { useAvgPrice } from '@/composables/useAvgPrice'
import { useFeoLeaves } from '@/composables/useFeoLeaves'
import { useFeoNodeAmounts } from '@/composables/useFeoNodeAmounts'
import type { FeoPlanPosition, FeoPlanSelection } from '@/composables/useFeoPlannedResiduals'
import { useItemMatching } from '@/composables/useItemMatching'
import { useItemsImport } from '@/composables/items/useItemsImport'
import { useItemsTable } from '@/composables/items/useItemsTable'
import { useItemsTotals } from '@/composables/items/useItemsTotals'
import { useItemForm } from '@/composables/items/useItemForm'
import { useItemsCatalog, productPhotoSrc } from '@/composables/items/useItemsCatalog'
import { useItemsContractors } from '@/composables/items/useItemsContractors'
import { useItemsSplit } from '@/composables/items/useItemsSplit'
import { useMoveToSiblingPurchase } from '@/composables/purchase/useMoveToSiblingPurchase'
import { useItemsFeo } from '@/composables/items/useItemsFeo'
import { useItemsBulkFeo } from '@/composables/items/useItemsBulkFeo'
import { useItemsPlanSuggest } from '@/composables/items/useItemsPlanSuggest'
import { useFeoPlannedBulkMatch } from '@/composables/items/feoPlanned/useFeoPlannedBulkMatch'
import { useToast, type ToastType } from '@/composables/useToast'
import { useAuthStore } from '@/stores/auth'
import { ACTIONS } from '@/constants/permissionActions'
import type { PriceFreshness } from '@/composables/usePriceFreshness'
import { pluralRu } from '@/utils/pluralize'
import {
  VAT_RATE_OPTIONS,
  vatAmount,
  totalWithVat,
  normalizeVatRate,
  effectiveVatOnTop,
  lineTotalWithVat,
  headerVatRateString,
} from '@/composables/useVatCalc'

// ── Interfaces ───────────────────────────────────────────────────────────────

interface Contractor {
  id: number
  name: string
  inn?: string | null
  kpp?: string | null
  address?: string | null
}

interface EditorItem {
  _uid?: string | number    // BUG #3: stable row identity for :key (insertion order)
  product_id: number | null
  item_name: string
  item_type: string
  quantity: number | null
  unit: string
  unit_price: number | null
  total_price: number | null
  country_origin: string
  vat_rate?: string | null       // Fix 3/4/5: НДС ставка per-item
  // 2026-10-02: «НДС сверху» построчно (per_item-режим); null = «как у закупки»
  // (props.tzVatOnTop) — см. effectiveVatOnTop в useVatCalc.ts.
  vat_on_top?: boolean | null
  match_confirmed?: boolean
  contractor_id?: number | null
  contractor_inn?: string | null
  contractor_name?: string | null
  receipt_id?: number | null  // Phase 26-BB
  // item-forms-accommodation-transport.md: поля спец-формы позиции («Проживание»/
  // «Перевозки автобусом») — единственное хранилище (mirrors PurchaseItem.extra_attrs
  // на бэке), item_form сам НЕ хранится тут, выводится из props.contractForm.
  extra_attrs?: Record<string, any> | null
  // Purchase-only (undefined when itemShape === 'wish'):
  final_unit_price?: number | null
  final_total?: number | null
  feo_planned_item_id?: number | null
  wish_item_id?: number | null  // W1: hard link к исходной позиции заявки
  // Позиция ЗАГРУЖЕНА из Плана закупок (владелец, 14.10.2026) — ТОЛЬКО этот
  // признак блокирует категорию/цену, не просто наличие wish_item_id/
  // feo_planned_item_id (см. utils/feoItemLock.ts, жалоба (а)). Только
  // читается — с фронта не патчится.
  from_plan?: boolean | null
  feo_category_id?: number | null  // FCAT-F1: per-item привязка к leaf FeoCategory
  feo_node_id?: number | null      // UI-only: позиция каскада ФЭО (любой узел, не только лист)
  // F-PLAN2: true — сумма позиции НЕ расходует план элемента ФЭО (сверх плана);
  // категория (feo_category_id) при этом остаётся заполненной.
  over_plan?: boolean | null
  // Per-item delivery date (ISO 'YYYY-MM-DD' | null)
  needed_date?: string | null
  // Per-item event binding (advance report / purchase items)
  event_id?: number | null
  // Per-item vehicle binding (purchase items)
  vehicle_id?: number | null
  // Бухгалтерские коды (авансовый отчёт / АО-1)
  okpd2_code?: string | null
  kosgu_code?: string | null
  debit_account?: string | null
  codes_locked_by_user?: boolean
  // Стадия «Приняли» (5-я стадия жизненного цикла позиции): автозаполняется на delivered,
  // правится вручную — см. «Поставка» подстрока в ItemsTableStages.vue.
  accepted_name?: string | null
  accepted_quantity?: number | null
  accepted_unit?: string | null
  // Своё ТЗ (характеристики) этой позиции — план item-tz-description.md,
  // Этап Б (владелец, 14.10.2026). НЕ UI-only — реально сохраняется, см.
  // CreateOrderView.vue::save() (не входит в список полей, вырезаемых перед
  // отправкой) и app/schemas/purchases.py::PurchaseItemCreate.tz_description.
  tz_description?: string | null
  // UI-local state (stripped by parent before save):
  _selectedProduct?: Product | null
  _photo_url?: string
  _description?: string
  _description_44fz?: string
  // Владелец, 2026-08-29: штамп даты/источника актуализации цены товара —
  // показывается под ценой за единицу в ItemsTableFlat/ItemsCardsView/
  // ItemsTableStages. UI-only, вырезается перед сохранением наравне с
  // _selectedProduct/_photo_url/_description (см. useItemMatching.applyCandidate).
  _price_meta?: {
    price_updated_at?: string | null
    price_source?: string | null
    price_source_ref?: string | null
    price_freshness?: PriceFreshness | null
  } | null
}

interface Product {
  id: number
  name: string
  description?: string
  product_type?: string
  category?: string
  price?: number | null
  avg_price?: number | null
  photo_url?: string | null
  photo_link?: string | null
  has_photo?: boolean
  contract_price?: number | null
  description_44fz?: string
  price_updated_at?: string | null
  price_source?: string | null
  price_source_ref?: string | null
  price_freshness?: PriceFreshness | null
}

// productPhotoSrc — composables/items/useItemsCatalog.ts

// ── Constants ────────────────────────────────────────────────────────────────

// Единица измерения позиции закупки — ТОЛЬКО выбор из списка, который
// принимает Росэлторг.Бизнес (решение владельца: единицы — только из
// списка, старые написания приводит бэкенд при сохранении). Список —
// ЕДИНСТВЕННЫЙ источник backend/app/services/units_okei.py, читается через
// GET /api/dictionaries/okei-units (composables/useOkeiUnits.ts, ПРАВИЛО
// №6 — без собственной копии на фронте). Дочерние таблицы
// (ItemsTableFlat/Stages/Wish, ItemsCardsView) переключили v-combobox на
// v-select с подсветкой значения не из списка.
const { okeiUnitNames } = useOkeiUnits()
const UNIT_OPTIONS = okeiUnitNames
const COUNTRIES = ['РФ', 'Беларусь', 'Казахстан', 'Китай', 'Германия', 'США', 'Япония', 'Турция', 'Индия']

// Fix 3 + Fix 4/5: VAT options/helpers now from @/composables/useVatCalc
// (VAT_RATE_OPTIONS, parseVatRatePercent, vatAmount, totalWithVat,
// normalizeVatRate imported above). Phase 27.1.16 convention preserved:
// unit_price / total_price из чека ФФД ВКЛЮЧАЮТ НДС; vatAmount выделяет НДС
// из суммы С НДС: total * pct / (100 + pct).
// Per-stage VAT helpers + calcItemTotal — composables/items/useItemsTotals.ts

// Export COUNTRIES so template can use it if needed (not currently rendered but kept for completeness)
void COUNTRIES

// ── Props & Emits ────────────────────────────────────────────────────────────

const props = withDefaults(defineProps<{
  modelValue: EditorItem[]
  contractItems?: ContractItem[]        // Phase 27.1 D-04: contract_items for side-by-side
  showContractColumns?: boolean         // @deprecated — use unifiedStagesView (Phase 27.1.1)
  unifiedStagesView?: boolean           // Phase 27.1.1: expand-row 3-stage mode
  purchaseStatus?: string               // Phase 27.1.1: для определения isDelivered (D-01.1.1)
  itemShape: 'purchase' | 'wish'
  purchaseId?: number | null
  // Замечание владельца 2 (правка 2026-09-21): id заявки, ИЗ КОТОРОЙ пришла ЭТА
  // закупка (purchaseData.wish_id в CreateOrderView.vue) — НЕ то же самое, что
  // wishId ниже (тот держит id ЕЩЁ НЕ СОХРАНЁННОЙ заявки в форме заявки, itemShape
  // ='wish'). Нужен только для построчного меню «→ В другую закупку заявки…»
  // (useMoveToSiblingPurchase ниже) — показывает GET /wishes/{id}/purchases-board
  // сестринских закупок. null/не передан → пункт меню не рендерится.
  purchaseWishId?: number | null
  // Дефект 2 (владелец, 2026-08-20): «удалить случайно созданную плановую позицию
  // прямо из заявки» — та же роль, что purchaseId выше, для формы заявки, у которой
  // закупки ещё нет. Прокидывается дальше в ItemsTableStages/ItemsCardsView/
  // ItemsTableFlat → FeoPlannedItemsSelect::wishId (см. deletePlannedItem там и
  // backend/app/routers/feo_planned_items.py::delete_planned_item).
  wishId?: number | null
  // Владелец (2026-09-17): «не починил продвижение при создании Новой заявки» —
  // requireArticle (см. ниже) раньше решался по !!props.wishId, а у ЕЩЁ НЕ
  // СОХРАНЁННОЙ заявки wishId=null совпадает СО СВОИМ ЖЕ дефолтом для закупки
  // (оба случая неотличимы: проп либо не передан вовсе, либо передан как null —
  // Vue не хранит разницу). Явный признак стадии — WishFormDialog.vue передаёт
  // true независимо от того, сохранена ли уже заявка; CreateOrderView.vue его
  // не передаёт (default false).
  isWishStage?: boolean
  allowedItemTypes?: string[]
  defaultItemType?: string
  defaultUnit?: string
  defaultCountry?: string
  supportsExcelImport?: boolean
  supportsSmartImport?: boolean
  supportsFullProductDialog?: boolean
  supportsPhotoUpload?: boolean
  readonly?: boolean
  // Владелец (2026-08-19): согласующий заявки из цепочки видит состав (название/
  // кол-во/цену/ед./страну) заблокированным через readonly=true — состав это
  // предмет закупки, менять его не его дело. Но перераспределить позиции по
  // категориям/плановым позициям ФЭО он должен мочь — это его специфика. Когда
  // readonly=true И feoAttrsEditable=true, кликабельны построчные FeoTreeSelect/
  // FeoPlannedItemsSelect (и кнопка «Создать в плане закупок» внутри последнего) —
  // см. feoReadonly в ItemsTableFlat/ItemsTableStages/ItemsCardsView.vue — а также
  // (владелец, заявка №55, 2026-09-04) общая кнопка «Создать в плане закупок» в
  // тулбаре выше (создаёт плановые сразу для всех непривязанных позиций разом —
  // раньше проверяла только !props.readonly и гасла у согласующего). Остальные
  // поля строки и add/remove-позиция по-прежнему не трогает.
  feoAttrsEditable?: boolean
  vatMode?: 'uniform' | 'per_item'          // Phase 26-U-3: НДС режим
  // НДС «одинаковый на всю закупку» (vatMode='uniform') — единственный источник:
  // form.vat_applicable/vat_rate/vat_exemption_article родителя (CreateOrderView.vue),
  // сюда идут как typed props (тот же паттерн, что уже был у vatMode/update:vatMode) —
  // читаются/пишутся ТОЛЬКО components/purchase/PurchaseVatBlock.vue, смонтированным
  // в шаблоне выше (владелец, закупка РЕЕ-2026-00918, 2026-09-16: «НДС должно быть
  // в ОДНОМ месте»; раньше эти поля жили в отдельной секции «Параметры договора»).
  vatApplicable?: boolean | null
  vatRate?: number | null
  vatExemptionArticle?: string | null
  // Автоподстановка основания «НДС не облагается» (самозанятый/ГПХ с физлицом) —
  // вычисляется один раз в CreateOrderView.vue (см. vatExemptionAutoBasis computed
  // там), только для отображения подсказки в PurchaseVatBlock.
  vatExemptionAutoBasis?: string | null
  // 2026-10-02 (НДС «в цене»/«сверху», .planning/quick/2026-10-02-vat-on-top):
  // заголовочные флаги закупки — цена ТЗ/договора введена БЕЗ НДС, сумма строки
  // считается НДС «сверху» (lineTotalWithVat в useVatCalc.ts). В режиме per_item
  // это только фолбэк для строк с vat_on_top=null (effectiveVatOnTop).
  // Единственный источник — form.tz_vat_on_top/contract_vat_on_top родителя.
  tzVatOnTop?: boolean
  contractVatOnTop?: boolean
  // Цель летящей стрелки-гида (composables/purchase/useGuideArrow.ts) — 'vat', когда
  // стрелка ведёт к этому блоку (missing_fields vat_rate/vat_exemption_article/
  // items.vat_rate, см. CreateOrderView.vue). Прокидывается в PurchaseVatBlock для
  // pub-pointer/pub-glow подсветки, сам composable живёт в родителе.
  pointerTarget?: string | null
  formMode?: string                          // Phase 26-X: 'advance_report' → показывать колонку Контрагент
  isAdvanceReport?: boolean
  canEditAccountingCodes?: boolean
  contractors?: Contractor[]                 // Phase 26-JJ: shared contractors state from parent
  events?: EventOption[]
  defaultEventId?: number | null
  eventPerItem?: boolean
  vehicles?: Array<{ id: number; label: string }>
  vehiclesLoading?: boolean
  // F-PIF1/F-PIF2: per-item FEO selector props
  feoPerItem?: boolean
  level2Id?: number | null
  subsidyId?: number | null
  // Название субсидии — «ствол» дерева ФЭО (FeoTreeSelect rootLabel), опционально
  subsidyName?: string | null
  purchaseIdFeo?: number | null
  // ISSUE-3: header-selected deepest FEO level — used to default per-item values
  defaultFeoCategoryId?: number | null
  // F-PLAN: привязка позиций заявки к плановым позициям плана закупок (FeoPlannedItem).
  // ⚠️ Не задавать значение по умолчанию в withDefaults ниже — undefined (проп НЕ передан
  // вызывающей стороной, напр. CreateOrderView.vue) обязан отличаться от явного null,
  // иначе шапка-источник-истины перезапишет feo_planned_item_id закупки, у которой
  // своя, никак не связанная с заявками, привязка (см. fillItemsWithDefaultPlannedItem).
  defaultFeoPlannedItemId?: number | null
  // Разные плановые позиции для каждого товара (аналог feoPerItem, но для Ур.5 ФЭО)
  feoPlannedPerItem?: boolean
  // Владелец (сессия 2026-08-17): «Создать в плане закупок» внутри позиции должна быть
  // доступна и в режиме «одна категория ФЭО на всю закупку» (feoPerItem=false), не только
  // в per-item режиме — раньше построчная FeoPlannedItemsSelect не рендерилась вовсе
  // (была жёстко внутри `<tr v-if="feoPerItem">`). Это отдельный от feoPlannedPerItem флаг
  // намеренно: feoPlannedPerItem ещё управляет ГЕЙТОМ автозаполнения feo_planned_item_id
  // из шапки (fillItemsWithDefaultPlannedItem ниже) — смешивать нельзя, иначе шапочный
  // выбор перестанет каскадом проставляться на пустые позиции.
  allowPerItemPlan?: boolean
  // Плановые позиции плана закупок субсидии (единый источник /feo-categories/plan-positions) —
  // для per-item выбора в таблице (FeoPlannedItemsSelect dense-режим в каждой строке).
  plannedItems?: FeoPlanPosition[]
  // SN-UX: кастомный заголовок секции позиций
  itemsTitle?: string
  // Per-item delivery date column (only shown when explicitly enabled)
  showNeededDate?: boolean
  // item-forms-accommodation-transport.md: Purchase.contract_form закупки —
  // ЕДИНСТВЕННЫЙ источник формы позиций (composables/items/useItemForm.ts
  // выводит itemForm/fields отсюда). Wish не передаёт (у Wish нет contract_form,
  // см. план «Модель») — тогда itemForm=null и все 4 таблицы работают как раньше.
  contractForm?: string | null
  // Владелец (2026-09-03, «подсказка о превышении должна быть понятной»): размер
  // превышения плана категории над финансированием по ФЭО и id категории-виновника —
  // ОДИН И ТОТ ЖЕ канал, что уже питает плашку «Превышение плана ФЭО» на карточке
  // закупки (GET /api/purchases/{id}.feo_excess_amount/feo_excess_category_id, см.
  // app.routers.purchases._compute_purchase_feo_excess). НЕ гейтится правом
  // feo_budget.view_leaf — используется в categoryResidualFor ниже, чтобы у
  // пользователя без права показать в позиции только факт и размер превышения
  // статьи (без «занято»/финансирования, из которых можно вычислить бюджет).
  // CreateOrderView.vue прокидывает purchaseData.feo_excess_amount/_category_id;
  // WishesView.vue (у заявки закупки ещё нет) их не передаёт — там блок тихо не
  // рендерится для пользователя без права (нет придуманных чисел).
  feoExcessAmount?: number | null
  feoExcessCategoryId?: number | null
  // Дефект «Перенести все позиции из ТЗ видит только N из M» (владелец,
  // 2026-09-17): кнопка ниже (handleCopyFromPurchase) читает purchase_items
  // ЧЕРЕЗ БЭКЕНД (POST /purchases/{id}/contract-items/copy-from-purchase —
  // единственный источник копии 1↔1), а ручные строки, добавленные в ТЗ
  // прямо сейчас (localItems), попадают в БД только полным сохранением формы
  // (CreateOrderView.vue::save → PUT /purchases/{id} с items — единственный
  // путь создать НОВУЮ строку purchase_items, PATCH одного поля недостаточен,
  // items там не Pydantic-partial). Без этого коллбэка кнопка молча работала
  // по устаревшему снимку БД: 9 позиций из чека уже сохранены, 2 введённые
  // вручную — только в памяти формы, сервер их не видел. Родитель передаёт
  // ensureItemsSavedForCopy — обёртку над ТЕМ ЖЕ save(), что и у кнопки
  // «Сохранить» (не второй путь сохранения, ПРАВИЛО №6). Возвращает boolean
  // успеха (правка 2026-09-17, п.5): раньше обход formRef.value.validate()
  // был БЕЗУСЛОВНЫМ (звал doSave() напрямую), что снимало гейт валидации и на
  // обычных закупках — теперь save() сам решает (для авансового отчёта
  // валидация мягкая, как раньше; для остальных — тот же гейт, что у кнопки
  // «Сохранить»), а false означает «не сохранено, копирование прерываем».
  ensureItemsSaved?: () => Promise<boolean> | boolean | Promise<void> | void
  // Подсказка «Средняя цена» у поля «Цена ед.» (план clever-bouncing-lantern.md,
  // Часть 2, п.7) — организация, для которой считается регион (место поставки
  // ЭТОЙ заявки/закупки, не юр.адрес владельца формы). CreateOrderView.vue
  // передаёт org_id субсидии закупки, WishFormDialog.vue — org_id субсидии
  // заявки. null/не передан → подсказка не показывается (useAvgPrice ниже
  // просто не планирует запрос без org_id и без партии).
  orgId?: number | null
}>(), {
  contractItems: () => [],
  showContractColumns: false,
  unifiedStagesView: false,
  purchaseStatus: '',
  allowedItemTypes: () => ['товар', 'услуга', 'работа'],
  defaultItemType: 'товар',
  defaultUnit: 'Штука',
  defaultCountry: 'РФ',
  supportsExcelImport: true,
  supportsSmartImport: true,
  supportsFullProductDialog: true,
  supportsPhotoUpload: true,
  readonly: false,
  feoAttrsEditable: false,
  purchaseId: null,
  purchaseWishId: null,
  wishId: null,
  isWishStage: false,
  vatMode: 'uniform',
  vatApplicable: false,
  vatRate: null,
  vatExemptionArticle: null,
  vatExemptionAutoBasis: null,
  pointerTarget: null,
  formMode: 'default',
  isAdvanceReport: false,
  canEditAccountingCodes: undefined,
  events: () => [],
  defaultEventId: null,
  eventPerItem: false,
  feoPerItem: false,
  level2Id: null,
  subsidyId: null,
  subsidyName: null,
  purchaseIdFeo: null,
  defaultFeoCategoryId: null,
  // defaultFeoPlannedItemId — БЕЗ дефолта намеренно, см. комментарий у типа пропа.
  feoPlannedPerItem: false,
  allowPerItemPlan: false,
  plannedItems: () => [],
  itemsTitle: undefined,
  showNeededDate: false,
  feoExcessAmount: null,
  feoExcessCategoryId: null,
  contractForm: null,
  orgId: null,
})

// Владелец (2026-09-03): «обычному пользователю не надо знать, сколько денег
// осталось в организации» — то же право, что гейтит денежные поля на
// GET /feo-categories/leaves (feoLeaves ниже) и /flat (feoNodes), см.
// categoryResidualFor. Считаем локально (authStore), а не ждём проп сверху — тот
// же паттерн, что canViewLeafBudget в CreateOrderView.vue.
const authStore = useAuthStore()
const canViewLeafBudget = computed(() => authStore.hasAction(ACTIONS.FEO_BUDGET_VIEW_LEAF!))

// Phase 27.1.1: stagesEnabled — either the new prop or backward-compat alias
const stagesEnabled = computed(() => props.unifiedStagesView || props.showContractColumns)

// ── F-PIF2: per-item FEO residuals (composable) ───────────────────────────────
// FCAT-F1: leaf FeoCategory loading + budget helpers via @/composables/useFeoLeaves.
// FeoLeaf type imported above.
const {
  feoLeaves,
  feoNodes,
  isOverBudget: feoIsOverBudget,
  overBudgetDelta: feoOverBudgetDelta,
} = useFeoLeaves({
  subsidyId: computed(() => props.subsidyId),
  excludePurchaseId: computed(() => props.purchaseIdFeo),
  // Авансовый отчёт: см. докстринг includeUnfunded в useFeoLeaves.ts — позиция
  // не требует существующей плановой записи у категории, плановая создаётся
  // автоматически, значит дерево построчного выбора не должно вырезать
  // категории-листья без собственного плана (жалоба владельца 2026-10-06,
  // субсидия «ФАДМ 2026_2»).
  includeUnfunded: computed(() => props.formMode === 'advance_report'),
})

// Задача владельца 2026-08-06: остаток по КАЖДОМУ узлу дерева ФЭО (не только листу),
// считается один раз здесь (см. composables/useFeoNodeAmounts) и передаётся готовым
// объектом во все 3 таблицы позиций + bulk-диалог ниже — FeoTreeSelect рендерится в
// каждой строке, пересчитывать роллап внутри него нельзя (перф).
const { nodeAmounts } = useFeoNodeAmounts({
  subsidyId: computed(() => props.subsidyId),
})

// Thin row-wrappers so templates keep calling isOverBudget(item) / overBudgetDelta(item)
function isOverBudget(row: EditorItem): boolean {
  return feoIsOverBudget(row.feo_category_id, row.total_price)
}

function overBudgetDelta(row: EditorItem): number {
  return feoOverBudgetDelta(row.feo_category_id, row.total_price)
}

function isFeoMissing(row: EditorItem): boolean {
  return props.feoPerItem && !row.feo_category_id
}

// ISSUE-3 PART A: when per-item mode is turned ON (or the header's deepest level
// changes while in per-item mode), fill ONLY items whose feo_category_id is empty
// with the header-selected default. Never overwrite user-picked per-item values.
function fillEmptyItemsWithDefaultFeo(): boolean {
  if (!props.feoPerItem) return false
  if (props.defaultFeoCategoryId == null) return false
  let changed = false
  for (const it of localItems.value) {
    if (it.feo_category_id == null) {
      it.feo_category_id = props.defaultFeoCategoryId
      changed = true
    }
  }
  return changed
}

// F-PLAN: шапка — источник feo_planned_item_id по умолчанию, когда режим
// «разные плановые позиции для каждого товара» выключен (та же логика, что у
// fillEmptyItemsWithDefaultFeo выше: заполняем ТОЛЬКО пустые позиции). После
// перестановки блоков диалога заявки (позиции теперь выше «Категории ФЭО»)
// пользователь может успеть построчно выбрать плановую позицию ДО того, как
// заполнит шапку — раньше эта функция затирала такой построчный выбор значением
// из шапки у ВСЕХ позиций; теперь она не трогает уже заполненные строки.
// ⚠️ КРИТИЧЕСКИЙ GUARD: выполняется ТОЛЬКО если проп defaultFeoPlannedItemId
// передан явно вызывающей стороной. Если он undefined (CreateOrderView.vue НЕ
// передаёт этот проп и использует свою, не связанную с заявками привязку) —
// немедленный выход, чтобы не затереть feo_planned_item_id закупки.
function fillItemsWithDefaultPlannedItem(): boolean {
  if (props.defaultFeoPlannedItemId === undefined) return false
  if (props.feoPlannedPerItem) return false
  let changed = false
  for (const it of localItems.value) {
    if (it.feo_planned_item_id == null) {
      it.feo_planned_item_id = props.defaultFeoPlannedItemId
      changed = true
    }
  }
  return changed
}

watch(
  () => [props.feoPerItem, props.defaultFeoCategoryId, props.feoPlannedPerItem, props.defaultFeoPlannedItemId] as const,
  () => {
    // ОСТОРОЖНО: не использовать || между вызовами — короткое замыкание
    // пропустит вторую fill-функцию, если первая уже вернула true.
    const changedFeo = fillEmptyItemsWithDefaultFeo()
    const changedPlanned = fillItemsWithDefaultPlannedItem()
    if (changedFeo || changedPlanned) emitUpdate()
  }
)
// ─────────────────────────────────────────────────────────────────────────────

const emit = defineEmits<{
  'update:modelValue': [items: EditorItem[]]
  'update:contractItems': [items: ContractItem[]]  // Phase 27.1 D-04
  'update:vatMode': [mode: string]                 // Phase 27.1.2: inline toggle
  'update:vatApplicable': [value: boolean | null]  // PurchaseVatBlock — единый блок НДС (null = «ещё не знаю»)
  'update:vatRate': [value: number | null]
  'update:vatExemptionArticle': [value: string | null]
  'update:tzVatOnTop': [value: boolean]
  'update:contractVatOnTop': [value: boolean]
  'item-added': [item: EditorItem]
  'item-removed': [idx: number]
  'product-created': [product: Product]
  'items-changed': []
  'reload-requested': []
  /** Плановая позиция создана диалогом FeoPlannedItemsSelect (внутри бы это ни было —
   *  массовый bulk-диалог или per-item пикер в таблице) — родитель должен перезагрузить
   *  props.plannedItems (см. FeoPlannedItemsSelect.vue, баг «кнопка ничего не делает»). */
  'planned-item-created': []
  /** Плановая позиция удалена корзинкой из строки списка (FeoPlannedItemsSelect,
   *  владелец, сессия 2026-08-19: «где эта корзиночка?») — родитель перезагружает
   *  props.plannedItems тем же обработчиком, что и на 'planned-item-created'. */
  'planned-item-deleted': []
  'enable-event-per-item': []
  'load-vehicles': []
  'search-vehicles': [q: string]
}>()

// ── Local state ──────────────────────────────────────────────────────────────

const display = useDisplay()

// View-mode toggle (table | cards). On mobile the card layout is forced
// regardless of the toggle; on desktop the toggle drives the effective mode.
const viewMode = ref<'table' | 'cards'>('table')
const mobile = computed(() => display.mobile.value)
const effectiveView = computed<'table' | 'cards'>(() => mobile.value ? 'cards' : viewMode.value)

// item-forms-accommodation-transport.md: форма позиций текущей закупки — ЕДИНСТВЕННЫЙ
// источник composables/items/useItemForm.ts (props.contractForm → item_forms.json).
// itemFormFields прокидывается в 4 таблицы (Flat/Stages/Wish/ItemsCardsView) — они сами
// список полей не хранят (Правило №6). Поднято выше useItemsTable/useItemsImport
// (было объявлено ниже) — обеим нужен itemForm для forced item_type, см. ниже.
const { itemForm, fields: itemFormFields, descriptor: itemFormDescriptor, rowChoices: itemFormRowChoices, itemFormForItem } = useItemForm(computed(() => props.contractForm))
const itemFormLabel = computed(() => itemFormDescriptor.value?.label ?? '')

// «Проживание и питание» (решение владельца): contract_form, где форма НЕ одна
// на весь договор — каждая строка переключателем «Проживание»/«Питание»
// (item.item_form, см. item_forms.py::CONTRACT_FORM_ROW_CHOICES). itemForm
// выше остаётся null для такого contract_form (он не из CONTRACT_FORM_TO_
// ITEM_FORM) — isFoodForm/обычная ветка шаблона не трогается, таблицы
// получают rowItemFormChoices и сами решают форму КАЖДОЙ строки.
function resolveRowItemForm(item: { item_form?: string | null } | null | undefined) {
  return itemFormForItem(item)
}

// food-menu-editor.md (владелец, 2026-09-15): форма «Питание» рендерится
// отдельной веткой шаблона (широкая панель на позицию вместо таблицы Flat/
// Stages/Cards/Wish) — см. `v-if="isFoodForm"` выше блока «Purchase shape table».
const isFoodForm = computed(() => itemForm.value === 'food')

// Автоназвание позиции «Питание» (владелец: «поле Наименование явно
// лишнее» — панель его не показывает вовсе, но item_name всё равно нужен
// бэку/документам как заголовок позиции). Единственное место, где строка
// прописывается — тот же паттерн, что и fillEmptyItemsWithDefaultFeo ниже
// (трогаем ТОЛЬКО пустые item_name, ручной ввод не перезаписываем).
const FOOD_DEFAULT_ITEM_NAME = 'Организация питания'
// Проживание (владелец, п. С4, 30.09): «наименование по умолчанию
// «Проживание» тем же механизмом, что у питания» — ТОТ ЖЕ guard-паттерн
// (watch ниже), но поле «Наименование» для accommodation НЕ скрывается
// (в отличие от питания — панель у accommodation встроена в обычную строку
// таблицы, колонка остаётся видимой и редактируемой, значение просто
// подставляется по умолчанию для пустой строки).
const ACCOMMODATION_DEFAULT_ITEM_NAME = 'Проживание'

// food-menu-editor.md: владелец, 2026-09-15 — у форм со спец-полями (food/
// accommodation/transport) ТИП позиции всегда «услуга» (это явно услуга, не
// товар/работа). useItemsTable.ts/useItemsImport.ts читают props.defaultItemType
// как единственный источник дефолта нового/импортированного item_type
// (Правило №6) — не заводим второй список форм и не трогаем сами композаблы
// (вне зоны этой задачи), а подменяем ТОЛЬКО это поле прозрачным Proxy поверх
// реактивных props. Тот же `if itemForm` — зеркало backend
// item_amounts.py::apply_item_amounts / utils/itemAmounts.ts::applyItemAmounts,
// которые дополнительно форсируют item_type и на уже существующих строках при
// каждом пересчёте (эта подмена покрывает МОМЕНТ СОЗДАНИЯ строки).
const effectiveDefaultItemType = computed(() => (itemForm.value || itemFormRowChoices.value) ? 'услуга' : props.defaultItemType)
const propsForItemDefaults = new Proxy(props, {
  get(target, key, receiver) {
    if (key === 'defaultItemType') return effectiveDefaultItemType.value
    return Reflect.get(target, key, receiver)
  },
}) as typeof props

// Row identity, CRUD (add/remove/clear/confirm-match) and selection (composable)
// — see composables/items/useItemsTable.ts.
const {
  nextUid, ensureUid, normalizeItems, localItems, emitUpdate,
  addItem: _addItemRaw, removeItem: _removeItemRaw, clearItem, confirmMatch,
  selectedItemIdxs, allItemsSelected, toggleSelectAll, toggleItemSelect, removeSelectedItems: _removeSelectedItemsRaw,
} = useItemsTable({ props: propsForItemDefaults, emit })
void ensureUid; void normalizeItems

// «Проживание и питание»: новая строка такого договора сразу получает
// item_form='accommodation' (первая форма из CONTRACT_FORM_ROW_CHOICES —
// см. item_forms.py::item_form_for_row, «выбранное на предыдущем этапе не
// меняется само» — Lessons.md, здесь ставим СРАЗУ колонкой, не угадываем
// эвристикой позже). useItemsTable.ts ничего не знает про item_forms
// (Правило №5/№6 — не плодим второй источник форм там), поэтому дефолт
// проставляется тут же, сразу после создания строки.
function addItem(atStart = false) {
  _addItemRaw(atStart)
  if (itemFormRowChoices.value && itemFormRowChoices.value.length) {
    const idx = atStart ? 0 : localItems.value.length - 1
    const row = localItems.value[idx]
    if (row && !row.item_form) row.item_form = itemFormRowChoices.value[0]
  }
}

// food-menu-editor.md: item_name автозаполняется для формы «Питание» — панель
// (см. `v-if="isFoodForm"` в шаблоне выше) не показывает поле «Наименование»
// вовсе, но пустая строка недопустима (документы/бэк ждут заголовок позиции).
// Трогаем ТОЛЬКО пустые значения — тот же guard-паттерн, что у
// fillEmptyItemsWithDefaultFeo ниже (не перезаписываем то, что пользователь
// мог ввести руками до переключения формы договора).
//
// Баг 2026-10-01 (QA, «Проживание и питание»): раньше условие было
// `if (!isFoodForm.value) return` — isFoodForm смотрит только на ЕДИНЫЙ
// itemForm (contract_form с одной формой на весь договор), а для contract_form
// из CONTRACT_FORM_ROW_CHOICES («Проживание и питание») itemForm всегда null
// (форма выбирается ПО СТРОКЕ, см. resolveRowItemForm/item_forms.py). Значит
// автозаполнение НИКОГДА не срабатывало для строки с row-form='food' под
// row-choice договором — item_name оставался пустым, а CreateOrderView.vue
// при сохранении отфильтровывает позиции с пустым item_name
// (`.filter(i => i.item_name?.trim())`) — строка «Питание» молча пропадала
// из PUT-запроса целиком. Теперь проверяем ЭФФЕКТИВНУЮ форму каждой строки
// (resolveRowItemForm, тот же источник, что и рендер строки) — единственное
// место с этой логикой (Правило №6), не дублируем список форм.
// row.item_form меняется кликом по переключателю ПОСЛЕ создания строки (длина
// localItems и itemFormRowChoices при этом не меняются) — без явной зависимости
// от каждого item_form строка watch не перезапускался бы на переключение
// «Проживание» → «Питание» на уже существующей строке.
watch(
  () => [isFoodForm.value, itemForm.value, itemFormRowChoices.value, localItems.value.length, localItems.value.map(it => it.item_form).join('|')] as const,
  () => {
    let changed = false
    for (const it of localItems.value) {
      const effectiveForm = isFoodForm.value ? 'food' : resolveRowItemForm(it)
      const isEmptyName = !it.item_name || !String(it.item_name).trim()
      if (effectiveForm === 'food' && isEmptyName) {
        it.item_name = FOOD_DEFAULT_ITEM_NAME
        changed = true
      }
      // Проживание (п. С4): тот же автоподстановщик, что у питания выше —
      // ТОЛЬКО пустое имя, ручной ввод не перезаписываем.
      if (effectiveForm === 'accommodation' && isEmptyName) {
        it.item_name = ACCOMMODATION_DEFAULT_ITEM_NAME
        changed = true
      }
    }
    if (changed) emitUpdate()
  },
  { immediate: true },
)

// ── Phase 27.1 D-04: Contract items side-by-side ─────────────────────────────

const localContractItems = ref<ContractItem[]>([...(props.contractItems || [])])

// Perf: same self-emit guard for the contractItems echo loop (CreateOrderView full mode).
let _selfEmitContract = false
watch(
  () => props.contractItems,
  (v) => {
    if (_selfEmitContract) { _selfEmitContract = false; return }
    localContractItems.value = [...(v || [])]
  },
)

function emitContractItemsUpdate() {
  _selfEmitContract = true
  emit('update:contractItems', [...localContractItems.value])
}

// При удалении позиции ТЗ удаляем связанные с ней позиции договора (иначе удалённая
// позиция остаётся в localContractItems / сумме позиций договора и экономии).
function removeLinkedContractItems(indices: number[]) {
  if (!localContractItems.value.length || !indices.length) return
  const linkedSet = new Set<ContractItem>()
  const removedPiIds = new Set<number>()
  for (const idx of indices) {
    const pi = localItems.value[idx] as any
    const pid = pi?.id
    if (pid != null) removedPiIds.add(pid)
    const directCi = getContractItemFor(idx)
    if (directCi) linkedSet.add(directCi)
  }
  const beforeLen = localContractItems.value.length
  localContractItems.value = localContractItems.value.filter((ci: any) => {
    if (linkedSet.has(ci)) return false
    if (ci.source_item_id != null && removedPiIds.has(ci.source_item_id)) return false
    if (ci.id != null) {
      const resolvedPid = resolvedContractLinks.value.get(ci.id)
      if (resolvedPid != null && removedPiIds.has(resolvedPid)) return false
    }
    return true
  })
  if (localContractItems.value.length !== beforeLen) {
    emitContractItemsUpdate()
  }
}

function removeItem(idx: number) {
  removeLinkedContractItems([idx])
  const nextExpanded: Record<number, boolean> = {}
  for (const [k, v] of Object.entries(expanded.value)) {
    const n = Number(k)
    if (n < idx) nextExpanded[n] = v
    else if (n > idx) nextExpanded[n - 1] = v
  }
  expanded.value = nextExpanded
  _removeItemRaw(idx)
}

function removeSelectedItems() {
  removeLinkedContractItems(selectedItemIdxs.value)
  expanded.value = {}
  _removeSelectedItemsRaw()
}

// Import mode: when true, results of import dialog go to localContractItems instead of localItems
const contractItemImportMode = ref(false)

// contractItemsTotal/purchasePlannedTotal/contractSavings* — composables/items/useItemsTotals.ts

// Phase 27.1.10: dynamic resolution orphan source_item_id → actual PurchaseItem.id
// по item_name OR qty+unit_price match. Backend может ещё не успеть relink — UI решает сам.
const resolvedContractLinks = computed(() => {
  // Map: ContractItem.id → resolved PurchaseItem.id (или null)
  const out = new Map<number, number | null>()
  const piById = new Map<number, any>()
  const piByNormName = new Map<string, any>()
  const piByQtyPrice = new Map<string, any>()

  for (const pi of localItems.value) {
    const pid = (pi as any).id
    if (pid != null) piById.set(pid, pi)
    const norm = ((pi as any).item_name || '').trim().toLowerCase()
    if (norm) piByNormName.set(norm, pi)
    const qty = Number((pi as any).quantity || 0)
    const price = Number((pi as any).unit_price || 0)
    if (qty > 0 && price > 0) {
      piByQtyPrice.set(`${qty}|${price}`, pi)
    }
  }

  for (const ci of localContractItems.value) {
    const ciId = (ci as any).id
    if (ciId == null) continue

    const srcId = (ci as any).source_item_id

    // Case 1: existing valid link
    if (srcId != null && piById.has(srcId)) {
      out.set(ciId, srcId)
      continue
    }

    // Case 2: orphan — try resolve by name
    const ciName = ((ci as any).name || '').trim().toLowerCase()
    if (ciName && piByNormName.has(ciName)) {
      const matched = piByNormName.get(ciName)
      out.set(ciId, (matched as any).id ?? null)
      continue
    }

    // Case 3: orphan — try resolve by qty+price
    const ciQty = Number((ci as any).quantity || 0)
    const ciPrice = Number((ci as any).unit_price || 0)
    if (ciQty > 0 && ciPrice > 0 && piByQtyPrice.has(`${ciQty}|${ciPrice}`)) {
      const matched = piByQtyPrice.get(`${ciQty}|${ciPrice}`)
      out.set(ciId, (matched as any).id ?? null)
      continue
    }

    // Case 4: 1-to-1 unconditional fallback
    if (localItems.value.length === 1 && localContractItems.value.length === 1) {
      const onlyPi = localItems.value[0]
      out.set(ciId, (onlyPi as any).id ?? null)
      continue
    }

    // Case 5: substring match — name содержится в item_name или наоборот
    if (ciName) {
      let foundSubstr = false
      for (const pi of localItems.value) {
        const piName = ((pi as any).item_name || '').trim().toLowerCase()
        if (!piName) continue
        if (piName.includes(ciName) || ciName.includes(piName)) {
          const piId = (pi as any).id
          if (piId != null) {
            out.set(ciId, piId)
            foundSubstr = true
            break
          }
        }
      }
      if (foundSubstr) continue
    }

    out.set(ciId, null)
  }

  return out
})

function getContractItemFor(rowIdx: number): ContractItem | undefined {
  const pi = localItems.value[rowIdx]
  const pid = (pi as any)?.id

  if (pid != null) {
    // Direct match по source_item_id
    const linked = localContractItems.value.find(ci => (ci as any).source_item_id === pid)
    if (linked) return linked

    // Reverse lookup через resolved links — может быть orphan CI который должен связаться с этим PI
    for (const ci of localContractItems.value) {
      const ciId = (ci as any).id
      if (ciId == null) continue
      if (resolvedContractLinks.value.get(ciId) === pid) {
        return ci
      }
    }
  }

  // 2026-09-20: позиционный фолбэк по rowIdx раньше срабатывал БЕЗУСЛОВНО (и
  // для сохранённых pid, и для несохранённых pid==null) — если ContractItem
  // на этом индексе массива на самом деле принадлежал ДРУГОЙ позиции (для
  // текущей строки ещё не создан ensureContractItemFor'ом), фолбэк подсовывал
  // чужую строку: стадия «Договор» показывала чужие цену/сумму, а правка через
  // updateContractField уходила в ContractItem чужой позиции (хвост жалобы
  // владельца 17.09 «в договоре суммы не отобразились, а в поставке
  // отобразились» — обе стадии читают один и тот же getContractItemFor).
  // Разрешаем фолбэк по индексу ТОЛЬКО для «ничьей» legacy-строки — у неё нет
  // source_item_id И resolvedContractLinks не смог подобрать для неё ни одной
  // позиции (значение null/отсутствует), т.е. она не привязана вообще ни к
  // одной строке ТЗ. Для такой строки (закупки до Phase 27.1.10, где
  // source_item_id ещё не проставлялся) позиционный индекс — единственный
  // доступный ориентир. Во всех остальных случаях — undefined; вызывающие уже
  // обрабатывают отсутствие (пустые поля стадии через `?? ...`, ensureContractItemFor
  // заводит новую строку при первом вводе).
  const candidate = localContractItems.value[rowIdx]
  if (!candidate) return undefined
  const candidateId = (candidate as any).id
  const candidateSrcId = (candidate as any).source_item_id
  const isUnclaimed =
    candidateSrcId == null &&
    (candidateId == null || (resolvedContractLinks.value.get(candidateId) ?? null) == null)
  return isUnclaimed ? candidate : undefined
}

// Дефект «НДС/сумма стадии Договор — 0,00» (владелец, 2026-09-17): цена и
// ставка НДС были заполнены на глаз, но vatAmountForStage/totalWithVatForStage
// (composables/items/useItemsTotals.ts) читают ЕДИНСТВЕННОЕ поле-источник —
// ContractItem.total — а первое редактирование строки «Договор» создавало
// ЭТУ строку без total (см. старую ветку `if (!ci)` ниже — total: null и
// пересчёт применялся только в ветке «ci уже есть»). Пока пользователь не
// трогал ИМЕННО quantity/unit_price ВТОРЫМ отдельным полем ПОСЛЕ создания
// строки, total оставался null/0 — отсюда 0,00 в обеих денежных колонках.
// recalcContractTotal — единственная формула qty×цена для стадии «Договор»
// (ПРАВИЛО №6): применяется что при создании строки, что при любой правке
// количества/цены, что раньше жило в двух копиях (одна вообще не пересчитывала).
function cleanTzExtraAttrs(raw: any): Record<string, any> {
  if (!raw || typeof raw !== 'object') return {}
  if (!('_accepted' in raw)) return { ...raw }
  const copy = { ...raw }
  delete copy._accepted
  return copy
}

function recalcContractTotal(ci: ContractItem, rowIdx?: number) {
  const pi = rowIdx != null
    ? (localItems.value[rowIdx] as any)
    : (ci.source_item_id != null ? localItems.value.find(p => (p as any).id === ci.source_item_id) : undefined)
  const form = isFoodForm.value
    ? 'food'
    : resolveRowItemForm({ item_form: (ci as any).item_form ?? (pi as any)?.item_form })
  if (form) {
    const tmp = {
      quantity: ci.quantity,
      unit_price: ci.unit_price,
      total_price: ci.total,
      extra_attrs: cleanTzExtraAttrs((ci as any).extra_attrs),
    }
    applyItemAmounts(tmp, form)
    ci.quantity = tmp.quantity ?? null
    ci.unit_price = tmp.unit_price ?? null
    ci.total = tmp.total_price ?? null
    return
  }
  // «НДС сверху» для стадии «Договор» (2026-10-02): цена договора/УПД может быть
  // введена без НДС — сумма строки всегда с НДС, формула ЕДИНСТВЕННАЯ в
  // useVatCalc.ts (lineTotalWithVat), effectiveVatOnTop разрешает построчный
  // флаг ci.vat_on_top с фолбэком на заголовочный props.contractVatOnTop.
  const onTop = effectiveVatOnTop((ci as any).vat_on_top, !!props.contractVatOnTop, props.vatMode)
  // 2026-10-02 (дефект приёмки): в uniform-режиме у строки Договор тоже нет
  // своего селектора ставки — resolvedVatRate подставляет шапочную (та же
  // функция, что у ТЗ-строки, см. useItemsTotals.ts, Правило №6).
  ci.total = lineTotalWithVat(ci.quantity, ci.unit_price, resolvedVatRate(ci.vat_rate), onTop)
}

function ensureContractItemFor(rowIdx: number): ContractItem {
  const existing = getContractItemFor(rowIdx)
  if (existing) return existing
  const pi = localItems.value[rowIdx] as any
  const newCi: ContractItem = {
    id: 0,
    purchase_id: props.purchaseId || 0,
    source_item_id: pi?.id ?? null,
    contract_id: null,
    product_id: pi?.product_id ?? null,
    name: pi?.item_name || '',
    quantity: pi?.quantity ?? null,
    unit: pi?.unit ?? null,
    unit_price: pi?.unit_price ?? null,
    total: null,
    vat_rate: pi?.vat_rate ?? null,
    vat_on_top: pi?.vat_on_top ?? null,
    extra_attrs: cleanTzExtraAttrs(pi?.extra_attrs),
    item_form: pi?.item_form ?? null,
    match_confirmed: true,
  } as ContractItem
  recalcContractTotal(newCi, rowIdx)
  localContractItems.value.push(newCi)
  return newCi
}

function updateContractField(rowIdx: number, field: keyof ContractItem, value: unknown) {
  const ci = ensureContractItemFor(rowIdx)
  ;(ci as any)[field] = value
  // vat_on_top/vat_rate и спец-поля (extra_attrs/item_form) тоже влияют на сумму строки.
  if (
    field === 'quantity' ||
    field === 'unit_price' ||
    field === 'vat_on_top' ||
    field === 'vat_rate' ||
    field === 'extra_attrs' ||
    field === 'item_form'
  ) {
    recalcContractTotal(ci, rowIdx)
  }
  emitContractItemsUpdate()
}

function acceptedDeliveryFor(idx: number): AcceptedDeliverySnapshot {
  const item = localItems.value[idx] as any
  const stored = item?.extra_attrs?._accepted
  if (stored && typeof stored === 'object') {
    return {
      extra_attrs: stored.extra_attrs && typeof stored.extra_attrs === 'object' ? stored.extra_attrs : {},
      unit_price: stored.unit_price != null
        ? Number(stored.unit_price)
        : (item?.final_unit_price != null ? Number(item.final_unit_price) : null),
      total: stored.total != null
        ? Number(stored.total)
        : (item?.final_total != null ? Number(item.final_total) : null),
      item_form: stored.item_form ?? item?.item_form ?? null,
    }
  }
  const ci = getContractItemFor(idx) as any
  if (ci) {
    return {
      extra_attrs: cleanTzExtraAttrs(ci.extra_attrs),
      unit_price: ci.unit_price != null ? Number(ci.unit_price) : null,
      total: ci.total != null ? Number(ci.total) : null,
      item_form: ci.item_form ?? item?.item_form ?? null,
    }
  }
  return {
    extra_attrs: cleanTzExtraAttrs(item?.extra_attrs),
    unit_price: item?.unit_price != null ? Number(item.unit_price) : null,
    total: item?.total_price != null ? Number(item.total_price) : null,
    item_form: item?.item_form ?? null,
  }
}

function updateAcceptedForm(idx: number, patch: Partial<AcceptedDeliverySnapshot>) {
  const item = localItems.value[idx] as any
  if (!item) return
  const cur = acceptedDeliveryFor(idx)
  const nextExtra = patch.extra_attrs !== undefined ? cleanTzExtraAttrs(patch.extra_attrs) : { ...cur.extra_attrs }
  const nextPrice = patch.unit_price !== undefined ? patch.unit_price : cur.unit_price
  const nextItemForm = patch.item_form !== undefined ? patch.item_form : cur.item_form
  const form = isFoodForm.value ? 'food' : resolveRowItemForm({ item_form: nextItemForm })
  const tmp = {
    quantity: item.accepted_quantity ?? null,
    unit_price: nextPrice,
    total_price: cur.total,
    extra_attrs: nextExtra,
  }
  if (form) {
    applyItemAmounts(tmp, form)
  }
  const prevRaw = item.extra_attrs && typeof item.extra_attrs === 'object' ? item.extra_attrs : {}
  item.extra_attrs = {
    ...prevRaw,
    _accepted: {
      extra_attrs: nextExtra,
      unit_price: tmp.unit_price ?? null,
      total: tmp.total_price ?? null,
      item_form: nextItemForm ?? null,
    },
  }
  item.accepted_quantity = tmp.quantity ?? item.accepted_quantity ?? null
  item.final_unit_price = tmp.unit_price ?? null
  item.final_total = tmp.total_price ?? null
  const ci = getContractItemFor(idx) as any
  if (!item.accepted_name) item.accepted_name = ci?.name || item.item_name || ''
  if (!item.accepted_unit) item.accepted_unit = ci?.unit ?? item.unit ?? null
  emitUpdate()
}

// Стадия «Поставка»/«Приняли» — то же по паттерну, что и updateContractField выше,
// но поля живут прямо на purchase_item (accepted_name/accepted_quantity/accepted_unit),
// не в отдельной сущности, поэтому просто мутируем localItems[idx] и синхронизируем наверх.
function updateAcceptedField(
  idx: number,
  field: 'accepted_name' | 'accepted_quantity' | 'accepted_unit',
  value: unknown,
) {
  const item = localItems.value[idx]
  if (!item) return
  ;(item as any)[field] = value
  emitUpdate()
}

// Layer 3: extracted from the inline Договор-VAT @update:model-value handler so
// the stages table template can call a named parent handler. Дефект (владелец,
// 2026-09-17): раньше `if (!ci) return` молча терял выбор ставки НДС, если
// пользователь трогал ставку ДО количества/цены (строки «Договор» ещё не
// существовало) — теперь ensureContractItemFor заводит её тем же путём, что
// updateContractField (ПРАВИЛО №6 — одна точка создания строки «Договор»).
function onContractVatRateChange(idx: number, v: any) {
  const ci = ensureContractItemFor(idx)
  ;(ci as any).vat_rate = normalizeVatRate(v)
  // 2026-10-02: смена ставки меняет сумму строки, когда действует «НДС сверху» —
  // раньше recalc здесь не требовался (total всегда был qty×price независимо от
  // ставки), теперь ставка — один из аргументов lineTotalWithVat.
  recalcContractTotal(ci)
  emitContractItemsUpdate()
}
// 2026-10-02: построчный флаг «НДС сверху» для строки «Договор» идёт через
// generic updateContractField('vat_on_top', v) выше (та же точка входа, что у
// остальных полей Договор) — отдельного обработчика не заводим (ПРАВИЛО №6).

const contractItemCopying = ref(false)

async function handleCopyFromPurchase() {
  if (!props.purchaseId) {
    showSnack('Сохраните закупку перед копированием позиций', 'warning')
    return
  }
  // Владелец, Волна 4 п.22: «Перенести все позиции из ТЗ» полностью СТИРАЕТ уже
  // введённые позиции договора (см. contract_items.py::copy_from_purchase_items —
  // DELETE перед вставкой) — подтверждение с конкретным числом, а не generic
  // "уверены?" (native confirm() — принятый в проекте паттерн, см.
  // useItemsCatalog.ts). Пусто в договоре — стирать нечего, подтверждение не нужно.
  if (localContractItems.value.length > 0) {
    const ok = confirm(
      `Позиции договора будут ПОЛНОСТЬЮ заменены позициями из ТЗ. Уже введённые ` +
      `позиции договора (${localContractItems.value.length} шт.) будут стёрты. Продолжить?`
    )
    if (!ok) return
  }
  contractItemCopying.value = true
  try {
    // Дефект «видит только 9 из 11» (владелец, 2026-09-17): copy-from-purchase
    // читает purchase_items ИЗ БД — строки, добавленные/изменённые вручную прямо
    // сейчас, там не появятся без сохранения. CreateOrderView.vue::ensureItemsSavedForCopy
    // проверяет, есть ли несохранённые изменения в items: если все позиции уже
    // сохранены, возвращает true сразу без save() (незаполненные поля карточки/договора
    // не блокируют перенос позиций); если есть несохранённые правки — сохраняет их.
    if (props.ensureItemsSaved) {
      const saved = await props.ensureItemsSaved()
      if (saved === false) return
    }
    const result = await apiCopyFromPurchase(props.purchaseId)
    localContractItems.value = result
    emit('update:contractItems', result)
    showSnack(`Перенесено ${result.length} ${pluralRu(result.length, 'позиция', 'позиции', 'позиций')} из ТЗ в договор`)
  } catch (e: any) {
    const msg = e?.response?.data?.detail?.message || e?.detail || e?.message || 'Ошибка переноса позиций'
    showSnack(msg, 'error')
  } finally {
    contractItemCopying.value = false
  }
}

const contractNamesCopying = ref(false)

async function handleCopyNamesFromPurchase() {
  if (!props.purchaseId) {
    showSnack('Сохраните закупку перед подстановкой названий', 'warning')
    return
  }
  contractNamesCopying.value = true
  try {
    const result = await apiCopyNamesFromPurchase(props.purchaseId)
    localContractItems.value = result.items
    emit('update:contractItems', result.items)
    // Владелец, Волна 4 п.22: если состав ТЗ/договора разошёлся или часть
    // позиций не сопоставилась — сказать человеку явно, не проглатывать
    // (см. feedback_no_false_absence_claims / правило проекта об отказах с
    // понятной причиной). Успех без замечаний — обычный короткий тост.
    if (result.unmatched_count > 0 || result.composition_mismatch) {
      const names = result.unmatched.slice(0, 5).map(u => `«${u.name}»`).join(', ')
      const more = result.unmatched.length > 5 ? ` и ещё ${result.unmatched.length - 5}` : ''
      const parts = [`Названия подставлены для ${result.updated_count} из ${result.contract_items_total} позиций договора.`]
      if (result.unmatched_count > 0) {
        parts.push(`Не удалось сопоставить с ТЗ: ${names}${more} — проверьте эти позиции вручную.`)
      }
      if (result.composition_mismatch) {
        parts.push(`Состав разошёлся: в ТЗ ${result.purchase_items_total} поз., в договоре ${result.contract_items_total} поз.`)
      }
      showSnack(parts.join(' '), 'warning')
    } else {
      showSnack(`Названия подставлены для ${result.updated_count} позиций`)
    }
  } catch (e: any) {
    const msg = e?.response?.data?.detail?.message || e?.detail || e?.message || 'Ошибка подстановки названий'
    showSnack(msg, 'error')
  } finally {
    contractNamesCopying.value = false
  }
}

const deliveryItemCopying = ref(false)

// Владелец, чек-лист п.22 (2026-10-13): «Перенести все позиции из договора в
// поставку» — обобщённый перенос Договор → Поставка, тот же паттерн
// (confirm + снэк с числом), что и handleCopyFromPurchase выше (ТЗ →
// Договор), второй механизм копирования не заводится — оба вызывают
// server-side auto-fill, эта кнопка только форсирует перезапись (force=True,
// см. backend/app/routers/contract_items.py::copy_contract_items_to_delivery).
async function handleCopyContractToDelivery() {
  if (!props.purchaseId) {
    showSnack('Сохраните закупку перед переносом позиций', 'warning')
    return
  }
  const ok = confirm(
    'Поля «Поставка» (наименование/количество/единица) у ВСЕХ позиций будут заменены ' +
    'данными из договора — уже внесённые вручную правки приёмки будут стёрты. Продолжить?'
  )
  if (!ok) return
  deliveryItemCopying.value = true
  try {
    const result = await apiCopyContractToDelivery(props.purchaseId)
    for (const upd of result.items) {
      const target = (localItems.value as any[]).find(it => it.id === upd.id)
      if (target) {
        target.accepted_name = upd.accepted_name
        target.accepted_quantity = upd.accepted_quantity
        target.accepted_unit = upd.accepted_unit
        if (upd.extra_attrs !== undefined) target.extra_attrs = upd.extra_attrs
        if (upd.final_unit_price !== undefined) target.final_unit_price = upd.final_unit_price
        if (upd.final_total !== undefined) target.final_total = upd.final_total
      }
    }
    emitUpdate()
    showSnack(`Перенесено ${result.updated_count} ${pluralRu(result.updated_count, 'позиция', 'позиции', 'позиций')} из договора в поставку`)
  } catch (e: any) {
    const msg = e?.response?.data?.detail?.message || e?.detail || e?.message || 'Ошибка переноса позиций'
    showSnack(msg, 'error')
  } finally {
    deliveryItemCopying.value = false
  }
}

function openContractImportDialog() {
  // D-02: reuse existing import dialog, routing output to localContractItems
  contractItemImportMode.value = true
  openSmartImportDialog()
}

function splitContractRow(rowIdx: number) {
  // D-05: split one contract row into 2 with same source_item_id
  const ci = getContractItemFor(rowIdx)
  if (!ci) return
  const half = Math.round(Number(ci.quantity || 0) / 2 * 1000) / 1000
  const halfTotal = Math.round(half * Number(ci.unit_price || 0) * 100) / 100
  const newCi: ContractItem = {
    ...ci,
    id: 0,
    quantity: half,
    total: halfTotal,
  }
  ci.quantity = half
  ci.total = halfTotal
  localContractItems.value.push(newCi)
  emitContractItemsUpdate()
}

// ── Phase 27.1.1: expand-row state + helpers ──────────────────────────────────

const expanded = ref<Record<number, boolean>>({})

function toggleExpand(idx: number) {
  expanded.value[idx] = !expanded.value[idx]
}

// Владелец 2026-08-18: «Развернуть всё / Свернуть всё» — один переключатель над
// таблицей. allExpanded=true только когда ВСЕ текущие строки раскрыты (пустой
// список позиций считается «не всё раскрыто», чтобы кнопка не пряталась в стейте
// «Свернуть всё» без единой строки).
const allExpanded = computed(() =>
  localItems.value.length > 0 && localItems.value.every((_, i) => !!expanded.value[i])
)

function toggleExpandAll() {
  const next: Record<number, boolean> = {}
  const shouldExpand = !allExpanded.value
  localItems.value.forEach((_, i) => { next[i] = shouldExpand })
  expanded.value = next
}

// Auto-expand для match_confirmed=false (D-01.1.2)
watch(localItems, (items) => {
  items.forEach((it, i) => {
    if (it.match_confirmed === false && it.product_id) expanded.value[i] = true
  })
}, { immediate: true })

// Подсказка «Средняя цена» у поля «Цена ед.» (план clever-bouncing-lantern.md,
// Часть 2, п.7) — ОДИН экземпляр useAvgPrice на весь редактор (ПРАВИЛО №6),
// прокидывается вниз в ItemsTableStages/Flat/Wish/CardsView как avgPriceFor().
// Пересчёт планируется (с дебаунсом, см. useAvgPrice.ts) при смене состава
// позиций/количеств/организации — не на каждую клавишу цены.
const avgPrice = useAvgPrice()
watch(
  [localItems, () => props.orgId],
  ([items]) => {
    avgPrice.schedule(
      items.map(it => ({ productId: it.product_id ?? null, quantity: it.quantity ?? null })),
      props.orgId,
    )
  },
  { deep: true, immediate: true },
)
function avgPriceFor(item: EditorItem) {
  return avgPrice.statsFor((item as any)?.product_id ?? null)
}
function applyAvgPrice(idx: number) {
  const item = localItems.value[idx]
  if (!item) return
  const stats = avgPriceFor(item)
  if (stats?.avg_price == null) return
  ;(item as any).unit_price = stats.avg_price
  moneyFieldOnBlur(item, 'unit_price')
  calcItemTotal(idx)
}

function rematchContractItem(contractIdx: number, newSourceItemId: number | null) {
  const ci = localContractItems.value[contractIdx]
  if (!ci) return
  ci.source_item_id = newSourceItemId
  ci.match_confirmed = true
  emit('update:contractItems', [...localContractItems.value])
}

function summaryName(idx: number): string {
  return getContractItemFor(idx)?.name || localItems.value[idx]?.item_name || '—'
}

function stageTotals(idx: number) {
  const item = localItems.value[idx] as any
  const tz = Number(item?.total_price || 0)
  const dog = Number(getContractItemFor(idx)?.total || 0)
  const acceptedRaw = item?.extra_attrs?._accepted?.total ?? item?.final_total
  const delivery = isDelivered(idx) ? Number(acceptedRaw != null ? acceptedRaw : dog) : 0
  return { tz, dog, delivery }
}

function isDelivered(idx: number): boolean {
  void idx
  return props.purchaseStatus === 'delivered' || props.purchaseStatus === 'paid'
}

// Шаг 2 «план ≠ факт» (сессия 2026-08-06): с этих статусов закупка объявлена —
// поля кол-ва/цены ТЗ замораживаются на фронте (то же множество статусов, что
// TZ_FROZEN_STATUSES в backend/app/routers/purchases.py::patch_purchase_item).
// Итоговую цену по факту закупки вносят в подстроке «Договор» позиции.
const TZ_FROZEN_STATUSES = new Set(['work_in_progress', 'contracted', 'ordered', 'delivered', 'paid'])
const tzFrozen = computed(() => TZ_FROZEN_STATUSES.has(props.purchaseStatus || ''))

function isDeliveryFilled(idx: number): boolean {
  return isDelivered(idx) && !!getContractItemFor(idx)
}

const rematchOptions = computed(() => {
  const base = localItems.value.map((it, i) => ({
    title: `№${i + 1}: ${(it.item_name || '').slice(0, 50) || '(без имени)'}`,
    value: (it as any).id ?? i,
  }))
  // Phase 26-nnn: orphan-заглушки. source_item_id у ContractItem может
  // указывать на удалённую PurchaseItem (после dedup phase26-ww или
  // ручного удаления строки ТЗ). Без заглушки Vuetify autocomplete не
  // находит item в items[] и рендерит raw value (голый id типа "1281")
  // — выглядит как "номер БД вместо названия". Добавляем виртуальный
  // option для каждого orphan source_item_id чтобы #selection slot
  // получил selItem с осмысленным title.
  const baseValues = new Set(base.map(o => o.value))
  const orphanIds = new Set<number>()
  for (const ci of localContractItems.value) {
    const sid = (ci as any).source_item_id
    if (sid != null && !baseValues.has(sid)) orphanIds.add(sid)
  }
  const orphans = Array.from(orphanIds).map(id => {
    // Найти ContractItem с этим orphan source_item_id и попытаться отрезолвить через resolvedContractLinks
    const ci = localContractItems.value.find(c => (c as any).source_item_id === id)
    if (ci) {
      const ciId = (ci as any).id
      if (ciId != null) {
        const resolved = resolvedContractLinks.value.get(ciId)
        if (resolved != null) {
          const matchedPi = localItems.value.find(pi => (pi as any).id === resolved)
          if (matchedPi) {
            const idx = localItems.value.indexOf(matchedPi)
            return {
              title: `№${idx + 1}: ${((matchedPi as any).item_name || '').slice(0, 50) || '(без имени)'} (восстановлено)`,
              value: id,  // Keep orphan id чтобы autocomplete found match. При save — fix через rematchContractItem.
            }
          }
        }
      }
    }
    return {
      title: `№${id} (связь не найдена)`,
      value: id,
    }
  })
  return [...base, ...orphans]
})

function isOrphanLink(idx: number): boolean {
  const ci = getContractItemFor(idx)
  if (!ci || ci.source_item_id == null) return false
  return !localItems.value.some(it => (it as any).id === ci.source_item_id)
}

// ── Phase 27.1.14: per-stage contractor chip helpers ──────────────────────────

function contractorNameById(cid: number | null | undefined): string {
  if (cid == null) return ''
  const c = contractors.value?.find(c => c.id === cid)
  return c?.name || ''
}

function contractStageContractorName(idx: number): string {
  // Договор stage: из PurchaseItem.contractor_id (для авансовых из чека Phase 24 D-05)
  // FALLBACK: пусто (Purchase.contractor_id можно передать через props в будущем)
  const pi = localItems.value[idx] as any
  if (pi?.contractor_id) return contractorNameById(pi.contractor_id)
  return ''
}

function deliveryStageContractorName(idx: number): string {
  // Поставка stage: fallback на Договор-контрагента (DeliveryItem Phase 27 ещё не реализован)
  return contractStageContractorName(idx)
}

// Snackbar — единый механизм (useToast + ToastContainer, смонтирован в App.vue).
// По умолчанию уведомление НЕ исчезает само (duration=0): результат действия
// пользователя должен быть прочитан, а не пропасть за 3-4 секунды.
const toast = useToast()
function showSnack(
  text: string,
  color: ToastType = 'success',
  opts?: { actionText?: string; onAction?: () => void; duration?: number },
) {
  toast.addToast(text, color, opts)
}

// Catalog matching (composable) — shared by inline match, repick, import review
const { applyCandidate: applyMatchCandidate, clearBinding: clearMatchBinding } = useItemMatching()

// Product catalogue: load/search/filter, per-row matching (picker/inline/full
// product dialog), category/type grouping, bulk-add-to-catalog — composable,
// see composables/items/useItemsCatalog.ts.
const {
  loadProducts, productById, onItemProductSelect,
  itemsGroupBy, itemsFilterCats, itemsFilterTypes,
  itemCategoryOptions, itemTypeOptions, itemsFilterActive, itemsDisplayRows, visibleItemsCount,
  hasUncatalogedSelected, uncatalogedSelectedCount, bulkAddCatalogLoading, bulkAddToCatalog,
  onInlineMatchPick, onInlineMatchClear, onInlineMatchCreateNew, onInlineMatchStoreSearch,
  onInlineMatchSearchText,
  productPickerDialog, productPickerSearch, productPickerResults,
  productPickerQuerySpecific, productPickerAutoStoreSearch,
  pickerTitle, bindProductToItem,
  openProductPicker, openRepickPicker, selectFromPicker, createProductFromPicker,
} = useItemsCatalog({
  props, localItems, selectedItemIdxs, emitUpdate, emit, showSnack,
  applyMatchCandidate, clearMatchBinding, clearItem,
  openProductEditor: (idx, prefill, productId, prefillPrice, mode) => openProductEditor(idx, prefill, productId, prefillPrice, mode),
})

// Кнопка-скрепка «Изменить привязку к каталогу» в позиции
// (ItemsTableStages.vue::open-repick-dialog) — открывает ОБЩЕЕ окно выбора
// товара (ProductPickerDialog.vue) в режиме repick через useItemsCatalog;
// отдельное окно components/SingleProductPickerDialog.vue убрано (ПРАВИЛО
// №6, владелец 16.10.2026: «надо вводить название товара, где картинки»).
function openRepickDialog(idx: number) {
  openRepickPicker(idx)
}

// ===== Единое окно товара (ProductEditorDialog.vue, ПРАВИЛО №6) =====
// Раньше здесь жила своя урезанная копия (fullProductForm/openFullProduct/
// saveFullProduct внутри useItemsCatalog.ts) — убрана, этот компонент теперь
// только держит ref на диалог и привязывает сохранённый товар к строке/
// set-product (моментально, без ожидания общего «Сохранить» — 27.4-14).
const productEditorRef = ref<InstanceType<typeof ProductEditorDialog> | null>(null)
// -1 — «Добавить товар в каталог» снизу/из пикера без привязки к строке.
const productEditorIdx = ref(-1)
// Режим, с которым была открыта форма товара — 'repick' (кнопка-скрепка/
// пикер в режиме привязки) не должен перезаписать имя/цену позиции после
// сохранения (см. openProductEditor/onProductEditorSaved).
const productEditorMode = ref<'normal' | 'repick'>('normal')

function openProductEditor(idx: number, prefill?: string, productId?: number | null, prefillPrice?: number, mode: 'normal' | 'repick' = 'normal') {
  productEditorIdx.value = idx
  productEditorMode.value = mode
  productEditorRef.value?.open({ productId: productId ?? null, name: prefill, price: prefillPrice })
}

function openQuickProductEdit(item: EditorItem) {
  const idx = localItems.value.indexOf(item)
  const price = !item.product_id && item.unit_price != null && Number(item.unit_price) > 0 ? Number(item.unit_price) : undefined
  openProductEditor(idx, item.item_name, item.product_id || undefined, price)
}

async function onProductEditorSaved(saved: Product) {
  // Массовое «Добавить в каталог» — очередь сама привязывает товар к ТЕКУЩЕЙ
  // позиции очереди и решает, открывать ли следующую (useBulkProductCreateQueue.ts).
  if (bulkQueue.active.value) {
    const next = await bulkQueue.onSaved(saved)
    if (next) openProductEditor(next.idx, next.name, undefined, next.price ?? undefined)
    emit('product-created', saved)
    return
  }
  const idx = productEditorIdx.value
  if (idx >= 0) {
    // Режим repick (кнопка-скрепка «Изменить привязку к каталогу») — только
    // привязка нового товара к позиции, имя/цена/количество не трогаются
    // (bindProductToItem), в отличие от обычного onItemProductSelect.
    if (productEditorMode.value === 'repick') {
      bindProductToItem(idx, saved)
    } else {
      onItemProductSelect(idx, saved)
    }
    // 27.4-14: моментальная запись привязки в БД (без ожидания общего
    // «Сохранить»), иначе после F5 product_id вернётся в null.
    const linkItem = localItems.value[idx]
    if (props.purchaseId && (linkItem as any)?.id && saved.id) {
      try {
        await apiFetch(`/purchases/${props.purchaseId}/items/${(linkItem as any).id}/set-product`,
          { method: 'POST', body: { product_id: saved.id } })
      } catch (e) { console.warn('Failed to persist product_id link', e) }
    }
  }
  emit('product-created', saved)
}

// ===== Массовое «Добавить в каталог» (владелец, 14.10) =====
// Очередь — composables/items/useBulkProductCreateQueue.ts (ПРАВИЛО №5/№6):
// то же единое окно товара, по одной позиции за раз, вместо прежнего одного
// POST /products/bulk-from-purchase-items без общей формы.
const bulkQueue = useBulkProductCreateQueue({
  purchaseId: props.purchaseId,
  onItemProductSelect,
  showSnack,
})

function startBulkAddToCatalog() {
  const items = selectedItemIdxs.value
    .map(idx => ({ idx, it: localItems.value[idx] }))
    .filter(({ it }) => it && !it.product_id && (it as any).id)
    .map(({ idx, it }) => ({
      idx,
      name: it.item_name || '',
      unit: it.unit || null,
      price: it.unit_price != null && Number(it.unit_price) > 0 ? Number(it.unit_price) : null,
      rowId: (it as any).id ?? null,
    }))
  if (!items.length) {
    showSnack('Выберите сохранённые позиции без привязки к каталогу', 'warning')
    return
  }
  const first = bulkQueue.start(items)
  if (first) openProductEditor(first.idx, first.name, undefined, first.price ?? undefined)
}

function onProductEditorSkip() {
  const next = bulkQueue.onSkip()
  if (next) openProductEditor(next.idx, next.name, undefined, next.price ?? undefined)
}

function onProductEditorClosed() {
  bulkQueue.onClosed()
}

// Excel/Smart import + product-match review + duplicate-merge + P1-B repick
// dialog (composable) — see composables/items/useItemsImport.ts. Presentational
// half is components/items/ItemsImportWizard.vue.
const {
  itemsImportDialog, itemsImportLoading, itemsImportResult,
  importPreviewData, importError, TARGET_FIELDS,
  currentSheetData, currentSheetHeaders, mappingHasName, unmappedCount,
  isMapped, isIgnored, isTargetFilled, getColumnLabel, getSamples,
  onDragStart, onDropToTarget, onDropToUnresolved, unmapTarget, ignoreColumn,
  openSmartImportDialog, switchImportMode,
  closeImportDialog, doImportPreview, doMappedImport, doImportAllTables,
  onItemsSheetSelected, applyItemsHeaderRow, onSmartSheetSelected, applySmartHeaderRow,
  smartImportPreview, smartImportColumns, smartImportResult,
  smartImportLoading, doSmartPreview, doSmartImport, downloadDebugReport,
  CRM_MAPPING_FIELDS, crmFieldSelectItems, columnMappingApplied, importWizardState,
  applyColumnMapping,
  matchReviewShow, matchReviewRows, onMatchConfirm, onMatchCancel,
  dupMergeShow, dupMergeGroups, onDupMergeConfirm,
  sumMismatchShow, sumMismatchWarnings, onSumMismatchConfirm,
  importTotalInFile, importTruncated,
  tzCompareShow, tzCompareRows, onTzCompareConfirm, onTzCompareCancel,
} = useItemsImport({
  props: propsForItemDefaults, localItems, localContractItems, contractItemImportMode,
  emitUpdate, emitContractItemsUpdate, emit, showSnack, nextUid,
  // 2026-10-02: импорт распознал УПД-колонки «цена без налога»/«сумма с налогом» —
  // предлагаем включить «НДС сверху» для стадии Договор, не переключаем молча.
  suggestContractVatOnTop: () => {
    if (props.contractVatOnTop) return
    showSnack(
      'Похоже на УПД: цена без НДС, сумма строки — с НДС. Включить «НДС сверху» для цены договора?',
      'info',
      { actionText: 'Включить', onAction: () => emit('update:contractVatOnTop', true) },
    )
  },
})

// ── Contractors catalogue — composables/items/useItemsContractors.ts ────────
const {
  localContractors, contractors,
  contractorPickerDialog, contractorPickerSaving, contractorPickerForm,
  contractorPickerIdx, contractorPickerPrefillName, contractorPickerPrefillInn,
  contractorLookupLoading,
  loadContractors, contractorFilter, onItemContractorSelect,
  openContractorQuickCreate, saveContractorQuickCreate,
  tryLookupContractorByInn, onContractorSearchInput,
} = useItemsContractors({ props, localItems, emitUpdate, showSnack })

// showContractorColumn: advance_report → отдельная колонка всегда видна
const showContractorColumn = computed(() => props.formMode === 'advance_report')

// isAdvance: для авансовых закупок Договор/Поставка sub-rows показывают данные из ТЗ
const isAdvance = computed(() => !!(props.isAdvanceReport || props.formMode === 'advance_report'))

// VAT-per-row helpers, item/stage totals and contract-vs-plan savings % —
// composables/items/useItemsTotals.ts. Phase 26-NN: showVatColumnsInExpandRow
// hides НДС columns in expand-row for advance reports with no vat_rate at all.
const {
  effectiveVatRate, vatAmountForStage, totalWithVatForStage, onVatRateChange, onVatOnTopChange, calcItemTotal,
  internalTotalNmck, contractItemsTotal, purchasePlannedTotal, contractSavings, contractSavingsPercent,
  showVatColumnsInExpandRow, recalcItemsForHeaderVatOnTop, resolvedVatRate,
} = useItemsTotals({
  localItems, localContractItems, getContractItemFor, isAdvance, emitUpdate, itemForm,
  resolveItemForm: resolveRowItemForm,
  tzVatOnTop: computed(() => !!props.tzVatOnTop),
  vatMode: computed(() => props.vatMode),
  headerVatRate: computed(() => headerVatRateString(props.vatApplicable, props.vatRate)),
})

// 2026-10-02 (защита ручных/файловых сумм, правка после приёмки владельцем):
// НИКАКОГО watch на props.tzVatOnTop/contractVatOnTop/vatRate/vatMode — он
// пересчитывал бы ВСЕ строки при каждом открытии карточки/автосейве/смене
// ставки или режима, включая те, где сумма введена вручную или «оставить как
// в файле» (qty×price ей не равно) — такая строка молча переписывалась бы.
// Пересчёт идёт ТОЛЬКО из explicit-обработчиков клика по переключателю шапки
// (onTzVatOnTopToggle/onContractVatOnTopToggle ниже) — им передаётся НОВОЕ
// значение напрямую, не через эхо props (эхо приходит позже, тем же путём,
// что и при загрузке). Построчные vat-rate-change/vat-on-top-change уже и так
// трогают ТОЛЬКО свою строку (onVatRateChange/onVatOnTopChange/
// onContractVatRateChange/updateContractField выше) — здесь ничего менять не нужно.
function onTzVatOnTopToggle(v: boolean) {
  emit('update:tzVatOnTop', v)
  recalcItemsForHeaderVatOnTop(v)
}
function onContractVatOnTopToggle(v: boolean) {
  emit('update:contractVatOnTop', v)
  // Строки с собственным флагом (per_item, vat_on_top !== null) не трогаем —
  // заголовок на них не действует (effectiveVatOnTop), как и в TZ-варианте выше.
  const mode = props.vatMode || 'uniform'
  localContractItems.value.forEach((ci: any) => {
    if (mode === 'per_item' && ci.vat_on_top != null) return
    if (ci.quantity == null || ci.unit_price == null) return
    ci.total = lineTotalWithVat(ci.quantity, ci.unit_price, resolvedVatRate(ci.vat_rate), v)
  })
  emitContractItemsUpdate()
}

// Phase 26-V: resizable columns
// Phase 26-V-fix (superseded below): «Тип» держал максимум «Услуга»+стрелка
// (6 букв) — 90px, ПОКА ФЭО-каскад рендерился внутри той же ячейки и
// растягивал её принудительно своим min-width. После выноса ФЭО в отдельную
// full-width подстроку (feo-attrs-row) 90px стало мало ДЛЯ САМОГО v-select:
// «Товар»/«Услуга» + встроенная стрелка v-select обрезались в «Т...». Поднято
// до 128 — замерено Playwright: оба варианта помещаются без многоточия.
// «Страна происхождения» ужата до 110 (текст в 2 строки заголовка), чтобы на
// типичной ширине (~1280px) «Ед. изм.» не уезжала за край без скролла.
// unit: жалоба владельца — 90px было мало для v-combobox с выпадающей стрелкой,
// самое длинное старое значение UNIT_OPTIONS («компл.») обрезалось в «ш..».
// 29.10.2026: единица стала v-select с полными названиями ОКЕИ («Квадратный
// метр», «Тонна; метрическая тонна (1000 кг)») — заметно длиннее старых
// сокращений, ширина поднята до 170 (текст в выбранном значении переносится/
// обрезается многоточием самим v-select при наведении видно полностью через title).
const { onResizeStart, resizeStyle } = useResizableColumns('purchase-items-editor', {
  name: 320, type: 128, qty: 90, unit: 170, price: 130, sum: 130,
  country: 110, contractor: 280, actions: 80,
})

onMounted(async () => {
  await loadProducts()
  await loadContractors()

  // Phase 27.1.10: auto-fix orphan source_item_id'ы при mount
  // — обновляем UI state синхронно с resolved map'ом + emit чтобы при ближайшем save в БД persist'илось правильно
  let changed = 0
  const orphans: any[] = []
  for (const ci of localContractItems.value) {
    const ciId = (ci as any).id
    if (ciId == null) continue
    const resolved = resolvedContractLinks.value.get(ciId)
    const current = (ci as any).source_item_id
    if (resolved != null && resolved !== current) {
      (ci as any).source_item_id = resolved
      changed++
    }
    // Phase 27.1.11: логируем unresolved orphans для отладки на проде
    if (current != null && resolved == null) {
      orphans.push({
        contract_item_id: ciId,
        contract_item_name: (ci as any).name,
        contract_item_qty: (ci as any).quantity,
        contract_item_price: (ci as any).unit_price,
        broken_source_item_id: current,
        available_pi_count: localItems.value.length,
      })
    }
  }
  if (changed > 0) {
    emit('update:contractItems', [...localContractItems.value])
    console.info(`[PurchaseItemsEditor] auto-resolved ${changed} orphan source_item_id(s)`)
  }
  if (orphans.length > 0) {
    console.warn('[PurchaseItemsEditor] unresolved orphans:', orphans)
  }
})

// ── Totals — composables/items/useItemsTotals.ts ──────────────────────────────

// ── Группировка/фильтр позиций, каталог, product-picker/full-product диалоги —
// composables/items/useItemsCatalog.ts

// ── Items CRUD (add/remove/clear/confirm-match) — composables/items/useItemsTable.ts
// calcItemTotal — composables/items/useItemsTotals.ts

// ── Разбивка позиции по категориям ФЭО — composables/items/useItemsSplit.ts ──
const {
  splitDialog, splitParts, splitItem, splitDialogWidth,
  splitDistributed, splitRemaining, splitBalanced, splitPartsValid, splitCanSave,
  openSplitDialog, closeSplitDialog, addSplitPart, removeSplitPart,
  onSplitPartFeoChange, splitPartPlannedSelection, onSplitPartPlannedChange, splitPartAmount,
  onSplitPartCreatePlannedChange,
  saveSplit,
} = useItemsSplit({
  props, localItems, feoNodes,
  plannedItems: computed(() => props.plannedItems || []),
  display, emit, showSnack,
})

// ── «Перенести позиции в другую закупку заявки» (владелец, замечание 2, правка
// 2026-09-21) — composables/purchase/useMoveToSiblingPurchase.ts. Построчное меню
// действий (ItemsTableFlat/ItemsTableStages/ItemsCardsView) рендерит список из
// siblingPurchases, эмитит move-item-to-purchase(idx, targetId) — обработчик здесь
// резолвит idx → реальный item.id и зовёт moveItemToPurchase. reload-requested —
// ТОТ ЖЕ emit, что и после saveSplit() выше (родитель CreateOrderView.vue уже
// слушает его через loadPurchase, второй канал перезагрузки не заводим).
const {
  siblingPurchases, siblingPurchasesLoading,
  ensureSiblingPurchasesLoaded, moveItemToPurchase,
} = useMoveToSiblingPurchase({
  purchaseId: computed(() => props.purchaseId),
  wishId: computed(() => props.purchaseWishId),
  emitReload: () => emit('reload-requested'),
  showSnack,
})
function onMoveItemToPurchase(idx: number, targetPurchaseId: number) {
  const itemId = (localItems.value[idx] as any)?.id
  void moveItemToPurchase(itemId, targetPurchaseId)
}

// ── Selection — composables/items/useItemsTable.ts ────────────────────────────

// ── Разное ФЭО/план хелперы (per-item) — composables/items/useItemsFeo.ts ────
const {
  pickUnallocatedForItem, _injectUnallocatedNode, _propagateToSelected,
  onItemFeoChange, plannedSelectionFor, pendingByPlannedItem, pendingItemsByPlannedItem,
  plannedAggregateForCategory, categoryResidualFor, planForItem, planExcessFor,
  onItemPlannedChange, onItemTypeChange,
} = useItemsFeo({
  props, localItems, selectedItemIdxs, feoNodes, feoLeaves, canViewLeafBudget,
  emitUpdate, showSnack,
})

async function onItemEventChange(idx: number, eventId: number | null) {
  const normalized = eventId ?? null
  const sel = selectedItemIdxs.value
  const targets = sel.length > 1 && sel.includes(idx) ? sel : [idx]
  const itemIds: number[] = []
  for (const i of targets) {
    const it = localItems.value[i]
    if (!it) continue
    it.event_id = normalized
    if ((it as any).id) itemIds.push((it as any).id)
  }
  emitUpdate()
  if (props.purchaseId && itemIds.length && !props.readonly) {
    await Promise.all(
      itemIds.map(itemId =>
        apiFetch(`/purchases/${props.purchaseId}/items/${itemId}`, {
          method: 'PATCH',
          body: { event_id: normalized },
          suppressErrorDialog: true,
        }).catch(() => null),
      ),
    )
  }
}

async function onItemVehicleChange(idx: number, vehicleId: number | null) {
  const normalized = vehicleId ?? null
  const sel = selectedItemIdxs.value
  const targets = sel.length > 1 && sel.includes(idx) ? sel : [idx]
  const itemIds: number[] = []
  for (const i of targets) {
    const it = localItems.value[i]
    if (!it) continue
    it.vehicle_id = normalized
    if ((it as any).id) itemIds.push((it as any).id)
  }
  emitUpdate()
  if (props.purchaseId && itemIds.length && !props.readonly) {
    await Promise.all(
      itemIds.map(itemId =>
        apiFetch(`/purchases/${props.purchaseId}/items/${itemId}`, {
          method: 'PATCH',
          body: { vehicle_id: normalized },
          suppressErrorDialog: true,
        }).catch(() => null),
      ),
    )
  }
}

// ── ISSUE-3 PART B: bulk-assign FEO level to selected items + «Создать в плане
// закупок» (владелец 2026-08-06) — composables/items/useItemsBulkFeo.ts ──────
const {
  bulkFeoDialog, bulkFeoId, bulkPlannedSelection, unallocatedLoading,
  effectivePlannedItems, bulkPlannedPrefill,
  openBulkFeoDialog, closeBulkFeoDialog, applyBulkFeo, applyBulkUnallocated,
  itemsMissingPlan, itemsMissingPlanWord, itemsMissingPlanSummary,
  needPlanRows, needPlanCount, noCategoryCount, itemsMissingCategoryForPlan,
  createPlannedBulkDialog, createPlannedBulkLoading, createPlannedBulkProgress, createPlannedBulkFailures,
  openCreatePlannedBulkDialog, closeCreatePlannedBulkDialog,
  highlightMissingCategoryForPlan, runCreatePlannedBulk,
  effectiveFeoCategoryId,
  setRowItemType, setAllItemType, highlightMissingTypeRow,
} = useItemsBulkFeo({
  props, localItems, selectedItemIdxs, feoNodes,
  injectUnallocatedNode: _injectUnallocatedNode,
  emitUpdate, emit, showSnack,
  productById,
})

// Дефект 2/4 (владелец, 2026-09-16): «похожие плановые позиции под каждой строкой»
// (useItemsPlanSuggest.ts) + кнопка «Привязать к плану» (useFeoPlannedBulkMatch.ts) —
// composables/items/feoPlanned/useFeoPlannedBulkMatch.ts, общий для закупки и заявки
// (требование владельца C — один композабл, один диалог, см. FeoPlannedBulkMatchDialog
// выше в template).
const planSuggest = useItemsPlanSuggest({
  localItems,
  subsidyId: computed(() => props.subsidyId),
  plannedItems: effectivePlannedItems,
  effectiveCategoryId: effectiveFeoCategoryId,
  disabled: false,
})
const bulkMatch = useFeoPlannedBulkMatch({
  localItems,
  subsidyId: computed(() => props.subsidyId),
  plannedItems: effectivePlannedItems,
  emitUpdate, showSnack,
})

// import-no-clutter: bulk-add несвязанных позиций в каталог
// hasUncatalogedSelected/uncatalogedSelectedCount/bulkAddCatalogLoading/
// bulkAddToCatalog — composables/items/useItemsCatalog.ts


// SN-UX: formatNumber / parseNumber now imported from @/utils/numberFormat

// F-PIF2/FCAT-F1: expose helpers for parent (CreateOrderView hard validation)
defineExpose({
  hasMissingFeoLinks() {
    if (!props.feoPerItem) return false
    return localItems.value.some(it => !it.feo_category_id)
  },
  missingFeoRowsCount() {
    if (!props.feoPerItem) return 0
    return localItems.value.filter(it => !it.feo_category_id).length
  },
  // Владелец (2026-09-04): «стрелка должна вести к полю» — родителю (CreateOrderView)
  // нужен _uid первой проблемной строки, чтобы guideArrowTo('item:'+uid) навёлся на
  // КОНКРЕТНУЮ позицию (id="item-row-<uid>" уже проставлен в ItemsTableFlat/
  // ItemsCardsView/ItemsTableStages), а не на весь блок позиций.
  firstMissingFeoRowUid() {
    if (!props.feoPerItem) return null
    return localItems.value.find(it => !it.feo_category_id)?._uid ?? null
  },
  expandRows(indexes: number[]) {
    const next = { ...expanded.value }
    for (const idx of indexes) {
      next[idx] = true
    }
    expanded.value = next
  },
  expandAll() {
    const next: Record<number, boolean> = {}
    localItems.value.forEach((_, i) => { next[i] = true })
    expanded.value = next
  },
})
</script>

<style scoped>
/* Мобильный фикс (владелец, 2026-09-04, «прокручиваемых вбок таблиц быть не должно»):
   растягивает v-btn-toggle (НДС / группировка) на всю ширину контейнера и переносит
   текст кнопок на вторую строку вместо обрезки за правым краем экрана. Vuetify держит
   white-space:nowrap на внутреннем .v-btn__content с приоритетом выше inline-стиля
   родителя — нужен :deep() именно по этому классу. Применяется только через
   :class="{ 'mobile-toggle-wrap': mobile }", на десктоп не влияет. */
.mobile-toggle-wrap {
  width: 100%;
}
.mobile-toggle-wrap :deep(.v-btn) {
  flex: 1 1 0;
  height: auto !important;
  min-height: 32px;
  padding-top: 4px;
  padding-bottom: 4px;
}
.mobile-toggle-wrap :deep(.v-btn__content) {
  white-space: normal;
  text-align: center;
  line-height: 1.2;
}

/* Владелец 2026-08-18: карточки частей в диалоге разбивки позиции */
.split-part-block {
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 8px;
}

/* Phase 26-V: resizable column handles */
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

/* ── Import column-mapping table (imap) ─────────────────── */
.imap-grid {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  padding-bottom: 4px;
}
.imap-col {
  flex: 1;
  min-width: 130px;
  border: 1px dashed #ccc;
  border-radius: 6px;
  background: #fafafa;
  transition: border-color 0.15s, background 0.15s;
}
.imap-col--over {
  border-color: #1976D2;
  background: rgba(25, 118, 210, 0.04);
}
.imap-col--filled {
  border-style: solid;
  border-color: #43A047;
  background: #f6fff6;
}
.imap-col--required {
  border-color: #ef9a9a;
  background: #fff8f8;
}
.imap-col-hdr {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.3px;
  color: #555;
  padding: 5px 7px 3px;
  border-bottom: 1px solid #e8e8e8;
  white-space: normal;
  word-break: break-word;
}
.imap-col-body {
  padding: 5px;
  min-height: 58px;
}
.imap-col-empty {
  font-size: 10px;
  color: #ccc;
  text-align: center;
  margin-top: 10px;
  font-style: italic;
}
.imap-card {
  border-radius: 4px;
  background: #fff;
  border: 1px solid #e0e0e0;
  padding: 4px 6px;
  cursor: grab;
  user-select: none;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.imap-card:hover {
  border-color: #1976D2;
  box-shadow: 0 1px 5px rgba(25, 118, 210, 0.15);
}
.imap-card-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 2px;
}
.imap-card-name {
  font-size: 11px;
  font-weight: 600;
  white-space: normal;
  word-break: break-word;
  flex: 1;
}
.imap-card-x {
  font-size: 14px;
  line-height: 1;
  background: none;
  border: none;
  cursor: pointer;
  color: #aaa;
  padding: 0 2px;
  flex-shrink: 0;
}
.imap-card-x:hover { color: #e53935; }
.imap-card-x--grey { color: #bbb; }
.imap-card-samples {
  font-size: 10px;
  color: #999;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin-top: 2px;
  line-height: 1.3;
}
.imap-card--free {
  background: #fafafa;
}
.imap-unresolved {
  border: 1px dashed #ccc;
  border-radius: 6px;
  padding: 6px 10px;
  min-height: 44px;
  transition: border-color 0.15s, background 0.15s;
}
.imap-unresolved--over {
  border-color: #1976D2;
  background: rgba(25, 118, 210, 0.04);
}
.imap-unresolved-label {
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
  color: #aaa;
  letter-spacing: 0.3px;
}
/* ──────────────────────────────────────────────────────── */
.purchase-items-editor {
  width: 100%;
}

/* food-menu-editor.md: широкая панель питания — на всю ширину, вместо
   таблицы позиций (см. `v-if="isFoodForm"` выше). */
.food-items-panels {
  width: 100%;
}
.food-item-panel {
  border-color: rgba(var(--v-border-color), var(--v-border-opacity)) !important;
}
</style>

<style>
/* Дефект 2 (владелец, 2026-08-20): «Создать в плане закупок» заблокирована, пока хоть у
   одной непривязанной позиции нет конечной категории ФЭО — визуально приглушена, но не
   :disabled (клик всё равно должен сработать и подсветить проблемную строку, а не молча
   ничего не делать; тот же приём, что .wish-btn-blocked в WishesView.vue). Глобальный
   (не scoped) стиль — id строки, к которой ведёт подсветка, живёт в дочернем компоненте
   (ItemsTableFlat/ItemsCardsView/ItemsTableStages), а не в этом шаблоне. */
.plan-bulk-btn-blocked {
  opacity: 0.55;
  filter: grayscale(0.35);
}
@keyframes plan-bulk-row-pulse-kf {
  0%   { box-shadow: 0 0 0 0 rgba(211, 47, 47, 0.6); outline: 2px solid rgba(211, 47, 47, 0.8); }
  40%  { box-shadow: 0 0 0 8px rgba(211, 47, 47, 0); outline: 2px solid rgba(211, 47, 47, 0.4); }
  60%  { box-shadow: 0 0 0 0 rgba(211, 47, 47, 0); outline: 2px solid rgba(211, 47, 47, 0.8); }
  100% { box-shadow: 0 0 0 0 rgba(211, 47, 47, 0); outline: 2px solid transparent; }
}
.plan-bulk-row-pulse {
  animation: plan-bulk-row-pulse-kf 1s ease-out 3;
  border-radius: 4px;
}
</style>
