<template>
  <!-- Раздел C (план ancient-prancing-music.md, 21.09): общий с дашбордом
       переключатель «целиком / товары-услуги» — тот же useKpiPrefs.ts. -->
  <div class="kpi-toggle-row">
    <!-- Переключатель «Всё / Только закупки / Только ФОТ» (владелец, план
         payroll_view, 23.10.2026) — отдельный файл (Правило №5), слева от
         «Целиком», та же строка; перенесён сюда из FeoTreeToolbar.vue, чтобы
         не было двух мест с одним переключателем. Свой KpiRecalcBadge внутри
         него умышленно убран (см. докстринг там) — здесь он был бы вторым
         подряд. -->
    <KpiPayrollViewToggle />
    <v-btn-toggle v-model="kpiPrefs.kpiTypeSplit.value" mandatory density="compact" color="primary">
      <v-btn value="total" size="small">Целиком</v-btn>
      <v-btn value="split" size="small">Товары и услуги</v-btn>
    </v-btn-toggle>
    <!-- Индикатор «пересчитываю…» (владелец, 23.10.2026, доп.) — общий
         компонент/флаг с KpiPayrollViewToggle.vue (Правило №6,
         useKpiRecalc.ts): первое включение «Товары и услуги» тоже уходит в
         silentRefreshSubsidies() (см. watch(kpiTypeSplit) в SubsidiesView.vue).
         Один на оба переключателя этой строки, второй не заводим. -->
    <KpiRecalcBadge />
  </div>

  <!-- Задача (владелец, 07.10.2026, прод id=74 «ЛНР», второй заход — скриншот
       показал плашку КАК ЯЧЕЙКУ грид-сетки карточек, сдвигавшую порядок):
       плашка — СНАРУЖИ .detail-kpis (не внутри грид-контейнера), одна строка
       текста, без лишних отступов. Карточки «Поставлено»/«Оплачено» ниже
       могут давать «оплачено больше, чем поставлено» (напр. закупка
       work_in_progress с оплатой по отметке, договора ещё нет — см.
       paid_over_delivered.py). Σ excess ПО ЗАКУПКАМ (paid_over_delivered),
       НЕ разность карточек «Оплачено» − «Поставлено» целиком (та разность
       может не совпасть — переплата одной закупки не гасит недоплату
       другой, см. её docstring) — клик открывает список закупок.
       purchasesCount — лёгкий GET того же /dashboard/paid-over-delivered-drill,
       что и сам диалог ниже (тот же источник числа, Правило №6 — здесь просто
       вызывается ещё раз ради счётчика в тексте плашки, не пересчитывается
       локально). -->
  <v-alert
    v-if="paidOverDeliveredTotal > 0.5"
    type="error"
    density="compact"
    variant="tonal"
    class="mb-3 paid-over-delivered-alert paid-over-delivered-alert-top"
    icon="mdi-alert-decagram"
    @click="paidOverDeliveredDrillVisible = true"
  >
    <span class="paid-over-delivered-alert-line">
      Оплачено больше, чем поставлено: +{{ formatCurrency(paidOverDeliveredTotal) }}
      <template v-if="paidOverDeliveredCount > 0"> — {{ paidOverDeliveredCount }} {{ paidOverDeliveredCountWord(paidOverDeliveredCount) }}</template>
      <span class="text-caption ml-1">(нажмите для списка)</span>
    </span>
  </v-alert>

  <NotStartedPlanBanner />

  <!-- KPI mini-cards for selected subsidy. Оборачиваем в KpiRecalcOverlay
       (владелец, 23.10.2026, доп.) — во время смены ФОТ/типа-разбивки
       (silentRefreshSubsidies в SubsidiesView.vue не трогает loading, чтобы
       не моргать сеткой на удалении/добавлении субсидии) числа оставались
       без признака пересчёта; теперь слой+полоска сверху, Правило №6 — тот
       же компонент, что у KpiCardsWidget.vue на дашборде. -->
  <KpiRecalcOverlay :active="kpiRecalc.recalculating.value">
  <div class="detail-kpis">
    <!-- 1. Бюджет (ФЭО) -->
    <v-tooltip location="bottom" :disabled="true">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="kpi-card kpi-budget" :class="kpi.kpiCardClass('budget')" title="Живой расчёт по дереву ФЭО: ручное финансирование категорий, без него — факт, иначе план. Совпадает с ИТОГО дерева ниже" @click="openCardDrill('budget', 'all')">
          <div class="kpi-icon-box"><v-icon icon="mdi-wallet" size="26" /></div>
          <div class="kpi-body">
            <!-- Решение владельца 07.10.2026 (план .planning/quick/2026-10-07-
                 dnr-feo-cards/PLAN.md шаг 1, решение №3): пока ФЭО не введено
                 ни у одной статьи субсидии (feo_entered=false) — текст «ФЭО не
                 введено», БЕЗ суммы и БЕЗ разбивки по товарам/услугам (старая
                 подмена «бюджет = план», budget_from_plan, отменена). -->
            <template v-if="feoEntered">
              <div class="kpi-value">{{ formatCurrency(isPayrollOnly ? (payrollOnlyValue('budget') ?? 0) : kpiSubAnim_budget) }}</div>
              <div class="kpi-label">Бюджет (ФЭО)</div>
              <div v-if="isSplit && !isPayrollOnly" class="kpi-split-rows" @click.stop>
                <template v-if="splitRowsFor('budget')">
                  <div v-for="row in splitRowsFor('budget')" :key="row.kind" class="kpi-split-row kpi-split-row-clickable"
                    @click="openCardDrill('budget', row.kind)">
                    <span class="kpi-split-dot" :class="'kpi-split-dot-' + row.kind" />
                    <span class="kpi-split-text">{{ row.label }} {{ formatCurrency(Math.abs(row.amount)) }}</span>
                  </div>
                </template>
                <div v-else class="kpi-split-loading text-caption">загрузка по типам…</div>
              </div>
            </template>
            <template v-else>
              <div class="kpi-value text-medium-emphasis">ФЭО не введено</div>
              <div class="kpi-label">Бюджет (ФЭО)</div>
            </template>
          </div>
        </div>
      </template>
    </v-tooltip>
    <!-- 2. Запланировано -->
    <v-tooltip location="bottom" :disabled="true">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="kpi-card kpi-plan_schedule" :class="[kpi.kpiCardClass('plan_schedule'), isPlanOverBudget ? 'kpi-card--over-budget' : '']" title="Плановая сумма дерева ФЭО: ручные позиции (импорт/создание в ФЭО) + заявки в плане закупок" @click="openCardDrill('plan_schedule', 'all')">
          <div class="kpi-icon-box"><v-icon icon="mdi-calendar-clock" size="26" /></div>
          <div class="kpi-body">
            <div class="kpi-value" :style="isPlanOverBudget ? 'color:#EF4444 !important;font-weight:700' : ''">{{ formatCurrency(isPayrollOnly ? (payrollOnlyValue('plan_schedule') ?? 0) : kpiSubAnim_plan_schedule) }}</div>
            <div class="kpi-label" title="Сумма всех плановых позиций">Запланировано</div>
            <div v-if="isPlanOverBudget && planOverBudgetDiff > 0.005" class="kpi-sub-note kpi-ceiling-over text-caption" style="color:#EF4444;font-weight:700;cursor:pointer;text-decoration:underline dotted" title="Нажмите, чтобы увидеть позиции и закупки превышения" @click.stop="openPlanExcessDialog">
              выше бюджета ФЭО на {{ formatCurrency(planOverBudgetDiff) }}
            </div>
            <!-- Шаг 6 (план humble-stirring-emerson.md, 23.10.2026), текст
                 ПЕРЕРАБОТАН 27.10.2026 — ссылка «выше ФЭО на N» поясняет, что
                 часть УЖЕ показанной полной суммы карточки лежит выше ФЭО
                 статьи и ждёт решения согласующего (не блокирует карточку).
                 Вся логика/разметка в отдельном файле (Правило №5,
                 PendingExcessNote.vue) — здесь только вызов, не
                 конфликтует с раскладкой «по позициям/экономия/превышение»
                 ниже (другой исполнитель, тот же блок карточки).
                 Скрыта в exclude/only (владелец, план payroll_view,
                 23.10.2026) — ссылка несёт сумму ПО ВСЕЙ субсидии, смешивать
                 с «только закупки»/«только ФОТ» нельзя, см. задание. -->
            <PendingExcessNote v-if="!hidePendingAndCeilingNotes" />
            <!-- Шаг 1 плана humble-stirring-emerson.md (23.10.2026, владелец)
                 — заменяет прежнюю подпись «в т.ч. перерасход+экономия»
                 (13.10.2026, была ОДНОЙ строкой) — ТРИ строки: «по плановым
                 позициям X» (Σ позиций и заданных на категорию сумм, как
                 завели) · «экономия −Y» (закупленные целиком дешевле плана)
                 · «превышение (согласовано) +Z» (закупленные дороже плана).
                 X − Y + Z = kpiSubAnim_plan_schedule (число карточки) ДО
                 КОПЕЙКИ — X получен ИЗ уже показанного числа карточки и
                 готовых per-item order_economy_items/order_overspend_items
                 узлов дерева (см. subsidyPlanPositionsTotal ниже, ПРАВИЛО
                 №6 — не независимый расчёт «в лоб», который разошёлся бы на
                 статьях с «полом»/над-планом/несогласованным превышением).
                 Клик по КАЖДОЙ строке — ТЕ ЖЕ диалоги, что уже существуют
                 (FeoCardDrillDialog через openCardDrill — тот же, что при
                 клике по самой карточке; OrderSubstitutionDialog для
                 экономии/превышения) — новое окно не заводим. Ссылка «выше
                 ФЭО на N» (PendingExcessNote.vue) выше — ОТДЕЛЬНАЯ строка
                 другого исполнителя, не трогаем. -->
            <div v-if="!hidePendingAndCeilingNotes" class="kpi-plan-breakdown text-caption text-medium-emphasis">
              <div class="kpi-plan-breakdown-row kpi-plan-breakdown-row-clickable"
                @click.stop="openCardDrill('plan_schedule', 'all')"
                title="Сумма плановых позиций и заданных на категорию сумм">
                по плановым позициям {{ formatCurrency(subsidyPlanPositionsTotal) }}
              </div>
              <div v-if="subsidyOrderEconomyItemsTotal > 0.005"
                class="kpi-plan-breakdown-row kpi-plan-breakdown-row-clickable"
                @click.stop="orderSubstitutionDialogVisible = true"
                title="Позиции, закупленные целиком дешевле плана">
                экономия −{{ formatCurrency(subsidyOrderEconomyItemsTotal) }}
              </div>
              <div v-if="subsidyOrderOverspendItemsTotal > 0.005"
                class="kpi-plan-breakdown-row kpi-plan-breakdown-row-clickable"
                @click.stop="orderSubstitutionDialogVisible = true"
                title="Позиции, купленные дороже плана; превышение согласовано">
                превышение (согласовано) +{{ formatCurrency(subsidyOrderOverspendItemsTotal) }}
              </div>
            </div>
            <!-- Задача владельца 15.10.2026: план субсидии выше жёсткого
                 потолка ФЭО (PLAN_OVER_SUBSIDY_CEILING) — плашка должна
                 кричать прямо на карточке, не только блокировать запросы
                 согласования. «Где взять деньги» на уровне субсидии целиком
                 (без categoryId — тот же приём, что и у «Можно
                 перераспределить» в SubsidyMoneyCards.vue, см. её шаблон). -->
            <div v-if="!hidePendingAndCeilingNotes && planOverCeilingAmount > 0.005" class="kpi-sub-note kpi-ceiling-over text-caption"
              :title="ceilingOverMatchesCards ? '' : 'статьи, где ФЭО не введено, в сравнение не входят'" @click.stop
            >
              {{ planCeilingNoteText }}
              <v-btn v-if="ctx.selectedSubsidy.value?.id" size="x-small" variant="text" color="error"
                prepend-icon="mdi-cash-sync" class="mt-1 d-block"
                @click.stop="funding.openFundingSources({ subsidyId: ctx.selectedSubsidy.value!.id, amount: planOverCeilingAmount })"
              >Где взять деньги</v-btn>
            </div>
            <!-- ИЗМЕНЕНО (27.10.2026, задача владельца): карточка теперь
                 показывает ПОЛНУЮ сумму плановых позиций (kpiSubTarget_
                 plan_schedule = selectedPlannedFullTotal, см. её комментарий
                 выше) — та же база, что у typed-разбивки plan_goods/
                 services/payroll/unspecified (node['plan_<kind>'] дерева
                 ФЭО), поэтому Σ строк разбивки совпадает с числом карточки и
                 поясняющая подпись «вместе с тем, что на согласовании» не
                 нужна (прежний разрыв устранён в источнике, не подписью). -->
            <div v-if="isSplit && !isPayrollOnly" class="kpi-split-rows" @click.stop>
              <template v-if="splitRowsFor('plan_schedule')">
                <div v-for="row in splitRowsFor('plan_schedule')" :key="row.kind" class="kpi-split-row kpi-split-row-clickable"
                  @click="openCardDrill('plan_schedule', row.kind)">
                  <span class="kpi-split-dot" :class="'kpi-split-dot-' + row.kind" />
                  <span class="kpi-split-text">{{ row.label }} {{ formatCurrency(Math.abs(row.amount)) }}</span>
                </div>
              </template>
              <div v-else class="kpi-split-loading text-caption">загрузка по типам…</div>
            </div>
          </div>
        </div>
      </template>
    </v-tooltip>
    <!-- 3. Ведётся работа — задача владельца 15.10.2026 (план abstract-
         noodling-pelican.md): вся карточка открывает список ВСЕХ закупок
         «Ведётся работа и дальше» (kind='all', StageFeoDrillDialog сам делит
         на товары/услуги), подсветка дерева остаётся (onKpiCardClick). Подпись
         «заказано … + договоры без заказа …» УБРАНА (владелец: «этого не
         надо, это в других карточках есть»). -->
    <v-tooltip location="bottom" text="включает заказанные, поставленные и оплаченные">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="kpi-card kpi-work" :class="kpi.kpiCardClass('work')" @click="openStageAll('work')">
          <div class="kpi-icon-box"><v-icon icon="mdi-progress-wrench" size="26" /></div>
          <div class="kpi-body">
            <div class="kpi-value">{{ formatCurrency(isPayrollOnly ? (payrollOnlyValue('work') ?? 0) : kpiSubAnim_work) }}</div>
            <div class="kpi-label">Ведётся работа</div>
            <div v-if="isSplit && !isPayrollOnly" class="kpi-split-rows" @click.stop>
              <template v-if="splitRowsFor('work')">
                <div v-for="row in splitRowsFor('work')" :key="row.kind" class="kpi-split-row"
                  :class="{ 'kpi-split-row-clickable': hasStageDrill('work'), 'kpi-split-row-active': hasStageDrill('work') && isActiveTypeRow('work', row.kind), 'kpi-split-row-neg': row.amount < -0.5 }"
                  @click="hasStageDrill('work') && onTypeRowClick('work', row.kind)">
                  <span class="kpi-split-dot" :class="'kpi-split-dot-' + row.kind" />
                  <span class="kpi-split-text">{{ row.label }} {{ formatCurrency(Math.abs(row.amount)) }}</span>
                </div>
              </template>
              <div v-else class="kpi-split-loading text-caption">загрузка по типам…</div>
            </div>
          </div>
        </div>
      </template>
    </v-tooltip>
    <!-- 4. Заказано -->
    <v-tooltip location="bottom" text="включает поставленные и оплаченные">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="kpi-card kpi-ordered" :class="kpi.kpiCardClass('ordered')" @click="openStageAll('ordered')">
          <div class="kpi-icon-box"><v-icon icon="mdi-cart-check" size="26" /></div>
          <div class="kpi-body">
            <div class="kpi-value">{{ formatCurrency(isPayrollOnly ? (payrollOnlyValue('ordered') ?? 0) : kpiSubAnim_ordered) }}</div>
            <div class="kpi-label">Заказано</div>
            <div v-if="isSplit && !isPayrollOnly" class="kpi-split-rows" @click.stop>
              <template v-if="splitRowsFor('ordered')">
                <div v-for="row in splitRowsFor('ordered')" :key="row.kind" class="kpi-split-row"
                  :class="{ 'kpi-split-row-clickable': hasStageDrill('ordered'), 'kpi-split-row-active': hasStageDrill('ordered') && isActiveTypeRow('ordered', row.kind), 'kpi-split-row-neg': row.amount < -0.5 }"
                  @click="hasStageDrill('ordered') && onTypeRowClick('ordered', row.kind)">
                  <span class="kpi-split-dot" :class="'kpi-split-dot-' + row.kind" />
                  <span class="kpi-split-text">{{ row.label }} {{ formatCurrency(Math.abs(row.amount)) }}</span>
                </div>
              </template>
              <div v-else class="kpi-split-loading text-caption">загрузка по типам…</div>
            </div>
          </div>
        </div>
      </template>
    </v-tooltip>
    <!-- 5. Заключено договоров — клик открывает список договоров (квик-план
         06.10.2026, sleepy-fluttering-walrus.md, п.2), не подсветку дерева
         ФЭО, как у остальных карточек (openContractsDrill ниже). -->
    <v-tooltip location="bottom" text="суммарная стоимость заключённых договоров — клик открывает список">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="kpi-card kpi-contracts" @click="openContractsDrill">
          <div class="kpi-icon-box"><v-icon icon="mdi-file-sign" size="26" /></div>
          <div class="kpi-body">
            <div class="kpi-value">{{ formatCurrency(isPayrollOnly ? (payrollOnlyValue('contracts') ?? 0) : kpiSubAnim_contracts) }}</div>
            <div class="kpi-label">Заключено договоров</div>
            <!-- Задача 3 (владелец, 04.10.2026): остаток помесячных платежей
                 по уже заключённым помесячным договорам до конца года —
                 готовое поле бэкенда (monthly_future_to_year_end), см.
                 SubsidyRow в composables/subsidies/types.ts. Кликабельна
                 (владелец, 15.10.2026, план abstract-noodling-pelican.md) —
                 раскрытое дерево договор → помесячные платежи, MonthlyFutureTreeDialog,
                 metric=monthly_future (backend/app/services/monthly_future_payments.py). -->
            <div v-if="!hidePendingAndCeilingNotes && monthlyFutureToYearEnd > 0" class="kpi-sub-note kpi-sub-note-clickable text-caption text-medium-emphasis"
              @click.stop="cardDrills.openMonthlyTree('monthly_future')">
              из них ещё уйдёт помесячно до конца года: {{ formatCurrency(monthlyFutureToYearEnd) }}
            </div>
            <div v-if="isSplit && !isPayrollOnly" class="kpi-split-rows" @click.stop>
              <template v-if="splitRowsFor('contracts')">
                <div v-for="row in splitRowsFor('contracts')" :key="row.kind" class="kpi-split-row"
                  :class="{ 'kpi-split-row-clickable': hasStageDrill('contracts'), 'kpi-split-row-active': hasStageDrill('contracts') && isActiveTypeRow('contracts', row.kind), 'kpi-split-row-neg': row.amount < -0.5 }"
                  @click="hasStageDrill('contracts') && onTypeRowClick('contracts', row.kind)">
                  <span class="kpi-split-dot" :class="'kpi-split-dot-' + row.kind" />
                  <span class="kpi-split-text">{{ row.label }} {{ formatCurrency(Math.abs(row.amount)) }}</span>
                </div>
              </template>
              <div v-else class="kpi-split-loading text-caption">загрузка по типам…</div>
            </div>
          </div>
        </div>
      </template>
    </v-tooltip>
    <!-- 6. Поставлено -->
    <v-tooltip location="bottom" text="включает оплаченные">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="kpi-card kpi-delivered" :class="kpi.kpiCardClass('delivered')" @click="openStageAll('delivered')">
          <div class="kpi-icon-box"><v-icon icon="mdi-truck-check" size="26" /></div>
          <div class="kpi-body">
            <div class="kpi-value">{{ formatCurrency(isPayrollOnly ? (payrollOnlyValue('delivered') ?? 0) : kpiSubAnim_delivered) }}</div>
            <div class="kpi-label">Поставлено</div>
            <div v-if="isSplit && !isPayrollOnly" class="kpi-split-rows" @click.stop>
              <template v-if="splitRowsFor('delivered')">
                <div v-for="row in splitRowsFor('delivered')" :key="row.kind" class="kpi-split-row"
                  :class="{ 'kpi-split-row-clickable': hasStageDrill('delivered'), 'kpi-split-row-active': hasStageDrill('delivered') && isActiveTypeRow('delivered', row.kind), 'kpi-split-row-neg': row.amount < -0.5 }"
                  @click="hasStageDrill('delivered') && onTypeRowClick('delivered', row.kind)">
                  <span class="kpi-split-dot" :class="'kpi-split-dot-' + row.kind" />
                  <span class="kpi-split-text">{{ row.label }} {{ formatCurrency(Math.abs(row.amount)) }}</span>
                </div>
              </template>
              <div v-else class="kpi-split-loading text-caption">загрузка по типам…</div>
            </div>
          </div>
        </div>
      </template>
    </v-tooltip>
    <!-- 7. Поставлено, не оплачено -->
    <v-tooltip location="bottom" text="поставлено, но оплата ещё не прошла">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="kpi-card kpi-delivered_unpaid" :class="kpi.kpiCardClass('delivered_unpaid')" @click="openStageAll('delivered_unpaid')">
          <div class="kpi-icon-box"><v-icon icon="mdi-truck-alert" size="26" /></div>
          <div class="kpi-body">
            <div class="kpi-value">{{ formatCurrency(isPayrollOnly ? (payrollOnlyValue('delivered_unpaid') ?? 0) : kpiSubAnim_delivered_unpaid) }}</div>
            <div class="kpi-label">Поставлено, не оплачено</div>
            <div v-if="isSplit && !isPayrollOnly" class="kpi-split-rows" @click.stop>
              <template v-if="splitRowsFor('delivered_unpaid')">
                <div v-for="row in splitRowsFor('delivered_unpaid')" :key="row.kind" class="kpi-split-row"
                  :class="{ 'kpi-split-row-clickable': hasStageDrill('delivered_unpaid'), 'kpi-split-row-active': hasStageDrill('delivered_unpaid') && isActiveTypeRow('delivered_unpaid', row.kind), 'kpi-split-row-neg': row.amount < -0.5 }"
                  @click="hasStageDrill('delivered_unpaid') && onTypeRowClick('delivered_unpaid', row.kind)">
                  <span class="kpi-split-dot" :class="'kpi-split-dot-' + row.kind" />
                  <span class="kpi-split-text">{{ row.label }} {{ formatCurrency(Math.abs(row.amount)) }}</span>
                </div>
              </template>
              <div v-else class="kpi-split-loading text-caption">загрузка по типам…</div>
            </div>
          </div>
        </div>
      </template>
    </v-tooltip>
    <!-- 8. Оплачено -->
    <v-tooltip location="bottom" :disabled="true">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="kpi-card kpi-paid"
          :class="[kpi.kpiCardClass('paid'), paidOverDeliveredTotal > 0.5 ? 'kpi-over' : (paidHasDiscrepancy ? 'kpi-paid-discrepancy' : '')]"
          @click="kpi.onKpiCardClick('paid'); cardDrills.openMetric('paid_declared')">
          <div class="kpi-icon-box"><v-icon icon="mdi-cash-check" size="26" /></div>
          <div class="kpi-body">
            <!-- Решение владельца (06.10.2026, переигран порядок карточки):
                 ГЛАВНОЕ крупное число снова «по отметке сотрудников»
                 (paid_declared) — именно эта запись у исполнителей, выписка
                 часто ещё не подтверждена/заведена. «Подтверждено выпиской» и
                 расхождение — строками ниже, тем же порядком и той же
                 разбивкой товары/услуги, что раньше показывались у главного
                 числа (ничего не пересчитывается — только порядок строк).
                 Задача владельца 15.10.2026 (план abstract-noodling-pelican.md):
                 крупное число/чипы → MetricDrillDialog paid_declared[/kind],
                 «подтверждено выпиской» → paid_confirmed (своя точка входа,
                 @click.stop — не триггерит клик карточки). -->
            <div class="kpi-value">{{ formatCurrency(isPayrollOnly ? (paidDeclaredByKind.payroll || 0) : kpiSubAnim_paid) }}</div>
            <div class="kpi-label">Оплачено</div>
            <div class="kpi-paid-dual">
              <!-- Задача 3 (владелец, 06.10.2026): кружки-маркеры товары/услуги —
                   тот же приём, что у остальных карточек (kpi-split-dot-*).
                   Скрыты в «Только ФОТ» (владелец, 23.10.2026) — главное число
                   карточки уже = ФОТ, смешивать с товарами/услугами не нужно. -->
              <div v-if="!isPayrollOnly" class="kpi-paid-dual-sub kpi-paid-dual-sub-dots">
                <span class="kpi-paid-dual-chip" @click.stop="cardDrills.openMetric('paid_declared', 'goods')"><span class="kpi-split-dot kpi-split-dot-goods" />тов. {{ formatCurrency(paidDeclaredByKind.goods) }}</span>
                <span class="kpi-paid-dual-chip" @click.stop="cardDrills.openMetric('paid_declared', 'services')"><span class="kpi-split-dot kpi-split-dot-services" />усл. {{ formatCurrency(paidDeclaredByKind.services) }}</span>
                <!-- ФОТ (задача владельца 21.10.2026, ХРО_2026) — третий чип,
                     только если сумма есть (та же видимость >0.5, что у
                     остальных карточек, см. splitRowsFor). -->
                <span v-if="Math.abs(paidDeclaredByKind.payroll || 0) > 0.5" class="kpi-paid-dual-chip" @click.stop="cardDrills.openMetric('paid_declared', 'payroll')"><span class="kpi-split-dot kpi-split-dot-payroll" />ФОТ {{ formatCurrency(paidDeclaredByKind.payroll || 0) }}</span>
                <!-- «без типа» (та же причина владельца — раньше эта сумма
                     в «Оплачено» вообще не была видна). -->
                <span v-if="Math.abs(paidDeclaredByKind.unspecified || 0) > 0.5" class="kpi-paid-dual-chip" @click.stop="cardDrills.openMetric('paid_declared', 'unspecified')"><span class="kpi-split-dot kpi-split-dot-unspecified" />без типа {{ formatCurrency(paidDeclaredByKind.unspecified || 0) }}</span>
              </div>
              <div class="kpi-paid-dual-row kpi-paid-dual-row-clickable" @click.stop="cardDrills.openMetric('paid_confirmed')">
                <span class="kpi-paid-dual-label">подтверждено выпиской:</span>
                <span class="kpi-paid-dual-amount">{{ formatCurrency(isPayrollOnly ? (paidConfirmedByKind.payroll || 0) : paidConfirmedTotal) }}</span>
              </div>
              <div v-if="!isPayrollOnly" class="kpi-paid-dual-sub kpi-paid-dual-sub-dots">
                <span class="kpi-paid-dual-chip" @click.stop="cardDrills.openMetric('paid_confirmed', 'goods')"><span class="kpi-split-dot kpi-split-dot-goods" />тов. {{ formatCurrency(paidConfirmedByKind.goods) }}</span>
                <span class="kpi-paid-dual-chip" @click.stop="cardDrills.openMetric('paid_confirmed', 'services')"><span class="kpi-split-dot kpi-split-dot-services" />усл. {{ formatCurrency(paidConfirmedByKind.services) }}</span>
                <span v-if="Math.abs(paidConfirmedByKind.payroll || 0) > 0.5" class="kpi-paid-dual-chip" @click.stop="cardDrills.openMetric('paid_confirmed', 'payroll')"><span class="kpi-split-dot kpi-split-dot-payroll" />ФОТ {{ formatCurrency(paidConfirmedByKind.payroll || 0) }}</span>
                <span v-if="Math.abs(paidConfirmedByKind.unspecified || 0) > 0.5" class="kpi-paid-dual-chip" @click.stop="cardDrills.openMetric('paid_confirmed', 'unspecified')"><span class="kpi-split-dot kpi-split-dot-unspecified" />без типа {{ formatCurrency(paidConfirmedByKind.unspecified || 0) }}</span>
              </div>
              <div
                v-if="!isPayrollOnly && paidHasDiscrepancy"
                class="kpi-paid-dual-row kpi-paid-dual-warn kpi-paid-dual-row-clickable"
                title="Нажмите, чтобы увидеть позиции расхождения и сопоставить их с банковской выпиской"
                @click.stop="paidDiscrepancyDialogVisible = true"
              >
                <span class="kpi-paid-dual-label">расхождение:</span>
                <span class="kpi-paid-dual-amount">{{ paidDiff >= 0 ? '+' : '−' }}{{ formatCurrency(Math.abs(paidDiff)) }}</span>
              </div>
              <!-- Задача (владелец, 07.10.2026, прод id=74 «ЛНР»): «должно прям
                   кричать» — последней строкой карточки, рядом с плашкой выше
                   (та же величина paidOverDeliveredTotal, Правило №6 — не
                   считаем здесь заново). @click.stop — не триггерит клик всей
                   карточки (kpi.onKpiCardClick('paid')). -->
              <div v-if="paidOverDeliveredTotal > 0.5" class="kpi-paid-dual-row kpi-paid-over-row" @click.stop="paidOverDeliveredDrillVisible = true">
                <span class="kpi-paid-dual-label">сверх поставленного:</span>
                <span class="kpi-paid-dual-amount">+{{ formatCurrency(paidOverDeliveredTotal) }}</span>
              </div>
            </div>
            <!-- Старые строки «товары 0 ₽ / услуги 0 ₽» (splitRowsFor('paid'),
                 статус-based widget.paid_goods/services) убраны 2026-10-06 —
                 дублировали и противоречили разбивке по выписке/отметке выше
                 (kpi-paid-dual-sub), которая теперь единственный источник
                 товары/услуги для «Оплачено» (ПРАВИЛО №6). -->
          </div>
        </div>
      </template>
    </v-tooltip>
    <!-- 9. Свободно -->
    <v-tooltip location="bottom" :disabled="true">
      <template #activator="{ props: tip }">
        <div v-bind="tip" class="kpi-card kpi-free"
          :class="[(feoEntered && freeDiffRounded < 0) ? 'kpi-over' : '', kpi.kpiCardClass('free')]"
          @click="openCardDrill('free', 'all')"
        >
          <div class="kpi-icon-box"><v-icon icon="mdi-cash-lock-open" size="26" /></div>
          <div class="kpi-body">
            <!-- Решение владельца 07.10.2026 — та же причина, что у «Бюджет
                 (ФЭО)» выше: без введённого ФЭО «Свободно»/«Превышение» не
                 посчитать (budget − planned с budget=0 — ложное превышение). -->
            <template v-if="feoEntered">
              <div class="kpi-value">{{ formatCurrency(Math.abs(isPayrollOnly ? (payrollOnlyValue('free') ?? 0) : kpiSubAnim_free)) }}</div>
              <div class="kpi-label">{{ (isPayrollOnly ? (payrollOnlyValue('free') ?? 0) : freeDiffRounded) < 0 ? 'Превышение' : 'Свободно' }}</div>
              <div v-if="isSplit && !isPayrollOnly" class="kpi-split-rows" @click.stop>
                <template v-if="splitRowsFor('free')">
                  <div v-for="row in splitRowsFor('free')" :key="row.kind" class="kpi-split-row kpi-split-row-clickable"
                    :class="{ 'kpi-split-row-neg': row.amount !== null && row.amount < 0 }"
                    @click="openCardDrill('free', row.kind)">
                    <span class="kpi-split-dot" :class="'kpi-split-dot-' + row.kind" />
                    <!-- row.amount === null — бюджет ФЭО по этому типу не введён
                         (решение владельца 06.10.2026): показываем «нет данных»,
                         НЕ считаем превышение из нуля бюджета (см. splitRowsFor). -->
                    <span class="kpi-split-text">{{ row.label }}: {{ row.amount === null ? 'нет данных по типу (бюджет ФЭО не разбит)' : ((row.amount < 0 ? 'превышение' : 'свободно') + ' ' + formatCurrency(Math.abs(row.amount))) }}</span>
                  </div>
                </template>
                <div v-else class="kpi-split-loading text-caption">загрузка по типам…</div>
              </div>
            </template>
            <template v-else>
              <div class="kpi-value text-medium-emphasis">ФЭО не введено</div>
              <div class="kpi-label">Свободно</div>
            </template>
          </div>
        </div>
      </template>
    </v-tooltip>
    <!-- 10-11. «Можно перераспределить» / «Экономия по закупкам» — квик-план
         2026-10-02, вынесены в отдельный компонент (Правило №5 — этот файл уже
         > 500 строк). -->
    <SubsidyMoneyCards :subsidy="ctx.selectedSubsidy.value" :is-split="isSplit" />
  </div>
  </KpiRecalcOverlay>

  <!-- Раздел E1 (план ancient-prancing-music.md, 21.09): два новых контроля
       превышения ПО ТИПУ на уровне субсидии целиком (независимые от «план над
       ФЭО»/«ТЗ над плановой позицией») — величины/approval/действия из
       composables/subsidies/useFeoTreeExcess.ts::typeExcessFor(null, kind) и
       компании (тот же источник и та же логика, что и FeoTreeRow.vue на
       уровне категории — node=null здесь означает уровень субсидии, см. её
       докстринг). Правило №6 — не дублировать GET/POST/decide/карту согласований. -->
  <div v-if="isSplit && !isPayrollOnly" class="kpi-type-excess-block">
    <template v-for="tk in feoTreeExcess.typeExcessKindDefs" :key="tk.kind">
      <div v-if="feoTreeExcess.typeExcessFor(null, tk.kind)" class="kpi-type-excess-row">
        <template v-if="feoTreeExcess.typeExcessFor(null, tk.kind)!.approval?.status === 'pending'">
          <!-- Жалоба владельца 06.10.2026: «предлагается подтвердить
               превышение, при этом я не могу посмотреть что это за
               превышение» — чип кликабелен (раскрывает дерево + стрелки,
               excessDrilldown.activate), и рядом с кнопками решения — «Где?»
               как явная вторая точка входа (Правило №6: один activate(), не
               два механизма поиска виновника). -->
          <v-tooltip location="top" text="Показать, где превышение">
            <template #activator="{ props: whereTip }">
              <v-chip v-bind="whereTip" size="x-small" color="orange" variant="flat" class="kpi-type-excess-chip-clickable" @click="excessDrilldown.activate(tk.kind)">
                <v-icon icon="mdi-crosshairs-gps" size="12" start />
                согласование: {{ tk.label }} на {{ formatCurrency(feoTreeExcess.typeExcessFor(null, tk.kind)!.amount) }} · на согласовании у: {{ feoTreeExcess.typeExcessPendingNames(null, tk.kind) || '—' }}
              </v-chip>
            </template>
          </v-tooltip>
          <v-btn size="x-small" variant="text" color="orange-darken-2" prepend-icon="mdi-crosshairs-gps"
            @click="excessDrilldown.activate(tk.kind)"
          >Где?</v-btn>
          <template v-if="feoTreeExcess.typeExcessMyPendingStep(null, tk.kind) && feoTreeExcess.typeExcessFor(null, tk.kind)!.approval?.can_decide">
            <v-btn size="x-small" variant="tonal" color="success"
              :loading="feoTreeExcess.typeExcessDecideLoading.value === feoTreeExcess.typeExcessKey(null, tk.kind)"
              @click="feoTreeExcess.decideTypeExcess(null, tk.kind, 'approved')"
            >Одобрить</v-btn>
            <v-btn size="x-small" variant="tonal" color="error"
              :loading="feoTreeExcess.typeExcessDecideLoading.value === feoTreeExcess.typeExcessKey(null, tk.kind)"
              @click="feoTreeExcess.decideTypeExcess(null, tk.kind, 'rejected')"
            >Отклонить</v-btn>
          </template>
          <div v-else-if="feoTreeExcess.typeExcessMyPendingStep(null, tk.kind) && !feoTreeExcess.typeExcessFor(null, tk.kind)!.approval?.can_decide" class="text-caption text-medium-emphasis" style="width:100%">
            Решение по превышению принимают только уполномоченные (владелец/финансист). Обратитесь к ним — согласовывать может не любой назначенный.
          </div>
        </template>
        <template v-else-if="feoTreeExcess.typeExcessFor(null, tk.kind)!.approved">
          <v-chip size="x-small" color="grey" variant="flat" class="kpi-type-excess-chip-clickable" @click="excessDrilldown.activate(tk.kind)">
            <v-icon icon="mdi-crosshairs-gps" size="12" start />
            {{ tk.label }} на {{ formatCurrency(feoTreeExcess.typeExcessFor(null, tk.kind)!.amount) }} · согласовано · {{ feoTreeExcess.typeExcessResolvedByName(null, tk.kind) }}{{ feoTreeExcess.typeExcessResolvedDate(null, tk.kind) ? ' · ' + feoTreeExcess.typeExcessResolvedDate(null, tk.kind) : '' }}
          </v-chip>
        </template>
        <template v-else-if="feoTreeExcess.typeExcessFor(null, tk.kind)!.approval?.status === 'rejected'">
          <v-chip size="x-small" color="red" variant="flat" class="kpi-type-excess-chip-clickable" @click="excessDrilldown.activate(tk.kind)">
            <v-icon icon="mdi-crosshairs-gps" size="12" start />
            {{ tk.label }} — отклонено{{ feoTreeExcess.typeExcessFor(null, tk.kind)!.approval?.comment ? ': ' + feoTreeExcess.typeExcessFor(null, tk.kind)!.approval!.comment : '' }}
          </v-chip>
          <v-btn size="x-small" variant="text" color="red-darken-1" prepend-icon="mdi-crosshairs-gps"
            @click="excessDrilldown.activate(tk.kind)"
          >Где?</v-btn>
          <v-btn size="x-small" variant="tonal" color="red"
            :loading="feoTreeExcess.typeExcessRequestLoading.value === feoTreeExcess.typeExcessKey(null, tk.kind)"
            @click="feoTreeExcess.requestTypeExcessApproval(null, tk.kind)"
          >Согласовать</v-btn>
        </template>
        <template v-else>
          <v-tooltip location="top" text="Показать, где превышение">
            <template #activator="{ props: whereTip }">
              <v-chip v-bind="whereTip" size="x-small" color="red" variant="flat" class="kpi-type-excess-chip-clickable" @click="excessDrilldown.activate(tk.kind)">
                <v-icon icon="mdi-crosshairs-gps" size="12" start />
                {{ tk.label }} на {{ formatCurrency(feoTreeExcess.typeExcessFor(null, tk.kind)!.amount) }} — требуется согласование
              </v-chip>
            </template>
          </v-tooltip>
          <v-btn size="x-small" variant="text" color="red-darken-1" prepend-icon="mdi-crosshairs-gps"
            @click="excessDrilldown.activate(tk.kind)"
          >Где?</v-btn>
          <v-btn size="x-small" variant="tonal" color="red"
            :loading="feoTreeExcess.typeExcessRequestLoading.value === feoTreeExcess.typeExcessKey(null, tk.kind)"
            @click="feoTreeExcess.requestTypeExcessApproval(null, tk.kind)"
          >Согласовать</v-btn>
        </template>
      </div>
    </template>
  </div>

  <!-- Панель навигации по найденным статьям-виновникам (задание владельца
       06.10.2026) — отдельный компонент (Правило №5), сам решает, показывать
       ли себя (activeKind). -->
  <ExcessDrilldownBar />

  <!-- Владелец (2026-08-30): предупреждение «сумма заказанного приближается
       к потолку субсидии» — потолок = calculate_budget_from_categories
       (тот же источник, что и жёсткий гейт PLAN_OVER_SUBSIDY_CEILING),
       заказано = разовые/авансовые/рамочные закупки в статусах Заказано+
       И ежемесячные платежи ВЕСЬ график целиком (см. app/services/feo_plan.py). -->
  <v-alert
    v-if="ctx.selectedSubsidy.value?.ceiling_exceeded || ctx.selectedSubsidy.value?.ceiling_near_warning"
    :type="ctx.selectedSubsidy.value?.ceiling_exceeded ? 'error' : 'warning'"
    density="compact"
    variant="tonal"
    class="mb-3"
    icon="mdi-alert-octagon-outline"
  >
    {{ ctx.selectedSubsidy.value?.ceiling_exceeded ? 'Потолок субсидии превышен: ' : 'Приближение к потолку субсидии: ' }}
    заказано {{ formatCurrency(ctx.selectedSubsidy.value?.ceiling_committed_total || 0) }}
    из потолка {{ formatCurrency(ctx.selectedSubsidy.value?.ceiling_total || 0) }}
    — это {{ ctx.selectedSubsidy.value?.ceiling_committed_percent }}%
    (порог предупреждения {{ ctx.selectedSubsidy.value?.ceiling_warn_percent }}%).
  </v-alert>
  <!-- Квик-план 2026-10-02 («Деньги субсидии», PLAN.md п.4): статистика по
       способу закупки для ТЕКУЩЕЙ субсидии — тот же компонент/composable,
       что и на дашборде (Правило №6), с subsidy_id вместо «без фильтра». -->
  <EconomyByMethodTable v-if="ctx.selectedId.value" class="mb-4"
    :rows="economyByMethod.rows.value" :loading="economyByMethod.loading.value" :format-currency="formatCurrency" />
  <!-- Подсказка активной KPI-метрики -->
  <div v-if="kpi.activeKpi.value" class="feo-kpi-banner">
    <v-icon icon="mdi-filter-variant" size="16" color="#fb923c" />
    <span v-if="!ctx.plannedItemsLoaded.value">загрузка состава…</span>
    <span v-else-if="kpi.kpiHasMatches.value">{{ KPI_LABELS[kpi.activeKpi.value!] }}</span>
    <span v-else>в дереве ФЭО нечего подсвечивать: {{ KPI_EMPTY_REASONS[kpi.activeKpi.value!] }}</span>
    <v-btn size="x-small" variant="text" color="primary" class="ml-auto" @click="kpi.resetKpi">Сбросить</v-btn>
  </div>

  <!-- Раздел C1: та же расшифровка по клику, что и на дашборде — один диалог,
       для карточки субсидии всегда одна субсидия в scope (managed, subsidy_ids
       = [текущая] всегда, не условно — владелец: «карточка субсидии — scope=
       managed&subsidy_ids=<текущая>»). Позиции диалог грузит сам через
       GET /dashboard/type-drill — allPurchases/subsidies здесь больше не нужны
       в режиме typeKind (единственный режим этого экрана). -->
  <StageFeoDrillDialog
    :visible="cardDrills.stageDrillVisible.value"
    :title="cardDrills.stageDrillTitle.value"
    :stage-statuses="cardDrills.stageDrillStatuses.value"
    :all-purchases="[]"
    :subsidy-ids="drillSubsidyIds"
    :subsidies="drillSubsidies"
    :effective-price="purchaseEffectivePrice"
    :status-label-map="STATUS_LABELS"
    :status-color-map="STATUS_COLORS"
    :type-kind="cardDrills.stageDrillTypeKind.value"
    :stage-key="cardDrills.stageDrillStageKey.value"
    scope="managed"
    :type-drill-subsidy-ids="drillSubsidyIds"
    @close="cardDrills.closeStageDrill()"
    @row-click="(id) => { cardDrills.closeStageDrill(); ctx.router.push(`/orders/${id}/edit`) }"
  />

  <!-- Квик-план 06.10.2026 (sleepy-fluttering-walrus.md, п.2): карточка
       «Заключено договоров» — отдельный диалог со списком ДОГОВОРОВ (не
       позиций закупок), см. ContractsDrillDialog.vue. -->
  <ContractsDrillDialog
    :visible="cardDrills.contractsDrillVisible.value"
    :subsidy-id="ctx.selectedId.value"
    scope="managed"
    @close="cardDrills.contractsDrillVisible.value = false"
  />

  <!-- Задача 2-3 (владелец, 07.10.2026, план .planning/quick/2026-10-07-dnr-
       feo-cards/PLAN.md): «из чего сложено» число карточек «Бюджет (ФЭО)» /
       «Запланировано» / «Свободно» — GET /subsidies/{id}/card-drill, см. её
       докстринг (Правило №6, одна формула и у карточки, и у окна). -->
  <FeoCardDrillDialog
    :visible="cardDrills.cardDrillVisible.value"
    :subsidy-id="ctx.selectedId.value"
    :card="cardDrills.cardDrillCard.value"
    :kind="cardDrills.cardDrillKind.value"
    :payroll-view="kpiPrefs.payrollView.value"
    @close="cardDrills.cardDrillVisible.value = false"
  />

  <!-- НОВЫЕ окна (владелец, 15.10.2026, план abstract-noodling-pelican.md,
       п.8): MetricDrillDialog — список по GET /dashboard/metric-drill
       (оплачено/хотелось бы/скорее всего/остаток/экономия); MonthlyFutureTreeDialog
       — дерево договор → помесячные платежи («Заключено»/«Можно
       перераспределить»). Состояние — useCardDrills.ts (cardDrills выше). -->
  <MetricDrillDialog
    :visible="cardDrills.metricDrillVisible.value"
    :subsidy-id="ctx.selectedId.value"
    :metric="cardDrills.metricDrillMetric.value"
    :kind="cardDrills.metricDrillKind.value"
    scope="managed"
    @close="cardDrills.metricDrillVisible.value = false"
    @row-click="(id) => { cardDrills.metricDrillVisible.value = false; ctx.router.push(`/orders/${id}/edit`) }"
  />
  <MonthlyFutureTreeDialog
    :visible="cardDrills.monthlyFutureVisible.value"
    :subsidy-id="ctx.selectedId.value"
    :metric="cardDrills.monthlyFutureMetric.value"
    scope="managed"
    @close="cardDrills.monthlyFutureVisible.value = false"
  />

  <!-- Плашка «Оплачено больше, чем поставлено» (07.10.2026) — список
       закупок, клик по строке открывает закупку, как у остальных drill. -->
  <PaidOverDeliveredDrillDialog
    :visible="paidOverDeliveredDrillVisible"
    :subsidy-id="ctx.selectedId.value"
    scope="managed"
    @close="paidOverDeliveredDrillVisible = false"
    @row-click="(id) => { paidOverDeliveredDrillVisible = false; ctx.router.push(`/orders/${id}/edit`) }"
  />

  <PaidDiscrepancyReconcileDialog
    :visible="paidDiscrepancyDialogVisible"
    :subsidy-id="ctx.selectedId.value"
    @close="paidDiscrepancyDialogVisible = false"
    @reconciled="onPaidDiscrepancyReconciled"
  />

  <!-- Задача владельца (13.10.2026, строки «экономия»/«превышение (согласовано)»
       раскладки карточки «Запланировано» — шаг 1 плана humble-stirring-
       emerson.md, 23.10.2026) — окно «Перерасход/экономия по заказам» по
       клику на любую из этих двух строк (см. subsidyOrderEconomyItemsTotal/
       subsidyOrderOverspendItemsTotal выше), без category-фильтра — вся
       субсидия. -->
  <OrderSubstitutionDialog
    :visible="orderSubstitutionDialogVisible"
    :subsidy-id="ctx.selectedId.value"
    @close="orderSubstitutionDialogVisible = false"
    @open-purchase="(id) => { orderSubstitutionDialogVisible = false; ctx.router.push(`/orders/${id}/edit`) }"
  />
  <!-- Диалог позиций превышения бюджета ФЭО (владелец, 04.11) -->
  <v-dialog v-model="planExcessDialogVisible" max-width="680">
    <v-card>
      <v-card-title class="d-flex align-center justify-space-between pb-1">
        <span class="text-h6" style="color:#DC2626">Превышение бюджета ФЭО</span>
        <v-btn icon="mdi-close" variant="text" size="small" @click="planExcessDialogVisible = false" />
      </v-card-title>
      <v-card-subtitle class="pt-0">
        План превышает финансирование по ФЭО на <strong>{{ formatCurrency(planOverBudgetDiff) }}</strong>. Позиции и категории, вызвавшие превышение:
      </v-card-subtitle>
      <v-card-text class="pt-2">
        <div v-if="!planExcessDialogRows.length" class="text-caption text-medium-emphasis py-4 text-center">
          Нет отдельных позиций-виновников — превышение распределено по категориям.
        </div>
        <div v-else class="d-flex flex-column ga-2">
          <div
            v-for="(row, idx) in planExcessDialogRows"
            :key="idx"
            class="pa-3 rounded border"
            style="background:#FFF5F5;border-color:#FCA5A5 !important"
          >
            <div class="d-flex align-start justify-space-between ga-2">
              <div style="min-width:0;flex:1">
                <div class="text-caption text-medium-emphasis" style="line-height:1.2;margin-bottom:2px">
                  <v-icon icon="mdi-folder-outline" size="14" class="mr-1" />{{ row.path }}
                </div>
                <div class="font-weight-bold text-body-2" style="color:#1E293B">
                  {{ row.itemName }}
                </div>
                <div v-if="row.purchaseNumber || row.purchaseId" class="text-caption text-medium-emphasis mt-1">
                  Закупка: № {{ row.purchaseNumber || row.purchaseId }}
                </div>
              </div>
              <div class="text-right">
                <div class="font-weight-bold" style="color:#DC2626;font-size:14px;white-space:nowrap">
                  +{{ formatCurrency(row.amount) }}
                </div>
                <div class="d-flex align-center justify-end ga-1 mt-2">
                  <v-btn
                    size="x-small"
                    color="primary"
                    variant="tonal"
                    prepend-icon="mdi-crosshairs-gps"
                    @click="showExcessInTree(row)"
                  >
                    Показать в дереве
                  </v-btn>
                  <v-btn
                    v-if="row.purchaseId"
                    size="x-small"
                    color="secondary"
                    variant="outlined"
                    prepend-icon="mdi-open-in-new"
                    @click="openExcessPurchase(row.purchaseId)"
                  >
                    Закупка
                  </v-btn>
                </div>
              </div>
            </div>
          </div>
        </div>
      </v-card-text>
      <v-card-actions class="px-4 pb-4 pt-1">
        <v-btn
          color="error"
          variant="tonal"
          prepend-icon="mdi-format-list-bulleted"
          @click="highlightAllExcessInTree"
        >
          Подсветить все в дереве
        </v-btn>
        <v-spacer />
        <v-btn variant="text" @click="planExcessDialogVisible = false">
          Закрыть
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useAnimatedNumber } from '@/composables/useAnimatedNumber'
import { KPI_LABELS, KPI_EMPTY_REASONS } from '@/constants/kpiMetrics'
import { apiFetch } from '@/api'
import { formatCurrency, roundMoney } from '@/composables/subsidies/format'
import { useSubsidyDetailCtx } from '@/composables/subsidies/useSubsidyDetail'
import { useKpiDrilldown } from '@/composables/subsidies/useKpiDrilldown'
// useFeoTreeExcess() без аргумента — переиспользует singleton, построенный
// SubsidiesView.vue раньше (см. её докстринг про порядок монтирования):
// typeExcessFor(null, kind)/requestTypeExcessApproval/decideTypeExcess и т.п.
// уже реализуют GET/POST/decide согласования по типу — второй раз этот
// механизм здесь не заводится (Правило №6).
import { useFeoTreeExcess } from '@/composables/subsidies/useFeoTreeExcess'
// «Где превышение» (жалоба владельца 06.10.2026: «не могу посмотреть что это
// за превышение... чтобы раскрылась субсидия и стрелочки привели к каждому
// пункту») — singleton уже построен SubsidiesView.vue с ctx, здесь
// переиспользуется без аргумента (тот же приём, что у useFeoTreeExcess()
// выше).
import { useExcessDrilldown, totalPlanOverFeoTargetIds } from '@/composables/subsidies/useExcessDrilldown'
// Шаг доработки (владелец, 23.10.2026) — тот же источник «на согласовании»,
// что у PendingExcessNote.vue (ПРАВИЛО №6, не вторая формула), нужен здесь
// для текста красной строки «план выше ФЭО» (planCeilingNoteText ниже).
import { usePendingExcessTotal } from '@/composables/subsidies/usePendingExcessTotal'
import { planCeilingNote } from '@/utils/planCeilingNote'
import { useKpiPrefs } from '@/composables/useKpiPrefs'
// Индикатор «карточки пересчитываются» (владелец, 23.10.2026, доп.) — общий
// singleton с дашбордом/переключателями (Правило №6, useKpiRecalc.ts).
import { useKpiRecalc } from '@/composables/useKpiRecalc'
import KpiRecalcOverlay from '@/components/KpiRecalcOverlay.vue'
import KpiRecalcBadge from '@/components/KpiRecalcBadge.vue'
import KpiPayrollViewToggle from '@/components/subsidies/KpiPayrollViewToggle.vue'
import NotStartedPlanBanner from '@/components/subsidies/NotStartedPlanBanner.vue'
import { payrollOnlyFromByKind, payrollOnlyFree } from '@/utils/kpiPayrollOnly'
import {
  KIND_LABELS, KIND_SHORT_LABELS, KPI_STAGE_CUMULATIVE_STATUSES, KPI_STAGE_LABELS, hasStageDrill,
  type ItemTypeKind,
} from '@/utils/itemTypeKind'
import { STATUS_LABELS, STATUS_COLORS } from '@/composables/dashboard/dashboardStatusMaps'
import { purchaseEffectivePrice } from '@/composables/dashboard/dashboardFormat'
import StageFeoDrillDialog from '@/components/StageFeoDrillDialog.vue'
import SubsidyMoneyCards from '@/components/subsidies/SubsidyMoneyCards.vue'
import ContractsDrillDialog from '@/components/subsidies/ContractsDrillDialog.vue'
import FeoCardDrillDialog from '@/components/subsidies/FeoCardDrillDialog.vue'
import PaidOverDeliveredDrillDialog from '@/components/subsidies/PaidOverDeliveredDrillDialog.vue'
import PaidDiscrepancyReconcileDialog from '@/components/subsidies/PaidDiscrepancyReconcileDialog.vue'
import OrderSubstitutionDialog from '@/components/subsidies/OrderSubstitutionDialog.vue'
import MetricDrillDialog from '@/components/subsidies/MetricDrillDialog.vue'
import MonthlyFutureTreeDialog from '@/components/subsidies/MonthlyFutureTreeDialog.vue'
import PendingExcessNote from '@/components/subsidies/PendingExcessNote.vue'
import EconomyByMethodTable from '@/components/dashboard/EconomyByMethodTable.vue'
import ExcessDrilldownBar from '@/components/subsidies/ExcessDrilldownBar.vue'
import { useEconomyByMethod } from '@/composables/dashboard/useEconomyByMethod'
import { useFundingSources } from '@/composables/subsidies/useFundingSources'
import { useCardDrills } from '@/composables/subsidies/useCardDrills'

