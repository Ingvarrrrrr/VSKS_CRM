// Общие типы карточки субсидии, вынесенные из SubsidiesView.vue при разбиении на
// компоненты (components/subsidies/*) и композаблы (composables/subsidies/*).
// Единственный источник этих интерфейсов — SubsidiesView.vue раньше объявлял их
// локально; теперь оба импортируют отсюда (Правило №6 — один показатель/тип,
// один источник истины).

export interface SubsidyRow {
  // budget — РУЧНОЙ ввод, может быть null («ещё не определено», владелец
  // 2026-09-15, см. backend/app/models/subsidy.py). feo_budget_total ниже —
  // ЭФФЕКТИВНЫЙ бюджет для расчётов (0, если и дерево ФЭО пусто, и budget не
  // задан) — он всегда число, не null.
  id: number; name: string; year: number; budget: number | null
  calculated_budget?: number
  description?: string; planned: number; paid: number; contracted: number
  // Задача владельца (27.10.2026) — ПОЛНАЯ сумма всех плановых позиций (Σ
  // позиций, БЕЗ урезания до ФЭО статьи), источник карточки «Запланировано»
  // (SubsidyKpiCards.vue) — см. subsidyMoneyFields.ts::pickSubsidyMoneyFields
  // и backend/app/services/feo_plan_totals.py::feo_plan_subsidy_full_totals.
  // `planned` выше (= planned_tree, урезанный до ФЭО) НЕ заменяется — он
  // остаётся источником для контролей блокировки превышения.
  planned_full?: number
  // Карточка «Оплачено» (владелец, 05.10.2026) — paid = «по отметке сотрудников»
  // (payment_amount + payment_amount_declared, см. backend/app/services/
  // subsidy_paid_breakdown.py::paid_breakdown_by_subsidy, ПРАВИЛО №6 — тот же
  // источник, что и SubsidyKpiCards.vue). paid_confirmed — «из них подтверждено
  // выпиской» (payment_amount, confirmed_by_statement=True), показывается
  // рядом мельче. *_by_kind — разбивка товары/услуги/без типа той же сумме.
  // Не путать с widget.paid (status='paid' only) — другая величина, не трогается.
  // paid_declared — то же число, что и paid (SubsidyKpiCards.vue читает отсюда
  // по имени backend-поля напрямую, остальные потребители — через paid выше).
  paid_declared?: number
  paid_confirmed?: number
  paid_declared_by_kind?: { goods: number; services: number; payroll?: number; unspecified: number } | null
  paid_confirmed_by_kind?: { goods: number; services: number; payroll?: number; unspecified: number } | null
  // Квик-план 06.10.2026 (statement-control): готовая разница paid_declared −
  // paid_confirmed от бэкенда (dashboard_charts.py::subsidy_stats) — карточка
  // «Оплачено» (SubsidyKpiCards.vue) берёт отсюда, не считает заново (Правило
  // №6); при отсутствии поля (старый бэк) считает локально тем же выражением.
  paid_diff?: number
  plan_schedule: number; ordered: number
  feo_filled?: boolean
  feo_budget_total?: number
  contractor_id?: number
  contractor_name?: string
  contractor_inn?: string
  basis_doc_number?: string
  basis_doc_date?: string
  procurement_regulation_date?: string
  procurement_regulation_order_number?: string
  // Phase 31-05: canonical budget fields
  remaining?: number | null
  planned_amount?: number | null
  budget_discrepancy?: number | null
  require_planned_dates?: boolean
  // Phase 32: dashboard KPI fields
  work: number
  contracts: number
  delivered: number
  // «Поставлено, не оплачено» (владелец, 05.10.2026) = «Поставлено» − «Оплачено
  // по отметке сотрудников» (paid_declared), не ниже 0 — см. backend
  // app/routers/dashboard_charts.py::total_delivered_unpaid (ПРАВИЛО №6).
  delivered_unpaid: number
  delivered_unpaid_declared_by_kind?: { goods: number; services: number; payroll?: number; unspecified: number } | null
  // Плашка «Оплачено больше, чем поставлено» (владелец, 07.10.2026, прод
  // id=74 «ЛНР») — Σ excess ПО ЗАКУПКАМ (max(0, оплачено−поставлено) на
  // уровне одной закупки), см. backend app/services/paid_over_delivered.py
  // (ПРАВИЛО №6, одна функция для карточки и для drill-списка).
  paid_over_delivered?: number
  paid_over_delivered_prepayment?: number
  paid_over_delivered_by_kind?: { goods: number; services: number; payroll?: number; unspecified: number } | null
  // Раздел B/C (план ancient-prancing-music.md, 21.09): та же накопительная
  // корзина закупок, что и work/ordered/contracts/delivered/delivered_unpaid/
  // paid выше, но по стадиям (`${stage}_amount` = w.amount и т.п.) плюс
  // ОПЦИОНАЛЬНАЯ разбивка по типу `${stage}_goods/_services/_unspecified`
  // (app.services.dashboard_type_split) — приходит ТОЛЬКО когда
  // /dashboard/charts запрошен с ?type_split=true (SubsidiesView.vue,
  // лениво, см. её докстринг). Тот же формат, что WidgetsData/WidgetMetric в
  // composables/dashboard/useDashboardData.ts — не дублируем тип 1:1 здесь
  // (там завязан на 7 конкретных ключей верхнего уровня), SubsidyKpiCards.vue
  // читает по строковому ключу этапа.
  widget?: Record<string, { amount: number; count: number } & Record<string, number>> | null
  // Владелец (2026-08-30): предупреждение «сумма заказанного приближается к
  // потолку субсидии» — см. app/services/feo_plan.py calculate_ceiling_forecast*.
  ceiling_warn_percent?: number | null
  ceiling_block_mode?: 'culprits_only' | 'all' | string
  ceiling_total?: number | null
  ceiling_committed_total?: number | null
  ceiling_committed_percent?: number | null
  ceiling_near_warning?: boolean
  ceiling_exceeded?: boolean
  // C4: черновые субсидии — статус/автор/утвердивший.
  status?: string
  created_by?: number | null
  approved_by?: number | null
  approved_at?: string | null
  // Квик-план 2026-10-02 («Деньги субсидии»): «Законтрактовано» — единый
  // предикат статусов/сумма (backend/app/services/*committed*), остальные
  // поля — производные от него (Правило №6, один источник — committed).
  // redistributable/redistributable_by_kind — null, если у субсидии не задан
  // бюджет (budget − committed не посчитать); planned_not_committed = Запланировано
  // − Законтрактовано, не null (Запланировано всегда известно).
  committed?: number | null
  committed_by_kind?: { goods: number; services: number; unspecified: number } | null
  planned_not_committed?: number | null
  planned_not_committed_by_kind?: { goods: number; services: number; unspecified: number } | null
  redistributable?: number | null
  redistributable_by_kind?: { goods: number; services: number; unspecified: number } | null
  // Задача (владелец, 04.10.2026): «не запланировано» строкой карточки «Можно
  // перераспределить» — free, если бюджет задан, иначе 0.0. Одна точка
  // расчёта — subsidy_money_summary.py (Правило №6), фронт больше НЕ считает
  // free сам (см. SubsidyMoneyCards.vue).
  redistributable_unplanned?: number | null
  // Задача 2 (владелец, 04.10.2026) — разбивка «В плане без договоров» по
  // статусу плановой позиции (need_level), одна точка расчёта —
  // subsidy_money_summary (см. backend/app/routers/dashboard_charts.py).
  // Сумма not_committed_likely + not_committed_nice == planned_not_committed.
  not_committed_likely?: number | null
  not_committed_nice?: number | null
  // Задача 3 (владелец, 04.10.2026) — сколько ещё уйдёт помесячно по уже
  // заключённым помесячным договорам до конца года (app.services.
  // dashboard_monthly_accrual.compute_monthly_future_map).
  monthly_future_to_year_end?: number | null
  economy_total?: number | null
  economy_no_planned_price_items?: number | null
  // ИСПРАВЛЕНО 02.10.2026 (база экономии — плановая позиция FeoPlannedItem,
  // не planned_total): разбивка economy_no_planned_price_items по причине —
  // показывать только ненулевые (см. SubsidyMoneyCards.vue).
  economy_unmeasured_by_reason?: {
    unlinked: number
    no_plan_price: number
    monthly: number
    no_fact: number
  } | null
  // Шаг 4 (план humble-stirring-emerson.md, 23.10.2026) — разбивка «Экономии
  // по закупкам» на товары/услуги (работы = услуги, ФОТ сюда не попадает
  // никогда — purchase_economy.py отфильтровал её раньше). null, пока
  // economy_total == null (нечего раскладывать). См. SubsidyMoneyCards.vue.
  economy_by_kind?: { goods: number; services: number; unspecified: number } | null
  // Число позиций закупок, у которых есть договор, но сумма договора не
  // заполнена — такие позиции учтены в committed по плановой цене (см.
  // подсказку карточки «Можно перераспределить»).
  committed_missing_fact_items?: number | null
  // «Остаток субсидии» (владелец, 06.10.2026) = бюджет ФЭО − оплачено.
  // Поступление пока = бюджету ФЭО (ввода поступлений нет). Две версии:
  // по отметке сотрудников (balance_by_marks) и по выписке (balance_by_statement).
  // Источник — backend/app/services/subsidy_money_summary.py (ПРАВИЛО №6,
  // Σ paid_marked/paid_confirmed КОРНЕЙ дерева ФЭО — готовые поля, фронт не считает).
  // null — бюджет не введён (budget <= 0).
  balance_paid_marked?: number | null
  balance_paid_confirmed?: number | null
  balance_by_marks?: number | null
  balance_by_statement?: number | null
  // 2026-10-06: перерасход по категориям ФЭО — готовое поле /dashboard/charts,
  // см. composables/subsidies/subsidyMoneyFields.ts. contracted_not_ordered
  // (сумма по заключённым рамочным договорам, ещё не выбранная заказами)
  // ПЕРЕИМЕНОВАНО бэкендом 15.10.2026 в monthly_future_not_started (план
  // abstract-noodling-pelican.md) — см. поле ниже в этом интерфейсе.
  over_plan_categories?: Array<{ category_id: number; name: string; excess_amount: number }> | null
  // Решение владельца 06.10.2026 (budget_basis = план, когда ФЭО не введён и
  // ручного бюджета нет, см. backend/app/services/subsidy_money_summary.py) —
  // true, когда calculated_budget/feo_budget_total/remaining выше временно
  // взяты из planned_tree, а не из бюджета. Карточки «Бюджет (ФЭО)»/«Остаток
  // субсидии» показывают подпись «по плану — суммы ФЭО не введены».
  budget_from_plan?: boolean
  // feo_entered (решение владельца 07.10.2026, план .planning/quick/
  // 2026-10-07-dnr-feo-cards/PLAN.md шаг 1) — false, когда у субсидии ни
  // официального бюджета, ни хоть одной суммы ФЭО не введено (budget_basis
  // backend/app/services/subsidy_money_summary.py <= 0). Карточки «Бюджет
  // (ФЭО)»/«Свободно»/«Можно перераспределить»/«Остаток субсидии» показывают
  // «ФЭО не введено» вместо числа — budget_from_plan выше больше НЕ подставляет
  // план (отменено владельцем), единственный флаг для фронта теперь этот.
  feo_entered?: boolean
  // «Копия субсидии для экспериментов» (план breezy-mixing-lovelace.md, Часть Б):
  // is_sandbox=true — копия, не входит в итоги дашборда/аккаунта, свои цифры
  // считаются как обычно. copied_from_id — исходная субсидия (если это копия).
  is_sandbox?: boolean
  copied_from_id?: number | null
  // Квик-план 06.10.2026 (sleepy-fluttering-walrus.md, п.1/2 — «Можно
  // перераспределить»/«Заключено договоров»/«Ведётся работа») → ПЕРЕИМЕНОВАНО
  // 15.10.2026 (план abstract-noodling-pelican.md): «договоры без заказа» стало
  // «ещё уйдёт помесячно до конца года» — monthly_future_not_started, поле
  // ОДНОГО модуля backend/app/services/monthly_future_payments.py (ПРАВИЛО №6,
  // источники (а) заказы рамочных договоров ещё не начавшихся месяцев + (б)
  // помесячные договоры с графиком). over_plan_categories — категории ФЭО,
  // законтрактованные сверх плана, с готовой суммой превышения — источник
  // backend/app/services/subsidy_money_summary.py, не трогается.
  monthly_future_not_started?: number | null
  // Шаг 2 плана humble-stirring-emerson.md (23.10.2026) — 5-я строка карточки
  // «Можно перераспределить»: «задано на категорию, но не расписано
  // позициями» (статья со своей заданной суммой больше Σ её плановых
  // позиций). Готовое поле backend/app/services/subsidy_money_summary.py
  // (node['manual_plan_gap'], ПРАВИЛО №6) — без него Σ строк карточки
  // расходилась с её итогом ровно на эту сумму (находка владельца на
  // ХРО_2026/30871).
  manual_plan_gap?: number | null
  over_plan_categories?: { category_id: number; name: string | null; excess_amount: number }[]
  // Жёсткий потолок субсидии (задача владельца 15.10.2026, карточка
  // «Запланировано» должна кричать, если план выше ФЭО) — готовые поля
  // backend/app/services/subsidy_ceiling.py через subsidy_money_summary.py
  // (ПРАВИЛО №6, фронт не считает). 0 — план в пределах/ФЭО нигде не введено.
  plan_over_ceiling_amount?: number | null
  feo_ceiling?: number | null
  // «Бюджет (ФЭО)»/«Запланировано» по видам (товары/услуги/ФОТ/без типа) —
  // ПРАВИЛО №6, находка приёмки 23.10.2026: раньше карточки SubsidyKpiCards.vue
  // читали их из subsidy_type_totals ДЕРЕВА (GET /feo-categories/plan-tree),
  // который гейтит ВСЕ денежные поля узла отдельным правом
  // feo_budget.view_tree_amounts — у пользователя без него (независимо от
  // «Видеть ФОТ») строки товары/услуги навечно висели «загрузка по типам…».
  // Эти поля — ТА ЖЕ сумма (app.services.type_totals.subsidy_type_totals),
  // но на строке /dashboard/charts (?type_split=true, dashboard_charts.py),
  // без того отдельного гейта, вычищены по ФОТ синхронно с budget/planned
  // выше (payroll_visibility.scrub_payroll_from_dashboard_charts). Приходят
  // ТОЛЬКО когда запрос сделан с ?type_split=true (как и widget[stage]*_goods
  // выше) — undefined, если ещё не догружено.
  budget_goods?: number
  budget_services?: number
  budget_payroll?: number
  budget_unspecified?: number
  planned_goods?: number
  planned_services?: number
  planned_payroll?: number
  planned_unspecified?: number
  // «Запланировано» по типу БЕЗ урезания до ФЭО (владелец, 27.10.2026) — та
  // же типизация, что planned_<kind> выше, но читает node['full_display_<kind>']
  // (backend/app/services/type_totals.py::plan_full_<kind>). SubsidyKpiCards.vue
  // ::rawSplitFor('plan_schedule') читает ЭТИ поля (не planned_<kind> выше) —
  // согласованно с planned_full (= главное число карточки «Запланировано»).
  planned_full_goods?: number
  planned_full_services?: number
  planned_full_payroll?: number
  planned_full_unspecified?: number
}

