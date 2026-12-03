<template>
  <!-- ── Level 5 панель: Плановые vs Фактические ──
       Условие расширено (!node.hasChildren || hasOwnPlannedAmountFor(node)) — у
       направления панель раскрывается, только если есть чем её наполнить. -->
  <!-- Владелец 21.09.2026: панель открывается у ЛЮБОГО узла (в т.ч. у направления
       без собственных позиций — пустая, с кнопкой «Добавить плановую»), иначе
       первую позицию на направление добавить неоткуда. -->
  <tr v-if="ctx.expandedItemPanels.value.has(node.id)" :data-feo-panel-for="node.id">
    <td colspan="8" style="padding:0">
      <div style="padding:10px 0 12px 0">
        <div class="d-flex align-center mb-2" style="gap:8px">
          <v-btn v-if="ctx.displayPlannedRowsFor(node).length > 1" size="x-small" variant="text" color="teal"
            :prepend-icon="ctx.anyPlannedExpandedFor(node) ? 'mdi-arrow-collapse-vertical' : 'mdi-arrow-expand-vertical'"
            @click="ctx.toggleAllPlannedItemsForCategory(node)"
          >{{ ctx.anyPlannedExpandedFor(node) ? 'Свернуть всё' : 'Развернуть всё' }}</v-btn>
          <!-- Задача владельца, п.12 волны 3 (2026-09-13): массовый выбор плановых
               позиций + перенос выбранных в другую категорию ФЭО. Тулбар виден,
               только когда в ЭТОЙ категории что-то отмечено (feoLevel5.selectedIdsForNode
               проецирует общий Set выбора на строки узла). -->
          <template v-if="feoLevel5.someSelectedForNode(node)">
            <v-chip size="small" color="orange" variant="tonal">
              Выбрано: {{ feoLevel5.selectedIdsForNode(node).length }}
            </v-chip>
            <v-btn size="x-small" variant="tonal" color="orange-darken-1" prepend-icon="mdi-folder-move-outline"
              @click="feoLevel5.openBulkMoveDialog(node)">
              Перенести в категорию
            </v-btn>
            <v-tooltip location="top" :disabled="appendableForNode(node).items.length > 0">
              <template #activator="{ props: bulkAppendTip }">
                <span v-bind="bulkAppendTip" style="display:inline-flex">
                  <v-btn size="x-small" variant="flat" color="teal" prepend-icon="mdi-cart-arrow-down"
                    :disabled="appendableForNode(node).items.length === 0"
                    @click="openBulkAppendForNode(node)">
                    В закупку ({{ feoLevel5.selectedIdsForNode(node).length }})
                  </v-btn>
                </span>
              </template>
              <span>{{ APPEND_BLOCKED_TOOLTIP }}</span>
            </v-tooltip>
            <v-btn size="x-small" variant="text" color="grey-darken-1"
              @click="feoLevel5.clearSelectionForNode(node)">
              Снять выбор
            </v-btn>
          </template>
          <v-spacer />
          <v-btn size="x-small" variant="tonal" color="teal" prepend-icon="mdi-plus"
            @click="ctx.openAddPlannedItem(node.id)">
            Добавить плановую
          </v-btn>
        </div>

        <div v-if="ctx.loadingComparison.value.has(node.id)" class="d-flex align-center" style="gap:8px;padding:8px 0">
          <v-progress-circular indeterminate size="16" color="teal" />
          <span class="text-caption">Загрузка...</span>
        </div>

        <template v-else-if="ctx.comparisonData.value[node.id]">
        <!-- Легенда цветов стадий закупки (владелец, п.15, 13.10.2026) — один раз
             над таблицей позиций, а не у каждой строки. Весь жизненный цикл
             (PURCHASE_STATUS_ORDER) — тот же единственный словарь цветов/подписей
             статусов закупки, что рисует и полоску, и список закупок ниже
             (Правило №6, второй словарь не заводим). -->
        <div class="feo-stage-legend">
          <span class="feo-stage-legend__label">Стадии закупки:</span>
          <span v-for="st in stageLegend" :key="st.key" class="feo-stage-legend__item">
            <span class="feo-stage-legend__dot" :style="{ background: st.color }" />{{ st.label }}
          </span>
        </div>

        <table style="width:100%;table-layout:fixed;border-collapse:collapse;font-size:12px">
          <thead>
            <tr>
              <th :style="[nameColStyle, { paddingLeft: `${ctx.plannedItemIndentPx(node)}px` }]" style="padding-top:4px;padding-right:8px;padding-bottom:4px;text-align:left;color:#1e40af;font-weight:600;border-bottom:1px solid #BFDBFE" title="Плановая позиция. Закупки, привязанные к ней (как выставили в закупку / как в договоре — по стадии), — в раскрывающемся блоке под строкой плана.">
                <div class="d-flex align-center" style="gap:2px">
                  <v-checkbox-btn
                    v-if="feoLevel5.selectableRowsFor(node).length > 0"
                    density="compact" color="orange-darken-1"
                    :model-value="feoLevel5.allSelectedForNode(node)"
                    :indeterminate="!feoLevel5.allSelectedForNode(node) && feoLevel5.someSelectedForNode(node)"
                    title="Выбрать все плановые позиции категории"
                    style="flex:0 0 auto"
                    @click.stop
                    @update:model-value="feoLevel5.toggleSelectAllForNode(node)"
                  />
                  <span>Позиция плана</span>
                </div>
              </th>
              <th :style="feoResize.resizeStyle('budget')" style="padding:4px 8px;text-align:right;color:#1e40af;font-weight:600;border-bottom:1px solid #BFDBFE">Плановая цена за единицу</th>
              <th :style="feoResize.resizeStyle('qty')" style="padding:4px 8px;text-align:right;color:#1e40af;font-weight:600;border-bottom:1px solid #BFDBFE">Кол-во плана</th>
              <th :style="feoResize.resizeStyle('planned')" style="padding:4px 8px;text-align:right;color:#1e40af;font-weight:600;border-bottom:1px solid #BFDBFE">Сумма плана</th>
              <th style="width:86px;min-width:86px;padding:4px 8px;text-align:center;color:#1e40af;font-weight:600;border-bottom:1px solid #BFDBFE">Тип</th>
              <!-- Задача владельца, п.15 волны 4 (2026-09-13): «на каком этапе находится
                   данная закупка» — свободное место сразу после «Тип». Переиспользуем
                   колонку 'spent' — в этой конкретной (Ур.5) таблице она и так всегда
                   пустая (её обычный смысл «В плане-графике» — метрика КАТЕГОРИИ, см.
                   FeoTreeTable.vue, у отдельной плановой позиции её нет и не может быть),
                   новую колонку не заводим — не сдвигает ширины остальных (feoResize
                   общий на всё дерево ФЭО, см. докстринг ниже про singleton). -->
              <th :style="feoResize.resizeStyle('spent')" style="padding:4px 8px;text-align:center;color:#1e40af;font-weight:600;border-bottom:1px solid #BFDBFE" title="Стадии закупок, привязанных к этой плановой позиции. Свёрнуто — полоска долей (сколько закупок на какой стадии), развёрнуто (кнопка «План vs факт» ниже) — список закупок с их текущим статусом.">Стадия закупки</th>
              <th :style="feoResize.resizeStyle('residual')" style="border-bottom:1px solid #BFDBFE"></th>
              <th style="width:112px;min-width:112px;max-width:112px;padding:4px 2px;border-bottom:1px solid #BFDBFE"></th>
            </tr>
          </thead>
          <tbody>
            <!-- Жалоба владельца 14.10.2026: позицию, спрятанную переключателем
                 «скрыть закупленные полностью» (useFeoHideFullyPurchased), было
                 не найти — единственный сигнал был мелкой серой строкой В КОНЦЕ
                 списка. Перенесена НАВЕРХ, сделана заметной (жёлтая плашка),
                 и список = ровно скрытые строки (hiddenFullyPurchasedRows,
                 computed из isPlannedRowHidden — Правило №6, не считаем
                 заново через isRowFullyPurchased напрямую, см. докстринг ниже). -->
            <tr v-if="hiddenFullyPurchasedRows.length > 0">
              <td colspan="8" style="padding:0">
                <div class="d-flex align-center" style="gap:6px;flex-wrap:wrap;background:#FEF3C7;border-left:3px solid #F59E0B;padding:6px 10px;font-size:12px;color:#92400E">
                  <v-icon icon="mdi-eye-off-outline" size="15" color="#B45309" />
                  <span>
                    Скрыто закупленных полностью ({{ hiddenFullyPurchasedRows.length }}):
                    <template v-for="(p, idx) in hiddenFullyPurchasedPreview" :key="p.id">
                      <template v-if="idx > 0">, </template>{{ p.name }}<template v-if="p.source_row != null"> (стр. {{ p.source_row }})</template>
                    </template>
                    <template v-if="hiddenFullyPurchasedRows.length > hiddenFullyPurchasedPreview.length">, и ещё {{ hiddenFullyPurchasedRows.length - hiddenFullyPurchasedPreview.length }}</template>
                    — <a href="#" style="color:inherit;text-decoration:underline;font-weight:600" @click.prevent="hideFullyPurchased.hideFullyPurchased.value = false">показать</a>
                  </span>
                </div>
              </td>
            </tr>
            <template v-for="entry in plannedGroupEntriesFor(node)" :key="entry.key">
              <!-- Группировка «Позиции: По категориям/Категории + виды» (задача
                   владельца 27.10.2026, ctx.feoItemsGroupBy) — заголовок
                   категории/вида перед позициями этой группы. Категория/вид —
                   FeoPlannedItem.catalog_category/catalog_product_type (точное
                   совпадение имени с товаром каталога, см. useFeoPlannedItemGroups.ts
                   и backend/app/services/feo_plan_catalog_category.py). -->
              <tr v-if="entry.kind === 'header'" class="feo-planned-group-header">
                <td colspan="8" :class="entry.level === 1 ? 'group-hdr--category' : 'group-hdr--type'"
                  :style="{ paddingLeft: `${ctx.plannedItemIndentPx(node) + (entry.level - 1) * 16}px` }"
                  style="padding-top:4px;padding-right:8px;padding-bottom:4px;font-size:12px">
                  {{ entry.label }} <span class="group-hdr-meta">· {{ entry.count }} · {{ formatCurrency(entry.sum) }}</span>
                </td>
              </tr>
              <!-- index плановой позиции внутри ЭТОГО v-for (entry.index) — исходная
                   позиция в несгруппированном ctx.displayPlannedRowsFor(node) (как
                   группировка строила её, см. docstring useFeoPlannedItemGroups.ts) —
                   реордер (кнопки вверх/вниз ниже) работает с ней, а не с видимым
                   («сгруппированным») порядком. -->
              <template v-for="planned in (entry.kind === 'item' ? [entry.item] : [])" :key="planned.id">
              <!-- data-feo-planned-item-id — цель прокрутки+подсветки поиска по субсидии
                   (useFeoTreeSearch.ts::scrollAndHighlight), тот же приём, что и
                   data-feo-node-id у строки категории (FeoTreeRow.vue). -->
              <tr v-if="!isPlannedRowHidden(planned)"
                style="border-bottom:1px solid #E5E7EB" :data-feo-planned-item-id="planned.id"
                :class="[
                  { 'feo-stage-row': !!rowStageBackground(planned), 'feo-search-highlight-row': ctx.isFeoSearchHighlighted(`p-${planned.id}`) },
                  feoMarks.feoRowAttrs(plannedTarget(planned).entityType, plannedTarget(planned).entityId).class,
                ]"
                :style="feoMarks.mergeRowStyle(rowStageBackground(planned) || { borderBottom: '1px solid #E5E7EB' }, plannedTarget(planned).entityType, plannedTarget(planned).entityId)"
                :title="rowStageTooltip(planned) || undefined"
                @contextmenu.prevent="onPlannedRowContextMenu($event, planned)"
              >
                <td :style="feoMarks.mergeCellStyle([nameColStyle, { paddingLeft: `${ctx.plannedItemIndentPx(node)}px` }], plannedTarget(planned, 'name').entityType, plannedTarget(planned, 'name').entityId, plannedTarget(planned, 'name').fieldName)"
                  :class="feoMarks.feoCellAttrs(plannedTarget(planned, 'name').entityType, plannedTarget(planned, 'name').entityId, plannedTarget(planned, 'name').fieldName).class"
                  style="padding-top:4px;padding-right:8px;padding-bottom:4px;color:#0c4a6e"
                  @click="onPlannedCellClick($event, planned, 'name')"
                  @contextmenu.prevent="onPlannedItemNameContextMenu($event, planned)"
                >
                  <div class="d-flex align-center" style="gap:2px">
                    <!-- Задача владельца, п.12 волны 3: чекбокс массового выбора — только у
                         настоящих записей (ручная псевдо-строка isManual не может переноситься
                         пачкой, у неё нет отдельной FeoPlannedItem-записи в базе).
                         Владелец (29.09.2026): в режиме «Создать закупку на основе плана»
                         позиция, целиком занятая СОГЛАСОВАННОЙ закупкой (остаток
                         planned_item_consumption <= 0 при наличии привязанной закупки, см.
                         usePlanToRequest.ts::isPlannedItemFullyTaken — Правило №6, второй
                         расчёт остатка не заводим), — некликабельна. Вне режима подбора
                         (обычный массовый перенос категорий) поведение не меняется. Обёртка
                         span нужна для tooltip — Vuetify не шлёт события наведения с
                         disabled-элемента напрямую. -->
                    <v-tooltip
                      v-if="!planned.isManual"
                      location="top"
                      :disabled="!(planToRequest.active.value && planToRequest.isPlannedItemFullyTaken(planned.id))"
                    >
                      <template #activator="{ props: takenTooltipProps }">
                        <span v-bind="takenTooltipProps" style="display:inline-flex">
                          <v-checkbox-btn
                            density="compact" color="orange-darken-1"
                            :model-value="feoLevel5.isPlannedItemSelected(planned.id)"
                            :disabled="planToRequest.active.value && planToRequest.isPlannedItemFullyTaken(planned.id)"
                            style="flex:0 0 auto"
                            @click.stop
                            @update:model-value="feoLevel5.togglePlannedItemSelected(planned.id)"
                          />
                        </span>
                      </template>
                      <span>Позиция целиком в согласованной закупке — выбрать нельзя</span>
                    </v-tooltip>
                    <!-- Задача 2 (владелец, «Создать закупку на основе плана»): ручной план
                         категории (isManual, id = −node.id — уже уникален в общем Set выбора,
                         Правило №6) выбирается ТОЙ ЖЕ галочкой/функцией, что и настоящие записи
                         выше — второй механизм выбора не заводим, разница только в id. Видна
                         ТОЛЬКО в режиме «Создать закупку на основе плана» (usePlanToRequest.ts):
                         вне этого режима у ручного плана нет операции, для которой имел бы смысл
                         этот чекбокс (массовый перенос категорий его не поддерживает — см. условие
                         выше, selectableRowsFor тоже исключает isManual). При подтверждении выбора
                         usePlanToRequest.ts::materializeSelectedManualPlans заменяет −node.id на id
                         только что созданной настоящей FeoPlannedItem (задача 2).
                         Владелец (29.09.2026, находка коллеги-агента): план листовой категории
                         (без отдельной FeoPlannedItem) на проде часто уже целиком занят
                         согласованной закупкой напрямую по feo_category_id («Брендвол»,
                         «Наградная продукция») — без блокировки здесь материализация создала бы
                         НОВУЮ FeoPlannedItem с нулевой историей потребления и обошла бы занятость
                         (см. usePlanToRequest.ts::isCategoryPlanFullyTaken — тот же
                         residual_quantity/linked_purchases категории, что и для настоящих
                         записей выше, Правило №6). -->
                    <v-tooltip
                      v-else-if="planToRequest.active.value"
                      location="top"
                      :disabled="!planToRequest.isCategoryPlanFullyTaken(node.id)"
                    >
                      <template #activator="{ props: catTakenTooltipProps }">
                        <span v-bind="catTakenTooltipProps" style="display:inline-flex">
                          <v-checkbox-btn
                            density="compact" color="orange-darken-1"
                            :model-value="feoLevel5.isPlannedItemSelected(planned.id)"
                            :disabled="planToRequest.isCategoryPlanFullyTaken(node.id)"
                            style="flex:0 0 auto"
                            title="Выбрать ручной план категории — при подтверждении выбора он станет настоящей плановой позицией"
                            @click.stop
                            @update:model-value="feoLevel5.togglePlannedItemSelected(planned.id)"
                          />
                        </span>
                      </template>
                      <span>Позиция целиком в согласованной закупке — выбрать нельзя</span>
                    </v-tooltip>
                    <v-btn
                      :icon="ctx.expandedPlannedItems.value.has(planned.id) ? 'mdi-chevron-down' : 'mdi-chevron-right'"
                      variant="text" density="compact" size="x-small" color="teal"
                      title="Показать/скрыть закупки, привязанные к этой плановой позиции"
                      @click="ctx.togglePlannedItemFolder(planned.id)"
                    />
                    <!-- Подсветка строки-виновника превышения (владелец, 22.10.2026,
                         дословно: «должно подсвечивать красным последнее добавленное,
                         из-за чего произошёл переход через лимит плана или ФЭО» —
                         пример: чайник и термопот, добавленные в «Бытовую технику»).
                         plannedItemExcessHit читает ЦЕПОЧКУ culprits (не только
                         первую позицию) со ВСЕХ узлов-предков — см. docstring
                         excessCulpritIndex в useFeoTreeExcess.ts. -->
                    <span :style="excessCulpritHit(planned.id) ? 'color:#DC2626;font-weight:600' : ''">{{ planned.name }}</span>
                    <v-chip v-if="excessCulpritHit(planned.id)" size="x-small" color="red" variant="flat"
                      style="font-size:9px;height:16px" :title="excessCulpritHitTooltip(planned.id)"
                    ><v-icon icon="mdi-alert-decagram" size="10" class="mr-1" />перебор</v-chip>
                  </div>
                  <!-- Шильдики происхождения (владелец, Волна 5, 2026-09-14): «от
                       статусов остались только обрезанные слова» — в узкой (плотной,
                       resizable) колонке 'name' v-chip внутри d-flex БЕЗ переноса
                       сжимался наравне с остальными flex-элементами строки заголовка,
                       текст обрезался («пла», «по (», «внутр»). Вынесены в отдельную
                       строку с flex-wrap (feo-plan-origin-row, см. <style> ниже) —
                       чипы не участвуют в сжатии однострочного заголовка и переносятся
                       на следующую строку целиком, не обрезаясь. -->
                  <div class="feo-plan-origin-row">
                    <v-chip size="x-small" color="blue-grey" variant="tonal" style="font-size:9px;height:16px"
                      title="Это плановая позиция — она запланирована, а не выставлена в закупку и не приехала по факту"
                    >план</v-chip>
                    <v-chip v-if="node.hasChildren" size="x-small" color="grey" variant="tonal" style="font-size:9px;height:16px"
                      title="Позиция привязана к направлению, а не к конечной категории. Её можно перенести вниз, в подходящую категорию — суммы при этом не изменятся."
                    >на направлении целиком</v-chip>
                    <v-chip v-if="!planned.isManual && planned.is_feo_breakdown" size="x-small" color="green" variant="tonal" style="font-size:9px;height:16px"
                      title="По ФЭО — жёсткая построчная разбивка ФЭО, покупать будут именно это, отчётность строгая"
                    >по ФЭО</v-chip>
                    <v-chip v-if="!planned.isManual && planned.is_internal_plan" size="x-small" color="amber-darken-3" variant="tonal" style="font-size:9px;height:16px"
                      title="Внутренний план — в ФЭО была более широкая категория (или позиции не было вовсе), состав определили сами"
                    >внутренний план</v-chip>
                    <!-- Статус «нужности» (владелец, 04.10.2026) — пометка ТОЛЬКО у
                         nice_to_have, likely не отмечается никак (задание владельца:
                         «Позиции likely без пометки»). NEED_LEVEL_LABELS/
                         NEED_LEVEL_SHORT_LABELS — единственный источник подписи
                         (@/utils/planNeedLevel.ts, Правило №6). -->
                    <v-chip v-if="!planned.isManual && planned.need_level === 'nice_to_have'" size="x-small" color="deep-orange" variant="tonal" style="font-size:9px;height:16px"
                      :title="NEED_LEVEL_LABELS.nice_to_have"
                    >{{ NEED_LEVEL_SHORT_LABELS.nice_to_have }}</v-chip>
                    <!-- Значок дубля строки листа (задача владельца 22.10.2026) —
                         эта же строка файла (source_row) заведена ещё и в
                         другой(их) категории(ях) ФЭО. Поле undefined-safe
                         (бэкенд может пока не отдавать source_duplicates) —
                         см. докстринг типа в composables/subsidies/types.ts. -->
                    <v-chip v-if="planned.source_duplicates && planned.source_duplicates.length" size="x-small" color="red" variant="flat" style="font-size:9px;height:16px"
                      :title="`Эта строка листа заведена ещё и в: ${planned.source_duplicates.map(d => `«${d.category_name}»`).join(', ')}`"
                    ><v-icon icon="mdi-content-duplicate" size="10" class="mr-1" />дубль строки{{ planned.source_row != null ? ` ${planned.source_row}` : '' }}</v-chip>
                  </div>
                  <!-- Правка 12.10.2026 (план lazy-swimming-hollerith.md, п.4г): вместо
                       нумерации «2.»/«4.» (убрана выше) — мелкая подпись «строка N файла»,
                       когда позиция заведена загрузкой плана (source_row задан). Позиции,
                       созданные в GALA вручную, подписи не имеют (source_row=null). -->
                  <div v-if="!planned.isManual && planned.source_row != null" class="feo-plan-note text-medium-emphasis">
                    строка {{ planned.source_row }} файла
                  </div>
                  <div v-if="planned.isManual" class="feo-plan-note text-medium-emphasis">
                    <v-icon icon="mdi-pencil-ruler" size="11" class="mr-1" />ручной план ФЭО — подробного деления в ФЭО не было
                  </div>
                  <!-- Владелец (29.09.2026): в режиме «Создать закупку на основе плана»
                       видно, ГДЕ уже занята позиция — переиспользуем FeoPlannedTakenBy.vue
                       (Правило №6, тот же компонент, что и в подсказках товара плановой
                       позиции), short-вид одной строкой. Для ручного плана категории
                       (isManual) — та же занятость, но на уровне листа (category_id),
                       см. usePlanToRequest.ts::linkedPurchasesForCategory. -->
                  <div v-if="!planned.isManual && planToRequest.active.value" class="mt-1">
                    <FeoPlannedTakenBy
                      :linked-purchases="planToRequest.linkedPurchasesForPlannedItem(planned.id)"
                      :linked-wishes="planToRequest.linkedWishesForPlannedItem(planned.id)"
                      short
                    />
                  </div>
                  <div v-else-if="planned.isManual && planToRequest.active.value" class="mt-1">
                    <FeoPlannedTakenBy
                      :linked-purchases="planToRequest.linkedPurchasesForCategory(node.id)"
                      :linked-wishes="planToRequest.linkedWishesForCategory(node.id)"
                      short
                    />
                  </div>
                  <!-- «Закуплено полностью»/«куплено k из N» (владелец, 30.09.2026, п.1) —
                       ВСЕГДА видно, не только в режиме подбора «Создать закупку на основе
                       плана» (в отличие от FeoPlannedTakenBy выше). Чип — зелёный, рядом со
                       строкой «занято: РЕЕ-...» (если она тоже показана, в active-режиме);
                       частично закупленные — без штриховки строки, только мини-подпись,
                       второй такой индикатор в проекте не заводим (Правило №6). -->
                  <div v-if="isRowFullyPurchased(planned)" class="mt-1">
                    <v-chip size="x-small" color="success" variant="flat" prepend-icon="mdi-check-all" style="font-size:9px;height:16px">{{ fullyPurchasedChipLabel(planned) }}</v-chip>
                  </div>
                  <div v-else-if="rowProgress(planned) && rowProgress(planned)!.consumed > 0" class="text-medium-emphasis"
                    style="font-size:10px;line-height:1.3"
                    :title="`Куплено ${rowProgress(planned)!.consumed} из ${rowProgress(planned)!.total}${planned.unit ? ' ' + planned.unit : ''} — осталось докупить ${rowProgress(planned)!.total - rowProgress(planned)!.consumed}${planned.unit ? ' ' + planned.unit : ''}`"
                  >
                    куплено {{ rowProgress(planned)!.consumed }} из {{ rowProgress(planned)!.total }}{{ planned.unit ? ` ${planned.unit}` : '' }}
                  </div>
                  <!-- Квик-план 2026-10-02 («Деньги субсидии», PLAN.md п.5):
                       «экономия»/«переплата» — ТОЛЬКО у закрытой позиции
                       (closed=true, количество набрано — план гарантированно
                       расходован, см. useFeoTreeAmounts.ts/PLAN.md п.2),
                       «не законтрактовано» — у частично законтрактованной.
                       Оба поля готовые с бэкенда (Правило №6, не считаем сами). -->
                  <div v-if="planned.closed && planned.savings != null && Math.abs(planned.savings) > 0.005"
                    class="text-caption" :style="{ color: planned.savings < 0 ? '#DC2626' : '#16A34A', lineHeight: '1.3' }"
                    :title="planned.savings < 0 ? 'Позиция закрыта: факт по договору выше плана (согласованная переплата)' : 'Позиция закрыта: план минус факт по договору'"
                  >
                    {{ planned.savings < 0 ? 'переплата' : 'экономия' }} {{ formatCurrency(Math.abs(planned.savings)) }}
                  </div>
                  <div v-else-if="!planned.closed && planned.not_committed != null && planned.not_committed > 0.005"
                    class="text-caption text-medium-emphasis" style="line-height:1.3"
                    title="План минус законтрактовано (договор ещё не на всю сумму плана)"
                  >
                    не законтрактовано {{ formatCurrency(planned.not_committed) }}
                  </div>
                  <div v-if="planned.amount != null" class="text-medium-emphasis" style="font-size:10px;line-height:1.3;white-space:normal">
                    {{ ctx.planBreakdownText(node.id, planned) }}
                  </div>
                </td>
                <td :style="feoMarks.mergeCellStyle(feoResize.resizeStyle('budget'), plannedTarget(planned, 'unit_price').entityType, plannedTarget(planned, 'unit_price').entityId, plannedTarget(planned, 'unit_price').fieldName)"
                  :class="feoMarks.feoCellAttrs(plannedTarget(planned, 'unit_price').entityType, plannedTarget(planned, 'unit_price').entityId, plannedTarget(planned, 'unit_price').fieldName).class"
                  style="padding:4px 8px;text-align:right;color:#64748b"
                  @click="onPlannedCellClick($event, planned, 'unit_price')"
                  @contextmenu.prevent="onPlannedItemUnitPriceContextMenu($event, planned)"
                >
                  <!-- Задача владельца, п.15б/Волна 5 (2026-09-14): позиция с ОБЕИМИ
                       галочками (по ФЭО + внутренний план) показывала одну и ту же
                       цифру под двумя подписями — цифры теперь РАЗНЫЕ (feo_unit_price
                       у строки «по ФЭО», unit_price — «внутренний план», см.
                       feoUnitPriceFor ниже), подсвечено цветом каждого происхождения.
                       Непроставленная галочка — строка не рисуется вовсе. Для ручного
                       плана (isManual) деления «по ФЭО/внутренний план» не существует
                       — там прежнее поведение без подписи. -->
                  <template v-if="!planned.isManual && (planned.is_feo_breakdown || planned.is_internal_plan)">
                    <div v-if="planned.is_feo_breakdown" class="feo-origin-split feo-origin-split--feo">
                      <span v-if="feoUnitPriceFor(planned) != null">{{ formatCurrency(Number(feoUnitPriceFor(planned))) }}</span>
                      <span v-else class="text-medium-emphasis" style="font-size:10px;line-height:1.3">{{ UNIT_PRICE_NOT_FIXED_HINT }}</span>
                      <div class="feo-origin-split__label feo-origin-split__label--feo">по ФЭО</div>
                      <RevisionCellBadge v-if="revisionOverlay?.active.value" v-bind="revPairFeo('feo_unit_price', planned.id, feoUnitPriceFor(planned))" />
                    </div>
                    <div v-if="planned.is_internal_plan" class="feo-origin-split feo-origin-split--internal" :class="planned.is_feo_breakdown ? 'mt-1' : ''">
                      <span v-if="planned.unit_price != null">{{ formatCurrency(Number(planned.unit_price)) }}</span>
                      <span v-else class="text-medium-emphasis" style="font-size:10px;line-height:1.3">{{ UNIT_PRICE_NOT_FIXED_HINT }}</span>
                      <div class="feo-origin-split__label feo-origin-split__label--internal">внутренний план</div>
                      <RevisionCellBadge v-if="revisionOverlay?.active.value" v-bind="revPairItem('unit_price', planned.id, planned.unit_price != null ? Number(planned.unit_price) : null)" />
                    </div>
                  </template>
                  <template v-else>
                    <span v-if="planned.unit_price != null">{{ formatCurrency(Number(planned.unit_price)) }}</span>
                    <span v-else-if="planned.amount != null" class="text-medium-emphasis" style="font-size:10px;line-height:1.3">{{ UNIT_PRICE_NOT_FIXED_HINT }}</span>
                    <RevisionCellBadge v-if="revisionOverlay?.active.value" v-bind="revPairItem('unit_price', planned.id, planned.unit_price != null ? Number(planned.unit_price) : null)" />
                  </template>
                </td>
                <td :style="feoMarks.mergeCellStyle(feoResize.resizeStyle('qty'), plannedTarget(planned, 'quantity').entityType, plannedTarget(planned, 'quantity').entityId, plannedTarget(planned, 'quantity').fieldName)"
                  :class="feoMarks.feoCellAttrs(plannedTarget(planned, 'quantity').entityType, plannedTarget(planned, 'quantity').entityId, plannedTarget(planned, 'quantity').fieldName).class"
                  style="padding:4px 8px;text-align:right;color:#64748b"
                  @click="onPlannedCellClick($event, planned, 'quantity')"
                  @contextmenu.prevent="onPlannedItemQtyContextMenu($event, planned)"
                >
                  <!-- Тот же принцип разбивки, что и у «Плановой цены за единицу»
                       выше (задача владельца, Волна 5, 2026-09-14: «то же самое
                       нужно в Кол-во плана и Сумма плана») — единообразно во всех
                       трёх колонках, строка только для реально стоящей галочки. -->
                  <template v-if="!planned.isManual && (planned.is_feo_breakdown || planned.is_internal_plan)">
                    <div v-if="planned.is_feo_breakdown" class="feo-origin-split feo-origin-split--feo">
                      <span v-if="feoQuantityFor(planned) != null">{{ parseFloat(String(feoQuantityFor(planned))) }} {{ planned.unit || '' }}</span>
                      <div class="feo-origin-split__label feo-origin-split__label--feo">по ФЭО</div>
                      <RevisionCellBadge v-if="revisionOverlay?.active.value" v-bind="revPairFeo('feo_quantity', planned.id, feoQuantityFor(planned))" />
                    </div>
                    <div v-if="planned.is_internal_plan" class="feo-origin-split feo-origin-split--internal" :class="planned.is_feo_breakdown ? 'mt-1' : ''">
                      <span v-if="planned.quantity">{{ parseFloat(String(planned.quantity)) }} {{ planned.unit || '' }}</span>
                      <div class="feo-origin-split__label feo-origin-split__label--internal">внутренний план</div>
                      <RevisionCellBadge v-if="revisionOverlay?.active.value" v-bind="revPairItem('quantity', planned.id, planned.quantity != null ? Number(planned.quantity) : null)" />
                    </div>
                  </template>
                  <template v-else>
                    <span v-if="planned.quantity">{{ parseFloat(String(planned.quantity)) }} {{ planned.unit || '' }}</span>
                    <RevisionCellBadge v-if="revisionOverlay?.active.value" v-bind="revPairItem('quantity', planned.id, planned.quantity != null ? Number(planned.quantity) : null)" />
                  </template>
                </td>
                <td :style="feoMarks.mergeCellStyle(feoResize.resizeStyle('planned'), plannedTarget(planned, 'amount').entityType, plannedTarget(planned, 'amount').entityId, plannedTarget(planned, 'amount').fieldName)"
                  :class="feoMarks.feoCellAttrs(plannedTarget(planned, 'amount').entityType, plannedTarget(planned, 'amount').entityId, plannedTarget(planned, 'amount').fieldName).class"
                  style="padding:4px 8px;text-align:right;color:#64748b"
                  @click="onPlannedCellClick($event, planned, 'amount')"
                  @contextmenu.prevent="onPlannedItemAmountContextMenu($event, planned)"
                >
                  <template v-if="!planned.isManual && (planned.is_feo_breakdown || planned.is_internal_plan)">
                    <div v-if="planned.is_feo_breakdown" class="feo-origin-split feo-origin-split--feo">
                      <span v-if="feoAmountFor(planned) != null">{{ formatCurrency(Number(feoAmountFor(planned))) }}</span>
                      <div class="feo-origin-split__label feo-origin-split__label--feo">по ФЭО</div>
                      <RevisionCellBadge v-if="revisionOverlay?.active.value" v-bind="revPairFeo('feo_amount', planned.id, feoAmountFor(planned))" />
                    </div>
                    <div v-if="planned.is_internal_plan" class="feo-origin-split feo-origin-split--internal" :class="planned.is_feo_breakdown ? 'mt-1' : ''">
                      <span v-if="planned.amount">{{ formatCurrency(planned.amount) }}</span>
                      <div class="feo-origin-split__label feo-origin-split__label--internal">внутренний план</div>
                      <RevisionCellBadge v-if="revisionOverlay?.active.value" v-bind="revPairItem('amount', planned.id, planned.amount != null ? Number(planned.amount) : null)" />
                    </div>
                  </template>
                  <template v-else>
                    <span v-if="planned.amount">{{ formatCurrency(planned.amount) }}</span>
                    <RevisionCellBadge v-if="revisionOverlay?.active.value" v-bind="revPairItem('amount', planned.id, planned.amount != null ? Number(planned.amount) : null)" />
                  </template>
                </td>
                <td :style="feoMarks.mergeCellStyle({ width: '86px', minWidth: '86px', padding: '2px 4px', textAlign: 'center', color: '#64748b' }, plannedTarget(planned, 'item_type').entityType, plannedTarget(planned, 'item_type').entityId, plannedTarget(planned, 'item_type').fieldName)"
                  :class="feoMarks.feoCellAttrs(plannedTarget(planned, 'item_type').entityType, plannedTarget(planned, 'item_type').entityId, plannedTarget(planned, 'item_type').fieldName).class"
                  style="width:86px;min-width:86px;padding:2px 4px;text-align:center;color:#64748b"
                  @click="onPlannedCellClick($event, planned, 'item_type')"
                  @contextmenu.prevent="onPlannedItemTypeContextMenu($event, planned)"
                >
                  <!-- Инлайн-правка (владелец, 21.09, раздел W2) — только у реальных
                       позиций (!isManual, есть id для PUT); ручная псевдо-строка
                       категории продолжает показываться текстом, как и раньше.
                       item_type_inherited (тип унаследован от позиций закупок,
                       собственный item_type у позиции пуст) — показываем как
                       read-only текст с той же подсказкой: смена типа здесь правит
                       СВОЙ item_type позиции, а не закупки, из которых унаследован
                       показанный текст, поэтому сразу давать редактировать нечего. -->
                  <template v-if="!planned.isManual && !planned.item_type_inherited">
                    <v-select
                      :ref="(el: any) => { if (el) itemTypeSelectRefs.set(planned.id, el); else itemTypeSelectRefs.delete(planned.id) }"
                      :model-value="planned.item_type_effective || null"
                      :items="ITEM_TYPE_OPTIONS"
                      :loading="itemTypeInline.savingItemTypeId.value === planned.id"
                      :disabled="itemTypeInline.savingItemTypeId.value === planned.id"
                      clearable hide-details density="compact" variant="plain"
                      style="font-size:11px"
                      @update:model-value="(v: string | null) => itemTypeInline.saveInlineItemType(planned, v)"
                      @click.stop
                    />
                  </template>
                  <template v-else>
                    <span
                      v-if="planned.item_type_inherited"
                      class="text-medium-emphasis"
                      title="Тип взят из позиций закупок — у самой плановой позиции он не задан"
                    >{{ planned.item_type_effective }}</span>
                    <span v-else>{{ planned.item_type_effective || '—' }}</span>
                  </template>
                  <!-- Раздел C0 (план ancient-prancing-music.md, 2026-09-21): позиция
                       без типа не участвует в контролях превышения по типу
                       (useFeoTreeExcess.ts::typeExcessFor/backend kind_of) — явная
                       подсказка вместо молчаливого выпадения из подсчёта. Клик
                       открывает выбор (владелец, 21.09) — фокусирует v-select выше. -->
                  <v-icon v-if="!planned.item_type_effective" icon="mdi-alert-circle-outline" size="12" color="amber-darken-3"
                    class="ml-1" style="cursor:pointer" title="укажите тип — иначе не участвует в контроле по типам"
                    @click.stop="focusItemTypeSelect(planned.id)"
                  />
                  <!-- Комментарии к плановой позиции (владелец, Волна 4, п.16, правка
                       2026-09-14) — «отображается после поля Тип»: сразу под значением
                       типа, в этой же ячейке (новую колонку не заводим — таблица
                       плотная, см. докстринг задачи). Жалоба владельца: «переключатель
                       просто показывает или выключает иконку... она должна быть видна
                       постоянно» — иконка теперь видна ВСЕГДА для настоящих записей
                       (!isManual — у ручной псевдо-строки нет id FeoPlannedItem);
                       общий переключатель субсидии (FeoTreeRow.vue) больше не прячет
                       иконку, а массово разворачивает/сворачивает ветки — см. watch на
                       feoComments.expandAllSignal ниже. -->
                  <div v-if="!planned.isManual" class="mt-1">
                    <!-- Счётчик комментариев (владелец, 2026-09-15) — виден ДО
                         раскрытия, тот же принцип, что и у категории в
                         FeoTreeRow.vue (см. её докстринг): по нему сразу видно,
                         есть ли комментарии и сколько, не открывая ветку. Клик
                         по иконке по-прежнему просто переключает раскрытие —
                         работает и при count = 0 (иначе некуда писать первый
                         комментарий). НЕ v-badge — см. докстринг классов
                         .feo-comment-icon-wrap/.feo-comment-count-badge в
                         styles/subsidies.css (живой QA нашёл: v-badge
                         перекрывает x-small-иконку и перехватывает клик мимо
                         кнопки). Классы общие с FeoTreeRow.vue — второй способ
                         рисовать тот же бейдж не заводим. -->
                    <span class="feo-comment-icon-wrap">
                      <v-btn
                        :icon="commentCountFor(planned.id) > 0 ? 'mdi-comment-text' : 'mdi-comment-text-outline'"
                        variant="text" density="compact" size="x-small"
                        :color="commentsExpandedIds.has(planned.id) ? 'teal' : 'grey-darken-1'"
                        title="Комментарии к этой плановой позиции"
                        @click.stop="toggleCommentsForItem(planned.id)"
                      />
                      <span v-if="commentCountFor(planned.id) > 0" class="feo-comment-count-badge">{{ commentCountFor(planned.id) }}</span>
                    </span>
                  </div>
                </td>
                <td :style="feoMarks.mergeCellStyle(feoResize.resizeStyle('spent'), plannedTarget(planned, 'spent').entityType, plannedTarget(planned, 'spent').entityId, plannedTarget(planned, 'spent').fieldName)"
                  :class="feoMarks.feoCellAttrs(plannedTarget(planned, 'spent').entityType, plannedTarget(planned, 'spent').entityId, plannedTarget(planned, 'spent').fieldName).class"
                  style="padding:4px 8px;vertical-align:top"
                  @click="onPlannedCellClick($event, planned, 'spent')"
                  @contextmenu.prevent="onPlannedItemStageContextMenu($event, planned)"
                >
                  <!-- Свёрнуто (нет ни одной раскрытой строки закупок под позицией) — полоска
                       долей по стадиям; развёрнуто — список закупок с текущим статусом каждой
                       (владелец, п.15 волны 4). Нет закупок вовсе — колонка честно молчит
                       (внешний v-if), не рисует пустую полоску. -->
                  <template v-if="feoLevel5.purchasesForPlanned(node.id, planned.id).length">
                    <template v-if="!ctx.expandedPlannedItems.value.has(planned.id)">
                      <div class="feo-stage-bar" :title="feoLevel5.stageBreakdownTitle(node.id, planned.id)">
                        <span
                          v-for="seg in feoLevel5.stageBreakdownFor(node.id, planned.id)"
                          :key="seg.key"
                          class="feo-stage-bar__seg"
                          :style="{ width: seg.pct + '%', background: seg.color }"
                        />
                      </div>
                      <!-- Подпись под полоской (владелец, п.15, 13.10.2026) — точка
                           цвета стадии + сумма закупок на ней (компактно, не
                           переписывает сумму — те же seg.amount, посчитанные
                           buildStageBreakdown из тех же факт-сумм, что и «План vs
                           факт», Правило №6), итог = сумма отрезков. -->
                      <div class="feo-stage-bar__sums">
                        <span v-for="seg in feoLevel5.stageBreakdownFor(node.id, planned.id)" :key="'sum-' + seg.key"
                          class="feo-stage-bar__sum-chip" :title="`${seg.label}: ${seg.count}`"
                        >
                          <span class="feo-stage-bar__sum-dot" :style="{ background: seg.color }" />{{ formatCurrency(seg.amount) }}
                        </span>
                      </div>
                      <div class="feo-stage-bar__caption">
                        Закупок: {{ feoLevel5.purchasesForPlanned(node.id, planned.id).length }}
                        · Итого: {{ formatCurrency(feoLevel5.stageBreakdownTotal(node.id, planned.id)) }}
                      </div>
                    </template>
                    <template v-else>
                      <div
                        v-for="p in feoLevel5.purchasesForPlanned(node.id, planned.id)"
                        :key="`stage-${p.purchase_id}`"
                        class="feo-stage-list-row"
                      >
                        <a
                          href="javascript:void(0)"
                          class="feo-purchase-link"
                          :title="`Перейти в закупку ${p.registry_number || ('#' + p.purchase_id)}`"
                          @click.stop="ctx.router.push(`/orders/${p.purchase_id}`)"
                        >{{ p.registry_number || (p.purchase_number != null ? `№ ${p.purchase_number}` : `#${p.purchase_id}`) }}</a>
                        <span class="feo-stage-list-row__status" :style="{ color: purchaseStatusColor(p.purchase_status) }">{{ purchaseStatusLabel(p.purchase_status) }}</span>
                        <span v-if="p.purchase_substatus" class="feo-stage-list-row__substatus text-caption text-teal-darken-2 font-weight-medium ms-1">({{ purchaseSubstatusLabel(p.purchase_substatus) || p.purchase_substatus }})</span>
                      </div>
                    </template>
                  </template>
                </td>
                <td :style="feoMarks.mergeCellStyle(feoResize.resizeStyle('residual'), plannedTarget(planned, 'residual').entityType, plannedTarget(planned, 'residual').entityId, plannedTarget(planned, 'residual').fieldName)"
                  :class="feoMarks.feoCellAttrs(plannedTarget(planned, 'residual').entityType, plannedTarget(planned, 'residual').entityId, plannedTarget(planned, 'residual').fieldName).class"
                  @click="onPlannedCellClick($event, planned, 'residual')"
                  @contextmenu.prevent="onPlannedItemResidualContextMenu($event, planned)"
                ></td>
                <td style="width:112px;min-width:112px;max-width:112px;padding:2px;text-align:center"
                  @contextmenu.prevent="onPlannedRowContextMenu($event, planned)"
                >
                  <div class="d-flex align-center flex-wrap justify-center" style="gap:0">
                    <template v-if="!planned.isManual">
                      <v-btn icon="mdi-chevron-up" variant="text" size="x-small" color="grey-darken-1"
                        :disabled="entry.kind === 'item' && entry.index === 0"
                        :loading="ctx.reorderingPlannedItemId.value === planned.id"
                        title="Переместить выше"
                        @click.stop="entry.kind === 'item' && ctx.reorderPlannedItem(node, entry.index, 'up')"
                      />
                      <v-btn icon="mdi-chevron-down" variant="text" size="x-small" color="grey-darken-1"
                        :disabled="entry.kind === 'item' && entry.index === ctx.displayPlannedRowsFor(node).length - 1"
                        :loading="ctx.reorderingPlannedItemId.value === planned.id"
                        title="Переместить ниже"
                        @click.stop="entry.kind === 'item' && ctx.reorderPlannedItem(node, entry.index, 'down')"
                      />
                    </template>
                  </div>
                  <v-btn
                    size="x-small" variant="text" color="teal" class="text-none"
                    :prepend-icon="ctx.expandedPlannedItems.value.has(planned.id) ? 'mdi-chevron-down' : 'mdi-chevron-right'"
                    title="Показать/скрыть закупки, привязанные к этой плановой позиции"
                    @click="ctx.togglePlannedItemFolder(planned.id)"
                  >План vs факт</v-btn>
                  <template v-if="!planned.isManual">
                    <v-menu v-if="node.hasChildren" location="bottom end">
                      <template #activator="{ props: moveMenuProps }">
                        <v-btn v-bind="moveMenuProps" icon="mdi-arrow-down-bold-box-outline"
                          size="x-small" variant="text" color="orange-darken-1"
                          :loading="ctx.movingPlannedItemId.value === planned.id"
                          title="Перенести позицию вниз, в подходящую конечную категорию — суммы не изменятся"
                        />
                      </template>
                      <v-list density="compact" max-height="320" style="overflow-y:auto">
                        <v-list-subheader>Перенести в категорию</v-list-subheader>
                        <v-list-item v-for="d in ctx.descendantCategoriesFor(node)" :key="d.id"
                          :title="d.name"
                          :style="{ paddingLeft: `${8 + (d.depth - node.depth - 1) * 16}px` }"
                          @click="ctx.movePlannedItemToCategory(planned, d.id)"
                        />
                      </v-list>
                    </v-menu>
                    <v-btn
                      v-if="canAppendToPurchase(planned)"
                      icon="mdi-cart-arrow-down" size="x-small" variant="text" color="teal"
                      :title="feoLevel5.selectedPlannedItemIds.value.size > 1 && feoLevel5.isPlannedItemSelected(planned.id) ? `Добавить выбранные (${feoLevel5.selectedPlannedItemIds.value.size} поз.) в закупку` : 'Добавить в закупку'"
                      @click.stop="openAppendToPurchaseFor(planned)"
                    />
                    <v-tooltip v-else-if="isBlockedFromAppendByPlanFields(planned)" location="top">
                      <template #activator="{ props: blockedAppendTip }">
                        <span v-bind="blockedAppendTip" style="display:inline-flex">
                          <v-btn
                            icon="mdi-cart-arrow-down" size="x-small" variant="text" color="grey"
                            disabled
                          />
                        </span>
                      </template>
                      <span>{{ APPEND_BLOCKED_TOOLTIP }}</span>
                    </v-tooltip>
                    <v-btn icon="mdi-pencil" size="x-small" variant="text" color="blue"
                      title="Редактировать плановую позицию"
                      @click="ctx.openEditPlannedItem(planned)"
                    />
                    <v-btn icon="mdi-delete-outline" size="x-small" variant="text" color="error"
                      title="Удалить плановую позицию"
                      :loading="ctx.deletingPlannedItemId.value === planned.id"
                      @click="ctx.deletePlannedItem(planned)"
                    />
                  </template>
                  <template v-else>
                    <v-btn
                      v-if="canAppendToPurchase(planned)"
                      icon="mdi-cart-arrow-down" size="x-small" variant="text" color="teal"
                      :title="feoLevel5.selectedPlannedItemIds.value.size > 1 && feoLevel5.isPlannedItemSelected(planned.id) ? `Добавить выбранные (${feoLevel5.selectedPlannedItemIds.value.size} поз.) в закупку` : 'Добавить в закупку'"
                      @click.stop="openAppendToPurchaseFor(planned)"
                    />
                    <v-tooltip v-else-if="isBlockedFromAppendByPlanFields(planned)" location="top">
                      <template #activator="{ props: blockedAppendTip }">
                        <span v-bind="blockedAppendTip" style="display:inline-flex">
                          <v-btn
                            icon="mdi-cart-arrow-down" size="x-small" variant="text" color="grey"
                            disabled
                          />
                        </span>
                      </template>
                      <span>{{ APPEND_BLOCKED_TOOLTIP }}</span>
                    </v-tooltip>
                    <v-btn icon="mdi-pencil" size="x-small" variant="text" color="blue"
                      title="Редактировать план категории — количество, цена за единицу, единица измерения"
                      @click="ctx.openEditCategoryPlan(node)"
                    />
                    <v-btn icon="mdi-playlist-plus" size="x-small" variant="text" color="teal"
                      title="Завести плановую позицию — именованный товар/услуга вместо строки категории; количество и цена берутся из плана листа, факты привяжутся к ней автоматически"
                      @click="ctx.openConvertManualPlanToItem(node)"
                    />
                  </template>
                </td>
              </tr>
              <!-- Правка 13.10.2026 (чек-лист, владелец): вложенные под-строки
                   частей объединённой позиции УБРАНЫ из основной таблицы
                   «Позиция плана» — у объединённой позиции здесь ровно одна
                   строка, как у обычной. Разбивка по частям теперь только в
                   развороте «План vs факт» ниже (ctx.expandedPlannedItems,
                   feoLevel5.planVsFactRowsWithParts) — см. комментарий там. -->
              <!-- Ветка комментариев плановой позиции (владелец, Волна 4, п.16) —
                   раскрывающийся блок под строкой, не колонка (см. докстринг задачи
                   про плотную таблицу). Тот же переиспользуемый FeoCommentThread.vue,
                   что и у категории в FeoTreeRow.vue (Правило №6 — второй копии нет). -->
              <tr v-if="!planned.isManual && commentsExpandedIds.has(planned.id) && !isPlannedRowHidden(planned)">
                <td colspan="8" style="padding:0">
                  <div style="margin:6px 8px 10px 32px;padding:8px;background:#F8FAFC;border:1px solid #E2E8F0;border-radius:6px">
                    <FeoCommentThread :feo-planned-item-id="planned.id" :subsidy-id="subsidyId" />
                  </div>
                </td>
              </tr>
              <tr v-if="ctx.expandedPlannedItems.value.has(planned.id) && !isPlannedRowHidden(planned)">
                <td colspan="8" style="padding:0">
                  <div style="margin:10px 8px 12px 32px;padding:8px;background:#F8FAFC;border:1px solid #E2E8F0;border-radius:6px">
                  <table style="width:100%;table-layout:fixed;border-collapse:collapse;font-size:12px">
                    <thead>
                      <tr>
                        <th style="padding:4px 8px;text-align:left;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4" :title="ctx.factStageHeaderFor(node.id, planned.id) === 'Позиция закупки' ? 'Закупки этой плановой позиции сейчас на разных стадиях — стадия каждой подписана на её строке' : ''">
                          {{ ctx.factStageHeaderFor(node.id, planned.id) }}
                        </th>
                        <th style="padding:4px 8px;text-align:right;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4;width:90px">Цена</th>
                        <th style="padding:4px 8px;text-align:right;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4;width:90px">Кол-во</th>
                        <th style="padding:4px 8px;text-align:right;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4;width:110px">Сумма</th>
                        <!-- Задача владельца, п.15б: заголовок «ФАКТ (из закупок)» стоял
                             прямо перед денежной колонкой «Сумма (факт)» и читался как
                             задвоенная сумма. Это заголовок ГРУППЫ колонок факта (имя
                             позиции/ссылка на закупку), а не число — переименован так,
                             чтобы не выглядеть суммой; данные строки не менялись. -->
                        <th style="padding:4px 8px;text-align:left;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4" title="Реальные закупки, привязанные к этой плановой позиции — что действительно куплено или заказано">Фактическая позиция</th>
                        <th style="padding:4px 8px;text-align:right;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4;width:90px">Цена (факт)</th>
                        <th style="padding:4px 8px;text-align:right;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4;width:90px">Кол-во (факт)</th>
                        <th style="padding:4px 8px;text-align:right;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4;width:110px">Сумма (факт)</th>
                        <th style="padding:4px 8px;text-align:right;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4;width:100px">Разница</th>
                        <th style="padding:4px 8px;text-align:left;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4;width:120px">Контрагент</th>
                        <th style="padding:4px 8px;text-align:center;color:#0f766e;font-weight:600;border-bottom:1px solid #99F6E4;width:80px">Статус</th>
                        <th style="padding:4px 2px;width:80px;border-bottom:1px solid #99F6E4"></th>
                      </tr>
                    </thead>
                    <tbody>
                      <!-- Правка 13.10.2026 (владелец, чек-лист): позиция с parts —
                           по строке на КАЖДУЮ часть, в порядке частей
                           (feoLevel5.planVsFactRowsWithParts, ПРАВИЛО №6 — те же
                           данные comparisonData/part.purchases, что уже загружены,
                           второй запрос не заводим). Часть с закупкой — обычная
                           строка «Как в договоре» (не изменилась); часть без
                           закупки — «Как запланировано» своими qty/price/amount
                           (ветка kind==='planned_only' ниже). Позиция без parts —
                           функция возвращает тот же список, что и раньше
                           (factForPlanned), поведение не меняется. -->
                      <tr v-if="!feoLevel5.planVsFactRowsWithParts(node.id, planned.id).length">
                        <td colspan="12" style="padding:8px 8px;color:#94a3b8;font-style:italic">Закупок по этой плановой позиции пока нет</td>
                      </tr>
                      <template v-for="row in feoLevel5.planVsFactRowsWithParts(node.id, planned.id)" :key="row.kind === 'actual' ? `pa-${row.actual.purchase_item_id}` : `pp-${planned.id}-${row.part.key}`">
                      <tr v-if="row.kind === 'planned_only'" style="border-bottom:1px solid #E2E8F0" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">
                        <td style="padding:4px 8px;color:#0c4a6e" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">
                          {{ planned.name }}
                          <v-chip size="x-small" color="grey" variant="tonal" class="ml-1" style="font-size:9px;height:16px"
                            title="Часть плановой позиции — своей закупки пока нет"
                          >как запланировано</v-chip>
                          <div v-if="row.part.row != null" class="feo-plan-note text-medium-emphasis">строка {{ row.part.row }} файла</div>
                        </td>
                        <td style="padding:4px 8px;text-align:right;color:#64748b" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">{{ row.part.unit_price != null ? formatCurrency(Number(row.part.unit_price)) : '—' }}</td>
                        <td style="padding:4px 8px;text-align:right;color:#64748b" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">{{ row.part.qty != null ? `${parseFloat(String(row.part.qty))} ${row.part.unit || ''}` : '—' }}</td>
                        <td style="padding:4px 8px;text-align:right;color:#64748b" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">{{ row.part.amount != null ? formatCurrency(row.part.amount) : '—' }}</td>
                        <td style="padding:4px 8px;color:#94a3b8;font-style:italic" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">—</td>
                        <td style="padding:4px 8px;text-align:right;color:#94a3b8" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">—</td>
                        <td style="padding:4px 8px;text-align:right;color:#94a3b8" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">—</td>
                        <td style="padding:4px 8px;text-align:right;color:#94a3b8" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">—</td>
                        <td style="padding:4px 8px" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)"></td>
                        <td style="padding:4px 8px;color:#94a3b8;font-size:11px" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">—</td>
                        <td style="padding:4px 8px;text-align:center;color:#94a3b8;font-size:10px" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">запланировано</td>
                        <td style="padding:2px" @contextmenu.prevent="onPlannedRowContextMenu($event, planned)">
                          <!-- Правка части позиции (владелец, 13.10.2026) — только
                               у частей БЕЗ закупки (эта ветка kind==='planned_only'
                               и есть «без закупки»); часть с закупкой не рисует
                               карандаш вовсе — редактирование только тут, backend
                               (update_planned_item_part) отдельно это тоже
                               проверяет и не доверяет одному фронту. -->
                          <v-btn icon="mdi-pencil" variant="text" density="compact" size="x-small" color="blue"
                            title="Редактировать часть позиции"
                            @click.stop="partEditDialog.openEditPlannedItemPart(planned.id, node.id, planned.name, row.part)"
                          />
                        </td>
                      </tr>
                      <template v-else>
                      <!-- Локальный алиас `actual` = row.actual (v-for по
                           одноэлементному массиву) — весь markup ниже не
                           менялся, читает `actual`, как и до разбивки на
                           части (чек-лист 13.10.2026). -->
                      <template v-for="actual in [row.actual]" :key="`pa-${actual.purchase_item_id}`">
                        <tr
                          :class="[ctx.kpiItemRowClass(actual), feoMarks.feoRowAttrs('purchase', actual.purchase_id).class]"
                          :data-item-id="actual.purchase_item_id" data-item-group="planned"
                          style="border-bottom:1px solid #E2E8F0"
                          :style="feoMarks.mergeRowStyle({ borderBottom: '1px solid #E2E8F0' }, 'purchase', actual.purchase_id)"
                          @contextmenu.prevent="onActualRowContextMenu($event, actual)"
                        >
                          <td style="padding:4px 8px;color:#0c4a6e"
                            :style="feoMarks.mergeCellStyle({}, 'purchase', actual.purchase_id, 'name')"
                            :class="feoMarks.feoCellAttrs('purchase', actual.purchase_id, 'name').class"
                            @click="onActualCellClick($event, actual, 'name')"
                            @contextmenu.prevent="onActualCellContextMenu($event, actual, 'name', leftGroupInfo(actual).name, 'Позиция')"
                          >
                            {{ leftGroupInfo(actual).name }}
                            <v-chip size="x-small" :color="ctx.stageChipColorFor(actual.purchase_status)" variant="tonal" class="ml-1" style="font-size:9px;height:16px"
                              :title="ctx.stageChipTitleFor(actual.purchase_status)"
                            >{{ ctx.stageChipLabelFor(actual.purchase_status) }}</v-chip>
                          </td>
                          <td style="padding:4px 8px;text-align:right;color:#64748b"
                            :style="feoMarks.mergeCellStyle({}, 'purchase', actual.purchase_id, 'unit_price')"
                            :class="feoMarks.feoCellAttrs('purchase', actual.purchase_id, 'unit_price').class"
                            @click="onActualCellClick($event, actual, 'unit_price')"
                            @contextmenu.prevent="onActualCellContextMenu($event, actual, 'unit_price', leftGroupInfo(actual).unitPrice, 'Цена')"
                          >{{ leftGroupInfo(actual).unitPrice != null ? formatCurrency(leftGroupInfo(actual).unitPrice!) : '—' }}</td>
                          <td style="padding:4px 8px;text-align:right;color:#64748b"
                            :style="feoMarks.mergeCellStyle({}, 'purchase', actual.purchase_id, 'quantity')"
                            :class="feoMarks.feoCellAttrs('purchase', actual.purchase_id, 'quantity').class"
                            @click="onActualCellClick($event, actual, 'quantity')"
                            @contextmenu.prevent="onActualCellContextMenu($event, actual, 'quantity', leftGroupInfo(actual).quantity, 'Кол-во')"
                          >{{ leftGroupInfo(actual).quantity != null ? `${parseFloat(String(leftGroupInfo(actual).quantity))} ${leftGroupInfo(actual).unit || ''}` : '—' }}</td>
                          <td style="padding:4px 8px;text-align:right;color:#64748b"
                            :style="feoMarks.mergeCellStyle({}, 'purchase', actual.purchase_id, 'amount')"
                            :class="feoMarks.feoCellAttrs('purchase', actual.purchase_id, 'amount').class"
                            @click="onActualCellClick($event, actual, 'amount')"
                            @contextmenu.prevent="onActualCellContextMenu($event, actual, 'amount', leftGroupInfo(actual).total, 'Сумма')"
                          >{{ leftGroupInfo(actual).total != null ? formatCurrency(leftGroupInfo(actual).total!) : '—' }}</td>
                          <td style="padding:4px 8px 4px 24px;color:#166534"
                            :style="feoMarks.mergeCellStyle({}, 'purchase', actual.purchase_id, 'item_name')"
                            :class="feoMarks.feoCellAttrs('purchase', actual.purchase_id, 'item_name').class"
                            @click="onActualCellClick($event, actual, 'item_name')"
                            @contextmenu.prevent="onActualCellContextMenu($event, actual, 'item_name', actual.item_name, 'Фактическая позиция')"
                          >
                            <div class="d-flex align-center" style="gap:6px">
                              <v-btn v-if="(actual.stages?.length || 0) >= 2"
                                :icon="ctx.expandedStageRows.value.has(`pa-${actual.purchase_item_id}`) ? 'mdi-chevron-down' : 'mdi-chevron-right'"
                                variant="text" density="compact" size="x-small" color="teal"
                                title="Показать стадии уточнения позиции"
                                @click.stop="ctx.toggleStageRow(`pa-${actual.purchase_item_id}`)"
                              />
                              <v-avatar v-if="actual.product_photo" size="24" rounded class="flex-shrink-0" style="cursor:pointer"
                                @click.stop="ctx.photoPreview.value = { src: actual.product_photo!, title: actual.item_name }">
                                <v-img :src="actual.product_photo" cover />
                              </v-avatar>
                              <div>{{ actual.item_name }}</div>
                              <!-- Подсветка ЛЮБОЙ позиции из цепочки culprits (не только
                                   первой) — purchaseItemExcessHit ищет по ВСЕМ узлам
                                   дерева, не только по node этой панели (владелец,
                                   22.10.2026, «ЛЮБОГО узла-предка»). -->
                              <v-chip v-if="ctx.purchaseItemExcessHit(actual)" size="x-small" color="red" variant="flat" class="ml-1"
                                style="font-size:9px;height:16px" :title="excessHitTooltip(ctx.purchaseItemExcessHit(actual)!, ctx.feoCategories.value)"
                              ><v-icon icon="mdi-alert-decagram" size="10" class="mr-1" />из-за неё превышение</v-chip>
                            </div>
                            <a
                              href="javascript:void(0)"
                              class="feo-purchase-link"
                              :title="`Перейти в закупку #${actual.purchase_id}`"
                              @click.stop="ctx.router.push(`/orders/${actual.purchase_id}`)"
                            >
                              <v-icon icon="mdi-link-variant" size="11" class="mr-1" />
                              {{ actual.registry_number || (actual.purchase_number != null ? `№ ${actual.purchase_number}` : `Закупка #${actual.purchase_id}`) }}
                            </a>
                            <a v-if="actual.wish_id" href="javascript:void(0)" class="feo-purchase-link ml-2"
                              title="Перейти к заявкам"
                              @click.stop="ctx.router.push('/wishes')"
                            >
                              <v-icon icon="mdi-hand-heart-outline" size="11" class="mr-1" />заявка #{{ actual.wish_id }}
                            </a>
                            <div v-if="actual.stopped_at" class="feo-stopped-marker mt-1">
                              <v-icon icon="mdi-alert-octagon" size="13" class="mr-1" />ЗАКУПКА ОСТАНОВЛЕНА · {{ ctx.feoStoppedLine(actual) }}
                            </div>
                          </td>
                          <td style="padding:4px 8px;text-align:right;color:#64748b"
                            :style="feoMarks.mergeCellStyle({}, 'purchase', actual.purchase_id, 'unit_price')"
                            :class="feoMarks.feoCellAttrs('purchase', actual.purchase_id, 'unit_price').class"
                            @click="onActualCellClick($event, actual, 'unit_price')"
                            @contextmenu.prevent="onActualCellContextMenu($event, actual, 'unit_price', actual.unit_price, 'Цена (факт)')"
                          >{{ actual.fact_amount != null && actual.unit_price ? formatCurrency(actual.unit_price) : '—' }}</td>
                          <td style="padding:4px 8px;text-align:right;color:#64748b"
                            :style="feoMarks.mergeCellStyle({}, 'purchase', actual.purchase_id, 'quantity')"
                            :class="feoMarks.feoCellAttrs('purchase', actual.purchase_id, 'quantity').class"
                            @click="onActualCellClick($event, actual, 'quantity')"
                            @contextmenu.prevent="onActualCellContextMenu($event, actual, 'quantity', actual.quantity, 'Кол-во (факт)')"
                          >{{ actual.fact_amount != null && actual.quantity ? `${parseFloat(String(actual.quantity))} ${actual.unit || ''}` : '—' }}</td>
                          <td style="padding:4px 8px;text-align:right;font-weight:500"
                            :style="feoMarks.mergeCellStyle({}, 'purchase', actual.purchase_id, 'amount')"
                            :class="feoMarks.feoCellAttrs('purchase', actual.purchase_id, 'amount').class"
                            @click="onActualCellClick($event, actual, 'amount')"
                            @contextmenu.prevent="onActualCellContextMenu($event, actual, 'amount', actual.fact_amount, 'Сумма (факт)', actual.fact_amount)"
                          >
                            <template v-if="actual.fact_amount != null">
                              <span :title="actual.fact_allocated ? 'Распределено пропорционально между позициями закупки' : ''">{{ formatCurrency(actual.fact_amount) }}</span>
                              <v-chip v-if="!actual.fact_confirmed" size="x-small" variant="tonal" color="warning" class="ml-1" style="font-size:9px;height:16px"
                                title="Сумма по договору — закрывающими документами (актом приёмки) ещё не подтверждена"
                              >по договору</v-chip>
                            </template>
                            <span v-else class="text-medium-emphasis" style="font-style:italic;font-weight:400">
                              {{ purchaseStatusLabel(actual.purchase_status) }}
                              <span v-if="actual.purchase_substatus" class="text-caption text-teal-darken-2 font-weight-medium ms-1">({{ purchaseSubstatusLabel(actual.purchase_substatus) || actual.purchase_substatus }})</span>
                            </span>
                          </td>
                          <td style="padding:4px 8px" @click="onActualCellClick($event, actual, 'diff')" @contextmenu.prevent="onActualCellContextMenu($event, actual, 'diff', null, 'Разница')"></td>
                          <td style="padding:4px 8px;color:#64748b;font-size:11px" @click="onActualCellClick($event, actual, 'contractor')" @contextmenu.prevent="onActualCellContextMenu($event, actual, 'contractor', actual.contractor_name, 'Контрагент')">{{ actual.contractor_name || '—' }}</td>
                          <td style="padding:4px 8px;text-align:center;color:#94a3b8;font-size:10px" @click="onActualCellClick($event, actual, 'status')" @contextmenu.prevent="onActualCellContextMenu($event, actual, 'status', actual.purchase_status, 'Статус')">
                            <div>{{ purchaseStatusLabel(actual.purchase_status) }}</div>
                            <div v-if="actual.purchase_substatus" class="text-teal-darken-2 font-weight-medium" style="font-size:9px;line-height:1.2">
                              ({{ purchaseSubstatusLabel(actual.purchase_substatus) || actual.purchase_substatus }})
                            </div>
                          </td>
                          <td style="padding:2px;text-align:center;white-space:nowrap" @contextmenu.prevent="onActualRowContextMenu($event, actual)">
                            <v-btn icon="mdi-pencil" size="x-small" variant="text" color="primary"
                              title="Редактировать позицию закупки"
                              @click="ctx.openReqItemEditFromActual(node, actual)"
                            />
                            <v-btn icon="mdi-link-off" size="x-small" variant="text" color="grey"
                              title="Снять сопоставление"
                              @click="() => { ctx.mapTarget.value = actual; ctx.mapCategoryId.value = node.id; ctx.applyMapping(null) }"
                            />
                          </td>
                        </tr>
                        <template v-if="ctx.expandedStageRows.value.has(`pa-${actual.purchase_item_id}`)">
                        <tr v-for="sr in ctx.stagesWithDiff(actual.stages)" :key="`pa-stage-${actual.purchase_item_id}-${sr.stage.key}`"
                          style="border-bottom:1px solid #E2E8F0">
                          <td style="padding:2px 8px 2px 40px;color:#94a3b8;font-size:10px">{{ sr.stage.label }}</td>
                          <td style="padding:2px 8px"></td>
                          <td style="padding:2px 8px"></td>
                          <td style="padding:2px 8px"></td>
                          <td style="padding:2px 8px" :style="sr.nameChanged ? 'color:#4F46E5' : ''">{{ sr.stage.name }}</td>
                          <td style="padding:2px 8px;text-align:right;color:#64748b">
                            {{ sr.stage.unit_price != null ? formatCurrency(sr.stage.unit_price) : '—' }}
                            <div v-if="sr.priceDeltaLabel" style="font-size:10px" :style="`color:${sr.priceDeltaColor}`">{{ sr.priceDeltaLabel }}</div>
                          </td>
                          <td style="padding:2px 8px;text-align:right;color:#64748b">
                            {{ sr.stage.quantity != null ? `${parseFloat(String(sr.stage.quantity))} ${sr.stage.unit || ''}` : '—' }}
                            <div v-if="sr.qtyDeltaLabel" style="font-size:10px" :style="`color:${sr.qtyDeltaColor}`">{{ sr.qtyDeltaLabel }}</div>
                          </td>
                          <td style="padding:2px 8px;text-align:right;color:#64748b">{{ sr.stage.total != null ? formatCurrency(sr.stage.total) : '—' }}</td>
                          <td style="padding:2px 8px"></td>
                          <td style="padding:2px 8px"></td>
                          <td style="padding:2px 8px"></td>
                          <td style="padding:2px 8px"></td>
                        </tr>
                        </template>
                      </template>
                      </template>
                      </template>
                    </tbody>
                  </table>
                  </div>
                </td>
              </tr>
              </template>
            </template>

            <tr v-if="!ctx.displayPlannedRowsFor(node).length && !ctx.comparisonData.value[node.id]!.actual.length">
              <td colspan="8" style="padding:12px 8px;text-align:center;color:#9ca3af;font-style:italic">
                Нет плановых позиций. Добавьте вручную или загрузите из Excel.
              </td>
            </tr>
          </tbody>
          <tfoot v-if="ctx.displayPlannedRowsFor(node).length || ctx.comparisonData.value[node.id]!.actual.length">
            <tr style="background:rgba(34,197,94,0.08);font-weight:600;border-top:2px solid rgba(34,197,94,0.3)">
              <td :style="{ paddingLeft: `${ctx.plannedItemIndentPx(node)}px` }" style="padding-top:4px;padding-right:8px;padding-bottom:4px" class="text-success">ИТОГО</td>
              <td style="padding:4px 8px"></td>
              <td style="padding:4px 8px"></td>
              <td style="padding:4px 8px;text-align:right">
                {{ formatCurrency(ctx.comparisonPlanTotal(node)) }}
              </td>
              <td style="padding:4px 8px"></td>
            </tr>
          </tfoot>
        </table>
        </template>

        <!-- Раздел C0 (план ancient-prancing-music.md, 2026-09-21): подытоги
             товары/услуги/без типа по СТРОКАМ ЭТОЙ панели — считаются на клиенте
             (kindOf, единственный источник правила на фронте — utils/
             itemTypeKind.ts, та же формула, что и на бэкенде kind_of) из уже
             отображаемых displayPlannedRowsFor(node), второй запрос не шлём. -->
        <div v-if="ctx.displayPlannedRowsFor(node).length" class="feo-level5-type-subtotals">
          товары: {{ formatCurrency(typeSubtotals.goods.sum) }} ({{ typeSubtotals.goods.count }} поз.)
          · услуги: {{ formatCurrency(typeSubtotals.services.sum) }} ({{ typeSubtotals.services.count }} поз.)
          <span v-if="typeSubtotals.unspecified.count > 0">
            · без типа: {{ formatCurrency(typeSubtotals.unspecified.sum) }} ({{ typeSubtotals.unspecified.count }} поз.)
          </span>
        </div>

        <!-- Диалог массового переноса (п.12 волны 3) — рендерится ТОЛЬКО в панели,
             которая его открыла (bulkMoveActiveNodeId === node.id): состояние
             диалога общее на все панели (синглтон useFeoLevel5), а не привязано к
             конкретному узлу — без этой проверки при нескольких одновременно
             раскрытых категориях каждая нарисовала бы свой <v-dialog> на общий
             v-model, и все открылись бы разом. Категория-приёмник выбирается тем
             же деревом, что и везде в проекте (FeoTreeSelect) — второй свой пикер
             не заводим. -->
        <v-dialog v-if="feoLevel5.bulkMoveActiveNodeId.value === node.id" v-model="feoLevel5.bulkMoveDialogOpen.value" max-width="640" persistent>
          <v-card>
            <v-card-title class="text-subtitle-1">
              Перенести {{ feoLevel5.bulkMoveItemIds.value.length }} плановых позиций в другую категорию
            </v-card-title>
            <v-card-text>
              <div v-if="feoLevel5.bulkMoveLoadingTree.value" class="d-flex align-center" style="gap:8px;padding:8px 0">
                <v-progress-circular indeterminate size="16" color="orange-darken-1" />
                <span class="text-caption">Загрузка дерева категорий...</span>
              </div>
              <FeoTreeSelect
                v-else
                v-model="feoLevel5.bulkMoveTargetCategoryId.value"
                :nodes="feoLevel5.bulkMoveNodes.value"
                :leaves="feoLevel5.bulkMoveLeaves.value"
                label="Категория-приёмник"
                required
              />
              <div v-if="feoLevel5.bulkMoveFailures.value.length" class="mt-3 text-caption text-error">
                <div class="font-weight-medium mb-1">Не удалось перенести ({{ feoLevel5.bulkMoveFailures.value.length }}):</div>
                <div v-for="f in feoLevel5.bulkMoveFailures.value" :key="f.name">«{{ f.name }}» — {{ f.error }}</div>
              </div>
            </v-card-text>
            <v-card-actions>
              <v-spacer />
              <v-btn variant="text" :disabled="feoLevel5.bulkMoveSubmitting.value" @click="feoLevel5.closeBulkMoveDialog()">Отмена</v-btn>
              <v-btn color="orange-darken-1" variant="tonal"
                :loading="feoLevel5.bulkMoveSubmitting.value"
                :disabled="!feoLevel5.bulkMoveTargetCategoryId.value"
                @click="feoLevel5.submitBulkMove()"
              >Перенести</v-btn>
            </v-card-actions>
          </v-card>
        </v-dialog>

      </div>
    </td>
  </tr>