const ctx = useSubsidyDetailCtx()
const funding = useFundingSources()
const kpi = useKpiDrilldown(ctx)
const feoTreeExcess = useFeoTreeExcess()
const excessDrilldown = useExcessDrilldown()
const kpiPrefs = useKpiPrefs()
const kpiRecalc = useKpiRecalc()
const isSplit = computed(() => kpiPrefs.kpiTypeSplit.value === 'split')
// «Всё / Только закупки / Только ФОТ» (владелец, план payroll_view,
// 23.10.2026). "exclude" ничего не трогает здесь — бэкенд уже прислал числа
// без ФОТ (SubsidiesView.vue добавляет ?payroll_view=exclude в запрос,
// ПРАВИЛО №6, тот же scrub, что и для пользователя без права «Видеть ФОТ»).
// "only" — главное число каждой карточки подменяется её payroll-строкой из
// УЖЕ готовой разбивки (rawSplitFor/*_by_kind) функцией из отдельного файла
// (kpiPayrollOnly.ts, Правило №6 — не считаем здесь заново).
const isPayrollOnly = computed(() => kpiPrefs.payrollView.value === 'only')
const hidePendingAndCeilingNotes = computed(() => kpiPrefs.payrollView.value !== 'all')
/** Главное число карточки-этапа (budget/plan_schedule/work/ordered/contracts/
 * delivered/delivered_unpaid/paid) в режиме «Только ФОТ» — читает ТОТ ЖЕ
 * rawSplitFor(stage), что уже строит строки «товары/услуги/без типа» (не
 * вторая функция сбора данных, см. docstring у rawSplitFor выше), payroll
 * выбирает kpiPayrollOnly.ts. */