// C4: участник (соредактор) черновой субсидии — калька wish_member без
// consent-флоу, см. backend/app/routers/subsidy_members.py.
export interface SubsidyMember {
  id: number
  subsidy_id: number
  user_id: number
  added_by_id: number | null
  username?: string | null
  full_name?: string | null
  added_by_name?: string | null
  created_at?: string | null
}

export interface FeoCategory {
  id: number; parent_id: number | null; subsidy_id: number
  level: number; name: string; code: string | null; appendix: string | null
  is_active: boolean; budget: number | null; planned_quantity: number | null; planned_amount: number | null; unit: string | null
  feo_quantity: number | null; feo_unit: string | null
  description: string | null; feo_amount: number | null
  // План zany-fluttering-mountain.md, п.1/п.5: способ расчёта плана — переключатель
  // «по плановым позициям» / «по вручную заданной сумме».
  plan_source?: 'planned_items' | 'manual_sum'
  manual_plan_amount?: number | null
  // ФОТ и иные выплаты персоналу (задача владельца 21.10.2026, ХРО_2026) —
  // ручной переключатель; подкатегории наследуют (см. backend
  // app.services.feo_payroll.payroll_category_ids), сама колонка хранит
  // только собственное значение этой статьи.
  is_payroll?: boolean
  // «Закрыть ФОТ по статье» (владелец, 22.10.2026, план humble-stirring-
  // emerson.md, шаг 1) — см. backend app/models/feo_category.py. Меняется
  // ТОЛЬКО через POST .../payroll-close|payroll-reopen.
  payroll_closed?: boolean
}