</template>

<script setup lang="ts">
// Level 5 дерева ФЭО — панель «Плановые позиции vs Фактические». Вынесена из
// SubsidiesView.vue (волна 5c); соседний <tr> с основной строкой узла — см.
// FeoTreeRow.vue. Формулы/состояние — composables/subsidies/useFeoLevel5.ts
// (Правило №6), здесь только вёрстка.
import { useSubsidyDetailCtx } from '@/composables/subsidies/useSubsidyDetail'
import { useFeoLevel5Api } from '@/composables/subsidies/useFeoLevel5'
import { usePlanToRequest } from '@/composables/subsidies/usePlanToRequest'
import { formatCurrency } from '@/composables/subsidies/format'
import { leftGroupInfo, withNameColumnFloor } from '@/composables/subsidies/feoCategoryUtils'
import { buildPlannedGroupEntries, type FeoPlannedGroupEntry } from '@/composables/subsidies/useFeoPlannedItemGroups'
import { UNIT_PRICE_NOT_FIXED_HINT } from '@/constants/planPriceLabels'
import { purchaseStatusLabel, purchaseSubstatusLabel, purchaseStatusColor, PURCHASE_STATUS_ORDER } from '@/constants/purchaseStatus'
import { planStageBackground, planStageTooltip, type PlanStageStyle } from '@/utils/planStageBackground'
import { planStageLabel } from '@/constants/planStageScale'
import type { FeoNode, FeoPlannedItem } from '@/composables/subsidies/types'
import FeoTreeSelect from '@/components/items/FeoTreeSelect.vue'
import { computed, reactive, watch } from 'vue'
import { useFeoComments } from '@/composables/subsidies/useFeoComments'
import FeoCommentThread from './FeoCommentThread.vue'
import FeoPlannedTakenBy from '@/components/items/feo-planned/FeoPlannedTakenBy.vue'
// Раздел C0 (план ancient-prancing-music.md, 2026-09-21) — единственный
// источник правила «тип позиции → товары/услуги» на фронте (зеркалит
// backend/app/services/item_type_split.py::kind_of, ПРАВИЛО №6, второй
// разбор item_type здесь не пишем). ⚠️ Файл пишет параллельный агент —
// на момент написания этого компонента ещё не существовал, импорт по
// согласованному пути; npx vue-tsc --noEmit перепроверить, когда появится.
import { kindOf, ITEM_TYPE_OPTIONS, matchesItemTypeFilter } from '@/utils/itemTypeKind'
import { NEED_LEVEL_LABELS, NEED_LEVEL_SHORT_LABELS } from '@/utils/planNeedLevel'
import { useFeoLevel5ItemType } from '@/composables/subsidies/useFeoLevel5ItemType'
import { useFeoHideFullyPurchased } from '@/composables/subsidies/useFeoHideFullyPurchased'
import { useRevisionOverlay } from '@/composables/subsidies/useRevisionOverlay'
import RevisionCellBadge from './RevisionCellBadge.vue'
// Правка части объединённой позиции (владелец, 13.10.2026) — singleton-состояние,
// диалог сам смонтирован ОДИН раз в FeoTreeTable.vue (см. её докстринг и
// FeoPlannedItemPartEditDialog.vue), здесь — только открытие по клику на карандаш.
import { useFeoPlannedItemPartEditDialog } from '@/composables/subsidies/useFeoPlannedItemPartEditDialog'
import {
  APPEND_BLOCKED_TOOLTIP,
  buildAppendItemsFromSelection,
  hasUnpurchasedResidual,
  useAppendToPurchaseDialog,
} from '@/composables/subsidies/useAppendToPurchaseDialog'
import { excessHitTooltip } from '@/composables/subsidies/useFeoTreeExcess'
import { useFeoMarksContext } from '@/composables/subsidies/useFeoMarksContext'
import type { ContextMenuItem } from '@/composables/useGalaContextMenu'
import '@/styles/feo-group-header.css'