function payrollOnlyValue(stage: SplitStageKey): number | null {
  if (stage === 'free') {
    return payrollOnlyFree(ctx.selectedSubsidy.value as any)
  }
  return payrollOnlyFromByKind(rawSplitFor(stage))
}
// «ФЭО не введено» (владелец 07.10.2026, план .planning/quick/2026-10-07-dnr-
// feo-cards/PLAN.md шаг 1, решение №3 — budget_from_plan отменено) — единственный
// флаг, на который теперь опираются карточки «Бюджет (ФЭО)»/«Свободно»
// (SubsidyMoneyCards.vue читает тот же признак у «Можно перераспределить» через
// props.subsidy.redistributable == null с бэка, см. её докстринг — тот же
// источник, другая проверка, Правило №6). !== false — старые строки без этого
// поля (кэш/старый бэк) продолжают считаться «ФЭО введено».
const feoEntered = computed(() => ctx.selectedSubsidy.value?.feo_entered !== false)

// Квик-план 2026-10-02: «Экономия по способу закупки» для текущей субсидии —
// тот же composable, что и дашборд (Правило №6), с её id.
const economyByMethod = useEconomyByMethod({ subsidyId: ctx.selectedId })
watch(() => ctx.selectedId.value, (id) => { if (id) economyByMethod.load() }, { immediate: true })