export interface FeoNode extends FeoCategory {
  depth: number
  hasChildren: boolean
  children: FeoNode[]
}

// ── Approvers types ───────────────────────────────
export interface SubsidyApprover {
  id: number
  subsidy_id: number
  role_name: string
  full_name: string
  order_num: number
  is_default: boolean
  can_initiate: boolean
  show_feo_path: boolean
  user_id?: number | null
}

// ── Events (Мероприятия) ──────────────────────────
export interface EventItem {
  id: number; subsidy_id: number; name: string; is_active: boolean
  region?: string; date_from?: string; date_to?: string
  order_decree?: string; planned_indicators?: string; actual_indicators?: string
  media_link_1?: string; media_link_2?: string; media_link_3?: string
}

// Владелец (2026-09-17, боевая жалоба): «Точнее сначала показало 2, я их
// удалил, теперь ни одной не показывает, но блокер по-прежнему работает» —
// единое число "purchases" включало status='wishes'/'split', которые реестр
// закупок (/orders) не показывает никаким фильтром. Бэкенд теперь отдаёт
// закупки разбитыми на группы по видимости (см.
// backend/app/services/subsidy_delete_impact.py, Правило №6 — единственный
// источник и для этого GET, и для 409 при DELETE) — каждая группа несёт
// точный count и до 50 конкретных объектов, чтобы диалог мог показать список
// без второго запроса.
export interface SubsidyDeleteImpactGroup {
  count: number
  items: { id: number; number: number | string | null; name: string | null; status: string | null }[]
}
export interface SubsidyDeleteImpact {
  feo_categories: number
  planned_items: number
  purchases: SubsidyDeleteImpactGroup
  wishes: SubsidyDeleteImpactGroup
  split: SubsidyDeleteImpactGroup
  contracts: SubsidyDeleteImpactGroup
}

