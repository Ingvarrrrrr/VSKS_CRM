"""Сериализация PurchaseItem/Purchase в Pydantic-схемы ответа API.

Вынесено из app/routers/purchases.py (Правило №5, модульность) без изменения
поведения. _purchase_to_full — единая точка сборки PurchaseOutFull и для
списка (GET /api/purchases), и для карточки (GET /api/purchases/{id}) —
второй копии сборки не заводить (ПРАВИЛО №6).
"""
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.schemas.schemas import PurchaseItemOut, PurchaseOutFull, PurchaseFileOut, SubsidyAllocationOut, PurchaseAmountsOut
from app.services.purchase_contract_header import contract_header as _contract_header
from app.services.item_contractor import item_contractor as _item_contractor
from app.services.purchase_contractor_display import (
    display_contractor_name as _display_contractor_name,
    seller_display_for_advance as _seller_display_for_advance,
)
from app.services.item_tz import effective_item_tz as _effective_item_tz


async def items_out_with_contractor_map(db, items) -> list:
    """POST/PUT /api/purchases возвращают items напрямую (не через
    _purchase_to_full — тот тянет шапку договора/ФЭО-дерево/суммы, которых на
    момент create/update ещё рано считать), но обязаны показывать контрагента
    ТАК ЖЕ, как GET (ПРАВИЛО №6, группа D5, QA-находка): «голый» ORM-ответ
    отдавал бы contractor_inn/name = NULL при заданном FK (текст очищен
    set_item_contractor). Один bulk SELECT на все переданные items (без N+1),
    сама сборка — тот же _item_to_out, второго сериализатора не заводим.
    """
    from sqlalchemy import select as _select
    from app.models.contractor import Contractor as _Contractor
    from app.models.event import Event as _Event

    _items = list(items or [])
    _contractor_ids = {it.contractor_id for it in _items if it.contractor_id}
    _names: dict = {}
    _inns: dict = {}
    if _contractor_ids:
        _rows = (await db.execute(_select(_Contractor).where(_Contractor.id.in_(_contractor_ids)))).scalars().all()
        _names = {c.id: c.name for c in _rows}
        _inns = {c.id: c.inn for c in _rows}
    _event_ids = {getattr(it, "event_id", None) for it in _items if getattr(it, "event_id", None)}
    _event_names: dict = {}
    if _event_ids:
        _ev_rows = (await db.execute(_select(_Event.id, _Event.name).where(_Event.id.in_(_event_ids)))).all()
        _event_names = {eid: ename for eid, ename in _ev_rows}
    return [
        _item_to_out(it, contractor_names=_names, contractor_inns=_inns, event_names=_event_names)
        for it in _items
    ]


