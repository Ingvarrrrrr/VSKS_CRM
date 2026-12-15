from pydantic import BaseModel, ConfigDict, field_validator
from typing import List, Optional
from datetime import datetime, date
from decimal import Decimal

from app.schemas.products import PriceFreshnessOut

# wishes.title — VARCHAR(500). Заголовок формируется на фронте из названий
# позиций; при множестве товаров он может превысить лимит → раньше падало
# INTERNAL_ERROR (StringDataRightTruncation). Клампим централизованно.
_TITLE_MAX = 500


def _clamp_title(v: Optional[str]) -> Optional[str]:
    if v and len(v) > _TITLE_MAX:
        return v[:_TITLE_MAX - 1] + "…"
    return v


def _blank_to_none(v):
    """Пустая строка из формы для опционального поля = «не заполнено» = None.
    Иначе pydantic роняет date/Decimal на '' с непонятным VALIDATION_ERROR."""
    if isinstance(v, str) and v.strip() == "":
        return None
    return v


class WishItemPurchaseMatch(BaseModel):
    """W-diff (2026-08-13): сведения о «двойнике» позиции заявки в закупке —
    нужны фронту для двух вещей, которые он сам посчитать не может:
    1) какие позиции остановлены, а какие идут (purchase_stopped_at);
    2) чип «в закупке иначе» — сравнение feo_category_id/quantity/unit_price/
       total_price этой модели с одноимёнными полями WishItemOut.

    Только читает, ничего не чинит: если сопоставить не удалось — все поля
    пустые (match_method=None), кроме, при неоднозначности по имени,
    ambiguous_candidates_count.
    """
    # 'wish_item_id' — надёжная прямая связь purchase_items.wish_item_id;
    # 'item_name' — старые данные без связи, сопоставлено по точному
    #   нормализованному имени (единственный кандидат) среди позиций закупок
    #   ЭТОЙ ЖЕ заявки;
    # 'item_name_qty' — по имени нашлось НЕСКОЛЬКО позиций закупки, но после
    #   сужения точным совпадением quantity остался ровно один кандидат
    #   (напр. одно и то же название дважды в заявке с разным количеством —
    #   человек различает их количеством, не наугад);
    # 'item_name_ambiguous' — по имени (и, если пробовали, по количеству)
    #   всё ещё НЕСКОЛЬКО позиций закупки (см. ambiguous_candidates_count) —
    #   специально не выбираем наугад, остальные поля в этом случае пустые.
    match_method: Optional[str] = None
    ambiguous_candidates_count: Optional[int] = None  # только при match_method='item_name_ambiguous'
    purchase_item_id: Optional[int] = None
    purchase_id: Optional[int] = None
    purchase_number: Optional[int] = None
    purchase_status: Optional[str] = None
    # Не пусто — закупка (или её рамочный договор) остановлена: см. app.routers.wishes.stop_wish.
    # По этому полю фронт красит позицию как «остановлена» vs «идёт».
    purchase_stopped_at: Optional[datetime] = None
    feo_category_id: Optional[int] = None
    feo_category_name: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    total_price: Optional[float] = None
    model_config = ConfigDict(from_attributes=True)