// ── Плановые/фактические позиции ФЭО (панель «План vs факт», волна 5a-2) ──────
// Вынесены из SubsidiesView.vue при разбиении на PlannedItem*/PlanGraph*-диалоги —
// единственный источник этих интерфейсов, парент и новые компоненты импортируют
// отсюда (Правило №6).
export interface FeoPlannedItem {
  id: number
  feo_category_id: number
  name: string
  quantity: number | null
  unit: string | null
  amount: number | null
  // Цена ЗА ЕДИНИЦУ (владелец, 2026-09-02) — необязательное поле, см. докстринг
  // FeoPlannedItem.unit_price (backend/app/models/feo_planned_item.py) и
  // assert_tz_not_over_plan (backend/app/services/feo_plan.py): задана → план
  // полноценный (кол-во/цена/сумма проверяются); NULL → amount сама по себе
  // итоговая сумма, quantity ориентировочное. PUT здесь — ПОЛНАЯ замена (см.
  // остальные PATCHABLE-комментарии в файле) — все места, шлющие PUT
  // /feo-planned-items/{id}, обязаны передавать unit_price существующей
  // позиции явно, иначе он молча обнулится.
  unit_price?: number | null
  notes: string | null
  is_active: boolean
  payment_mode?: 'one_time' | 'monthly'
  planned_date?: string | null
  monthly_start_date?: string | null
  // Конец периода (владелец, Волна 3, п.3) — основной способ задать
  // длительность ежемесячного платежа для новых позиций, см. докстринг
  // FeoPlannedItem.monthly_end_date (backend/app/models/feo_planned_item.py)
  // и compute_monthly_schedule (backend/app/services/feo_monthly_schedule.py).
  monthly_end_date?: string | null
  months_count?: number | null
  monthly_amount?: number | null
  // Владелец (2026-08-12, замечание 2): порядок позиций внутри категории —
  // настраиваемый (стрелки вверх/вниз), см. reorderPlannedItem в SubsidiesView.vue.
  sort_order?: number | null
  // Блок 1 (план zany-fluttering-mountain.md, 2026-08-14): товар / услуга / работа.
  item_type?: string | null
  // Владелец (2026-08-18): «данные есть [у связанных позиций закупок], почему
  // не подтягиваются?» — свой item_type, иначе унаследованный от purchase_items,
  // иначе null (GET /feo-planned-items/comparison, см. FeoPlannedItemOut в бэкенде).
  item_type_effective?: string | null
  item_type_inherited?: boolean
  // Происхождение плановой позиции (владелец, 2026-09-01) — ДВЕ НЕЗАВИСИМЫЕ
  // галочки, не переключатель: is_feo_breakdown — жёсткая построчная разбивка
  // ФЭО реально есть (покупать будут именно это, отчётность строгая);
  // is_internal_plan — в ФЭО была только более широкая категория (или позиции
  // не было вовсе), состав придумали сами. См. backend/app/models/feo_planned_item.py.
  is_feo_breakdown?: boolean
  is_internal_plan?: boolean
  // Раздельные числа по ФЭО (владелец, 2026-09-14): quantity/unit_price/amount
  // выше ОСТАЮТСЯ «планом» (единственный источник для дерева/контроля
  // превышения, ПРАВИЛО №6) — эти три поля ТОЛЬКО «число по ФЭО» для
  // отображения рядом с планом «для сверки» (см. backend/app/models/
  // feo_planned_item.py). NULL = «не задано» (не 0) — заполняются, только
  // когда ОБЕ галочки происхождения стоят и числа расходятся.
  feo_quantity?: number | null
  feo_unit_price?: number | null
  feo_amount?: number | null
  // Составная плановая позиция (задача «Составная плановая позиция») — см.
  // докстринг FeoPlannedItem.is_composite (backend/app/models/feo_planned_item.py):
  // несколько строк закупки на эту позицию не складывают количество между
  // собой (MAX, не сумма), цена за единицу группы сравнивается с планом как
  // сумма цен строк. Дефолт false — старое поведение не меняется.
  is_composite?: boolean
  // Ответ PUT /feo-planned-items/{id} (владелец, 21.09, раздел W2) — true,
  // когда sync_product_kind=true в этом запросе реально записал item_type в
  // Product.item_kind (см. backend/app/schemas/feo.py::FeoPlannedItemOut,
  // resolve_product_for_planned_item в backend/app/services/item_types.py).
  // Только для чтения ответа PUT — GET .../comparison эти поля не отдаёт.
  product_kind_synced?: boolean
  product_name?: string | null
  // Квик-план 2026-10-02 («Деньги субсидии», плановые позиции, PLAN.md п.5):
  // committed/committed_quantity — та же формула «Законтрактовано», что и у
  // категории/субсидии (Правило №6). not_committed — null у закрытой позиции
  // (closed=true), иначе план минус законтрактовано. savings — ТОЛЬКО у
  // закрытой позиции (план минус факт по договору), иначе null; отрицательная
  // savings = согласованная переплата. closed = «количество набрано — план
  // гарантированно расходован» (см. GET /api/feo-planned-items/residuals и
  // /api/feo-categories/plan-positions).
  committed?: number | null
  committed_quantity?: number | null
  not_committed?: number | null
  savings?: number | null
  closed?: boolean
  // Статус «нужности» (владелец, 04.10.2026) — 'likely'/'nice_to_have', см.
  // @/utils/planNeedLevel.ts (Правило №6, единственный источник подписей) и
  // backend/app/services/plan_need_level.py.
  need_level?: 'likely' | 'nice_to_have' | null
  // Состав объединённой позиции (владелец, 12.10.2026, план
  // merged-item-parts.md) — заполняется ТОЛЬКО загрузкой плана «Объединить в
  // одну» (см. backend FeoPlannedItem.parts, app/services/
  // feo_import_duplicates.py). [] у обычной позиции — FeoLevel5Panel.vue не
  // рисует раскрытие на части.
  // purchases — закупки ЭТОЙ части (владелец, чек-лист 13.10.2026, п.1/3) —
  // ЕДИНСТВЕННЫЙ источник (backend app.services.feo_plan_part_purchases.
  // planned_item_part_purchases, ПРАВИЛО №6): тот же, что отдаёт GET
  // /feo-categories/plan-positions пикеру импорта факта — больше не считаем
  // это второй раз клиентским фильтром comparisonData.actual по
  // feo_plan_part_key (см. FeoLevel5Panel.vue/useFeoLevel5.ts, было
  // purchasesForPlanPart — удалено, расходилось с пикером на проде).
  parts?: {
    key: string; row: number | null; qty: number | null; unit: string | null; unit_price: number | null; amount: number | null
    purchases: { id: number; registry_number: string | null; status: string | null; status_label?: string | null; amount: number; paid?: number }[]
  }[]
  // Номер строки файла загрузки плана (правка 12.10.2026, план
  // lazy-swimming-hollerith.md п.4г) — «строка N файла» вместо нумерации
  // «2.»/«4.» у позиции (см. backend FeoPlannedItem.source_row). null —
  // позиция заведена в GALA вручную либо подписи сняты кнопкой «Убрать
  // номера строк файла».
  source_row?: number | null
  // Значок дубля строки листа (бэкенд, задача владельца 22.10.2026) — непусто,
  // когда ЭТА ЖЕ строка файла (source_row) заведена ещё и в другой категории
  // ФЭО. Поле может пока отсутствовать на бэкенде (раздельная выкладка фронта/
  // бэкенда) — undefined читается как «нет дублей», чип не рисуется.
  source_duplicates?: { item_id: number; category_id: number; category_name: string }[]
  // Категория/вид каталога по ТОЧНОМУ совпадению нормализованного имени
  // (задача владельца, 27.10.2026) — считается ТОЛЬКО GET /feo-planned-items/
  // comparison (backend/app/routers/feo_planned_items_reports.py::get_comparison,
  // app/services/feo_plan_catalog_category.py). null — товара с таким именем в
  // каталоге нет, либо у совпавших товаров категория/вид расходятся (не
  // угадываем). Используется переключателем «Позиции: По категориям/Категории
  // + виды» (FeoTreeToolbar.vue feoItemsGroupBy) для группировки плановых
  // позиций — см. useFeoPlannedItemGroups.ts.
  catalog_category?: string | null
  catalog_product_type?: string | null
  // Название статьи ФЭО этой плановой позиции (задача владельца, 28.10.2026,
  // SubsidyCategoryPanel.vue — «вся субсидия по категориям товара») — нужно
  // ТОЛЬКО когда GET /feo-planned-items/comparison?subsidy_id= собирает
  // позиции РАЗНЫХ статей ФЭО в один список (backend считает его в обоих
  // режимах comparison, см. docstring FeoPlannedItemOut.feo_category_name).
  feo_category_name?: string | null
}

// Стадия уточнения позиции (ФЭО → План → Что выставили на закупку → Номенклатура
// подрядчика → Приняли) — справочная детализация, отдаётся бэкендом внутри FeoActualItem.stages.
export interface FeoStage {
  key: string
  label: string
  name: string
  quantity: number | null
  unit: string | null
  unit_price: number | null
  total: number | null
}

export interface FeoActualItem {
  purchase_item_id: number
  item_name: string
  quantity: number | null
  unit: string | null
  unit_price: number | null
  total_price: number | null
  feo_planned_item_id: number | null
  purchase_id: number
  purchase_number: number | null
  registry_number: string | null
  purchase_status: string | null
  purchase_substatus?: string | null
  wish_id?: number | null
  contract_number: string | null
  contractor_name: string | null
  product_photo?: string | null
  // Требование владельца (2026-08-05): факт появляется с «Заказано», уточняется закрывающими
  // документами при «Поставлено»/«Оплачено» — см. calcDiff/FACT_STATUSES в SubsidiesView.vue.
  final_unit_price?: number | null
  final_total?: number | null
  acceptance_doc_amount?: number | null
  contract_price?: number | null
  purchase_items_count?: number | null
  fact_amount?: number | null
  fact_confirmed?: boolean
  fact_allocated?: boolean
  over_plan?: boolean
  // Разворот по стадиям уточнения наименования/кол-ва (панель «план vs факт», см. FeoStage)
  stages?: FeoStage[]
  // Владелец, 2026-08-13: остановка закупки — read-only, системой проставляется в
  // POST /api/wishes/{wish_id}/stop. ⚠️ /feo-planned-items/comparison пока не
  // выбирает и не отдаёт эти поля на строке позиции (только Purchase.status) —
  // поля опциональны и на практике сейчас всегда undefined, маркер «ЗАКУПКА
  // ОСТАНОВЛЕНА» ниже по файлу не появится, пока бэкенд их не добавит.
  stopped_at?: string | null
  stopped_by_name?: string | null
  // Часть объединённой позиции (план merged-item-parts.md) — какой элемент
  // FeoPlannedItem.parts получила эта строка закупки (импорт факта); null —
  // позиция не объединённая, ИЛИ часть не выбрана.
  feo_plan_part_key?: string | null
}