// amount: null — «нет данных по типу» (решение владельца 06.10.2026, см.
// splitRowsFor('free') ниже) — пока только у карточки «Свободно».
interface SplitRow { kind: ItemTypeKind; label: string; amount: number | null }

const kpiSubTarget_budget            = computed(() => ctx.selectedBudget.value)
// Задача владельца (27.10.2026) — главное число карточки «Запланировано» =
// ПОЛНАЯ сумма всех плановых позиций (Σ позиций, без урезания до ФЭО
// статьи), то же число, что «Итого» в FeoCardDrillDialog (card='planned',
// kind='all') — см. useFeoTreeAmounts.ts::selectedPlannedFullTotal.
// ctx.selectedPlannedTotal (клэмп до ФЭО) больше НЕ питает эту карточку, но
// сам НЕ изменён — он остаётся источником для selectedFree/«Можно
// перераспределить»/контролей блокировки превышения (ПРАВИЛО №6, меняется
// только показ карточки).
const kpiSubTarget_plan_schedule     = computed(() => ctx.selectedPlannedFullTotal.value)
// Жёсткий потолок субсидии (задача владельца 15.10.2026, ФАДМ 2026_3:
// «Запланировано» 15 920 830 > «Бюджет (ФЭО)» 15 880 100, карточка никак не
// кричала) — готовое поле бэкенда (app.services.subsidy_ceiling через
// subsidy_money_summary.py, ПРАВИЛО №6, фронт не считает).
const planOverCeilingAmount = computed(() => ctx.selectedSubsidy.value?.plan_over_ceiling_amount ?? 0)
// Расхождение (координатор, 15.10.2026, стенд, субсидия 10695): potolok
// считает только статьи с ВВЕДЁННЫМ ФЭО (см. app.services.subsidy_ceiling),
// а карточки «Запланировано»/«Бюджет (ФЭО)» — по ВСЕМ статьям субсидии,
// поэтому план−бюджет карточек (520 332,70) может НЕ совпасть с
// over_amount потолка (115 690,70 — статьи без ФЭО не в счёт). Числа карточек
// уже отображаются (kpiSubTarget_plan_schedule/_budget) — здесь только
// сравниваем, не считаем заново (Правило №6). ±0.01 — та же защита от шума
// плавающей точки, что formatCurrency/roundMoney (format.ts).
const ceilingOverMatchesCards = computed(() =>
  Math.abs(planOverCeilingAmount.value - (kpiSubTarget_plan_schedule.value - kpiSubTarget_budget.value)) <= 0.01
)
const planOverBudgetDiff = computed(() => {
  const plan = isPayrollOnly.value ? (payrollOnlyValue('plan_schedule') ?? 0) : kpiSubTarget_plan_schedule.value
  const budget = isPayrollOnly.value ? (payrollOnlyValue('budget') ?? 0) : kpiSubTarget_budget.value
  const diff = roundMoney(plan - budget)
  if (budget > 0 && diff > 0.005) return diff
  if (planOverCeilingAmount.value > 0.005) return roundMoney(planOverCeilingAmount.value)
  if (pendingExcessForCeilingNote.total.value > 0.005) return roundMoney(pendingExcessForCeilingNote.total.value)
  return 0
})
const isPlanOverBudget = computed(() => planOverBudgetDiff.value > 0.005)
// Шаг доработки (владелец, 23.10.2026) — три случая текста красной строки
// (см. docstring frontend/src/utils/planCeilingNote.ts): план карточки уже
// выше бюджета / план+«на согласовании» вместе превысят бюджет / статьи без
// ФЭО не входят в сравнение. pendingTotal — ТОТ ЖЕ composable, что и
// PendingExcessNote.vue (ПРАВИЛО №6).
const pendingExcessForCeilingNote = usePendingExcessTotal(ctx)
const planCeilingNoteText = computed(() => planCeilingNote({
  planOverCeilingAmount: planOverCeilingAmount.value,
  planCardValue: kpiSubTarget_plan_schedule.value,
  budgetCardValue: kpiSubTarget_budget.value,
  pendingTotal: pendingExcessForCeilingNote.total.value,
  ceilingOverMatchesCards: ceilingOverMatchesCards.value,
  formatCurrency,
}).text)
const kpiSubTarget_work              = computed(() => ctx.selectedSubsidy.value?.work              ?? 0)
const kpiSubTarget_ordered           = computed(() => ctx.selectedSubsidy.value?.ordered           ?? 0)
const kpiSubTarget_contracts         = computed(() => ctx.selectedSubsidy.value?.contracts         ?? 0)
const kpiSubTarget_delivered         = computed(() => ctx.selectedSubsidy.value?.delivered         ?? 0)
const kpiSubTarget_delivered_unpaid  = computed(() => ctx.selectedSubsidy.value?.delivered_unpaid  ?? 0)
// Переигран владельцем 06.10.2026 (карточка «Оплачено», см. шаблон выше):
// ГЛАВНОЕ число — снова «по отметке сотрудников» (paid_declared), «по
// выписке» (paid_confirmed) — строкой ниже. .paid остаётся фолбэком для
// совсем старого бэка (до paid_declared/paid_confirmed).
const kpiSubTarget_paid              = computed(() => Number(ctx.selectedSubsidy.value?.paid_declared ?? ctx.selectedSubsidy.value?.paid ?? 0))
// Задача (владелец, 06.10.2026) — карточка «Оплачено»: ДВЕ величины словами
// владельца, «по выписке» (главная) и «по отметке сотрудников» (вторая) —
// готовые поля бэкенда (dashboard_charts.py::subsidy_stats: paid_confirmed,
// paid_declared, paid_diff), Правило №6 — не считаем здесь заново формулу,
// только берём готовый paid_diff если бэкенд его прислал, иначе считаем
// разницу локально (declared − confirmed) для обратной совместимости.
const paidDeclaredTotal = computed(() => Number(ctx.selectedSubsidy.value?.paid_declared ?? 0))
const paidConfirmedTotal = computed(() => Number(ctx.selectedSubsidy.value?.paid_confirmed ?? 0))
const paidDeclaredByKind = computed(() => ctx.selectedSubsidy.value?.paid_declared_by_kind ?? { goods: 0, services: 0, payroll: 0, unspecified: 0 })
const paidConfirmedByKind = computed(() => ctx.selectedSubsidy.value?.paid_confirmed_by_kind ?? { goods: 0, services: 0, payroll: 0, unspecified: 0 })
const paidDiff = computed(() => {
  const explicit = ctx.selectedSubsidy.value?.paid_diff
  if (explicit != null) return Number(explicit)
  return paidDeclaredTotal.value - paidConfirmedTotal.value
})
const paidHasDiscrepancy = computed(() => Math.abs(paidDiff.value) > 0.5)
// Плашка «Оплачено больше, чем поставлено» (владелец, 07.10.2026, прод id=74
// «ЛНР») — готовые поля бэкенда (dashboard_charts.py::subsidy_stats:
// paid_over_delivered/paid_over_delivered_prepayment, Правило №6, не считаем
// здесь заново). Σ excess ПО ЗАКУПКАМ — не разность paid/delivered карточек.
const paidOverDeliveredTotal = computed(() => Number(ctx.selectedSubsidy.value?.paid_over_delivered ?? 0))
const paidOverDeliveredPrepayment = computed(() => Number(ctx.selectedSubsidy.value?.paid_over_delivered_prepayment ?? 0))
const paidOverDeliveredDrillVisible = ref(false)
const paidDiscrepancyDialogVisible = ref(false)