class WishPurchaseSync(BaseModel):
    """Ответ повторного согласования заявки, у которой уже есть закупка (план
    crystalline-soaring-heron.md, п.2) — приведение существующей закупки к
    текущему состоянию заявки. См. app.routers.wishes._sync_purchase_from_wish.
    Фронт использует для предпросмотра «что изменилось» (предмет было/стало,
    добавленные/убранные/изменённые позиции). `blocked_reason` непусто, если
    закупка ушла дальше «Плана закупок» — тогда предмет/состав НЕ менялись, и
    остальные списки (items_added/items_removed/items_changed) пустые.

    QA-правки (2026-08-21): items_conflicted — поля (quantity/unit_price/
    total_price), которые правили В ЗАКУПКЕ после переноса (значение разошлось
    со снимком planned_*) — из заявки НЕ перезаписаны, конфликт возвращён на
    показ человеку. items_kept_manual — строки закупки без живой связи с этой
    заявкой (заведены закупщиком прямо в закупке) — НЕ удалены при сверке с
    заявкой, но и не участвуют в её составе; список для «эти позиции остались,
    не потерялись»."""
    purchase_id: int
    registry_number: Optional[str] = None
    subject_before: Optional[str] = None
    subject_after: Optional[str] = None
    items_added: List[dict] = []
    items_removed: List[dict] = []
    items_changed: List[dict] = []
    items_conflicted: List[dict] = []
    items_kept_manual: List[dict] = []
    blocked_reason: Optional[str] = None
    # Задача A (владелец, лист 2 №2, 2026-09-20): заявка, распределённая
    # канбаном на НЕСКОЛЬКО закупок — верхние поля (purchase_id/…/items_added/…)
    # остаются АГРЕГАТОМ по всем закупкам заявки (обратная совместимость с
    # текущим потребителем, см. useWishesContext.ts::showPurchaseSync), а
    # разбивка по каждой закупке — здесь, для будущего UI. Пусто для
    # одиночной закупки (см. app.services.wish_distribution._sync_purchase_from_wish).
    purchases: List[dict] = []
    model_config = ConfigDict(from_attributes=True)


class WishPurchaseSummary(BaseModel):
    """Пункт 4 (владелец, 2026-08-13): «из согласованной заявки нужно перейти
    в закупку(и), которые из неё исполняются; если их несколько — выпадающий
    список». purchase_ids (List[int]) для этого недостаточно — фронту нужны
    номер/статус/сумма для каждой закупки, чтобы список был осмысленным, без
    догадок и доп. запросов на клике. Заполняется батчем (см. _wish_purchase_summaries_map
    в app.routers.wishes) — так же, как purchase_ids/items_total рядом."""
    id: int
    purchase_number: Optional[int] = None
    registry_number: Optional[str] = None
    item_name: Optional[str] = None
    status: Optional[str] = None
    status_label: Optional[str] = None
    amount: Optional[Decimal] = None
    stopped_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class WishItemOut(BaseModel):
    id: int
    product_id: Optional[int] = None
    item_name: str
    item_type: Optional[str] = "товар"
    quantity: Optional[float] = 1
    unit: Optional[str] = "шт"
    unit_price: Optional[float] = 0
    total_price: Optional[float] = 0
    country_origin: Optional[str] = "РФ"
    target_column_key: Optional[str] = None  # Phase 13 D-04: kanban column override
    feo_category_id: Optional[int] = None  # B9: per-item FEO category
    feo_planned_item_id: Optional[int] = None  # привязка к плановой позиции плана закупок (mirrors PurchaseItem.feo_planned_item_id)
    planned_item_auto_created: Optional[bool] = None
    feo_planned_item_match_confirmed: bool = False  # человек подтвердил похожую-поимени привязку (см. WishItem model)
    needed_date: Optional[date] = None  # W2: дата потребности per-item
    vat_rate: Optional[str] = None  # per-item НДС ставка (mirrors PurchaseItem.vat_rate)
    vat_on_top: Optional[bool] = None  # «НДС сверху» этой строки (mirrors PurchaseItem.vat_on_top)
    over_plan: bool = False  # false — расходует план элемента ФЭО; true — сверх плана (mirrors PurchaseItem.over_plan)
    # Позиция ЗАГРУЖЕНА из Плана закупок (владелец, 14.10.2026, mirrors
    # PurchaseItem.from_plan) — см. app/services/feo_item_lock.py.
    from_plan: bool = False
    # item-forms-accommodation-transport.md: поля спец-формы (mirrors PurchaseItem.extra_attrs) —
    # заявка может завести их до конвертации, форма выводится из закупки, не из заявки.
    extra_attrs: dict = {}
    # «Проживание и питание» (mirrors PurchaseItem.item_form, миграция
    # w7x8y9z0a1b2) — выбор формы ЭТОЙ строки, см. комментарий там.
    item_form: Optional[str] = None
    # W-diff (2026-08-13): «двойник» позиции в закупке — заполняется ТОЛЬКО в карточке
    # заявки (GET /{wish_id}), в списке (GET /) отсутствует (лишний вес). См. WishItemPurchaseMatch.
    purchase_match: Optional[WishItemPurchaseMatch] = None
    # Снимок товара каталога (владелец, 2026-09-20): заполняется ТОЛЬКО в карточке
    # заявки (GET /{wish_id}, см. app.services.wish_serializers._attach_item_product_snapshot),
    # в списке отсутствует — как и purchase_match выше. Одна функция-источник
    # (app.services.product_snapshot.build_product_snapshot) — то же price_freshness,
    # что и PriceFreshnessOut в GET /api/products/. has_photo=None/photo_url=None и
    # т.п. — товар не нашёлся (нет product_id и по имени не сопоставилось однозначно).
    has_photo: Optional[bool] = None
    photo_url: Optional[str] = None
    photo_link: Optional[str] = None
    # ТЗ заявки (владелец, 2026-09-20, доп. к задаче 2): WishTzSection.vue на
    # фронте раньше брало описание товара из полного каталога — без них ТЗ
    # заявки пустело, когда фронт перестал грузить каталог целиком.
    description: Optional[str] = None
    description_44fz: Optional[str] = None
    # Своё ТЗ (характеристики) ЭТОЙ позиции (владелец, 14.10.2026, план
    # item-tz-description.md) — непустое значение здесь уже учтено в
    # description выше (effective_item_tz, см. app/services/item_tz.py);
    # отдаётся отдельно, чтобы редактор позиции мог различить «своё ТЗ» от
    # «ТЗ каталога» (фронт Этапа Б).
    tz_description: Optional[str] = None
    price_updated_at: Optional[datetime] = None
    price_source: Optional[str] = None
    price_source_ref: Optional[str] = None
    price_freshness: Optional[PriceFreshnessOut] = None
    model_config = ConfigDict(from_attributes=True)