// ── Левая группа колонок панели «план vs факт» (см. leftGroupInfo в feoCategoryUtils.ts) ──
export interface FeoLeftGroupInfo {
  name: string
  quantity: number | null
  unit: string | null
  unitPrice: number | null
  total: number | null
  isContract: boolean
}

// ── Позиции заявок «из закупок», привязанные к категории ФЭО (панель «План vs
// факт», волна 5b) — вынесены из SubsidiesView.vue (interface FeoReqItem) при
// разбиении useKpiDrilldown.ts: используется и деревом ФЭО (остаётся в
// SubsidiesView.vue), и KPI drill-down (kpiItemMatches из constants/kpiMetrics.ts
// принимает эту форму структурно). Единственный источник — не копия (Правило №6).
export interface FeoReqItem {
  id: number
  item_name: string
  quantity: number
  unit: string | null
  unit_price: number
  total_price: number
  purchase_id: number
  purchase_number: number | null
  registry_number: string | null
  purchase_status: string
  purchase_substatus?: string | null
  wish_id: number | null
  category: string
  product_type: string
  product_photo?: string | null
  // Phase KPI-drilldown: расширено бэкендом, старый бэк может не отдавать — все опциональны
  contract_id?: number | null
  purchase_contract_type?: string | null
  contract_type?: string | null
  contract_status?: string | null
  contract_number?: string | null
  // Anti-doublecount: позиция привязана к плановой позиции (feo_planned_items) — РАСХОДУЕТ
  // её план, а не складывается с ним поверх. wish_item_id — исходная позиция заявки (справочно).
  feo_planned_item_id?: number | null
  wish_item_id?: number | null
  // Задача владельца «план ≠ факт» (сессия 2026-08-06, шаг 5): снимок ТЗ — заморожен
  // с момента объявления закупки (см. purchase_items.planned_*), фолбэк на текущие
  // quantity/unit_price/total_price для старых записей без снимка — см. backend
  // /feo-categories/planned-purchase-items.
  planned_quantity?: number | null
  planned_unit_price?: number | null
  planned_total?: number | null
  // Факт — та же формула, что и FeoActualItem.fact_amount (comparison-эндпоинт):
  // точное сопоставление по ContractItem.source_item_id, иначе пропорция от
  // purchases.contract_price. null — факта ещё нет (план_schedule/нет договорных данных).
  fact_amount?: number | null
  fact_quantity?: number | null
  fact_unit_price?: number | null
  fact_confirmed?: boolean
  fact_allocated?: boolean
  // Владелец, 2026-08-13: остановка закупки — см. аналогичный комментарий у
  // FeoActualItem.stopped_at. /feo-categories/planned-purchase-items тоже пока
  // не отдаёт эти поля — на практике всегда undefined.
  stopped_at?: string | null
  stopped_by_name?: string | null
}

// Режим базы для колонок «Плановое кол-во/сумма/остаток» дерева ФЭО — вынесен
// сюда вместе с FeoReqItem (используется и useKpiDrilldown.ts, и деревом).
export type PlannedBase = 'all' | 'manual' | 'requests' | 'purchases'