const props = defineProps<{ node: FeoNode }>()
const node = props.node

const ctx = useSubsidyDetailCtx()

// Подсветка строки-виновника плановой позиции (владелец, 22.10.2026) — тонкая
// обёртка над ctx.plannedItemExcessHit, см. докстринги в useFeoTreeExcess.ts.
function excessCulpritHit(plannedItemId: number) {
  return ctx.plannedItemExcessHit(plannedItemId)
}
function excessCulpritHitTooltip(plannedItemId: number): string {
  const hit = ctx.plannedItemExcessHit(plannedItemId)
  return hit ? excessHitTooltip(hit, ctx.feoCategories.value) : ''
}
const partEditDialog = useFeoPlannedItemPartEditDialog(ctx)
// Волна 3B, доп. пробел: «Было | Станет» у строк плановых позиций (кол-во/
// цена/сумма) — тот же приём, что и в FeoTreeRow.vue (revPair ниже), только
// kind='item' и liveValue берутся из полей planned.* (а не из ctx.feoXxxFor).
const revisionOverlay = useRevisionOverlay()
function revPairItem(field: string, itemId: number, liveValue: number | null): { before: number; after: number } {
  const live = liveValue ?? 0
  if (!revisionOverlay?.active.value) return { before: live, after: live }
  const b = revisionOverlay.beforeFieldFor('item', itemId, field)
  const a = revisionOverlay.afterFieldFor('item', itemId, field)
  return { before: b != null ? b : live, after: a != null ? a : live }
}
// Пара «Было|Станет» для подблока «по ФЭО» (feo_unit_price/feo_quantity/
// feo_amount) — доработка 02.10.2026. Тот же фолбэк на внутренний план, что и
// у feoUnitPriceFor/feoQuantityFor/feoAmountFor ниже (поле feo_* пустое — это
// то же число, что и «план»), применённый ОТДЕЛЬНО к before и к after
// (значения до/после правки корректировки могут иметь разный набор пустых
// полей) — ОДНА вспомогательная функция на все три колонки, не три копии
// (ПРАВИЛО №6). liveValue передаётся готовым (уже через feoXxxFor) — для
// режима без overlay достаточно его одного.
function revPairFeo(feoField: string, itemId: number, liveValue: number | null): { before: number; after: number } {
  const live = liveValue ?? 0
  if (!revisionOverlay?.active.value) return { before: live, after: live }
  const fallbackField = feoField.replace(/^feo_/, '')
  const b = revisionOverlay.beforeFieldFor('item', itemId, feoField) ?? revisionOverlay.beforeFieldFor('item', itemId, fallbackField)
  const a = revisionOverlay.afterFieldFor('item', itemId, feoField) ?? revisionOverlay.afterFieldFor('item', itemId, fallbackField)
  return { before: b != null ? b : live, after: a != null ? a : live }
}
// useResizableColumns() НЕ singleton — создаёт новый colWidths при каждом вызове
// (см. её докстринг). Единственный экземпляр 'feo-table' живёт в SubsidiesView.vue
// и приходит через ctx.feoResize — иначе у каждого узла была бы своя, не связанная
// с основной таблицей ширина колонок (см. комментарий в FeoTreeTable.vue).
const feoResize = ctx.feoResize
// Нижний порог ширины «Наименование» (координатор, регресс приёмки 2026-09-20
// №2) — эта панель рисует СВОЮ <table> (table-layout:fixed внутри неё считает
// ширины независимо от внешнего дерева), поэтому оборачивает feoResize.resizeStyle
// тем же порогом отдельно (feoCategoryUtils.ts, Правило №6 — общая формула).
// Чекбокс массового выбора здесь виден при bulk-move ИЛИ режиме «Создать
// закупку на основе плана» независимо от их состояния — всегда берём порог
// «с чекбоксом» (true), а не гоняемся за тем, показан ли он в конкретный момент.
const nameColStyle = computed(() => withNameColumnFloor(feoResize.resizeStyle('name'), true))
// Массовый выбор/перенос плановых позиций (п.12 волны 3, 2026-09-13) — берём
// напрямую из синглтона useFeoLevel5, а не через ctx: SubsidyDetailContext
// (SubsidiesView.vue) собирается параллельным исполнителем этой же волны в
// файле, который трогать нельзя. useFeoLevel5Api() возвращает уже построенный
// SubsidiesView.vue синглтон (см. её докстринг) — второй экземпляр состояния
// не заводится, это тот же объект, что и ctx.movePlannedItemToCategory и т.п.
const feoLevel5 = useFeoLevel5Api()
// Инлайн-правка колонки «Тип» (владелец, 21.09, раздел W2) — см. докстринг
// useFeoLevel5ItemType.ts. ctx.refreshComparison/ctx.refreshReqData — те же
// функции, что и у openEditPlannedItem/saveEditPlannedItem (второй набор не
// заводим, Правило №6).
const itemTypeInline = useFeoLevel5ItemType(ctx)
// Ссылки на v-select строк «Тип» — клик по подсказке «укажите тип» открывает
// выбор (задача владельца), а не просто подсвечивает.
const itemTypeSelectRefs = reactive(new Map<number, any>())
function focusItemTypeSelect(plannedId: number) {
  itemTypeSelectRefs.get(plannedId)?.focus?.()
}
// «Создать закупку на основе плана» (задача 2) — только для видимости чекбокса
// у ручных планов (isManual), см. докстринг в шаблоне выше.
const planToRequest = usePlanToRequest()
const appendToPurchase = useAppendToPurchaseDialog()

