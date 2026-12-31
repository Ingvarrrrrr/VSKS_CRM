from typing import Optional
from sqlalchemy import Boolean, Column, Integer, String, Text, Numeric, ForeignKey, text, Date
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base


class PurchaseItem(Base):
    __tablename__ = "purchase_items"

    id = Column(Integer, primary_key=True, index=True)
    purchase_id = Column(Integer, ForeignKey("purchases.id", ondelete="CASCADE"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    item_name = Column(Text, nullable=False)
    item_type = Column(String(200))  # как у WishItem.item_type — вид товара («Клей-карандаш…»), не только товар/услуга
    quantity = Column(Numeric(15, 4))
    unit = Column(String(50))
    unit_price = Column(Numeric(15, 2))
    total_price = Column(Numeric(15, 2))
    final_unit_price = Column(Numeric(15, 2))
    final_total = Column(Numeric(15, 2))
    # Снимок плана (Шаг 1, «план ≠ факт», zany-fluttering-mountain.md) — заполняется
    # при постановке позиции в план закупок (из заявки/импорта/ручного ввода) и
    # НЕ трогается после ухода закупки из статуса «План закупок» (заморозка ТЗ —
    # сама блокировка правки поля вводится Шагом 2, здесь только не портим снимок).
    # unit_price/total_price остаются «текущей» ценой ТЗ; planned_* — зафиксированный
    # план, который дерево ФЭО должно читать вместо мутирующей unit_price/total_price.
    planned_quantity = Column(Numeric(15, 4), nullable=True)
    planned_unit_price = Column(Numeric(15, 2), nullable=True)
    planned_total = Column(Numeric(15, 2), nullable=True)
    country_origin = Column(String(100), nullable=True)
    feo_planned_item_id = Column(Integer, ForeignKey("feo_planned_items.id", ondelete="SET NULL"), nullable=True)
    feo_category_id = Column(Integer, ForeignKey('feo_categories.id', ondelete='SET NULL'), nullable=True, index=True)
    match_confirmed = Column(Boolean, nullable=False, default=True, server_default=text("TRUE"))
    contractor_id = Column(Integer, ForeignKey("contractors.id", ondelete="SET NULL"), nullable=True)
    contractor_inn = Column(String(20), nullable=True)
    contractor_name = Column(String(500), nullable=True)
    vat_rate = Column(String(20), nullable=True)  # Phase 26-U-3: per-item НДС ставка
    vat_amount = Column(Numeric(15, 2), nullable=True)      # import-vat-cols: сумма НДС по позиции
    total_with_vat = Column(Numeric(15, 2), nullable=True)  # import-vat-cols: стоимость с НДС
    # «НДС сверху» этой СТРОКИ (02.10.2026) — bool|null. Действует только в
    # Purchase.vat_mode='per_item'; null означает «как у закупки» (см.
    # item_amounts.effective_vat_on_top — единственное место разрешения).
    vat_on_top = Column(Boolean, nullable=True)
    receipt_id = Column(Integer, ForeignKey('purchase_receipts.id', ondelete='SET NULL'), nullable=True, index=True)  # Phase 26-BB
    needed_date = Column(Date, nullable=True)   # дата потребности per-item
    event_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("events.id", ondelete="SET NULL"), nullable=True, index=True
    )
    vehicle_id = Column(Integer, ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True, index=True)
    # Часть объединённой плановой позиции (владелец, 12.10.2026, план
    # merged-item-parts.md) — какому элементу FeoPlannedItem.parts
    # принадлежит эта строка закупки. key тот же, что в parts[].key (номер
    # строки файла импорта плана строкой). NULL — позиция не объединённая
    # (parts=[]) ИЛИ часть не выбрана (см. historical_fact_import/plan_parts.py:
    # не найдено точного совпадения суммы — закупка создаётся без части,
    # владелец решает вручную). Заполняется ТОЛЬКО импортом факта — заявки/
    # закупки, созданные вручную, часть не выбирают (см. план, «Не делаем»).
    feo_plan_part_key = Column(String(32), nullable=True)
    wish_item_id = Column(Integer, ForeignKey("wish_items.id", ondelete="SET NULL"), nullable=True)  # W1: hard link to source WishItem
    # Позиция ЗАГРУЖЕНА из Плана закупок (владелец, 14.10.2026, жалобы (а)-(г)) —
    # НЕ то же самое, что «есть привязка к плановой позиции» (feo_planned_item_id/
    # wish_item_id появляются и у РУЧНЫХ позиций через auto_assign_planned_items/
    # явный выбор человеком). Ставится ТОЛЬКО там, где позиция рождается из
    # плана: app/services/plan_to_wish.py::build_items_from_plan (общий источник
    # для «в заявку» и «сразу в авансовый», см. app/services/plan_to_purchase.py),
    # и переносится (не выставляется заново) при конвертации заявки в закупку
    # (app/routers/wish_convert.py) и при пересборке компаньона авансового
    # (app/routers/purchases.py). НЕ патчится с фронта — см.
    # app/services/feo_item_lock.py (единственный читатель замка ФЭО) и
    # отсутствие поля в _ItemPatchBody/PATCHABLE_FIELDS.
    from_plan = Column(Boolean, nullable=False, default=False, server_default=text("FALSE"))
    # false — позиция расходует план своего конечного элемента ФЭО; true — «сверх плана»,
    # прибавляется к плановой сумме (не вычитается из исходного лимита элемента).
    over_plan = Column(Boolean, nullable=False, default=False, server_default=text("FALSE"))
    # Стадия «Приняли» (5-я стадия жизненного цикла позиции, «в голубой обложке»):
    # заполняется автоматически при переходе закупки в delivered (из contract_items
    # по source_item_id, либо из самой purchase_items), правится вручную дальше.
    accepted_name = Column(Text, nullable=True)
    accepted_quantity = Column(Numeric(15, 4), nullable=True)
    accepted_unit = Column(String(50), nullable=True)
    # item-forms-accommodation-transport.md: поля спец-формы позиции («Проживание»/
    # «Перевозки», см. services/item_forms.py::ITEM_FORMS) — форма выводится из
    # purchase.contract_form (один источник, см. item_form_for_purchase), сама
    # позиция item_form не хранит, только эти атрибуты.
    extra_attrs = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # «Проживание и питание» (миграция w7x8y9z0a1b2): выбор формы ЭТОЙ строки
    # ('accommodation'/'food') — только для contract_form из CONTRACT_FORM_
    # ROW_CHOICES (app/services/item_forms.py); для остальных contract_form
    # форма по-прежнему одна на всю закупку и это поле не используется.
    # Хранится колонкой, не эвристикой (выбранное не меняется само) — см.
    # item_form_for_row/item_form_for_purchase_item в item_forms.py.
    item_form = Column(String(30), nullable=True)
    # Черновая раскладка канбана «Разбить на несколько» (2026-09-16, владелец:
    # «перекидывал по категориям, вышел из окна — всё слетело»). null — колонка
    # берётся из product.category (как раньше); непустая строка — ручной
    # override, переживает закрытие/переоткрытие диалога и перезагрузку страницы.
    # Тот же приём, что WishItem.target_column_key — см. app/models/wish_item.py.
    split_column_key = Column(String(200), nullable=True)
    # Своё ТЗ (характеристики) ЭТОЙ позиции закупки (владелец, 14.10.2026, план
    # item-tz-description.md) — NULL, если позиция использует ТЗ из каталога
    # (product.description). Пишется импортом файла в закупку (строка файла
    # НИКОГДА больше не трогает описание уже существующего товара каталога —
    # см. app/services/items_import_catalog.py). «Действующее ТЗ позиции» —
    # ОДНА функция-источник app.services.item_tz.effective_item_tz (ПРАВИЛО
    # №6), не читать это поле напрямую в документах/выдаче.
    tz_description = Column(Text, nullable=True)
    okpd2_code = Column(String(32), nullable=True)
    kosgu_code = Column(String(16), nullable=True)
    debit_account = Column(String(32), nullable=True)
    codes_locked_by_user = Column(Boolean, nullable=False, default=False, server_default=text("FALSE"))

    purchase = relationship("Purchase", back_populates="items")
    product = relationship("Product")
    feo_planned_item = relationship("FeoPlannedItem")
    feo_category = relationship("FeoCategory")
    contractor = relationship("Contractor", foreign_keys=[contractor_id])
    event = relationship("Event")
    vehicle = relationship("Vehicle")