// ── Дерево ФЭО: превышение плана/финансирования (волна 5c) ────────────────────
// Вынесены из SubsidiesView.vue при разбиении на composables/subsidies/useFeoTree*.ts
// (единственный источник — раньше объявлены только там; Правило №6).
export interface ExcessCulprit {
  purchase_id: number | null
  purchase_number: string | number | null
  item_name: string | null
  amount_before: number
  amount_at_crossing: number
  cumulative_after: number
  // Владелец, Волна 1 п.13 (2026-09-13): без этих двух чисел плашка называла
  // только «накопленный итог на момент пересечения» (cumulative_after) и это
  // читалось как «добавочная сумма», которую владелец складывал с итоговым
  // планом — total_plan_amount/total_excess (то же число, что в чипе
  // «превышение N — требуется согласование», см. excessFor) дают текст,
  // который не провоцирует такое сложение. См. find_excess_culprit
  // (backend/app/services/feo_plan_excess.py) — оттуда и приходят эти поля.
  total_plan_amount: number
  total_excess: number
  // Задача владельца 22.10.2026, дословно: «должно подсвечивать красным
  // последнее добавленное, из-за чего произошёл переход через лимит плана
  // или ФЭО» — пример: чайник и термопот, добавленные в «Бытовую технику».
  // Поля выше (purchase_id/item_name/amount_before/...) называют ТОЛЬКО
  // первую пересекшую границу позицию — culprits ниже отдаёт ВСЮ цепочку
  // (от пересекающей ВКЛЮЧИТЕЛЬНО и до конца, в порядке добавления), чтобы
  // подсветить КАЖДУЮ строку, а не только одну. Может отсутствовать на
  // старом бэкенде (undefined) — фронт в этом случае ведёт себя как раньше
  // (один виновник через purchase_id/item_name).
  culprits?: {
    planned_item_id: number | null
    purchase_id: number | null
    purchase_number: string | number | null
    purchase_item_id: number | null
    category_id: number | null
    item_name: string | null
    amount: number
  }[]
}
export interface ExcessPlanItemPurchase {
  id: number
  registry_number: string | number | null
  purchase_number: string | number | null
  status: string | null
  status_label: string | null
  amount: number
  stopped_at: string | null
}
export interface ExcessPlanItem {
  id: number
  name: string
  amount: number
  purchases: ExcessPlanItemPurchase[]
}
export interface PlanTreeEntry {
  display: number; display_quantity: number
  full_display?: number
  excess_amount?: number; excess_pending?: boolean; excess_approved?: boolean
  plan_manual?: number; ordered_sum?: number; residual?: number; consumed?: number
  // Правка 12.10.2026 (план lazy-swimming-hollerith.md, п.4б) — «план из
  // файла» (владелец): Σ amount активных плановых позиций узла+поддерева
  // БЕЗ замещения «заказ вместо плана» (plan_manual для plan_source=
  // 'planned_items' это замещение УЖЕ содержит, см. compute_feo_plan_tree).
  plan_items_raw?: number
  // Задача владельца (13.10.2026) — «перерасход по заказам», зеркало
  // plan_items_raw выше (ПРАВИЛО №6): plan_items_raw + order_overspend −
  // order_economy == plan_manual, не влияет на plan/display/excess_*.
  order_overspend?: number
  order_economy?: number
  qty_plan?: number
  plan?: number; fact?: number; fact_quantity?: number
  excess_fact_over_plan?: number; excess_fact_pending?: boolean; excess_fact_approved?: boolean
  excess_over_feo?: number; excess_culprit?: ExcessCulprit | null
  over?: number
  manual_plan_entered?: number
  excess_plan_over_manual?: number
  excess_plan_approved?: boolean
  excess_plan_pending?: boolean
  excess_plan_items?: ExcessPlanItem[]
  excess_approval_amount?: number | null
  excess_approval_at?: string | null
  excess_approval_by_name?: string | null
  excess_approval_plan_before?: number | null
  excess_approval_plan_after?: number | null
  plan_source?: 'planned_items' | 'manual_sum'
  manual_plan_amount?: number | null
  // Раздел E1 (план ancient-prancing-music.md, 2026-09-21) — «товары/услуги»
  // на КАЖДОМ узле дерева (compute_feo_plan_tree, backend/app/services/
  // feo_plan_tree.py:1091-1099): goods+services+unspecified == соответствующему
  // итогу узла (plan/budget-эквивалент/fact) — тест test_feo_plan_tree_type_split.py.
  plan_goods?: number; plan_services?: number; plan_unspecified?: number
  // ИСПРАВЛЕНИЕ (22.10.2026, ПРАВИЛО №6, backend/app/services/
  // feo_type_excess_basis.py) — typed-базис excess_plan_over_feo_* (НЕ
  // «Запланировано»/«Бюджет», те читают plan_goods/plan_services выше без
  // изменений): plan_<kind> минус та часть, что гарантированно осела в
  // unspecified ФЭО статьи «своей суммой». excess_plan_over_feo_goods/services
  // (ниже) УЖЕ посчитаны backend'ом от этого поля — фронт не пересчитывает.
  plan_typed_goods?: number; plan_typed_services?: number
  feo_goods?: number; feo_services?: number; feo_unspecified?: number
  fact_goods?: number; fact_services?: number; fact_unspecified?: number
  // Задача владельца «Б, продолжение» (13.10.2026) — null, если у узла нет
  // своей явной суммы ФЭО (или своя typed-разбивка уже есть по строкам);
  // иначе budget узла + пул плана по видам (goods/services/payroll/
  // unspecified), которым backend (_feo_by_kind/split_amount_by_kind_pool,
  // feo_plan_tree.py) РЕАЛЬНО поделил этот budget — подпись «из чего бюджет
  // вида» в FeoCardDrillDialog.vue читает проценты отсюда, не считает заново.
  // Решение владельца 14.10.2026 (ДНР_Правильная id 98) — info существует
  // ТОЛЬКО когда ФЭО узла приравнено к плану (budget == Σ пула до копейки);
  // своя сумма, не совпадающая с планом, больше НЕ делится по видам вообще
  // (budget целиком в unspecified) — тогда это поле null, aligned=true
  // присутствует только внутри непустого info (см. feo_plan_tree.py::
  // _feo_split_explicit_info).
  feo_split_explicit?: { budget: number; pool: { goods: number; services: number; payroll: number; unspecified: number }; aligned?: boolean } | null
  // Решение владельца (02.10.2026): «Оплачено (по отметке)» — Σ(payment_amount +
  // payment_amount_declared), «Подтверждено выпиской» — Σ payment_amount — см.
  // backend/app/services/feo_plan_payments.py.
  paid_marked?: number
  paid_confirmed?: number
  // Раздел E2 — 4 НЕЗАВИСИМЫХ контроля превышения по типу (kind — см.
  // TypeExcessKind ниже), каждый со своим amount/pending/approved. НЕ имеют
  // legacy-фолбэка (backend/app/services/feo_plan_tree.py::_exact_kind_appr) —
  // независимы и от старых трёх видов (excess_amount и т.п. выше), и друг от
  // друга (одобрение goods не гасит services).
  excess_plan_over_feo_goods?: number
  excess_plan_over_feo_goods_pending?: boolean
  excess_plan_over_feo_goods_approved?: boolean
  excess_plan_over_feo_services?: number
  excess_plan_over_feo_services_pending?: boolean
  excess_plan_over_feo_services_approved?: boolean
  excess_fact_over_plan_goods?: number
  excess_fact_over_plan_goods_pending?: boolean
  excess_fact_over_plan_goods_approved?: boolean
  excess_fact_over_plan_services?: number
  excess_fact_over_plan_services_pending?: boolean
  excess_fact_over_plan_services_approved?: boolean
  // Квик-план 2026-10-02 («Деньги субсидии», узел дерева ФЭО, см.
  // PLAN.md п.5): committed/planned_not_committed — та же формула, что и на
  // уровне субсидии (SubsidyRow выше), redistributable — null, если у узла
  // не задан бюджет (используется fallback на planned_not_committed, см.
  // useFeoTreeAmounts.ts::feoResidualNoteFor/feoPlanConsumedNoteFor).
  committed?: number
  planned_not_committed?: number
  redistributable?: number | null
  // Решение владельца (02.10.2026, PLAN.md money-redistribution шаг 3): сколько ₽
  // договоров БЕЗ плановой позиции включено в plan/display узла (own + Σ детей) —
  // см. backend/app/services/feo_plan_common.py::plan_floor_addition. Нужно
  // фронту, чтобы объяснить расхождение «Запланировано» с Σ плановых позиций.
  plan_floor_added?: number | null
}
export interface PlanExcessStep {
  id: number; approval_id: number; user_id: number | null; order_num: number
  role_name: string | null; full_name: string | null; status: string
  comment: string | null; decided_at: string | null; decided_by_user_id: number | null
}
export interface PlanExcessApprovalDto {
  id: number
  // Владелец, задача 2026-09-21 (раздел D): уровень «субсидия целиком» —
  // feo_category_id=null (см. app.services.plan_excess_kinds.level_for_category_id,
  // backend/app/routers/plan_excess.py::_approval_dict). Раньше поле было ВСЕГДА
  // числом — старые три вида (kind='over_feo'/'fact_over_plan'/'plan_over_manual')
  // остаются category-only, только новые 4 вида по типу умеют уровень 'subsidy'.
  feo_category_id: number | null
  subsidy_id: number
  // kind/kind_label/level — единственный источник подписей
  // app.services.plan_excess_kinds (ПРАВИЛО №6). level — 'category' | 'subsidy'.
  kind?: string
  kind_label?: string
  level?: 'category' | 'subsidy'
  excess_amount: number; plan_amount: number | null; budget_amount: number | null
  status: string; mode: string; requested_by_id: number | null
  created_at: string | null; resolved_at: string | null; comment: string | null
  steps: PlanExcessStep[]
  self_approval?: boolean; warning?: string | null
  can_decide?: boolean
}

// ── Раздел E (план ancient-prancing-music.md, 2026-09-21): контроли
// превышения ПО ТИПУ (товары/услуги) — 4 вида, НЕЗАВИСИМЫЕ от старых трёх
// (excess_amount/excess_fact_over_plan/excess_plan_over_manual) и друг от
// друга; каждый — на ДВУХ уровнях (category/subsidy). Единственный источник
// констант на фронте — composables/subsidies/useFeoTreeExcess.ts::
// TYPE_EXCESS_KIND_DEFS (Правило №6), сюда вынесен только тип значений.
export type TypeExcessKind =
  | 'plan_over_feo_goods' | 'plan_over_feo_services'
  | 'fact_over_plan_goods' | 'fact_over_plan_services'

export interface TypeExcessInfo {
  amount: number
  pending: boolean
  approved: boolean
  approval: PlanExcessApprovalDto | null
}