function canAppendToPurchase(planned: FeoPlannedItem & { isManual?: boolean }): boolean {
  if (planned.isManual) return false
  return hasUnpurchasedResidual(planToRequest.residualRowFor(planned.id))
}
function isBlockedFromAppendByPlanFields(planned: FeoPlannedItem & { isManual?: boolean }): boolean {
  if (planned.isManual) return false
  const row = planToRequest.residualRowFor(planned.id)
  if (!row || hasUnpurchasedResidual(row)) return false
  const missingQtyOrPrice = !(Number(row.planned_quantity) > 0 && Number(row.unit_price) > 0)
  const hasUnspentResidual = Number(row.residual) > 0 || Number(row.residual_quantity) > 0
  return missingQtyOrPrice && hasUnspentResidual
}
function appendableForNode(n: FeoNode) {
  return buildAppendItemsFromSelection(
    feoLevel5.selectedIdsForNode(n),
    planToRequest.residualRowFor,
    feoLevel5.comparisonData.value,
  )
}
function openBulkAppendForNode(n: FeoNode) {
  const ids = feoLevel5.selectedIdsForNode(n)
  if (!ids.length) return
  appendToPurchase.openFromSelection(
    new Set(ids),
    planToRequest.residualRowFor,
    feoLevel5.comparisonData.value,
  )
}
function openAppendToPurchaseFor(planned: FeoPlannedItem) {
  if (feoLevel5.selectedPlannedItemIds.value.size > 1 && feoLevel5.isPlannedItemSelected(planned.id)) {
    appendToPurchase.openFromSelection(
      feoLevel5.selectedPlannedItemIds.value,
      planToRequest.residualRowFor,
      feoLevel5.comparisonData.value,
    )
    return
  }
  const row = planToRequest.residualRowFor(planned.id)
  if (!hasUnpurchasedResidual(row)) return
  appendToPurchase.openWithItems([{
    feo_planned_item_id: planned.id,
    name: planned.name,
    residual_quantity: Number(row!.residual_quantity),
    residual_amount: Number(row!.residual) > 0 ? Number(row!.residual) : null,
    unit: row!.unit || planned.unit || null,
    unit_price: Number(row!.unit_price),
  }])
}