class WishItemPatch(BaseModel):
    """D-04: Patch payload for drag-drop column reassignment.

    feo_category_id (владелец, 2026-09-20, задача 3) — необязательная
    построчная смена категории ФЭО одной позиции вне полного пересбора
    состава (см. WishUpdate.items). Optional[...] = None + чтение через
    model_fields_set в роутере (как и остальные точечные патчи в проекте) —
    None-по-умолчанию НЕ должен трогать существующее значение при обычном
    drag-drop запросе (тот присылает только target_column_key). Гейтится
    app.services.wish_item_category_guard.assert_wish_item_category_from_plan."""
    target_column_key: Optional[str] = None
    feo_category_id: Optional[int] = None


class WishCreate(BaseModel):
    title: str
    category: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit: Optional[str] = None
    estimated_price: Optional[Decimal] = None
    link: Optional[str] = None
    priority: Optional[str] = None
    desired_date: Optional[date] = None
    justification: Optional[str] = None
    subsidy_id: Optional[int] = None
    feo_category_id: Optional[int] = None
    event_id: Optional[int] = None
    assigned_to: Optional[int] = None
    executor_id: Optional[int] = None
    execution_deadline: Optional[date] = None
    feo_per_item: bool = False  # режим «своя категория ФЭО для каждого товара»
    vat_mode: Optional[str] = None  # 'uniform' | 'per_item'
    # Значения НДС при vat_mode='uniform' (владелец, 2026-09-17) — зеркалируют
    # Purchase.vat_applicable/vat_rate/vat_exemption_article. None у vat_applicable
    # значит «ещё не знаю», а не «не облагается».
    vat_applicable: Optional[bool] = None
    vat_rate: Optional[int] = None
    vat_exemption_article: Optional[str] = None
    tz_vat_on_top: bool = False  # «НДС в цене или сверху» для цены ТЗ (02.10.2026)
    # Контрагент — необязательное поле (владелец, 2026-08-17): либо ссылка на
    # справочник (contractor_id), либо просто имя от руки, если контрагента
    # там ещё нет (contractor_name). Ни то, ни другое не обязательно и не
    # блокирует сохранение/согласование/конвертацию заявки.
    contractor_id: Optional[int] = None
    contractor_name: Optional[str] = None
    # Форма договора заявки (mirrors Purchase.contract_form, владелец,
    # 2026-09-15) — источник для item_form_for_wish/спец-полей позиций
    # («Проживание»/«Перевозки автобусом»/«Питание»). См. Wish.contract_form.
    contract_form: Optional[str] = None
    # Договор заявки — необязательный (владелец, 12.10.2026): см. Wish.contract_id.
    # Фронт предлагает только рамочные договоры (GET /contracts/?contract_type=...).
    contract_id: Optional[int] = None
    items: Optional[list] = None  # list of dicts with item_name, item_type, quantity, unit, unit_price, total_price, country_origin

    @field_validator('title')
    @classmethod
    def _v_title(cls, v):
        return _clamp_title(v)

    @field_validator('desired_date', 'execution_deadline', 'quantity', 'estimated_price', mode='before')
    @classmethod
    def _v_blank(cls, v):
        return _blank_to_none(v)