// Раздел E1 — итог по СУБСИДИИ целиком (GET /api/feo-categories/plan-tree,
// ключи "subsidy_type_totals"/"subsidy_type_excess" — см. backend/app/services/
// feo_plan_tree.py::compute_subsidy_type_summary и backend/app/routers/
// feo_plan_reads_tree.py:205-210). Composables/subsidies/useFeoTreeState.ts
// (splitPlanTree) НЕ фильтрует эти два строковых ключа из planTreeByCat — они
// проезжают в ЕЁ Record<number,...> нетронутыми (объявленный тип — компромисс,
// см. докстринг splitPlanTree), useFeoTreeExcess.ts читает их оттуда же по
// строковому ключу (единственное место с этим кастом, не копировать).
export interface SubsidyTypeTotals {
  plan_goods: number; plan_services: number; plan_unspecified: number
  feo_goods: number; feo_services: number; feo_unspecified: number
  fact_goods: number; fact_services: number; fact_unspecified: number
  // ФОТ и выплаты персоналу (07.10.2026, план dnr-feo-cards, задача 1) — тот
  // же backend/app/services/type_totals.py (_EMPTY_TOTALS уже включает эти
  // поля всегда, не опционально).
  plan_payroll: number; feo_payroll: number
  // ИСПРАВЛЕНИЕ (22.10.2026, ПРАВИЛО №6) — typed-базис plan_over_feo_* на
  // уровне субсидии (см. комментарий у plan_typed_goods выше в узле дерева) —
  // Σ plan_typed_<kind> корневых узлов (compute_subsidy_type_summary).
  // Опциональны — старый кэш/моки без этих полей не ломаются, читающий код
  // фолбэкает на plan_goods/plan_services (см. freeByKindFromTypeTotals).
  plan_typed_goods?: number; plan_typed_services?: number
}
export type SubsidyTypeExcess = Record<TypeExcessKind, { amount: number; pending: boolean; approved: boolean }>

// ── Дерево ФЭО: настройки отображения (localStorage), персистятся useFeoTreePrefs.ts ──
export type FeoItemsGroupBy = 'none' | 'category' | 'category_type' | 'category_subsidy' | 'by_purchases'

export interface FeoDisplayPrefs {
  plannedBase?: PlannedBase
  // 'category_subsidy' (задача владельца, 28.10.2026) — «По категориям — вся
  // субсидия»: дерево ФЭО заменяется SubsidyCategoryPanel.vue, которая группирует
  // ВСЕ плановые позиции субсидии по категории каталога независимо от статьи ФЭО
  // (см. docstring SubsidyCategoryPanel.vue). Остальные три значения — прежний
  // режим (группировка внутри категории ФЭО, дерево остаётся на экране).
  feoItemsGroupBy?: FeoItemsGroupBy
  // Фильтр «Все / Товары / Услуги» (задача владельца, 28.10.2026) — работает и в
  // обычном дереве (FeoLevel5Panel.vue), и в SubsidyCategoryPanel.vue; единственный
  // источник классификации — kindOf() (@/utils/itemTypeKind.ts, ПРАВИЛО №6,
  // «работа» считается услугой). 'all' — дефолт, ничего не меняется без этой задачи.
  feoItemTypeFilter?: 'all' | 'goods' | 'services'
  expandedIds?: number[]
  expandedReqItems?: number[]
  expandedItemPanels?: number[]
  expandedPlannedItems?: number[]
  collapsedPlannedItems?: number[]
}

// ── Дерево ФЭО: позиции «из заявок» как узлы дерева (useFeoReqItems.ts) ────────
export interface FeoVirtualGroup {
  name: string
  unit: string | null
  qty: number
  total: number
  category: string
  product_type: string
  items: FeoReqItem[]
}
export interface FeoReqRow {
  key: string
  header: string
  level: number
  count: number
  sumQty: number
  sum: number
  group: FeoVirtualGroup | null
  items: FeoReqItem[]
}
export interface FeoPurchaseFolder {
  purchase_id: number
  purchase_number: number | null
  registry_number: string | null
  purchase_status: string
  purchase_substatus?: string | null
  wish_id: number | null
  qty: number
  unit: string | null
  total: number
  items: FeoReqItem[]
  stopped_at?: string | null
  stopped_by_name?: string | null
}

// ── Дерево ФЭО: разворот стадий уточнения (useFeoLevel5.ts) ────────────────────
export interface FeoStageRow {
  stage: FeoStage
  nameChanged: boolean
  qtyDeltaLabel: string | null
  qtyDeltaColor: string
  priceDeltaLabel: string | null
  priceDeltaColor: string
}
export type DiffActual = { total_price?: number | string | null; fact_amount?: number | string | null; purchase_status?: string | null }

// ── Импорт ФЭО из Excel (FeoImportWizard.vue/useFeoImport.ts) ─────────────────
export interface FeoWarning {
  kind: 'level_gap' | 'level_duplicate' | 'sum_mismatch' | 'sum_without_qty' | 'parent_sum_mismatch'
    | 'level_name_in_number_column' | 'item_promoted_to_level2' | 'item_type_unknown'
    | 'column_shift' | 'group_plan_ignored' | 'plan_vs_items_mismatch' | 'plan_skipped_has_items'
    // Баг 2026-09-09: 'subsidy_name_ignored' — открытая субсидия перебила
    // другую, названную в файле (см. resolve_target_subsidy_id в
    // app/services/feo_import_common.py). Агрегированное предупреждение на
    // импорт, без привязки к строке/имени, поэтому row/name у него null.
    | 'subsidy_name_ignored'
    // Задача владельца 2026-09-09: 'amount_without_level2' — в строке есть
    // Сумма по ФЭО, но Уровень 2 пуст и строка не подходит под промоушен
    // (см. feo_import_apply.py) — деньги теряются молча без этого текста.
    // 'budget_overwritten_by_row' — несколько строк подряд задают Сумму по
    // ФЭО ОДНОГО И ТОГО ЖЕ узла (см. budget_writes в feo_import_apply.py) —
    // последняя побеждает, это предупреждение делает видимым сам факт и все
    // строки-кандидаты, а не только итог.
    | 'amount_without_level2' | 'budget_overwritten_by_row'
    // Волна 4, п.23 (владелец): полное совпадение имени Ур.5 в одной
    // категории — раньше был единственный warning 'duplicate_row_in_file'
    // («учтена последняя строка», самовольное объединение, запрещено
    // владельцем). Теперь решение по каждой ГРУППЕ явное (см.
    // FeoDuplicateGroup/duplicate_groups ниже, показывается на шаге
    // предпросмотра) — 'duplicate_group_merged' появляется в warnings ТОЛЬКО
    // когда человек выбрал «объединить» для конкретной группы (см.
    // app/services/feo_import_duplicates.py::_upsert_merge); выбор «оставить
    // как есть» (по умолчанию) предупреждения не создаёт — это больше не
    // аномалия, а нормальный путь.
    | 'duplicate_group_merged'
    // Владелец (2026-09-16): выбор человека «взять сумму позиций» для
    // категории, у которой заполнены ОБА источника (см.
    // FeoCategorySumConflictGroup) — появляется в warnings ТОЛЬКО когда
    // резолюция группы 'items' (см. apply_category_sum_conflicts); выбор
    // 'own' (по умолчанию) предупреждения не создаёт — прежнее поведение.
    | 'category_sum_replaced_by_items'
    // Задача 2026-09-22: строка файла называет товар/услугу/работу, которая
    // отличается от значения уже существующего товара в каталоге (см.
    // FeoItemTypeConflict ниже) — 'item_type_from_catalog' информационное
    // (значение пусто в файле, взято из каталога), 'item_type_conflict_
    // unresolved' — конфликт есть, а решения человека нет (импорт возьмёт
    // значение из файла по умолчанию, каталог не изменится).
    | 'item_type_from_catalog' | 'item_type_conflict_unresolved'
  row: number | null
  name: string | null
  message: string
}