async function onPaidDiscrepancyReconciled() {
  await ctx.silentRefreshSubsidies()
  if (ctx.selectedId.value) {
    await ctx.loadFeo(ctx.selectedId.value)
  }
}
// Счётчик закупок в тексте плашки (07.10.2026, второй заход) — тот же
// /dashboard/paid-over-delivered-drill, что и PaidOverDeliveredDrillDialog.vue
// ниже (Правило №6, purchases_count не пересчитывается локально, только
// читается из того же ответа API ещё раз). Лёгкий запрос — грузится только
// когда плашка видна (есть excess по субсидии).
const paidOverDeliveredCount = ref(0)
function paidOverDeliveredCountWord(n: number): string {
  const mod100 = Math.abs(n) % 100
  const mod10 = mod100 % 10
  if (mod100 >= 11 && mod100 <= 14) return 'закупок'
  if (mod10 === 1) return 'закупка'
  if (mod10 >= 2 && mod10 <= 4) return 'закупки'
  return 'закупок'
}
watch([() => ctx.selectedId.value, paidOverDeliveredTotal], async ([sid, total]) => {
  if (!sid || !(total > 0.5)) { paidOverDeliveredCount.value = 0; return }
  try {
    const res = await apiFetch<{ purchases_count: number }>(`/dashboard/paid-over-delivered-drill?scope=managed&subsidy_ids=${sid}`)
    paidOverDeliveredCount.value = res.purchases_count || 0
  } catch {
    paidOverDeliveredCount.value = 0
  }
}, { immediate: true })
// ИСПРАВЛЕНИЕ (ПРАВИЛО №6, находка владельца 23.10.2026 — стенд, субсидия
// 31799/org 29, сотрудник без права «Видеть ФОТ»: карточка «Свободно»
// показывала 100, а «не запланировано» карточки «Можно перераспределить» —
// 20, та же величина двумя формулами): «Свободно» больше НЕ считается здесь
// локально (selectedBudget − selectedPlannedTotal, где planned раньше брался
// из отдельного дерева ФЭО со своим скрабом ФОТ) — читает ГОТОВОЕ
// useFeoTreeAmounts.ts::selectedFree (remaining/free_basis строки субсидии
// /dashboard/charts, та же сводка, что и «Можно перераспределить»). roundMoney
// применён уже внутри selectedFree (защита от шума плавающей точки — бюджет
// ФЭО и план суммируются из десятков строк, «равно нулю» на деле выходит
// 0.000000002 ₽, что переворачивало подпись карточки на «Превышение 0 ₽»,
// владелец, 2026-10-06, ФАДМ 2026_2). freeDiffRounded — НЕ анимированная
// версия, используется для знака/подписи/класса (анимация kpiSubAnim_free
// меняла бы подпись раньше времени посреди анимации числа).
const freeDiffRounded = computed(() => ctx.selectedFree.value)
const kpiSubTarget_free              = computed(() => freeDiffRounded.value)
// Задача 3 (владелец, 04.10.2026) — готовое поле бэкенда, не считаем здесь (Правило №6).
const monthlyFutureToYearEnd = computed(() => ctx.selectedSubsidy.value?.monthly_future_to_year_end ?? 0)