class WishUpdate(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit: Optional[str] = None
    estimated_price: Optional[Decimal] = None
    link: Optional[str] = None
    priority: Optional[str] = None
    desired_date: Optional[date] = None
    justification: Optional[str] = None
    subsidy_id: Optional[int] = None
    feo_category_id: Optional[int] = None
    event_id: Optional[int] = None
    assigned_to: Optional[int] = None
    executor_id: Optional[int] = None
    execution_deadline: Optional[date] = None
    # Optional[...] = None (не bool = False) намеренно: update_wish делает
    # body.model_dump(exclude_none=True) — default False затирал бы существующее
    # значение при каждом частичном PUT, не содержащем это поле.
    feo_per_item: Optional[bool] = None
    vat_mode: Optional[str] = None  # 'uniform' | 'per_item'
    # См. WishCreate — те же три поля, то же значение None у vat_applicable
    # («ещё не знаю»). update_wish обрабатывает их точечно через
    # model_fields_set, как и contractor_id ниже — общий exclude_none-дамп
    # иначе не отличит явный null от «поле не прислали».
    vat_applicable: Optional[bool] = None
    vat_rate: Optional[int] = None
    vat_exemption_article: Optional[str] = None
    tz_vat_on_top: Optional[bool] = None
    # Контрагент — см. WishCreate.contractor_id/contractor_name. Optional[...] = None,
    # как и у остальных полей формы заявки (feo_category_id/subsidy_id выше) —
    # общий model_dump(exclude_none=True) в update_wish по-прежнему трактует
    # отсутствующий/null ключ как «не менять». НО контрагент — необязательное
    # поле, которое обязано уметь и ОЧИЩАТЬСЯ явным null (иначе поставить его
    # можно, а снять — нельзя ничем). update_wish обрабатывает это точечно,
    # ПОСЛЕ общего exclude_none-дампа: смотрит body.model_fields_set (Pydantic v2
    # помечает поле как «set», если ключ реально присутствовал в теле запроса,
    # даже если значение null) — так отличает «прислали null» (очистить) от
    # «ключ не прислали вовсе» (не трогать, например автосохранение другого
    # поля). См. комментарий в app/routers/wishes.py::update_wish.
    contractor_id: Optional[int] = None
    contractor_name: Optional[str] = None
    # Форма договора заявки — см. WishCreate.contract_form. Optional[...] = None,
    # как и остальные поля формы заявки выше — общий model_dump(exclude_none=True)
    # в update_wish трактует отсутствующий/null ключ как «не менять».
    contract_form: Optional[str] = None
    # Договор заявки — см. WishCreate.contract_id. Optional[...] = None, как и
    # contractor_id выше — update_wish обрабатывает очистку точечно через
    # body.model_fields_set (общий exclude_none-дамп не отличил бы явный null
    # от «ключ не прислали»).
    contract_id: Optional[int] = None
    items: Optional[list] = None  # list of dicts with item_name, item_type, quantity, unit, unit_price, total_price, country_origin

    @field_validator('title')
    @classmethod
    def _v_title(cls, v):
        return _clamp_title(v)

    @field_validator('desired_date', 'execution_deadline', 'quantity', 'estimated_price', mode='before')
    @classmethod
    def _v_blank(cls, v):
        return _blank_to_none(v)


class WishReject(BaseModel):
    rejection_reason: str


class WishStop(BaseModel):
    """POST /{wish_id}/stop — необязательная причина остановки."""
    reason: Optional[str] = None


class WishItemFeoPatch(BaseModel):
    """Владелец (2026-08-19): согласующий из цепочки может перераспределять
    позиции заявки по категориям/плановым позициям ФЭО, НЕ трогая состав
    (название/кол-во/цену/ед./страну) — тот заблокирован для него на фронте
    (PurchaseItemsEditor readonly + feoAttrsEditable). Только эти два поля
    и попадают в патч построчно, см. patch_wish_execution."""
    id: int
    feo_category_id: Optional[int] = None
    feo_planned_item_id: Optional[int] = None


class WishExecutionPatch(BaseModel):
    """B-exec: approver sets executor + execution deadline + event + assigned_to."""
    executor_id: Optional[int] = None
    execution_deadline: Optional[date] = None
    event_id: Optional[int] = None
    feo_category_id: Optional[int] = None
    feo_per_item: Optional[bool] = None
    # Владелец (2026-09-30, инцидент РЕЕ-2026-00973/заявка №95): согласующий
    # с правом wish.edit_feo может пересмотреть не только категорию ФЭО, но и
    # субсидию заявки-компаньона авансового отчёта целиком (WishFormDialog.vue,
    # поле «Субсидия» — см. patch_wish_execution, тот же гейт, что и у
    # feo_category_id/items).
    subsidy_id: Optional[int] = None
    assigned_to: Optional[int] = None
    # Договор заявки (владелец, 12.10.2026, план lazy-swimming-hollerith.md,
    # п.2, правка 🟡): согласующий может сменить договор заявки при
    # согласовании — то же поле, что в форме автора (Wish.contract_id), тот же
    # принцип точечной очистки через model_fields_set, что и у остальных
    # полей этого патча (см. patch_wish_execution).
    contract_id: Optional[int] = None
    # Форма договора (владелец, пакет 2, 22.10.2026): согласующий может
    # сменить «Форму договора» тем же каналом, что и contract_id выше —
    # валидация значения против CONTRACT_FORM_LABELS в patch_wish_execution
    # (app/services/dictionaries.py, ПРАВИЛО №6, единственный справочник).
    contract_form: Optional[str] = None
    # Построчные ФЭО-правки согласующего (см. WishItemFeoPatch) — отдельно от
    # WishUpdate.items (тот меняет состав, доступен только автору/участнику).
    items: Optional[List[WishItemFeoPatch]] = None

    @field_validator('execution_deadline', mode='before')
    @classmethod
    def _v_blank(cls, v):
        return _blank_to_none(v)


class WishStatusForce(BaseModel):
    """Superadmin: force-set wish status (bypass workflow guards)."""
    status: str  # draft / submitted / approved / rejected / converted


class WishConvert(BaseModel):
    approved_quantity: Optional[Decimal] = None
    approved_price: Optional[Decimal] = None
    subsidy_id: Optional[int] = None


class WishOut(BaseModel):
    id: int
    org_id: int
    title: str
    category: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit: Optional[str] = None
    estimated_price: Optional[Decimal] = None
    link: Optional[str] = None
    priority: Optional[str] = None
    desired_date: Optional[date] = None
    justification: Optional[str] = None
    status: str
    rejection_reason: Optional[str] = None
    # Владелец (2026-08-19): «нужно, чтобы было видно, кто отклонил» — переживает
    # сброс WishApproval-цепочки (см. Wish.rejected_by докстринг в models/wish.py).
    rejected_by: Optional[int] = None
    rejected_at: Optional[datetime] = None
    rejected_by_name: Optional[str] = None
    created_by: int
    creator_name: Optional[str] = None
    approved_by: Optional[int] = None
    approver_name: Optional[str] = None
    purchase_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    subsidy_id: Optional[int] = None
    subsidy_name: Optional[str] = None
    feo_category_id: Optional[int] = None
    feo_per_item: bool = False  # режим «своя категория ФЭО для каждого товара»
    vat_mode: Optional[str] = None  # 'uniform' | 'per_item'
    vat_applicable: Optional[bool] = None
    vat_rate: Optional[int] = None
    vat_exemption_article: Optional[str] = None
    tz_vat_on_top: bool = False
    # Контрагент заявки — необязательный (владелец, 2026-08-17). contractor_id —
    # ссылка на справочник, contractor_name — свободный ввод, когда контрагента
    # там ещё нет. contractor_display_name — готовое имя для показа: из
    # справочника, если contractor_id задан, иначе contractor_name — фронту не
    # нужно резолвить самому (см. _enrich в app.routers.wishes).
    contractor_id: Optional[int] = None
    contractor_name: Optional[str] = None
    contractor_display_name: Optional[str] = None
    # Форма договора заявки — см. WishCreate.contract_form / Wish.contract_form.
    # Источник для item_form_for_wish() и спец-полей позиций на фронте
    # (PurchaseItemsEditor :contract-form) до конвертации в закупку.
    contract_form: Optional[str] = None
    # Договор заявки — необязательный (владелец, 12.10.2026). contract_number/
    # contract_type_label/contract_contractor_name — готовые для карточки поля
    # (см. _enrich в app.services.wish_serializers), фронту не нужно резолвить
    # сам Contract по contract_id отдельным запросом.
    contract_id: Optional[int] = None
    contract_number: Optional[str] = None
    contract_type: Optional[str] = None
    contract_contractor_name: Optional[str] = None
    event_id: Optional[int] = None
    event_name: Optional[str] = None
    assigned_to: Optional[int] = None
    assignee_name: Optional[str] = None
    assigned_to_name: Optional[str] = None  # alias for legacy frontend
    executor_id: Optional[int] = None
    executor_name: Optional[str] = None
    execution_deadline: Optional[date] = None
    approval_mode: Optional[str] = None
    # «От кого»: имена участников заявки (WishMember), помимо автора
    member_names: List[str] = []
    # «Кому»: цепочка согласующих (WishApproval, по order_num)
    approver_names: List[str] = []
    # Все закупки, созданные из заявки (конвертация разбивает по категориям)
    purchase_ids: List[int] = []
    # Пункт 4 (владелец, 2026-08-13): то же самое, но с номером/статусом/суммой —
    # для меню «Перейти в закупку». purchase_ids НЕ убираем (используется как есть).
    purchases: List[WishPurchaseSummary] = []
    items: List[WishItemOut] = []
    # Phase 31: diff-tracking — unseen changes from other users
    unseen_fields: List[str] = []
    unseen_changes_count: int = 0
    # Предупреждение конвертации (например, удалённая категория ФЭО обнулена)
    convert_warning: Optional[str] = None
    # Владелец (2026-08-12): согласование больше не блокируется несогласованным
    # превышением плана ФЭО — вместо отказа список предупреждений по категориям,
    # где план после создания закупок превышает финансирование (см.
    # _collect_excess_warnings в app.routers.wishes). Пустой список — превышения нет.
    excess_warnings: List[dict] = []
    # Владелец (2026-09-02): ТЗ позиции дороже её КОНКРЕТНОЙ плановой позиции
    # (FeoPlannedItem) — тоже больше не блокирует согласование заявки, а
    # регистрируется как запрос на согласование превышения (см.
    # app.services.tz_excess_approval.register_tz_excess_approvals). Формат
    # элементов — тот же, что у GET /api/plan-excess (см. plan_excess._approval_dict).
    # Пустой список — превышений над плановыми позициями нет.
    tz_excess_approvals: List[dict] = []
    # Владелец (06.10.2026, заявка №115): предупреждение «ТЗ дороже плановой
    # позиции» на самой КАРТОЧКЕ заявки (GET/PUT), а не только после
    # согласования/конвертации — заполняется
    # app.services.wish_tz_warnings.wish_tz_over_plan_warnings, читающей ту же
    # collect_tz_over_plan_violations, что и tz_excess_approvals выше (ПРАВИЛО
    # №6, формула не вторая). Пустой список — превышений нет.
    tz_over_plan_warnings: List[dict] = []
    # Плановые позиции следуют за сменой категории (владелец, 2026-08-17):
    # непусто, когда PUT сменил категорию ФЭО у позиции заявки, чья плановая
    # позиция была общей с другими закупками/заявками — переехать она не
    # смогла (испортила бы план для остальных), привязка снята явно, а не
    # молча. См. app/services/plan_autoassign.py::move_or_detach_planned_item.
    plan_transfer_warnings: List[str] = []
    # Повторное согласование, приведение существующей закупки к заявке (план
    # crystalline-soaring-heron.md, п.2) — см. WishPurchaseSync. None — либо
    # закупка ещё не создавалась, либо этот вызов её не создавал/не проверял.
    purchase_sync: Optional[WishPurchaseSync] = None
    # 'advance_report' = авто-заявка из авансового отчёта; NULL = обычная
    source: Optional[str] = None
    # W1: True если привязанная закупка перешла в Договор+ (редактирование запрещено)
    contracted_locked: bool = False
    # Правка владельца (2026-08-18): человекочитаемое описание блокирующих закупок
    # («№890 «...» — стадия «Заказано»») для баннера на фронте — раньше текст был
    # захардкожен «на этапе «Договор»» независимо от реальной стадии. None, если
    # заявка не заблокирована. См. _wish_locked_descr в app/routers/wishes.py.
    contracted_locked_reason: Optional[str] = None
    # Остановка заявки (владелец, 2026-08-13) — см. POST /{wish_id}/stop
    stopped_at: Optional[datetime] = None
    stopped_by: Optional[int] = None
    stopped_by_name: Optional[str] = None
    stopped_reason: Optional[str] = None
    stopped_partial: bool = False
    # Владелец (30.09): «Без ТЗ (мелкие закупки)» — галочка согласующего при
    # решении по заявке (см. Wish.tz_not_required докстринг в models/wish.py,
    # app.services.tz_items.tz_required). Переезжает на создаваемую закупку.
    tz_not_required: bool = False
    tz_waived_by_user_id: Optional[int] = None
    tz_waived_by_name: Optional[str] = None
    # Владелец: столбец «сумма заявки» на листе /wishes — Σ total_price её
    # позиций (WishItem), НЕ то же самое, что estimated_price (единая ручная
    # оценка на уровне заявки, не сумма по позициям). Список считает батчем
    # одним агрегирующим запросом (см. list_wishes); карточка — из уже
    # загруженных items, без доп. запроса.
    items_total: Optional[Decimal] = None
    # Число позиций заявки (WishItem) — тем же батч-запросом, что items_total
    # в list_wishes (см. wish_lists.py); на карточке не проставляется отдельно.
    items_count: Optional[int] = None

    class Config:
        from_attributes = True