// Задача 2026-09-22: товар/услуга/работа в файле импорта отличается от
// значения уже сопоставленного товара в каталоге — решение по каждой строке
// принимает человек (см. блок «Товар/услуга расходятся с каталогом» в
// FeoImportItemTypeConflicts.vue). Бэкенд отдаёт этот список и в
// предпросмотре (dry_run), и в результате боевого импорта — единственный
// источник построения списка и применения решения (Правило №6).
export interface FeoItemTypeConflict {
  row: number
  item_name: string
  file_type: 'товар' | 'услуга' | 'работа'
  catalog_type: 'товар' | 'услуга' | 'работа' | null
  product_id: number
  product_name: string
  decision: 'file' | 'catalog' | null
}

// Волна 4, п.23 (владелец): группа строк файла с ПОЛНЫМ (после нормализации
// пробелов/регистра) совпадением имени плановой позиции внутри одной и той
// же категории — решение «оставить как есть» (по умолчанию, каждая строка —
// своя позиция) или «объединить» (суммы/количества складываются, цена — от
// деления) принимает человек ПО КАЖДОЙ ГРУППЕ ОТДЕЛЬНО, см.
// app/services/feo_import_duplicates.py (единственный источник — раньше
// объединение/«взять последнюю» делалось самовольно).
export interface FeoDuplicateGroupRow {
  row: number
  qty: number | null
  unit: string | null
  amount: number | null
}
export interface FeoDuplicateGroup {
  key: string
  category_path: string
  name: string
  rows: FeoDuplicateGroupRow[]
  count: number
  sum_before: number | null
  qty_before: number | null
  merged_preview: { qty: number | null; unit: string | null; price: number | null; amount: number | null; prices_differ?: boolean }
  // Присутствует только в ОТВЕТЕ (после того, как это решение уже применено
  // сервером) — на предпросмотре (dry-run) до выбора человека равно 'keep'
  // (серверный дефолт), фронт держит собственный выбор в
  // feoImport.duplicateResolutions[key] и не читает это поле для UI-стейта.
  resolution?: 'merge' | 'keep'
}

// Владелец (2026-09-15, опрос): одна КАТЕГОРИЯ (строка-заголовок без
// «Плановой позиции»), чья «Сумма по ФЭО» объявлена в файле НЕСКОЛЬКИМИ
// строками с РАЗНЫМИ суммами — импорт не берёт молча последнюю, решение по
// каждой такой категории отдельно принимает человек (варианты: первая /
// последняя / сложить), тот же паттерн карточек с радио, что и у
// FeoDuplicateGroup выше. См. backend/app/services/feo_import_budget_conflicts.py
// (единственный источник построения групп и применения решения).
export interface FeoBudgetConflictRow {
  row: number
  amount: number | null
}
// Владелец 2026-09-22 (дословно): «Там 4 суммы — должно предлагать 4 суммы
// на выбор. Было бы 3 — три. Это динамическое поле» — один пункт радио-группы
// на КАЖДУЮ строку файла (options.rows), value = `row:<номер строки>`
// (backend/app/services/feo_import_budget_conflicts.py, тот же формат, что и
// принимает duplicate_resolutions для ключей budget::).
export interface FeoBudgetConflictRowOption {
  value: string // `row:<row>`
  row: number
  amount: number | null
}
export interface FeoBudgetConflictGroup {
  key: string
  name: string
  category_path: string
  rows: FeoBudgetConflictRow[]
  options: {
    first: { row: number; amount: number | null }
    last: { row: number; amount: number | null }
    sum: { amount: number | null }
    rows: FeoBudgetConflictRowOption[]
  }
  // Присутствует только в ОТВЕТЕ (решение уже применено сервером) — на
  // предпросмотре (dry-run) до выбора человека равно 'last' (серверный
  // дефолт — прежнее поведение «последняя побеждает»); фронт держит
  // собственный выбор в feoImport.duplicateResolutions[key] (тот же канал,
  // что и у FeoDuplicateGroup, ключи различаются префиксом `budget::`).
  // Строка (row:<N>) — тоже допустимое значение (Правило №6 — не заводить
  // отдельного строкового типа под то же поле).
  resolution?: string
}

// Владелец (2026-09-16, дословно): сумма категории «по ФЭО» — либо её
// собственная сумма (строка-заголовок с числом), либо сумма вложенных
// позиций; если в файле заполнены ОБА источника ОДНОЙ категории — импорт не
// берёт молча собственную сумму (как это уже делает compute_budget_map,
// subsidy_budget.py — это остаётся поведением ПО УМОЛЧАНИЮ), а даёт
// выбрать. Тот же паттерн карточек с радио, что и у FeoBudgetConflictGroup
// выше. См. backend/app/services/feo_import_budget_conflicts.py::
// apply_category_sum_conflicts (единственное место построения групп).
export interface FeoCategorySumConflictGroup {
  key: string
  name: string
  category_path: string
  own_amount: number | null
  items_amount: number | null
  items_count: number
  options: ['own', 'items']
  // Присутствует только в ОТВЕТЕ (решение уже применено сервером) — на
  // предпросмотре (dry-run) до выбора человека равно 'own' (серверный
  // дефолт — прежнее поведение, явная сумма узла главнее); фронт держит
  // собственный выбор в feoImport.duplicateResolutions[key] (тот же канал,
  // ключи различаются префиксом `catsum::`).
  resolution?: 'own' | 'items'
}
export interface FeoUnmatchedNode {
  id: number
  path: string
  kind: 'empty' | 'needs_mapping'
  suggestion: string | null
  suggestion_reason: string | null
  load: {
    purchases?: number
    purchase_items?: number
    wishes?: number
    wish_items?: number
    products?: number
    feo_planned_items?: number
  }
  blocking_purchases: { id: number; purchase_number: number | null; subject: string; status: string; status_label: string }[]
}
export interface FeoRemapApplied {
  old_path: string
  new_path: string
  counts: Record<string, number>
}
export interface FeoImportResult {
  created: number
  updated?: number
  skipped: number
  errors: { row: number; name: string; message: string }[]
  updated_details?: { row: number; name: string; reason: string }[]
  skipped_details?: { row: number; name: string; reason: string }[]
  created_details?: { row: number; name: string; reason: string }[]
  warnings?: FeoWarning[]
  duplicate_groups?: FeoDuplicateGroup[]
  budget_conflict_groups?: FeoBudgetConflictGroup[]
  category_sum_conflict_groups?: FeoCategorySumConflictGroup[]
  item_type_conflicts?: FeoItemTypeConflict[]
  comments_created?: number
  unmatched?: FeoUnmatchedNode[]
  new_paths?: string[]
  deleted_count?: number
  relinked_count?: number
  deleted_details?: { path: string; reason: string }[]
  remap_applied?: FeoRemapApplied[]
  remap_aborted_reason?: string | null
  version_created?: boolean
  deletes_applied?: boolean
  // Решение владельца 05.10.2026: файл шаблона ФЭО мог нести необязательный
  // блок «Факт» (статусы уже прошедших закупок) — мастер ФЭО после успешной
  // загрузки предлагает перейти в «Импорт факта» с ТЕМ ЖЕ файлом, см.
  // app/services/feo_import_fact_summary.py (единственный источник счёта).
  has_fact_columns?: boolean
  fact_rows?: number
}