// Шаг 1 плана humble-stirring-emerson.md (23.10.2026, владелец) — раскладка
// карточки «Запланировано» на три строки «по плановым позициям X · экономия
// −Y · превышение (согласовано) +Z». ЗАМЕНЯЕТ прежнюю подпись «в т.ч.
// перерасход+экономия» (13.10.2026) — та читала node['order_overspend']/
// node['order_economy'] НАПРЯМУЮ, а эти поля для статей «Задано на
// категорию» (plan_source='manual_sum') без (или с неполными) позициями
// УЖЕ несут manual_plan_gap под видом «перерасхода» (см. docstring
// compute_feo_plan_tree._visit у order_overspend_items/order_economy_items,
// 23.10.2026) — показывать их здесь ЕЩЁ РАЗ удвоило бы gap (он уже отдельная
// строка карточки «Можно перераспределить», «задано на категорию, но не
// расписано позициями»). Y/Z ниже читают НОВУЮ пару полей дерева
// (order_economy_items/order_overspend_items — ТОЛЬКО настоящий перерасход/
// экономия ПОЗИЦИИ, см. их докстринг), та же схема Σ корней, что и раньше.
const subsidyOrderOverspendItemsTotal = computed(() => {
  const byCat = ctx.planTreeByCat.value as Record<number, any>
  return ctx.feoTree.value.reduce((sum, root) => sum + Number(byCat[root.id]?.order_overspend_items || 0), 0)
})
const subsidyOrderEconomyItemsTotal = computed(() => {
  const byCat = ctx.planTreeByCat.value as Record<number, any>
  return ctx.feoTree.value.reduce((sum, root) => sum + Number(byCat[root.id]?.order_economy_items || 0), 0)
})
// «По плановым позициям» (X) — НЕ отдельная Σ (та разошлась бы с картой на
// статьях с «полом»/над-планом/несогласованным превышением, см. докстринг в
// шаблоне выше) — ВЫВЕДЕНА из уже показанного числа карточки
// (kpiSubTarget_plan_schedule, НЕ анимированная версия — иначе строка
// «прыгала» бы посреди анимации числа) и Y/Z: X = card − Z + Y, тогда
// X − Y + Z == card ТОЖДЕСТВЕННО, при любых значениях (ПРАВИЛО №6 — card
// уже единственный источник «Запланировано», вторая формула не вводится).
const subsidyPlanPositionsTotal = computed(() => (
  kpiSubTarget_plan_schedule.value - subsidyOrderOverspendItemsTotal.value + subsidyOrderEconomyItemsTotal.value
))
const orderSubstitutionDialogVisible = ref(false)

const kpiSubAnim_budget            = useAnimatedNumber(kpiSubTarget_budget,           800)
const kpiSubAnim_plan_schedule     = useAnimatedNumber(kpiSubTarget_plan_schedule,    800)
const kpiSubAnim_work              = useAnimatedNumber(kpiSubTarget_work,             800)
const kpiSubAnim_ordered           = useAnimatedNumber(kpiSubTarget_ordered,          800)
const kpiSubAnim_contracts         = useAnimatedNumber(kpiSubTarget_contracts,        800)
const kpiSubAnim_delivered         = useAnimatedNumber(kpiSubTarget_delivered,        800)
const kpiSubAnim_delivered_unpaid  = useAnimatedNumber(kpiSubTarget_delivered_unpaid, 800)
const kpiSubAnim_paid              = useAnimatedNumber(kpiSubTarget_paid,             800)
const kpiSubAnim_free              = useAnimatedNumber(kpiSubTarget_free,             800)