// «Закуплено полностью» ВНЕ режима подбора (владелец, 30.09.2026, п.1) —
// остаток плановой позиции/ручного плана категории по согласованным закупкам
// равен нулю. Источник — usePlanToRequest.ts::isPlannedItemFullyTaken/
// isCategoryPlanFullyTaken/plannedItemProgress/categoryPlanProgress — ТА ЖЕ
// feoResiduals, что и режим «Создать закупку на основе плана» (Правило №6,
// второй расчёт остатка не заводим); ensureResidualsLoaded уже вызван один
// раз на всю субсидию в FeoTreeToolbar.vue, здесь только читаем.
// Группировка «Позиции: По категориям/Категории + виды» для плановых позиций
// (задача владельца 27.10.2026) — см. докстринг useFeoPlannedItemGroups.ts.
// ctx.feoItemsGroupBy — тот же переключатель FeoTreeToolbar.vue, которым уже
// группируются виртуальные позиции «из заявок» (useFeoReqItems.ts), второй
// переключатель не заводим (Правило №6). displayPlannedRowsFor(node) —
// единственный источник списка позиций листа (тот же, что уже рисует таблицу).
function plannedGroupEntriesFor(node: FeoNode): FeoPlannedGroupEntry[] {
  // 'category_subsidy' (задача 28.10.2026) заменяет ВСЁ дерево на
  // SubsidyCategoryPanel.vue (см. SubsidiesView.vue) — эта функция в таком
  // режиме не вызывается, но ctx.feoItemsGroupBy — общий тип на 4 значения
  // (useFeoTreePrefs.ts), поэтому страхуемся фолбэком на 'category_type'
  // вместо расширения buildPlannedGroupEntries() под значение, которое сюда
  // не долетает по построению экрана.
  const mode = (ctx.feoItemsGroupBy.value === 'category_subsidy' || ctx.feoItemsGroupBy.value === 'by_purchases')
    ? 'category_type'
    : ctx.feoItemsGroupBy.value
  return buildPlannedGroupEntries(
    ctx.displayPlannedRowsFor(node).filter(p => matchesItemTypeFilter(p.item_type_effective, ctx.feoItemTypeFilter.value)),
    mode,
  )
}
function isRowFullyPurchased(planned: FeoPlannedItem & { isManual?: boolean }): boolean {
  return planned.isManual
    ? planToRequest.isCategoryPlanFullyTaken(node.id)
    : planToRequest.isPlannedItemFullyTaken(planned.id)
}
function rowProgress(planned: FeoPlannedItem & { isManual?: boolean }): { consumed: number; total: number } | null {
  return planned.isManual
    ? planToRequest.categoryPlanProgress(node.id)
    : planToRequest.plannedItemProgress(planned.id)
}
// Раскраска строки по стадии закупки (владелец, 16.10.2026) — ЗАМЕНЯЕТ
// штриховку/«пузырьки», которые раньше читали isRowFullyPurchased/
// usePlanToRequest.ts::isPlannedItemPartiallyTaken для фона строки (сам флаг
// isRowFullyPurchased выше остаётся — на нём держится мини-подпись
// «куплено k из N» и логика переключателя «скрыть закупленные полностью»,
// Правило №6, второй расчёт занятости не заводим). stage_segments — с бэка
// (planToRequest.plannedItemStageSegments/categoryPlanStageSegments читают
// то же FeoPlanPosition, что isPlannedItemFullyTaken выше).
function rowStageSegments(planned: FeoPlannedItem & { isManual?: boolean }) {
  return planned.isManual
    ? planToRequest.categoryPlanStageSegments(node.id)
    : planToRequest.plannedItemStageSegments(planned.id)
}
function rowStageBackground(planned: FeoPlannedItem & { isManual?: boolean }): PlanStageStyle | null {
  return planStageBackground(rowStageSegments(planned))
}
function rowStageTooltip(planned: FeoPlannedItem & { isManual?: boolean }): string {
  return planStageTooltip(rowStageSegments(planned), planned.unit)
}
// Подпись чипа «Закуплено полностью» (владелец, 16.10.2026) — если ВСЕ полосы
// позиции одной стадии (одна закупка, либо несколько одной стадии), чип
// называет именно её; иначе остаётся общая подпись (несколько стадий сразу).
function fullyPurchasedChipLabel(planned: FeoPlannedItem & { isManual?: boolean }): string {
  const segments = rowStageSegments(planned)
  if (segments && segments.length > 0) {
    const stages = new Set(segments.map((s) => s.stage))
    if (stages.size === 1) return planStageLabel(segments[0]?.stage)
  }
  return 'Закуплено полностью'
}
const hideFullyPurchased = useFeoHideFullyPurchased()
// Баг владельца 06.10.2026: переключатель «Скрыть закупленные полностью»
// прятал только основную строку плановой позиции, а соседние <tr> той же
// позиции (ветка комментариев и развёрнутый блок «План vs факт») оставались
// видимыми — на полностью закупленной субсидии были видны «висящие» блоки
// без названия/цены/значка комментариев. ОДНА функция на все три v-if строки
// (Правило №6, второй расчёт видимости не заводим).
// Найденная поиском плановая позиция не прячется этим фильтром, пока держится
// подсветка (владелец, 2026-10-13) — см. докстринг searchPathCategoryIds в
// useFeoTreeSearch.ts (та же логика «путь к найденному», здесь — сама позиция).
function isPlannedRowHidden(planned: FeoPlannedItem & { isManual?: boolean }): boolean {
  if (!planned.isManual && !feoMarks.matchesColorFilter('feo_item', planned.id)) {
    return true
  }
  return hideFullyPurchased.hideFullyPurchased.value && isRowFullyPurchased(planned) && !ctx.isFeoSearchHighlighted(`p-${planned.id}`)
}
// Список скрытых переключателем позиций — для плашки НАД списком (жалоба
// владельца 14.10.2026: позицию «Комбинезон» принял за потерянную импортом,
// т.к. сигнал был мелкой строкой в конце списка, а счётчик врал — считал по
// isRowFullyPurchased напрямую, не исключая найденную поиском строку, которую
// показывает isPlannedRowHidden). Фильтруем ТЕМ ЖЕ isPlannedRowHidden, что и
// сами <tr> (Правило №6, второй расчёт видимости не заводим) — список и
// счётчик (.length) гарантированно совпадают с реально скрытыми строками.
const hiddenFullyPurchasedRows = computed(() => {
  return ctx.displayPlannedRowsFor(node).filter((p) => isPlannedRowHidden(p))
})
// Плашка показывает первые 8 названий, остальное — «и ещё K» (владелец,
// 14.10.2026), чтобы не растягивать строку на весь экран при массовой закупке.
const hiddenFullyPurchasedPreview = computed(() => hiddenFullyPurchasedRows.value.slice(0, 8))