def _item_to_out(
    item: PurchaseItem, plan_residual=None, plan_planned_amount=None,
    contractor_names: dict | None = None, contractor_inns: dict | None = None,
    light: bool = False, event_names: dict | None = None,
) -> PurchaseItemOut:
    """`light=True` — реестр (GET /api/purchases/) не показывает описание
    позиции (владелец, 21.10.2026, перф «список грузится долго» часть 3):
    product_description/product_description_44fz/effective_tz_description —
    тексты каталога/ТЗ, нужные только карточке закупки (GET /api/purchases/{id},
    _purchase_to_full там зовётся с light=False) и редактору позиций — не
    реестру. Поле остаётся в схеме (Optional), просто не заполняется."""
    product_name = None
    product_photo_url = None
    product_description = None
    product_description_44fz = None
    if item.product:
        product_name = item.product.name
        product_photo_url = item.product.photo_url
        if not light:
            product_description = item.product.description
            product_description_44fz = item.product.description_44fz
    # ПРАВИЛО №6 (группа D5): единственный читатель — item_contractor.item_contractor.
    # FK (contractor_id) — источник истины, когда задан; contractor_names/contractor_inns —
    # bulk-карты (тот же приём, что и для шапки закупки), без N+1 на страницу.
    _ic = _item_contractor(item, name_map=contractor_names, inn_map=contractor_inns)
    _item_event_id = getattr(item, 'event_id', None)
    if event_names is not None:
        _item_event_name = event_names.get(_item_event_id) if _item_event_id else None
    else:
        _item_event_obj = (
            item.__dict__.get('event')
            if hasattr(item, '_sa_instance_state')
            else getattr(item, 'event', None)
        )
        _item_event_name = getattr(_item_event_obj, 'name', None) if _item_event_obj else getattr(item, 'event_name', None)
    return PurchaseItemOut(
        id=item.id,
        wish_item_id=getattr(item, 'wish_item_id', None),
        from_plan=getattr(item, 'from_plan', False) or False,
        product_id=item.product_id,
        event_id=_item_event_id,
        event_name=_item_event_name,
        vehicle_id=getattr(item, 'vehicle_id', None),
        item_name=item.item_name,
        item_type=item.item_type,
        quantity=item.quantity,
        unit=item.unit,
        unit_price=item.unit_price,
        total_price=item.total_price,
        final_unit_price=item.final_unit_price,
        final_total=item.final_total,
        # Снимок плана (Шаг 1 «план ≠ факт») — отдаём фронту вместе с текущей ценой,
        # иначе дерево ФЭО/панели план-vs-факт (Шаг 5) не смогут отличить план от ТЗ.
        planned_quantity=getattr(item, 'planned_quantity', None),
        planned_unit_price=getattr(item, 'planned_unit_price', None),
        planned_total=getattr(item, 'planned_total', None),
        country_origin=item.country_origin,
        # Phase 26-V/W/BB: contractor + match + receipt linkage — критично для UI
        contractor_id=_ic["contractor_id"],
        contractor_inn=_ic.get("contractor_inn"),
        contractor_name=_ic["contractor_name"],
        match_confirmed=item.match_confirmed if item.match_confirmed is not None else True,
        receipt_id=getattr(item, 'receipt_id', None),
        vat_rate=getattr(item, 'vat_rate', None),
        vat_amount=getattr(item, 'vat_amount', None),
        total_with_vat=getattr(item, 'total_with_vat', None),
        # 02.10.2026 (дефект приёмки): поле было в модели/схеме, но этот
        # kwargs-конструктор (НЕ from_attributes) его не передавал — GET
        # /api/purchases/{id} отдавал vat_on_top=None ВСЕГДА, хотя в БД было
        # true/false. Тумблер строки после перезагрузки карточки показывал
        # «как у закупки» независимо от сохранённого значения.
        vat_on_top=getattr(item, 'vat_on_top', None),
        feo_planned_item_id=getattr(item, 'feo_planned_item_id', None),
        feo_category_id=getattr(item, 'feo_category_id', None),
        over_plan=getattr(item, 'over_plan', False) or False,
        needed_date=getattr(item, 'needed_date', None),
        accepted_name=getattr(item, 'accepted_name', None),
        accepted_quantity=getattr(item, 'accepted_quantity', None),
        accepted_unit=getattr(item, 'accepted_unit', None),
        product_name=product_name,
        product_photo_url=product_photo_url,
        product_description=product_description,
        product_description_44fz=product_description_44fz,
        tz_description=getattr(item, 'tz_description', None),
        effective_tz_description=(
            None if light else _effective_item_tz(item, item.product if item.product else None)
        ),
        plan_residual=plan_residual,
        plan_planned_amount=plan_planned_amount,
        extra_attrs=getattr(item, 'extra_attrs', None) or {},
        # «Проживание и питание» (миграция w7x8y9z0a1b2): без явной передачи
        # здесь PurchaseItemOut(item_form=...) молча брал бы pydantic-дефолт
        # None, даже когда на самой строке item_form реально выставлен —
        # этот конструктор НЕ from_attributes, каждое поле отдельным kwarg.
        item_form=getattr(item, 'item_form', None),
        split_column_key=getattr(item, 'split_column_key', None),
        okpd2_code=getattr(item, 'okpd2_code', None),
        kosgu_code=getattr(item, 'kosgu_code', None),
        debit_account=getattr(item, 'debit_account', None),
        codes_locked_by_user=getattr(item, 'codes_locked_by_user', False) or False,
    )