// ── Раздел C/E1: товары/услуги по карточкам ──────────────────────────────────
// «Бюджет (ФЭО)»/«Запланировано»/«Свободно» — ИСПРАВЛЕНИЕ (ПРАВИЛО №6,
// находка приёмки 23.10.2026, та же сессия, что и selectedFree в
// useFeoTreeAmounts.ts): раньше читались из subsidy_type_totals ДЕРЕВА
// (GET /feo-categories/plan-tree, compute_subsidy_type_summary) — та ветка
// гейтит ВСЕ денежные поля узла отдельным правом feo_budget.view_tree_amounts
// (см. её докстринг), и у пользователя без этого права (независимо от
// «Видеть ФОТ») строки товары/услуги/ФОТ навечно висели «загрузка по
// типам…» (баг найден приёмкой на qa_revision_executor). Теперь — готовые
// budget_goods/budget_services/budget_payroll/budget_unspecified и
// planned_goods/planned_services/planned_payroll/planned_unspecified той же
// строки субсидии /dashboard/charts (SubsidyRow, см. её докстринг в
// composables/subsidies/types.ts) — БЕЗ этого отдельного гейта, вычищены по
// ФОТ синхронно с budget/planned карточек выше. Остальные 6 карточек
// (work/ordered/contracts/delivered/delivered_unpaid/paid) — из
// ctx.selectedSubsidy.value.widget[stage] (SubsidiesView.vue догружает
// ?type_split=true в /dashboard/charts?scope=managed при включении
// переключателя — второй запрос здесь не заводится, Правило №6); оба набора
// полей приходят ОДНИМ тем же запросом.
type SplitStageKey = 'budget' | 'plan_schedule' | 'work' | 'ordered' | 'contracts' | 'delivered' | 'delivered_unpaid' | 'paid' | 'free'

function rawSplitFor(stage: SplitStageKey): { goods: number; services: number; payroll?: number; unspecified: number } | null {
  // 'free' обрабатывается отдельно в splitRowsFor() ниже (решение владельца
  // 06.10.2026: без разбивки бюджета ФЭО по типу превышение по типу — ложная
  // тревога, см. её докстринг) — здесь больше НЕ обрабатывается.
  if (stage === 'budget' || stage === 'plan_schedule') {
    const s = ctx.selectedSubsidy.value
    if (!s) return null
    if (stage === 'budget') {
      if (s.budget_goods === undefined) return null
      return { goods: s.budget_goods || 0, services: s.budget_services || 0, payroll: s.budget_payroll || 0, unspecified: s.budget_unspecified || 0 }
    }
    // plan_schedule — ИЗМЕНЕНО (владелец, 27.10.2026): главное число карточки
    // теперь full_display (БЕЗ урезания до ФЭО, см. kpiSubTarget_plan_schedule
    // выше) — разбивка по типу обязана читать ТУ ЖЕ базу (planned_full_<kind>
    // = node['full_display_<kind>'], backend/app/services/type_totals.py),
    // иначе Σ строк разошлась бы с числом карточки на величину клэмпа
    // (planned_<kind> остаётся отдельным контролем «план по типу над ФЭО по
    // типу», см. docstring type_totals.py — не трогаем его, просто не читаем
    // здесь больше). Фолбэк на planned_goods — старый бэк без *_full_* полей.
    if (s.planned_full_goods === undefined && s.planned_goods === undefined) return null
    return {
      goods: s.planned_full_goods ?? s.planned_goods ?? 0,
      services: s.planned_full_services ?? s.planned_services ?? 0,
      payroll: s.planned_full_payroll ?? s.planned_payroll ?? 0,
      unspecified: s.planned_full_unspecified ?? s.planned_unspecified ?? 0,
    }
  }
  // «Поставлено, не оплачено» (владелец, 05.10.2026) — по типам источник НЕ
  // widget.delivered_unpaid (тот означает status='delivered' без paid, его же
  // читает дашборд через effectiveWidgets/stageTypeSplit, ПРАВИЛО №6 — старое
  // поле не трогаем), а отдельное точное поле delivered_unpaid_declared_by_kind
  // (delivered − paid_declared по типам, см. backend dashboard_charts.py).
  if (stage === 'delivered_unpaid') {
    const k = ctx.selectedSubsidy.value?.delivered_unpaid_declared_by_kind
    if (!k) return null
    return { goods: Number(k.goods) || 0, services: Number(k.services) || 0, payroll: Number((k as any).payroll) || 0, unspecified: Number(k.unspecified) || 0 }
  }
  const w = (ctx.selectedSubsidy.value?.widget as any)?.[stage]
  if (!w) return null
  const g = w[`${stage}_goods`]
  if (g === undefined) return null
  // ФОТ на карточках-этапах (задача владельца 21.10.2026, ХРО_2026) — те же
  // widget[stage][`${stage}_payroll`], что backend теперь кладёт на ВСЕХ
  // этапах (dashboard_type_split.py, см. комментарий в itemTypeKind.ts).
  return {
    goods: Number(g) || 0, services: Number(w[`${stage}_services`]) || 0,
    payroll: Number(w[`${stage}_payroll`]) || 0, unspecified: Number(w[`${stage}_unspecified`]) || 0,
  }
}

function splitRowsFor(stage: SplitStageKey): SplitRow[] | null {
  if (stage === 'free') {
    // Решение владельца (06.10.2026, жалоба «превышение без типа 20 093 275,58
    // ложная тревога»): «Свободно» по типу = «Бюджет (ФЭО) по типу» − «Запланировано
    // по типу». Бюджет по типу нередко НЕ разбит (суммы ФЭО заданы на статьях
    // целиком, без распределения на товары/услуги) — тогда budget_goods/budget_services
    // стоят 0, а «план по типу» (из плановых позиций, у которых тип ЕСТЬ) —
    // не 0, и вычитание давало огромное ложное «превышение». row.amount = null
    // («нет данных»), когда у ЭТОЙ конкретной корзины (товары/услуги) бюджет
    // по типу не введён (budget_<kind> <= 0); посчитанное число — только когда
    // бюджет по типу у этой корзины реально есть (частичная разбивка — считаем
    // превышение только для разбитой части, см. задание владельца). «без
    // типа» НИКОГДА не помечается превышением (budget_unspecified — остаток,
    // не отдельно заданная величина), поэтому строка для unspecified не строится.
    //
    // ИСПРАВЛЕНИЕ (ПРАВИЛО №6, та же находка 23.10.2026, см. docstring у
    // rawSplitFor выше) — budget_goods/services/payroll и planned_goods/
    // services/payroll читаются из строки субсидии /dashboard/charts, НЕ из
    // subsidy_type_totals дерева (тот гейтится отдельным правом
    // feo_budget.view_tree_amounts и вечно null у части пользователей).
    // Для товаров/услуг это plain plan_goods/plan_services (а не typed-базис
    // plan_typed_goods/services, который только дерево считает, владелец
    // 14.10.2026, см. itemTypeKind.ts::freeByKindFromTypeTotals) — на статьях
    // «своей суммой» (budget не приравнен к плану) строка может отличаться от
    // старой typed-версии на их разницу; ФОТ — ТА ЖЕ пара полей (budget_payroll/
    // planned_payroll ≡ feo_payroll/plan_payroll), формула не меняется.
    const s = ctx.selectedSubsidy.value
    if (!s || s.budget_goods === undefined) return null
    const bg = s.budget_goods || 0, bs = s.budget_services || 0, bp = s.budget_payroll || 0
    const pg = s.planned_goods || 0, ps = s.planned_services || 0, pp = s.planned_payroll || 0
    const freeRows: SplitRow[] = [
      { kind: 'goods', label: KIND_LABELS.goods, amount: bg > 0 ? roundMoney(bg - pg) : null },
      { kind: 'services', label: KIND_LABELS.services, amount: bs > 0 ? roundMoney(bs - ps) : null },
    ]
    // ФОТ (задача 1, 07.10.2026) — показываем строку, только если сумма
    // payroll ≠ 0 (то же правило, что у «без типа» ниже), null — «нет данных
    // по типу».
    const payrollFree = bp > 0 ? roundMoney(bp - pp) : null
    if (payrollFree !== null && Math.abs(payrollFree) > 0.5) {
      freeRows.push({ kind: 'payroll', label: KIND_SHORT_LABELS.payroll ?? KIND_LABELS.payroll, amount: payrollFree })
    }
    return freeRows
  }
  const raw = rawSplitFor(stage)
  if (!raw) return null
  // Задача владельца «B» (14.10.2026, субсидия «ДНР_Правильная» id 98) —
  // карточка «Бюджет (ФЭО)»: когда своя сумма ФЭО НЕ приравнена к плану
  // (feo_goods/feo_services/feo_payroll все ≈0 — backend теперь кладёт её
  // ЦЕЛИКОМ в unspecified, см. feo_plan_tree.py::_feo_by_kind, решение
  // владельца 14.10.2026), подстрок «товары/услуги/без типа» быть не должно
  // вообще — только общий итог карточки (kpiValue выше уже показывает его).
  // Раньше здесь всегда рисовались пустые «Товары 0 ₽ / Услуги 0 ₽», что и
  // было жалобой («когда ввожу сумму — не надо самостоятельно показывать»).
  if (stage === 'budget' && Math.abs(raw.goods) <= 0.5 && Math.abs(raw.services) <= 0.5
    && Math.abs(raw.payroll ?? 0) <= 0.5) {
    return []
  }
  const rows: SplitRow[] = [
    { kind: 'goods', label: KIND_LABELS.goods, amount: raw.goods },
    { kind: 'services', label: KIND_LABELS.services, amount: raw.services },
  ]
  // ФОТ и выплаты персоналу (задача 1, 07.10.2026) — только budget/plan_schedule
  // присылают raw.payroll (rawSplitFor выше); показываем строку, только если
  // сумма ≠ 0 (то же правило видимости, что у «без типа» ниже).
  if (raw.payroll !== undefined && Math.abs(raw.payroll) > 0.5) {
    rows.push({ kind: 'payroll', label: KIND_SHORT_LABELS.payroll ?? KIND_LABELS.payroll, amount: raw.payroll })
  }
  if (Math.abs(raw.unspecified) > 0.5) {
    // Подпись «без типа» — единая для ВСЕХ карточек (решение владельца
    // 07.10.2026, план .planning/quick/2026-10-07-dnr-feo-cards/PLAN.md п.4):
    // раньше «Запланировано» получало отдельную длинную подпись «без разбивки
    // (статьи без плановых позиций или позиции без типа)» — второй текст для
    // той же корзины unspecified, не несущий дополнительного смысла.
    rows.push({ kind: 'unspecified', label: KIND_LABELS.unspecified, amount: raw.unspecified })
  }
  return rows
}

function isActiveTypeRow(stage: string, kind: ItemTypeKind): boolean {
  const f = kpiPrefs.activeTypeFilter.value
  return !!f && f.stage === stage && f.kind === kind
}

// ── Расшифровка по клику (StageFeoDrillDialog, режим typeKind) ──────────────
// Позиции больше НЕ грузятся этим компонентом (правка после приёмки 21.09) —
// диалог сам зовёт GET /dashboard/type-drill?scope=managed&subsidy_ids=
// <текущая> (тот же расчёт, что и card.split, Правило №6). Состояние «что
// открыть» (диалоги StageFeoDrillDialog/FeoCardDrillDialog/ContractsDrillDialog/
// MetricDrillDialog/MonthlyFutureTreeDialog) — ОДНО место, useCardDrills.ts
// (план abstract-noodling-pelican.md, п.9, Правило №6): строится здесь первым
// (с ctx), SubsidyMoneyCards.vue переиспользует уже построенный singleton
// (useCardDrills() без аргумента).
const cardDrills = useCardDrills(ctx)

const drillSubsidyIds = computed(() => ctx.selectedId.value ? [ctx.selectedId.value] : [])
const drillSubsidies = computed(() => ctx.selectedSubsidy.value ? [ctx.selectedSubsidy.value] : [])

watch(() => ctx.selectedId.value, () => {
  cardDrills.closeStageDrill()
})

// ── «Ведётся работа»/«Заказано»/«Поставлено»/«Поставлено, не оплачено» —
// клик по ВСЕЙ карточке (владелец, 15.10.2026, план abstract-noodling-pelican.md):
// подсветка дерева (как раньше) + список ВСЕХ закупок стадии, kind='all'
// (StageFeoDrillDialog сам делит на товары/услуги/без типа).
function openStageAll(stage: 'work' | 'ordered' | 'delivered' | 'delivered_unpaid') {
  kpi.onKpiCardClick(stage)
  const statuses = KPI_STAGE_CUMULATIVE_STATUSES[stage]
  if (!statuses) return
  cardDrills.openStageKind(stage, 'all', KPI_STAGE_LABELS[stage] || stage, statuses)
}