// Комментарии к плановым позициям (владелец, Волна 4, п.16) — переиспользуем
// ОДИН FeoCommentThread.vue (та же копия, что и у категории в FeoTreeRow.vue,
// см. её докстринг про Правило №6) + общий флаг видимости субсидии из
// useFeoComments.ts (загружается в FeoTreeRow.vue при монтировании дерева —
// здесь читаем уже закэшированное значение, второй сетевой запрос не шлём).
const feoComments = useFeoComments()
const subsidyId = computed(() => ctx.selectedId.value)
const feoMarks = useFeoMarksContext()

watch(
  () => [node.id, subsidyId.value, ctx.displayPlannedRowsFor(node)],
  () => {
    const items = ctx.displayPlannedRowsFor(node).filter((p) => !p.isManual && p.id > 0)
    if (items.length && subsidyId.value) {
      void feoMarks.loadMarks('feo_item', items.map((p) => p.id), subsidyId.value)
    }
  },
  { immediate: true },
)

feoMarks.onEntityRestored((detail) => {
  if (detail.entityType === 'feo_item' || detail.entityType === 'feo_category') {
    if (subsidyId.value) void ctx.loadFeo(subsidyId.value)
    void ctx.ensureComparison(node.id)
  }
})

function getItemExtraItems(planned: FeoPlannedItem & { isManual?: boolean }): ContextMenuItem[] {
  const items: ContextMenuItem[] = []
  if (!planned.isManual) {
    items.push({
      key: 'edit_item',
      label: '✏️ Редактировать позицию',
      icon: 'mdi-pencil',
      onClick: () => {
        ctx.openEditPlannedItem(planned)
      },
    })
    items.push({
      key: 'plan_vs_fact',
      label: '📊 План vs факт / закупки',
      icon: 'mdi-compare-horizontal',
      onClick: () => {
        ctx.togglePlannedItemFolder(planned.id)
      },
    })
    items.push({
      key: 'create_wish',
      label: '🛒 В заявку / закупку',
      icon: 'mdi-cart-plus',
      onClick: () => {
        ctx.router.push({
          path: '/wishes',
          query: {
            feo_category_id: String(planned.feo_category_id || node.id || ''),
            subsidy_id: String(subsidyId.value || ''),
          },
        })
      },
    })
  } else {
    items.push({
      key: 'edit_category_plan',
      label: '✏️ Редактировать план категории',
      icon: 'mdi-pencil',
      onClick: () => {
        ctx.openEditCategoryPlan(node)
      },
    })
    items.push({
      key: 'convert_to_item',
      label: '📋 Завести плановую позицию',
      icon: 'mdi-playlist-plus',
      onClick: () => {
        ctx.openConvertManualPlanToItem(node)
      },
    })
  }
  return items
}