def _purchase_to_full(
    p: Purchase, contractors: dict, subsidies: dict, allocations: list | None = None,
    contractor_inns: dict | None = None, receipt_map: dict | None = None, ru_map: dict | None = None,
    su_map: dict | None = None, feo_excess_map: dict | None = None, item_plan_map: dict | None = None,
    wish_title_map: dict | None = None, wish_status_map: dict | None = None,
    feo_mismatch_map: dict | None = None, amounts_map: dict | None = None,
    contract=None, tz_waived_by_map: dict | None = None, sn_map: dict | None = None,
    economy_map: dict | None = None, subsidy_sandbox_map: dict | None = None,
    ceiling_map: dict | None = None, light_items: bool = False,
    receipt_file_meta_map: dict | None = None,
    event_names: dict | None = None,
    statement_article_mismatch_map: dict | None = None,
) -> PurchaseOutFull:
    # Ленивый импорт — избежать цикла на уровне модуля: purchases.py (ядро)
    # импортирует _purchase_to_full ОТСЮДА, поэтому этот модуль не может
    # импортировать is_framework_head из purchases.py на уровне модуля.
    from app.routers.purchases import is_framework_head

    data = {c.name: getattr(p, c.name) for c in Purchase.__table__.columns}
    # ПРАВИЛО №6 (2026-09-07, группа D7): при заданном contract_id — шапка
    # договора (number/date/type/contractor_id) читается из связанного
    # Contract, а не из денормализованного кэша на закупке (см. докстринг
    # app.services.purchase_contract_header — четыре фазы бэкфилла чинили
    # ровно это расхождение). `contract` — уже загруженный вызывающим
    # (selectinload(Purchase.contract), без N+1); если не передан — как
    # раньше, из кэша.
    _hdr = _contract_header(p, contract)
    data["contract_number"] = _hdr.contract_number
    data["contract_date"] = _hdr.contract_date
    data["purchase_contract_type"] = _hdr.purchase_contract_type
    data["contractor_id"] = _hdr.contractor_id
    # Контракт API (PLAN.md шаг 3, п. D, ревью 02.10.2026): `economy` —
    # РАСЧЁТ (app.services.purchase_economy.purchase_economy_bulk, batch,
    # передан вызывающим через economy_map, БЕЗ N+1), не голая колонка БД
    # (та больше не пишется). economy_map=None (путь ещё не переведён на
    # batch-расчёт) → fallback на старую колонку (postепенная миграция всех
    # вызывающих, см. _purchase_to_full callers).
    _econ_bucket = (economy_map or {}).get(p.id)
    economy_no_planned_price_items = 0
    economy_unmeasured_by_reason = None
    if _econ_bucket is not None:
        data["economy"] = _econ_bucket["economy"]
        economy_no_planned_price_items = _econ_bucket["unmeasured_total"]
        economy_unmeasured_by_reason = dict(_econ_bucket["unmeasured_by_reason"])
    _ipm = item_plan_map or {}
    # ПРАВИЛО №6 (группа D5): те же bulk-карты contractors/contractor_inns,
    # что уже собраны вызывающим для шапки закупки (один SELECT на страницу) —
    # переиспользуем их и для контрагента ПОЗИЦИИ, второй карты не заводим.
    items = [
        _item_to_out(
            i, *(_ipm.get(i.id) or (None, None)), contractor_names=contractors, contractor_inns=contractor_inns,
            light=light_items, event_names=event_names,
        )
        for i in (p.items or [])
    ]
    _rfm = receipt_file_meta_map or {}
    files = [
        PurchaseFileOut(
            id=f.id,
            purchase_id=f.purchase_id,
            filename=f.filename,
            mime_type=f.mime_type,
            size=f.size,
            file_type=f.file_type,
            doc_format=f.doc_format,
            is_active=f.is_active if f.is_active is not None else True,
            content_hash=f.content_hash,
            uploaded_by_id=f.uploaded_by_id,
            created_at=str(f.created_at) if f.created_at else None,
            receipt_seller_name=(_rfm.get(f.id) or {}).get("receipt_seller_name"),
            receipt_total_sum=(_rfm.get(f.id) or {}).get("receipt_total_sum"),
            receipt_date=(_rfm.get(f.id) or {}).get("receipt_date"),
        )
        for f in (p.files or [])
    ]
    alloc_out = None
    if allocations is not None:
        alloc_out = [
            SubsidyAllocationOut(
                id=a.id,
                subsidy_id=a.subsidy_id,
                subsidy_name=a.subsidy.name if a.subsidy else subsidies.get(a.subsidy_id),
                amount=a.amount,
            )
            for a in allocations
        ]
    # Продавец(ы) авансового — для реестра авансовых (колонка "Контрагент",
    # AdvanceReportsView.vue) и для «Мн. контрагент» в общем реестре/договорах
    # (OrdersTable.vue, ContractsTable.vue). ЕДИНСТВЕННЫЙ расчёт —
    # seller_display_for_advance (ПРАВИЛО №6, see его докстринг в
    # purchase_contractor_display.py); второй копии формулы здесь не держим.
    multi_contractor_label: str | None = None
    if p.purchase_method == 'advance':
        _item_contractor_names = [
            _item_contractor(item, name_map=contractors, inn_map=contractor_inns)["contractor_name"]
            for item in (p.items or [])
        ]
        multi_contractor_label = _seller_display_for_advance(
            p,
            item_contractor_names=_item_contractor_names,
            header_contractor_name=contractors.get(_hdr.contractor_id),
        )

    _excess = (feo_excess_map or {}).get(p.id) or {}
    _mismatch = (feo_mismatch_map or {}).get(p.id) or {}
    _ceiling = (ceiling_map or {}).get(p.id) or {}
    # ПРАВИЛО №6 (2026-09-05): amounts_map — bulk-загруженный
    # app.services.purchase_amounts.load_purchase_amounts (без N+1, см. вызывающий
    # код). Если карта не передана (путь ещё не переведён) — считаем на месте
    # чистой функцией purchase_amounts() без item-фолбэков (contract_items_total/
    # items_total/framework_max_amount не переданы), лучше приблизительное
    # значение, чем совсем без amounts.
    from app.services.purchase_amounts import PurchaseAmounts as _PurchaseAmounts, purchase_amounts as _purchase_amounts_fn
    _pa: _PurchaseAmounts = (amounts_map or {}).get(p.id) or _purchase_amounts_fn(p)
    amounts_out = PurchaseAmountsOut(
        plan=_pa.plan, contract=_pa.contract, fact=_pa.fact, paid=_pa.paid,
        effective=_pa.effective, effective_source=_pa.effective_source,
    )
    return PurchaseOutFull(
        **data,
        economy_no_planned_price_items=economy_no_planned_price_items,
        economy_unmeasured_by_reason=economy_unmeasured_by_reason,
        amounts=amounts_out,
        items=items,
        files=files,
        files_count=len(files),
        # Владелец (30.09): контрагент авансового отчёта в шапке закупки —
        # получатель возмещения, а не продавец из чеков (см. docstring
        # display_contractor_name — единственная развилка, переиспользуется
        # и в Excel-экспорте, purchase_export.py). Продавцы позиций видны
        # отдельно — items[].contractor_name выше (_item_to_out), их эта
        # подмена не трогает.
        contractor_name=_display_contractor_name(
            p,
            contractor_name=contractors.get(_hdr.contractor_id),
            reimbursement_user_name=(ru_map or {}).get(p.reimbursement_user_id),
            service_note_by_name=(sn_map or {}).get(p.service_note_by),
        ),
        contractor_inn=(contractor_inns or {}).get(_hdr.contractor_id),
        feo_category_name=p.feo_category.name if p.feo_category else None,
        subsidy_name=subsidies.get(p.subsidy_id),
        subsidy_is_sandbox=(subsidy_sandbox_map or {}).get(p.subsidy_id),
        event_name=p.event.name if p.event else None,
        subsidy_allocations=alloc_out,
        last_receipt_date=(receipt_map or {}).get(p.id),
        reimbursement_user_name=(ru_map or {}).get(p.reimbursement_user_id),
        multi_contractor_label=multi_contractor_label,
        # Остановка закупки (владелец, 2026-08-13) — имя того, кто остановил
        # (см. Wish._enrich stopped_by_name: тот же приём — full_name или username).
        stopped_by_name=(su_map or {}).get(p.stopped_by),
        # «Без ТЗ» (владелец, 30.09) — ФИО согласующего, разрешившего закупку
        # без технического задания (см. Purchase.tz_waived_by_user_id).
        tz_waived_by_name=(tz_waived_by_map or {}).get(p.tz_waived_by_user_id),
        # Превышение плана ФЭО (план crystalline-soaring-heron.md, п.4) — см.
        # _compute_purchase_feo_excess; пусто (feo_excess=False), если карта не
        # передана (вызывающий не просил ?with_feo_excess) или превышения нет.
        feo_excess=_excess.get("feo_excess", False),
        feo_excess_hint=_excess.get("feo_excess_hint"),
        feo_excess_amount=_excess.get("feo_excess_amount"),
        feo_excess_category=_excess.get("feo_excess_category"),
        feo_excess_category_id=_excess.get("feo_excess_category_id"),
        feo_excess_state=_excess.get("feo_excess_state", "none"),
        feo_excess_approved_by=_excess.get("feo_excess_approved_by"),
        feo_excess_approved_at=_excess.get("feo_excess_approved_at"),
        # Значок «Стоит: план субсидии выше ФЭО на X» (владелец, 19.10.2026) —
        # см. app.services.purchase_ceiling_block (ПРАВИЛО №6, та же сумма,
        # что у плитки «Запланировано»/plan_over_ceiling_amount).
        ceiling_blocked=_ceiling.get("ceiling_blocked", False),
        ceiling_over_amount=_ceiling.get("ceiling_over_amount"),
        # Родительская заявка (план crystalline-soaring-heron.md, п.3) — «Создана
        # из заявки №N «…»» на карточке закупки.
        wish_title=(wish_title_map or {}).get(p.wish_id) if p.wish_id else None,
        # Статус заявки — карточке закупки в статусе 'wishes' нужно объяснить,
        # ждёт она одобрения или отцеплена (владелец, 2026-08-21, дефект 1).
        wish_status=(wish_status_map or {}).get(p.wish_id) if p.wish_id else None,
        # Владелец (2026-09-02): «уведомление глобально, если позиция категории
        # ФЭО вверху и в каждом товаре не соответствует друг другу» — см.
        # _compute_purchase_feo_mismatch. Считается ВСЕГДА (не опционально, в
        # отличие от feo_excess) — расхождение редкое (страховка на будущее),
        # дешевле проверять всегда, чем прятать за флагом.
        feo_mismatch=_mismatch.get("feo_mismatch", False),
        feo_mismatch_items=_mismatch.get("feo_mismatch_items", []),
        statement_article_mismatch=(statement_article_mismatch_map or {}).get(p.id),
        # Владелец (2026-09-03): фронту нужно отличать рамочную ГОЛОВУ
        # (согласование необходимости договора — ApprovalPanel в спец-режиме)
        # от дочерних закупок внутри того же рамочного контракта (те
        # согласуются как обычная закупка, purchase_contract_type у них тоже
        # framework_* — одного этого поля недостаточно). Единый источник
        # истины — is_framework_head() в app.routers.purchases.
        is_framework_head=is_framework_head(p),
    )