// ── «Заключено договоров» — список договоров (квик-план 06.10.2026) ─────────
function openContractsDrill() {
  cardDrills.openContracts()
}

// ── «Бюджет (ФЭО)» / «Запланировано» / «Свободно» — FeoCardDrillDialog ──────
// (задача 2-3, 07.10.2026) — ИТОГ карточки (kind='all') и каждая строка типа
// (включая payroll/unspecified) открывают это окно, а НЕ StageFeoDrillDialog
// со списком закупок (hasTreeDrill() в itemTypeKind.ts — отдельный признак от
// hasStageDrill(), см. её докстринг; дашборд KpiCardsWidget.vue не трогается).
function openCardDrill(stage: 'budget' | 'plan_schedule' | 'free', kind: ItemTypeKind | 'all') {
  cardDrills.openCard(stage, kind)
}

function onTypeRowClick(stage: SplitStageKey, kind: ItemTypeKind) {
  if (!hasStageDrill(stage)) return  // budget/free — нет списка закупок; шаблон уже не вешает click (см. hasStageDrill выше)
  const active = kpiPrefs.toggleTypeFilter(stage, kind)
  if (!active) {
    cardDrills.closeStageDrill()
    return
  }
  const statuses = KPI_STAGE_CUMULATIVE_STATUSES[stage]
  if (!statuses) return
  cardDrills.openStageKind(stage, kind, `${KPI_STAGE_LABELS[stage] || stage} · ${KIND_LABELS[kind]}`, statuses)
}


const planExcessDialogVisible = ref(false)

function openPlanExcessDialog() {
  planExcessDialogVisible.value = true
}

function openExcessPurchase(purchaseId: number) {
  planExcessDialogVisible.value = false
  ctx.router.push(`/orders/${purchaseId}/edit`)
}

function highlightAllExcessInTree() {
  planExcessDialogVisible.value = false
  excessDrilldown.activate('total', { direction: 'over', chipAmount: planOverBudgetDiff.value })
}

function showExcessInTree(row: { categoryId: number; path: string; itemName: string; categoryName: string }) {
  planExcessDialogVisible.value = false
  excessDrilldown.activate('total', { direction: 'over', chipAmount: planOverBudgetDiff.value })
  ctx.goToFeoSearchResult({
    key: `c-${row.categoryId}`,
    kind: 'category',
    id: row.categoryId,
    name: row.categoryName,
    path: row.path,
    categoryId: row.categoryId,
  })
}

const planExcessDialogRows = computed(() => {
  const categories = ctx.feoCategories.value
  const planTree = ctx.planTreeByCat.value
  if (!categories.length || !planTree) return []

  const catMap = new Map<number, any>()
  for (const c of categories) catMap.set(c.id, c)

  function getPath(catId: number): string {
    const parts: string[] = []
    let cur: any = catMap.get(catId)
    while (cur) {
      parts.unshift(cur.name)
      cur = cur.parent_id != null ? catMap.get(cur.parent_id) : null
    }
    return parts.join(' → ')
  }

  const rows: Array<{
    categoryId: number
    path: string
    categoryName: string
    itemName: string
    purchaseId: number | null
    purchaseNumber: string | number | null
    amount: number
  }> = []

  const targetCatIds = totalPlanOverFeoTargetIds(categories, planTree)
  const catIdsToInspect = targetCatIds.length
    ? targetCatIds
    : Object.keys(planTree)
        .map(Number)
        .filter(id => (planTree[id]?.excess_amount || 0) > 0.005 || (planTree[id]?.excess_over_feo || 0) > 0.005)

  for (const catId of catIdsToInspect) {
    const entry = planTree[catId]
    if (!entry) continue
    const cat = catMap.get(catId)
    const categoryName = cat?.name || `#${catId}`
    const path = getPath(catId)
    const excessAmt = Number(entry.excess_over_feo || entry.excess_amount || 0)

    const culprit = entry.excess_culprit
    if (culprit?.culprits?.length) {
      for (const c of culprit.culprits) {
        rows.push({
          categoryId: catId,
          path,
          categoryName,
          itemName: c.item_name || 'Позиция закупки',
          purchaseId: c.purchase_id,
          purchaseNumber: c.purchase_number,
          amount: c.amount || excessAmt,
        })
      }
    } else if (culprit) {
      rows.push({
        categoryId: catId,
        path,
        categoryName,
        itemName: culprit.item_name || 'Позиция закупки',
        purchaseId: culprit.purchase_id,
        purchaseNumber: culprit.purchase_number,
        amount: culprit.amount_at_crossing || excessAmt,
      })
    } else {
      const items = ctx.plannedItemsByCat.value[catId] || []
      const overItem = items.find(it => it.name && excessAmt > 0)
      rows.push({
        categoryId: catId,
        path,
        categoryName,
        itemName: overItem ? overItem.name : 'Превышение плана над ФЭО',
        purchaseId: null,
        purchaseNumber: null,
        amount: excessAmt,
      })
    }
  }

  return rows
})

</script>

<style scoped>
.kpi-card--over-budget {
  border: 1.5px solid #EF4444 !important;
  background-color: rgba(239, 68, 68, 0.04) !important;
  box-shadow: 0 0 12px rgba(239, 68, 68, 0.25) !important;
}
.kpi-card--over-budget .kpi-icon-box {
  background-color: rgba(239, 68, 68, 0.12) !important;
  color: #EF4444 !important;
}
.kpi-card--over-budget .kpi-value {
  color: #EF4444 !important;
  font-weight: 700 !important;
}
/* Задача владельца 15.10.2026: план субсидии выше жёсткого потолка ФЭО —
   красная строка на карточке «Запланировано» (PLAN_OVER_SUBSIDY_CEILING). */
.kpi-ceiling-over {
  color: #EF4444;
  white-space: normal;
  word-break: break-word;
  margin-top: 4px;
}
.kpi-toggle-row {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 8px;
}
.kpi-split-rows {
  margin-top: 4px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
/* Задача 3 (04.10.2026): подпись «из них ещё уйдёт помесячно...» у карточки
   «Заключено договоров» — переносится на мобильной ширине, не вылезает. */
.kpi-sub-note {
  margin-top: 4px;
  line-height: 1.3;
  white-space: normal;
  word-break: break-word;
}
.kpi-sub-note-clickable {
  cursor: pointer;
  text-decoration: underline dotted;
}
.kpi-sub-note-clickable:hover {
  color: inherit;
  opacity: 0.8;
}
/* Шаг 1 плана humble-stirring-emerson.md (23.10.2026) — раскладка карточки
   «Запланировано» на 3 строки (та же вёрстка, что .kpi-sub-note выше, просто
   каждая строка — отдельный блок, не одна строка с «·»). */
.kpi-plan-breakdown {
  margin-top: 4px;
  line-height: 1.3;
}
.kpi-plan-breakdown-row {
  white-space: normal;
  word-break: break-word;
}
.kpi-plan-breakdown-row-clickable {
  cursor: pointer;
  text-decoration: underline dotted;
}
.kpi-plan-breakdown-row-clickable:hover {
  color: inherit;
  opacity: 0.8;
}
.kpi-split-row {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  line-height: 1.3;
  padding: 1px 4px;
  border-radius: 4px;
  cursor: default;
  opacity: 0.85;
  transition: background 0.15s, opacity 0.15s;
}
.kpi-split-row-clickable {
  cursor: pointer;
}
.kpi-split-row-clickable:hover {
  opacity: 1;
  background: rgba(0, 0, 0, 0.05);
}
.kpi-split-row-active {
  opacity: 1;
  background: rgba(251, 146, 60, 0.16);
  outline: 1px solid rgba(251, 146, 60, 0.5);
}
.kpi-split-row-neg {
  color: #EF4444;
}
.kpi-split-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}
.kpi-split-dot-goods { background: #3B82F6; }
.kpi-split-dot-services { background: #A855F7; }
/* ФОТ и выплаты персоналу (задача 1, 07.10.2026) — отдельный цвет, не
   пересекается с товарами/услугами/без типа. */
.kpi-split-dot-payroll { background: #F59E0B; }
.kpi-split-dot-unspecified { background: #94A3B8; }
.kpi-split-loading {
  opacity: 0.6;
}
/* Карточка «Оплачено» (05.10.2026) — «подтверждено выпиской» / «по отметке
   сотрудников», каждая со своей строкой товары/услуги. */
.kpi-paid-dual {
  margin-top: 4px;
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.kpi-paid-dual-row {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 2px 6px;
  font-size: 11.5px;
  line-height: 1.3;
  min-width: 0;
}
.kpi-paid-dual-label {
  opacity: 0.75;
}
/* «Подтверждено выпиской» (15.10.2026) и чипы тов./усл. — кликабельны,
   открывают MetricDrillDialog (см. шаблон карточки «Оплачено» выше). */
.kpi-paid-dual-row-clickable,
.kpi-paid-dual-sub-dots .kpi-paid-dual-chip {
  cursor: pointer;
}
.kpi-paid-dual-row-clickable:hover .kpi-paid-dual-label,
.kpi-paid-dual-row-clickable:hover .kpi-paid-dual-amount,
.kpi-paid-dual-sub-dots .kpi-paid-dual-chip:hover {
  text-decoration: underline;
}
.kpi-paid-dual-amount {
  font-weight: 600;
  white-space: nowrap;
  margin-left: auto;
}
.kpi-paid-dual-warn .kpi-paid-dual-amount {
  color: #fb923c;
}
.paid-over-delivered-alert {
  cursor: pointer;
}
/* Перенесена над сеткой карточек, СНАРУЖИ .detail-kpis (07.10.2026, второй
   заход — на первом скриншоте плашка встала ЯЧЕЙКОЙ грид-сетки карточек и
   сдвинула их порядок). Полоса на всю ширину, текст в одну строку, без
   лишних отступов. */
.paid-over-delivered-alert-top {
  margin-top: 0;
}
.paid-over-delivered-alert-top :deep(.v-alert__content) {
  overflow: visible;
}
.paid-over-delivered-alert-line {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  display: block;
}
/* Расхождение «подтверждено выпиской» vs «по отметке» без переплаты сверх
   поставленного — рамка оранжевая (как сам текст расхождения выше,
   kpi-paid-dual-warn). При paidOverDeliveredTotal > 0.5 класс kpi-over
   (красный, #EF4444, та же рамка, что у «Превышение»/«Свободно») ставится
   ВМЕСТО этого класса в шаблоне — красный приоритетнее оранжевого. */
.kpi-card.kpi-paid-discrepancy {
  border-top-color: #fb923c;
}
/* Строка «сверх поставленного: +N ₽» (07.10.2026) — красная, жирная,
   кликабельная, последняя в карточке «Оплачено» (та же величина, что в
   плашке выше карточек, Правило №6). */
.kpi-paid-over-row {
  cursor: pointer;
  margin-top: 2px;
}
.kpi-paid-over-row .kpi-paid-dual-label,
.kpi-paid-over-row .kpi-paid-dual-amount {
  color: #EF4444;
  font-weight: 700;
}
.kpi-paid-over-row:hover .kpi-paid-dual-label,
.kpi-paid-over-row:hover .kpi-paid-dual-amount {
  text-decoration: underline;
}
.kpi-paid-dual-sub {
  font-size: 10.5px;
  opacity: 0.6;
  margin-bottom: 3px;
}
/* Задача 3 (06.10.2026): кружки-маркеры перед «товары»/«услуги» — в одну
   строку (card шире, высота карточки расти не должна). */
.kpi-paid-dual-sub-dots {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.kpi-paid-dual-chip {
  display: flex;
  align-items: center;
  gap: 4px;
}
.kpi-type-excess-block {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 8px 0 12px;
}
.kpi-type-excess-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
  font-size: 12.5px;
  padding: 4px 8px;
  border-radius: 6px;
  background: rgba(251, 191, 36, 0.1);
}
.kpi-type-excess-text {
  margin-right: 4px;
}
/* Задание владельца 06.10.2026 («где превышение») — чип сам кликабелен,
   не только отдельная кнопка «Где?» рядом с решением. */
.kpi-type-excess-chip-clickable {
  cursor: pointer;
}
</style>