function plannedTarget(planned: FeoPlannedItem & { isManual?: boolean }, rawField = '*') {
  if (planned.isManual) {
    let field = rawField
    if (rawField === 'amount') field = 'planned_amount'
    else if (rawField === 'quantity') field = 'planned_quantity'
    else if (rawField === 'name') field = 'name'
    return {
      entityType: 'feo_category',
      entityId: node.id,
      fieldName: field,
    }
  }
  return {
    entityType: 'feo_item',
    entityId: planned.id,
    fieldName: rawField,
  }
}

function onPlannedCellClick(event: MouseEvent, planned: FeoPlannedItem & { isManual?: boolean }, fieldName: string) {
  const t = plannedTarget(planned, fieldName)
  feoMarks.onFeoCellClick(event, {
    entityType: t.entityType,
    entityId: t.entityId,
    fieldName: t.fieldName,
    subsidyId: subsidyId.value,
  })
}

function onPlannedRowContextMenu(e: MouseEvent, planned: FeoPlannedItem & { isManual?: boolean }) {
  const t = plannedTarget(planned, '*')
  feoMarks.onFeoCellContextMenu(e, {
    entityType: t.entityType,
    entityId: t.entityId,
    fieldName: t.fieldName,
    fieldLabel: planned.name || 'Плановая позиция',
    cellValue: planned.name,
    subsidyId: subsidyId.value,
    extraItems: getItemExtraItems(planned),
  })
}

function onPlannedItemNameContextMenu(e: MouseEvent, planned: FeoPlannedItem & { isManual?: boolean }) {
  const t = plannedTarget(planned, 'name')
  feoMarks.onFeoCellContextMenu(e, {
    entityType: t.entityType,
    entityId: t.entityId,
    fieldName: t.fieldName,
    fieldLabel: 'Наименование',
    cellValue: planned.name,
    subsidyId: subsidyId.value,
    extraItems: getItemExtraItems(planned),
  })
}

function onPlannedItemUnitPriceContextMenu(e: MouseEvent, planned: FeoPlannedItem & { isManual?: boolean }) {
  const t = plannedTarget(planned, 'unit_price')
  const price = !planned.isManual && planned.is_feo_breakdown ? feoUnitPriceFor(planned) : planned.unit_price
  feoMarks.onFeoCellContextMenu(e, {
    entityType: t.entityType,
    entityId: t.entityId,
    fieldName: t.fieldName,
    fieldLabel: 'Цена за единицу',
    cellValue: price != null ? formatCurrency(Number(price)) : '—',
    rawNumber: price,
    subsidyId: subsidyId.value,
    extraItems: getItemExtraItems(planned),
  })
}

function onPlannedItemQtyContextMenu(e: MouseEvent, planned: FeoPlannedItem & { isManual?: boolean }) {
  const t = plannedTarget(planned, 'quantity')
  const qty = !planned.isManual && planned.is_feo_breakdown ? feoQuantityFor(planned) : planned.quantity
  feoMarks.onFeoCellContextMenu(e, {
    entityType: t.entityType,
    entityId: t.entityId,
    fieldName: t.fieldName,
    fieldLabel: 'Количество',
    cellValue: qty != null ? `${qty} ${planned.unit || ''}` : '—',
    rawNumber: qty,
    subsidyId: subsidyId.value,
    extraItems: getItemExtraItems(planned),
  })
}

function onPlannedItemAmountContextMenu(e: MouseEvent, planned: FeoPlannedItem & { isManual?: boolean }) {
  const t = plannedTarget(planned, 'amount')
  const amt = !planned.isManual && planned.is_feo_breakdown ? feoAmountFor(planned) : planned.amount
  feoMarks.onFeoCellContextMenu(e, {
    entityType: t.entityType,
    entityId: t.entityId,
    fieldName: t.fieldName,
    fieldLabel: 'Сумма (план)',
    cellValue: amt != null ? formatCurrency(Number(amt)) : '—',
    rawNumber: amt,
    subsidyId: subsidyId.value,
    extraItems: getItemExtraItems(planned),
  })
}

function onPlannedItemTypeContextMenu(e: MouseEvent, planned: FeoPlannedItem & { isManual?: boolean }) {
  const t = plannedTarget(planned, 'item_type')
  feoMarks.onFeoCellContextMenu(e, {
    entityType: t.entityType,
    entityId: t.entityId,
    fieldName: t.fieldName,
    fieldLabel: 'Тип (товар/услуга/работа)',
    cellValue: planned.item_type_effective || '—',
    subsidyId: subsidyId.value,
    extraItems: getItemExtraItems(planned),
  })
}

function onPlannedItemStageContextMenu(e: MouseEvent, planned: FeoPlannedItem & { isManual?: boolean }) {
  const t = plannedTarget(planned, 'amount')
  const purchases = feoLevel5.purchasesForPlanned(node.id, planned.id)
  feoMarks.onFeoCellContextMenu(e, {
    entityType: t.entityType,
    entityId: t.entityId,
    fieldName: t.fieldName,
    fieldLabel: 'Стадия закупки',
    cellValue: purchases.length
      ? `${purchases.length} закупок, ${formatCurrency(feoLevel5.stageBreakdownTotal(node.id, planned.id))}`
      : 'Без закупок',
    rawNumber: feoLevel5.stageBreakdownTotal(node.id, planned.id),
    subsidyId: subsidyId.value,
    extraItems: getItemExtraItems(planned),
  })
}

function onPlannedItemResidualContextMenu(e: MouseEvent, planned: FeoPlannedItem & { isManual?: boolean }) {
  const t = plannedTarget(planned, 'amount')
  const residualVal = planned.not_committed != null ? planned.not_committed : (planned.savings != null ? planned.savings : null)
  feoMarks.onFeoCellContextMenu(e, {
    entityType: t.entityType,
    entityId: t.entityId,
    fieldName: t.fieldName,
    fieldLabel: 'Остаток плана',
    cellValue: residualVal != null ? formatCurrency(residualVal) : '—',
    rawNumber: residualVal,
    subsidyId: subsidyId.value,
    extraItems: getItemExtraItems(planned),
  })
}

function onActualCellClick(event: MouseEvent, actual: any, fieldName: string) {
  if (!actual?.purchase_id) return
  feoMarks.onFeoCellClick(event, {
    entityType: 'purchase',
    entityId: actual.purchase_id,
    fieldName,
    subsidyId: subsidyId.value,
  })
}

function onActualRowContextMenu(e: MouseEvent, actual: any) {
  if (!actual?.purchase_id) return
  feoMarks.onFeoCellContextMenu(e, {
    entityType: 'purchase',
    entityId: actual.purchase_id,
    fieldName: '*',
    fieldLabel: actual.item_name || 'Закупка',
    cellValue: actual.item_name,
    subsidyId: subsidyId.value,
    extraItems: [
      {
        key: 'open_order',
        label: `🛒 Открыть закупку #${actual.purchase_id}`,
        icon: 'mdi-cart',
        onClick: () => {
          ctx.router.push(`/orders/${actual.purchase_id}`)
        },
      },
    ],
  })
}

function onActualCellContextMenu(e: MouseEvent, actual: any, fieldName: string, cellVal: any, label: string, rawNum?: any) {
  if (!actual?.purchase_id) return
  feoMarks.onFeoCellContextMenu(e, {
    entityType: 'purchase',
    entityId: actual.purchase_id,
    fieldName,
    fieldLabel: label,
    cellValue: cellVal,
    rawNumber: rawNum,
    subsidyId: subsidyId.value,
    extraItems: [
      {
        key: 'open_order',
        label: `🛒 Открыть закупку #${actual.purchase_id}`,
        icon: 'mdi-cart',
        onClick: () => {
          ctx.router.push(`/orders/${actual.purchase_id}`)
        },
      },
    ],
  })
}
// Раскрытые ветки — локальный набор ЭТОЙ панели (per-node UI-состояние, не
// разделяемые данные), reactive(Set) даёт корректную реактивность на add/delete.
const commentsExpandedIds = reactive(new Set<number>())
function toggleCommentsForItem(plannedId: number) {
  if (commentsExpandedIds.has(plannedId)) commentsExpandedIds.delete(plannedId)
  else commentsExpandedIds.add(plannedId)
}

// Счётчик комментариев плановой позиции (владелец, 2026-09-15) — тот же
// общесубсидийный кэш, что и у категории в FeoTreeRow.vue (см. её докстринг
// про loadCounts/ПРАВИЛО №6). Панель раскрывается позже строки дерева — на
// момент монтирования кэш обычно уже загружен FeoTreeRow.vue (та же
// субсидия), но вызов здесь всё равно безопасен: loadCounts дедуплицирует
// параллельные запросы и просто вернёт уже закэшированное значение, второй
// сетевой запрос не уйдёт.
if (subsidyId.value != null) void feoComments.loadCounts(subsidyId.value)
function commentCountFor(plannedId: number): number {
  return feoComments.plannedItemCommentCount(subsidyId.value, plannedId)
}

// Общий переключатель субсидии (FeoTreeRow.vue) — жалоба владельца (2026-09-14):
// «при включении видимости комментариев должны все комментарии разворачиваться»
// (индивидуальный клик по иконке ветки продолжает работать как раньше и не
// переопределяется этим сигналом навсегда — см. докстринг expandAllSignal в
// useFeoComments.ts). Второй механизм не заводим — подписываемся на ТОТ ЖЕ
// синглтон-сигнал, что уже слушает FeoTreeRow.vue для своих категорий.
watch(
  () => feoComments.expandAllSignal.version,
  () => {
    const sig = feoComments.expandAllSignal
    if (sig.version === 0) return // начальное значение — сигнала ещё не было
    if (sig.subsidyId !== subsidyId.value) return
    if (sig.expanded) {
      // Жалоба владельца 2026-09-15: массовое раскрытие открывает ТОЛЬКО
      // позиции, где комментарии реально есть — пустые «Комментариев пока
      // нет — будьте первым» больше не разворачиваются сами по себе.
      for (const pl of ctx.displayPlannedRowsFor(node)) {
        if (!pl.isManual && commentCountFor(pl.id) > 0) commentsExpandedIds.add(pl.id)
      }
    } else {
      commentsExpandedIds.clear()
    }
  },
)

// Раздельные числа по ФЭО (владелец, Волна 5, 2026-09-14) — см. докстринг
// FeoPlannedItem.feo_quantity/feo_unit_price/feo_amount (backend/app/models/
// feo_planned_item.py). Второй, независимый комплект чисел заполняется ТОЛЬКО
// когда обе галочки происхождения стояли разом и человек явно ввёл число «по
// ФЭО» отдельно от «внутреннего плана» (диалоги добавления/правки). Если он
// NULL (не задан — единственная галочка «по ФЭО», либо обе галочки, но числа
// совпадают и второй ввод не понадобился) — строка «по ФЭО» честно показывает
// ТО ЖЕ число, что и «план» (quantity/unit_price/amount), а не пустоту: это
// единственное число, которое вообще есть у позиции, и по определению это и
// есть «число по ФЭО» для этого случая (см. отчёт задачи, п.1).
function feoUnitPriceFor(p: FeoPlannedItem): number | null {
  return p.feo_unit_price != null ? Number(p.feo_unit_price) : (p.unit_price != null ? Number(p.unit_price) : null)
}
function feoQuantityFor(p: FeoPlannedItem): number | null {
  return p.feo_quantity != null ? Number(p.feo_quantity) : (p.quantity != null ? Number(p.quantity) : null)
}
function feoAmountFor(p: FeoPlannedItem): number | null {
  return p.feo_amount != null ? Number(p.feo_amount) : (p.amount != null ? Number(p.amount) : null)
}

// Раздел C0 — подытоги товары/услуги/без типа по строкам панели (см. докстринг
// в шаблоне выше). kindOf принимает item_type_effective строки (уже с учётом
// наследования от позиций закупок, см. resolve_effective_item_types на
// бэкенде) — псевдо-строка ручного плана (isManual) не имеет этого поля и
// честно попадает в «без типа».
// Легенда цветов стадий закупки над таблицей позиций (владелец, п.15,
// 13.10.2026) — весь жизненный цикл разом, а не только стадии, встреченные в
// ЭТОЙ категории: позиция без закупок пока на стадии не показана вовсе, но
// легенда должна читаться одинаково для любой категории субсидии. Тот же
// PURCHASE_STATUS_ORDER/purchaseStatusColor/purchaseStatusLabel, что и в
// самой полоске (Правило №6).
const stageLegend = computed(() => PURCHASE_STATUS_ORDER.map(key => ({
  key, label: purchaseStatusLabel(key), color: purchaseStatusColor(key),
})))

const typeSubtotals = computed(() => {
  const acc = {
    goods: { sum: 0, count: 0 },
    services: { sum: 0, count: 0 },
    unspecified: { sum: 0, count: 0 },
  }
  for (const row of ctx.displayPlannedRowsFor(node)) {
    const kind = kindOf((row as any).item_type_effective)
    const bucket = acc[kind as 'goods' | 'services' | 'unspecified'] || acc.unspecified
    bucket.sum += Number(row.amount || 0)
    bucket.count += 1
  }
  return acc
})
</script>

<style scoped>

/* Шильдики происхождения/статуса позиции (владелец, Волна 5, 2026-09-14):
   ДЕФЕКТ — на скриншоте владельца текст обрезан до огрызков («пла», «по (»,
   «внутр»). Причина: раньше чипы жили ВНУТРИ строки заголовка (d-flex
   align-center БЕЗ переноса) вперемешку с чекбоксом/номером/кнопкой-стрелкой —
   в узкой (плотной, resizable) колонке 'name' flex сжимал все элементы строки
   разом, а v-chip обрезает свой текст ellipsis при недостатке места. Вынесены
   в отдельную строку ПОД заголовком с flex-wrap: каждый чип — flex:0 0 auto
   (не сжимается никогда), при нехватке ширины переносится на новую строку
   ЦЕЛИКОМ, а не обрезается посимвольно. */
.feo-plan-origin-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  row-gap: 3px;
  margin-top: 2px;
}
.feo-plan-origin-row :deep(.v-chip) {
  flex: 0 0 auto;
  white-space: nowrap;
  /* Vuetify задаёт чипу max-width:100% относительно flex-контейнера — в узкой
     фиксированной колонке 'name' (resizeStyle задаёт px-ширину) это ровно то,
     что резало текст («внутренний» без «план»), даже с flex:0 0 auto (та
     правка не даёт чипу СЖИМАТЬСЯ, но не мешает Vuetify ограничить его
     максимальную ширину контейнером). none — чип всегда по размеру своего
     текста, обрезание больше невозможно. */
  max-width: none;
}
.feo-plan-origin-row :deep(.v-chip__content) {
  white-space: nowrap;
  overflow: visible;
  text-overflow: unset;
}

/* Раздельные числа по ФЭО/внутреннему плану (задача владельца, Волна 5) —
   единообразная подсветка происхождения во всех трёх колонках («Плановая цена
   за единицу», «Кол-во плана», «Сумма плана»), а не только в первой. */
.feo-origin-split__label {
  font-size: 10px;
  line-height: 1.2;
}
.feo-origin-split--feo .feo-origin-split__label {
  color: #15803d; /* тот же зелёный, что и у чипа «по ФЭО» (color="green") */
}
.feo-origin-split--internal .feo-origin-split__label {
  color: #b45309; /* тот же янтарный, что и у чипа «внутренний план» (amber-darken-3) */
}

/* Колонка «Стадия закупки» (п.15 волны 4): свёрнутая полоска долей по стадиям
   + подпись, развёрнутый список закупок со статусом. Элементы — прямые дети
   шаблона ЭТОГО компонента (не дочернего SFC), scoped CSS их достаёт. */
.feo-stage-bar {
  display: flex;
  align-items: stretch;
  width: 100%;
  height: 8px;
  border-radius: 4px;
  overflow: hidden;
  background: #E5E7EB;
}
.feo-stage-bar__seg {
  display: block;
  height: 100%;
}
.feo-stage-bar__caption {
  margin-top: 3px;
  font-size: 10px;
  color: #94A3B8;
  white-space: nowrap;
}
/* Легенда цветов стадий над таблицей позиций (владелец, п.15, 13.10.2026). */
.feo-stage-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  row-gap: 4px;
  margin-bottom: 6px;
  font-size: 10px;
  color: #64748b;
}
.feo-stage-legend__label {
  font-weight: 600;
  color: #475569;
}
.feo-stage-legend__item {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
}
.feo-stage-legend__dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
/* Суммы по стадиям под полоской (владелец, п.15) — компактно: точка цвета
   стадии + сумма, перенос строки вместо сжатия (как и шильдики происхождения
   выше в этом файле). */
.feo-stage-bar__sums {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  row-gap: 2px;
  margin-top: 2px;
}
.feo-stage-bar__sum-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 10px;
  color: #475569;
  white-space: nowrap;
  flex: 0 0 auto;
}
.feo-stage-bar__sum-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}
.feo-stage-list-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  font-size: 10px;
  line-height: 1.6;
  white-space: nowrap;
  overflow: hidden;
}
.feo-stage-list-row .feo-purchase-link {
  overflow: hidden;
  text-overflow: ellipsis;
}
.feo-stage-list-row__status {
  font-weight: 600;
  flex-shrink: 0;
}
/* Раздел C0 (план ancient-prancing-music.md, 2026-09-21): подытоги товары/
   услуги/без типа под таблицей плановых позиций панели. */
.feo-level5-type-subtotals {
  margin-top: 6px;
  padding: 4px 8px;
  font-size: 11px;
  color: #64748b;
}
</style>
