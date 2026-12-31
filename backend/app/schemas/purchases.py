"""Purchases and purchase items schemas (extracted from schemas.py)."""
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Optional, List, Any
from datetime import date, datetime
from decimal import Decimal

_Date = date


class PurchaseStop(BaseModel):
    """POST /api/purchases/{pid}/stop — необязательная причина остановки
    (app/routers/purchase_stop.py). Тот же смысл, что WishStop (schemas/wishes.py)."""
    reason: Optional[str] = None


# PurchaseItem
class PurchaseItemCreate(BaseModel):
    # Аудит безопасности 20.10.2026 (п.5): минус бессмыслен для количества и
    # цены/суммы позиции (на стенде 0 строк с отрицательными значениями в
    # этих колонках, код их не пишет) — ge=0. Денежные поля, где минус
    # ЗАКОННО возможен (оплаты/возвраты, корректировки выписки — Payment.amount,
    # BankPayment.amount), этим правилом НЕ трогаем (владелец, аудит п.5).
    product_id: Optional[int] = None
    item_name: str
    item_type: Optional[str] = None
    quantity: Optional[Decimal] = Field(None, ge=0)
    unit: Optional[str] = None
    unit_price: Optional[Decimal] = Field(None, ge=0)
    total_price: Optional[Decimal] = Field(None, ge=0)
    final_unit_price: Optional[Decimal] = Field(None, ge=0)
    final_total: Optional[Decimal] = Field(None, ge=0)
    # Снимок плана (Шаг 1 «план ≠ факт») — обычно заполняется сервером, но поле
    # оставлено настраиваемым на входе на случай явной установки (импорт/скрипт).
    planned_quantity: Optional[Decimal] = Field(None, ge=0)
    planned_unit_price: Optional[Decimal] = Field(None, ge=0)
    planned_total: Optional[Decimal] = Field(None, ge=0)
    country_origin: Optional[str] = None
    match_confirmed: bool = True
    contractor_id: Optional[int] = None
    contractor_inn: Optional[str] = None
    contractor_name: Optional[str] = None
    # Прод-инцидент РЕЕ-2026-00962 (30.09): поля вообще НЕ было на входной схеме —
    # PurchaseItemCreate (не только PurchaseItemOut) обязан принимать receipt_id,
    # иначе pydantic молча отбрасывает его из ЛЮБОГО PUT/POST payload (в т.ч. когда
    # фронт его честно шлёт), и привязка позиции к чеку теряется при каждом
    # сохранении — единственный источник истины для этой привязки, не пересчитывать
    # заново эвристикой там, где он уже известен клиенту.
    receipt_id: Optional[int] = None  # Phase 26-BB
    vat_rate: Optional[str] = None  # Phase 26-U-3: per-item НДС ставка
    vat_amount: Optional[float] = None       # import-vat-cols: сумма НДС по позиции
    total_with_vat: Optional[float] = None   # import-vat-cols: стоимость с НДС
    # «НДС сверху» этой строки (02.10.2026) — bool|null, действует только в
    # vat_mode='per_item'; null = «как у закупки», см. item_amounts.effective_vat_on_top.
    vat_on_top: Optional[bool] = None
    feo_planned_item_id: Optional[int] = None  # 27.4-15: FEO link для plan-graph version
    feo_category_id: Optional[int] = None  # FCAT-B1: per-item привязка к leaf FeoCategory
    needed_date: Optional[_Date] = None  # W2: дата потребности per-item
    event_id: Optional[int] = None  # CL-50: per-item мероприятие (для авансовых отчётов и служебок)
    vehicle_id: Optional[int] = None  # Привязка конкретной позиции закупки к ТС (3D-гараж)
    over_plan: bool = False  # false — расходует план элемента ФЭО; true — сверх плана
    # Стадия «Приняли» (5-я стадия жизненного цикла позиции): заполняется автоматически
    # при переходе закупки в delivered, правится вручную — см. purchase_transitions.py.
    accepted_name: Optional[str] = None
    accepted_quantity: Optional[Decimal] = Field(None, ge=0)
    accepted_unit: Optional[str] = None
    # item-forms-accommodation-transport.md: поля спец-формы позиции («Проживание»/
    # «Перевозки», см. app/services/item_forms.py) — форма выводится из
    # purchase.contract_form, не хранится на позиции отдельно.
    extra_attrs: dict = {}
    # «Проживание и питание» (миграция w7x8y9z0a1b2): выбор формы ЭТОЙ строки
    # ('accommodation'/'food') — только для contract_form из CONTRACT_FORM_
    # ROW_CHOICES; для остальных contract_form не используется (форма одна на
    # всю закупку, как и раньше). См. item_forms.py::item_form_for_row.
    item_form: Optional[str] = None
    # Часть объединённой плановой позиции (план merged-item-parts.md,
    # владелец 12.10.2026) — к какому элементу FeoPlannedItem.parts относится
    # эта строка. Заполняется ТОЛЬКО импортом факта (historical_fact_import/
    # plan_parts.py); без этого поля на входной схеме pydantic молча отбросил
    # бы его из payload (тот же баг, что уже был с receipt_id — см. комментарий
    # выше). Заявки/закупки, созданные вручную, часть не выбирают (None).
    feo_plan_part_key: Optional[str] = None
    # Прямая связь на исходную позицию заявки (mirrors PurchaseItem.wish_item_id,
    # владелец 2026-09-20) — ОБЯЗАНА быть и на входной схеме (не только на
    # PurchaseItemOut): PUT /api/purchases/{id} удаляет и пересоздаёт ВСЕ
    # позиции из items_data (PurchaseItemCreate) — без поля здесь связь молча
    # терялась бы при каждом сохранении закупки через полный PUT (фронт шлёт
    # то же значение, что получил в GET, — обычный round-trip).
    wish_item_id: Optional[int] = None
    # Позиция ЗАГРУЖЕНА из Плана закупок (владелец, 14.10.2026) — см.
    # app/models/purchase_item.py и app/services/feo_item_lock.py. На входе
    # нужен для того же round-trip, что и wish_item_id выше (PUT пересоздаёт
    # позиции целиком), НО не доверяем клиенту как источнику истины: PUT
    # перезатирает это поле значением СТАРОЙ строки по сопоставлению id (см.
    # app/routers/purchases.py::update_purchase, build_purchase_item_id_map) —
    # клиентское значение здесь используется только для НОВЫХ позиций (нет
    # старой строки для сопоставления), где оно по умолчанию False.
    from_plan: bool = False
    # Своё ТЗ (характеристики) ЭТОЙ позиции закупки (владелец, 14.10.2026, план
    # item-tz-description.md) — NULL значит «действует ТЗ каталога» (см.
    # app/services/item_tz.py::effective_item_tz, ПРАВИЛО №6). На входной схеме
    # тоже нужно (round-trip PUT пересоздаёт позиции целиком, тот же приём,
    # что и wish_item_id/from_plan выше).
    tz_description: Optional[str] = None
    okpd2_code: Optional[str] = None
    kosgu_code: Optional[str] = None
    debit_account: Optional[str] = None
    codes_locked_by_user: bool = False

class PurchaseItemOut(PurchaseItemCreate):
    id: int
    event_name: Optional[str] = None
    product_name: Optional[str] = None
    product_photo_url: Optional[str] = None
    product_description: Optional[str] = None
    product_description_44fz: Optional[str] = None
    # «Действующее ТЗ позиции» (tz_description, если непустое, иначе
    # product_description) — effective_item_tz, та же функция, что и у
    # документов/WishItemOut.description. Отдаётся отдельно, чтобы фронт не
    # пересчитывал формулу у себя (ПРАВИЛО №6).
    effective_tz_description: Optional[str] = None
    # receipt_id теперь объявлен один раз на PurchaseItemCreate (ПРАВИЛО №6,
    # прод-инцидент РЕЕ-2026-00962) — здесь наследуется, вторая копия убрана.
    # Владелец (план crystalline-soaring-heron.md, п.4): остаток плановой позиции
    # этой строки закупки, с учётом ВСЕХ расходов (включая саму эту строку) —
    # отрицательное значение = превышение. Источник — FeoPlannedItem (Ур.5), если
    # позиция к ней привязана (feo_planned_item_id), иначе узел дерева ФЭО её
    # категории (см. GET /api/purchases/{id} — _attach_feo_excess_fields). None —
    # у позиции вовсе нет категории ФЭО (план посчитать не от чего).
    plan_residual: Optional[Decimal] = None
    plan_planned_amount: Optional[Decimal] = None
    # Черновая раскладка канбана «Разбить на несколько» (см. app/models/purchase_item.py) —
    # прочитана здесь, чтобы PurchaseSplitKanban.vue мог восстановить колонки после
    # переоткрытия диалога/перезагрузки страницы, не только на время сессии.
    split_column_key: Optional[str] = None
    model_config = {"from_attributes": True}

class PurchaseFileOut(BaseModel):
    id: int
    purchase_id: int
    filename: str
    mime_type: Optional[str] = None
    size: Optional[int] = None
    file_type: Optional[str] = "other"
    doc_format: Optional[str] = "scan"
    content_hash: Optional[str] = None
    is_active: Optional[bool] = True
    created_at: Optional[datetime] = None
    uploaded_by_id: Optional[int] = None
    uploaded_by_name: Optional[str] = None
    receipt_seller_name: Optional[str] = None
    receipt_total_sum: Optional[float] = None
    receipt_date: Optional[str] = None
    model_config = {"from_attributes": True}

# SubsidyAllocation
class SubsidyAllocationIn(BaseModel):
    subsidy_id: int
    amount: Optional[Decimal] = None

class SubsidyAllocationOut(BaseModel):
    id: int
    subsidy_id: int
    subsidy_name: Optional[str] = None
    amount: Optional[Decimal] = None
    model_config = ConfigDict(from_attributes=True)

# Purchase
class PurchaseCreate(BaseModel):
    @model_validator(mode='before')
    @classmethod
    def empty_strings_to_none(cls, data: Any) -> Any:
        """Convert empty strings to None for Optional fields to avoid validation errors."""
        if isinstance(data, dict):
            for key, value in data.items():
                if value == '' or value == '':
                    data[key] = None
        return data

    row_number: Optional[int] = None
    purchase_number: Optional[int] = None
    order_number: Optional[str] = None
    feo_category_id: Optional[int] = None
    item_type: Optional[str] = None
    item_name: Optional[str] = None
    contractor_id: Optional[int] = None
    # Аудит безопасности 20.10.2026 (п.5): та же причина, что у PurchaseItemCreate
    # выше — минус бессмыслен для количества/цены/суммы ТЗ (на стенде 0 строк
    # с отрицательными значениями, код их не пишет).
    planned_quantity: Optional[Decimal] = Field(None, ge=0)
    unit: Optional[str] = None
    planned_unit_price: Optional[Decimal] = Field(None, ge=0)
    planned_total_price: Optional[Decimal] = Field(None, ge=0)
    confirmed: Optional[bool] = False
    final_unit_price: Optional[Decimal] = Field(None, ge=0)
    final_total_amount: Optional[Decimal] = Field(None, ge=0)
    delivery_payment_amount: Optional[Decimal] = None
    contract_id: Optional[int] = None
    subsidy_id: Optional[int] = None
    status: str = "wishes"
    substatus: Optional[str] = None
    is_monthly_payment: Optional[bool] = False
    monthly_payment_count: Optional[int] = None
    monthly_payment_amount: Optional[Decimal] = None
    # Phase 24: stages + financial plan
    is_likely_needed: Optional[bool] = True
    is_prepayment: Optional[bool] = False
    prepayment_date: Optional[date] = None
    prepayment_percent: Optional[Decimal] = None
    stage_label: Optional[str] = None
    # Phase 1: extended fields
    contract_number: Optional[str] = None
    contract_date: Optional[date] = None
    registry_number: Optional[str] = None
    purchase_method: Optional[str] = None  # 'single' | 'competitive' | 'advance'
    # Уточнение к purchase_method == 'competitive': 'price_request' | 'auction' | 'tender'
    competitive_form: Optional[str] = None
    purchase_basis: Optional[str] = None   # 'plan_schedule' | 'service_note'
    responsible_person: Optional[str] = None
    nmck: Optional[Decimal] = None
    contract_price: Optional[Decimal] = None
    economy: Optional[Decimal] = None
    price_increase: Optional[Decimal] = None
    execution_term: Optional[date] = None
    execution_term_changed: Optional[date] = None
    delivery_date: Optional[date] = None
    delivery_address: Optional[str] = None
    # Структурированный адрес доставки (Фабрикант: место поставки)
    delivery_region: Optional[str] = None
    delivery_city: Optional[str] = None
    delivery_street: Optional[str] = None
    delivery_house: Optional[str] = None
    delivery_building: Optional[str] = None
    delivery_postcode: Optional[str] = None
    procurement_planned_date: Optional[date] = None
    country_origin: Optional[str] = None
    subject: Optional[str] = None
    acceptance_doc_name: Optional[str] = None
    acceptance_doc_date: Optional[date] = None
    acceptance_doc_number: Optional[str] = None
    acceptance_doc_amount: Optional[Decimal] = None
    acceptance_docs: Optional[list] = None  # [{name, number, date, amount}, ...]
    payment_doc_number: Optional[str] = None
    payment_doc_date: Optional[date] = None
    payment_amount: Optional[Decimal] = None
    # Владелец (2026-08-19): «заявлено, ждёт подтверждения» — сумма ручных
    # неподтверждённых платежей, отдельно от payment_amount («оплачено» —
    # только подтверждённое казначейством). См. app/services/purchase_payments.py.
    payment_amount_declared: Optional[Decimal] = None
    payment_federal: Optional[Decimal] = None
    total_nmck: Optional[Decimal] = None
    purchase_contract_type: Optional[str] = None
    framework_seq: Optional[int] = None          # порядковый номер в рамочном договоре
    # Владелец (2026-08-31): технический номер договора (рамочная голова без
    # известных номера/даты) — True, пока номер не актуализирован пользователем.
    contract_number_is_temporary: Optional[bool] = False
    # Contract document generation fields
    vat_applicable: Optional[bool] = False
    vat_rate: Optional[int] = None
    vat_exemption_article: Optional[str] = None
    # «НДС в цене или сверху» (02.10.2026) — раздельно для цены ТЗ и цены договора.
    tz_vat_on_top: bool = False
    contract_vat_on_top: bool = False
    third_party_involved: Optional[bool] = False
    contract_end_date: Optional[date] = None
    commitment_quarter: Optional[int] = None
    planned_payment_month: Optional[date] = None
    service_period_type: Optional[str] = None
    service_start_date: Optional[date] = None
    service_end_date: Optional[date] = None
    description_mode: Optional[str] = "exact"
    event_id: Optional[int] = None
    approval_status: Optional[str] = None
    approval_mode: Optional[str] = None
    approval_sign_type: Optional[str] = None
    treasury_code: Optional[str] = None
    has_pretension: Optional[bool] = False
    payment_basis_type: Optional[str] = "contract"
    # Условия оплаты закупки — lot.payment Росэлторг.Бизнес (решение владельца:
    # поле обязательно при отправке на площадку, дефолт — «по факту поставки»).
    payment_terms_type: Optional[str] = "postpayment"
    payment_postpone_days: Optional[int] = None
    payment_postpone_day_type: Optional[str] = None
    payment_other_terms: Optional[str] = None
    service_note_text: Optional[str] = None
    service_note_by: Optional[int] = None
    service_note_at: Optional[datetime] = None
    # Phase 19: template fields for docx context
    submission_deadline: Optional[datetime] = None
    delivery_location: Optional[str] = None
    delivery_location_kind: Optional[str] = None    # '' | 'delivery' | 'service' (фидбек 5 мая, ручной тогл)
    region: Optional[str] = None                    # Регион проведения мероприятия (89 субъектов РФ или спец-значения)
    service_term_mode: Optional[str] = None         # 'range' | 'duration' | 'deadline'
    service_term_days: Optional[int] = None         # mode='duration'
    service_term_type: Optional[str] = None         # 'calendar' | 'working' (mode='duration')
    service_deadline_date: Optional[date] = None    # mode='deadline'
    reimbursement_user_id: Optional[int] = None
    assigned_user_id: Optional[int] = None  # Phase 28 B4: ответственный исполнитель
    service_note_to_user_id: Optional[int] = None  # SN-UX: адресат служебной записки
    vat_mode: Optional[str] = None  # Phase 26-U-3: 'uniform' | 'per_item'
    feo_per_item: bool = False  # режим «своя категория ФЭО для каждого товара»
    # Phase 26-K: доп. соглашение и дата заказа
    agreement_number: Optional[str] = None
    agreement_date: Optional[date] = None
    order_date: Optional[date] = None
    # Phase 28: форма договора для выбора шаблона при генерации
    contract_form: Optional[str] = None
    # Методичка (большая/малая/без), приклеивается к договору отдельно от формы
    methodology: Optional[str] = None
    # Phase 28: contract-specific поля (условия конкретного договора)
    acceptance_term_days: Optional[int] = None
    penalty_rate: Optional[Decimal] = None
    contractor_ogrnip_date: Optional[date] = None
    repair_request_number: Optional[str] = None
    commission_member_1_name: Optional[str] = None
    commission_member_2_name: Optional[str] = None
    commission_member_3_name: Optional[str] = None
    advance_amount: Optional[Decimal] = None
    # Phase 28: гарантия + ретроактивный договор (комментарии пользователя 2026-05-19)
    warranty_period_days: Optional[int] = None
    # Владелец (жалоба п.10, 2026-09-17): единица к числу выше — 'days'|'months'|'years'
    warranty_period_unit: Optional[str] = None
    is_retroactive: Optional[bool] = False
    # Phase 28 T6/T7: условные блоки шаблонов + протокол/приказ закупки
    delivery_by_supplier: Optional[bool] = True
    has_stages: Optional[bool] = False
    procurement_protocol_number: Optional[str] = None
    procurement_order_number: Optional[str] = None
    # Владелец (28.10.2026): дата к номеру приказа выше — обычно проставляется
    # автоматически вместе с номером (app/services/purchase_order_numbering.py),
    # но доступна и для ручной правки той же формой.
    procurement_order_date: Optional[date] = None
    # Phase 29: связь с ТС
    vehicle_id: Optional[int] = None
    # ЭТП: ссылка на конкурсную процедуру
    etp_url: Optional[str] = None
    wish_id: Optional[int] = None  # Связь с заявкой; при авансовом создаётся авто-заявка
    # Fabrikant: срок оплаты и дата рассмотрения заявок
    payment_term_days: Optional[int] = None
    applications_review_date: Optional[date] = None
    # Fabrikant: «Без НМЦД» — единственное хранимое состояние (ПРАВИЛО №6),
    # читают и пишут диалог отправки (publications.py) и скачивание ZIP-пакета
    # (routers/documents.py::download_fabrikant_package).
    fabrikant_no_nmcd: Optional[bool] = False
    items: List[PurchaseItemCreate] = []
    subsidy_allocations: Optional[List[SubsidyAllocationIn]] = None


class PurchaseUpdate(BaseModel):
    """Partial update — all fields optional. Accepts any known Purchase field."""
    row_number: Optional[int] = None
    purchase_number: Optional[int] = None
    order_number: Optional[str] = None
    feo_category_id: Optional[int] = None
    item_type: Optional[str] = None
    item_name: Optional[str] = None
    contractor_id: Optional[int] = None
    # Аудит безопасности 20.10.2026 (п.5) — см. PurchaseCreate выше.
    planned_quantity: Optional[Decimal] = Field(None, ge=0)
    unit: Optional[str] = None
    planned_unit_price: Optional[Decimal] = Field(None, ge=0)
    planned_total_price: Optional[Decimal] = Field(None, ge=0)
    confirmed: Optional[bool] = None
    final_unit_price: Optional[Decimal] = Field(None, ge=0)
    final_total_amount: Optional[Decimal] = Field(None, ge=0)
    delivery_payment_amount: Optional[Decimal] = None
    contract_id: Optional[int] = None
    subsidy_id: Optional[int] = None
    status: Optional[str] = None
    substatus: Optional[str] = None
    is_monthly_payment: Optional[bool] = None
    monthly_payment_count: Optional[int] = None
    monthly_payment_amount: Optional[Decimal] = None
    # Phase 24: stages + financial plan
    is_likely_needed: Optional[bool] = None
    is_prepayment: Optional[bool] = None
    prepayment_date: Optional[date] = None
    prepayment_percent: Optional[Decimal] = None
    stage_label: Optional[str] = None
    contract_number: Optional[str] = None
    contract_date: Optional[date] = None
    registry_number: Optional[str] = None
    purchase_method: Optional[str] = None
    # Уточнение к purchase_method == 'competitive': 'price_request' | 'auction' | 'tender'
    competitive_form: Optional[str] = None
    purchase_basis: Optional[str] = None
    responsible_person: Optional[str] = None
    nmck: Optional[Decimal] = None
    contract_price: Optional[Decimal] = None
    economy: Optional[Decimal] = None
    price_increase: Optional[Decimal] = None
    execution_term: Optional[date] = None
    execution_term_changed: Optional[date] = None
    delivery_date: Optional[date] = None
    delivery_address: Optional[str] = None
    # Структурированный адрес доставки (Фабрикант: место поставки)
    delivery_region: Optional[str] = None
    delivery_city: Optional[str] = None
    delivery_street: Optional[str] = None
    delivery_house: Optional[str] = None
    delivery_building: Optional[str] = None
    delivery_postcode: Optional[str] = None
    procurement_planned_date: Optional[date] = None
    country_origin: Optional[str] = None
    subject: Optional[str] = None
    acceptance_doc_name: Optional[str] = None
    acceptance_doc_date: Optional[date] = None
    acceptance_doc_number: Optional[str] = None
    acceptance_doc_amount: Optional[Decimal] = None
    acceptance_docs: Optional[list] = None
    payment_doc_number: Optional[str] = None
    payment_doc_date: Optional[date] = None
    payment_amount: Optional[Decimal] = None
    payment_amount_declared: Optional[Decimal] = None
    payment_federal: Optional[Decimal] = None
    total_nmck: Optional[Decimal] = None
    purchase_contract_type: Optional[str] = None
    framework_seq: Optional[int] = None
    # Владелец (2026-08-31): технический номер договора (рамочная голова без
    # известных номера/даты) — True, пока номер не актуализирован пользователем.
    contract_number_is_temporary: Optional[bool] = None
    vat_applicable: Optional[bool] = None
    vat_rate: Optional[int] = None
    vat_exemption_article: Optional[str] = None
    tz_vat_on_top: Optional[bool] = None
    contract_vat_on_top: Optional[bool] = None
    third_party_involved: Optional[bool] = None
    contract_end_date: Optional[date] = None
    commitment_quarter: Optional[int] = None
    planned_payment_month: Optional[date] = None
    service_period_type: Optional[str] = None
    service_start_date: Optional[date] = None
    service_end_date: Optional[date] = None
    description_mode: Optional[str] = None
    event_id: Optional[int] = None
    approval_status: Optional[str] = None
    approval_mode: Optional[str] = None
    approval_sign_type: Optional[str] = None
    treasury_code: Optional[str] = None
    has_pretension: Optional[bool] = None
    payment_basis_type: Optional[str] = None
    payment_terms_type: Optional[str] = None
    payment_postpone_days: Optional[int] = None
    payment_postpone_day_type: Optional[str] = None
    payment_other_terms: Optional[str] = None
    service_note_text: Optional[str] = None
    service_note_by: Optional[int] = None
    service_note_at: Optional[datetime] = None
    # Phase 19
    submission_deadline: Optional[datetime] = None
    delivery_location: Optional[str] = None
    delivery_location_kind: Optional[str] = None
    region: Optional[str] = None                    # Регион проведения мероприятия
    service_term_mode: Optional[str] = None
    service_term_days: Optional[int] = None
    service_term_type: Optional[str] = None
    service_deadline_date: Optional[date] = None
    reimbursement_user_id: Optional[int] = None
    assigned_user_id: Optional[int] = None  # Phase 28 B4
    vat_mode: Optional[str] = None  # Phase 26-U-3: 'uniform' | 'per_item'
    feo_per_item: Optional[bool] = None  # режим «своя категория ФЭО для каждого товара»
    # Phase 26-K: доп. соглашение и дата заказа
    agreement_number: Optional[str] = None
    agreement_date: Optional[date] = None
    order_date: Optional[date] = None
    # Phase 28: форма договора для выбора шаблона при генерации
    contract_form: Optional[str] = None
    # Методичка (большая/малая/без), приклеивается к договору отдельно от формы
    methodology: Optional[str] = None
    # Phase 28: contract-specific поля (условия конкретного договора)
    acceptance_term_days: Optional[int] = None
    penalty_rate: Optional[Decimal] = None
    contractor_ogrnip_date: Optional[date] = None
    repair_request_number: Optional[str] = None
    commission_member_1_name: Optional[str] = None
    commission_member_2_name: Optional[str] = None
    commission_member_3_name: Optional[str] = None
    advance_amount: Optional[Decimal] = None
    # Phase 28: гарантия + ретроактивный договор (комментарии пользователя 2026-05-19)
    warranty_period_days: Optional[int] = None
    # Владелец (жалоба п.10, 2026-09-17): единица к числу выше — 'days'|'months'|'years'
    warranty_period_unit: Optional[str] = None
    is_retroactive: Optional[bool] = None
    # Phase 28 T6/T7: условные блоки шаблонов + протокол/приказ закупки
    delivery_by_supplier: Optional[bool] = None
    has_stages: Optional[bool] = None
    procurement_protocol_number: Optional[str] = None
    procurement_order_number: Optional[str] = None
    # Владелец (28.10.2026): дата к номеру приказа выше — обычно проставляется
    # автоматически вместе с номером (app/services/purchase_order_numbering.py),
    # но доступна и для ручной правки той же формой.
    procurement_order_date: Optional[date] = None
    # Phase 29: связь с ТС
    vehicle_id: Optional[int] = None
    # ЭТП: ссылка на конкурсную процедуру
    etp_url: Optional[str] = None
    # Fabrikant: срок оплаты и дата рассмотрения заявок
    payment_term_days: Optional[int] = None
    applications_review_date: Optional[date] = None
    # Fabrikant: «Без НМЦД» — см. PurchaseCreate выше.
    fabrikant_no_nmcd: Optional[bool] = None


# Владелец (2026-09-02): «уведомление глобально, если позиция категории ФЭО
# вверху и в каждом товаре не соответствует друг другу — об этом должен быть
# алярм прям стоять» — см. app.routers.purchases._compute_purchase_feo_mismatch.
# НЕ голый булев флаг: пользователь должен понять, ЧТО именно расходится.
class FeoMismatchItemOut(BaseModel):
    item_id: Optional[int] = None
    item_name: Optional[str] = None
    reason: str  # 'planned' | 'header' | 'both'
    message: str
    item_category_id: Optional[int] = None
    item_category_name: Optional[str] = None
    header_category_id: Optional[int] = None
    header_category_name: Optional[str] = None
    planned_item_id: Optional[int] = None
    planned_item_name: Optional[str] = None
    planned_category_id: Optional[int] = None
    planned_category_name: Optional[str] = None


class PurchaseOut(PurchaseCreate):
    id: int
    # Заявка-источник (конвертация заявки в закупки)
    wish_id: Optional[int] = None
    items: List[PurchaseItemOut] = []
    files: List[PurchaseFileOut] = []
    subsidy_allocations: Optional[List[SubsidyAllocationOut]] = None
    # Phase 31: diff-tracking — unseen changes from other users
    unseen_fields: List[str] = []
    unseen_changes_count: int = 0
    # Phase 31-04: contract sync — True when linked contract data differs from purchase copy
    contract_conflict: bool = False
    # Phase 32: quick access to file count from list view
    files_count: int = 0
    # Владелец (2026-08-12): значок «закупка создаёт превышение плана ФЭО» в списке
    # закупок — считается опционально (?with_feo_excess=true), см. list_purchases.
    # Дополнено планом crystalline-soaring-heron.md (п.4, 2026-08-21): теперь
    # считается и в карточке закупки (GET /api/purchases/{id}), не только в
    # списке — см. app.routers.purchases._compute_purchase_feo_excess.
    feo_excess: bool = False
    feo_excess_hint: Optional[str] = None
    feo_excess_amount: Optional[Decimal] = None
    feo_excess_category: Optional[str] = None
    # Владелец (2026-09-03): id категории-виновника — НЕ гейтится правом
    # feo_budget.view_leaf (в отличие от FeoCategory.budget), см. докстринг
    # _compute_purchase_feo_excess. Фронт сверяет его с item.feo_category_id, чтобы
    # без права показать в позиции закупки только факт и размер превышения статьи.
    feo_excess_category_id: Optional[int] = None
    # "none" — превышения нет; "not_requested" — есть, согласование не запрошено;
    # "pending" — запрос на согласование превышения ФЭО на рассмотрении;
    # "approved" — согласовано (feo_excess при этом остаётся True — согласование
    # НЕ прячет сам факт превышения, см. докстринг _compute_purchase_feo_excess).
    feo_excess_state: str = "none"
    feo_excess_approved_by: Optional[str] = None
    feo_excess_approved_at: Optional[str] = None
    # Название родительской заявки (Wish.title) — «Создана из заявки №N «…»»
    # на карточке закупки (wish_id уже был на PurchaseOut, см. ниже).
    wish_title: Optional[str] = None
    # Статус родительской заявки (Wish.status: draft/submitted/approved/rejected/
    # converted) — владелец (2026-08-21, дефект «отцеплённая закупка»): карточка
    # закупки, скрытой в статусе 'wishes', обязана прямо объяснять, что с ней —
    # ждёт одобрения или отцеплена обратно в черновик (см. wish_id/wish_title,
    # используется вместе на карточке; см. get_purchase в purchases.py).
    wish_status: Optional[str] = None
    # Остановка закупки (владелец, 2026-08-13) — read-only, системой проставляется
    # в POST /api/wishes/{wish_id}/stop, НЕ через PUT/PATCH закупки напрямую
    # (намеренно отсутствует в PurchaseCreate/PurchaseUpdate — см. update_purchase
    # payload_dict/exclude_unset и PATCHABLE_FIELDS в purchases.py).
    stopped_at: Optional[datetime] = None
    stopped_by: Optional[int] = None
    stopped_by_name: Optional[str] = None
    stopped_wish_id: Optional[int] = None
    # Причина остановки (владелец, 2026-09-15) — заполняется и каскадом от
    # заявки, и POST /api/purchases/{id}/stop (app/routers/purchase_stop.py).
    stopped_reason: Optional[str] = None
    # Владелец (2026-09-02): расхождение категории ФЭО шапки/позиции/плановой
    # позиции — считается ВСЕГДА (см. _compute_purchase_feo_mismatch), в списке
    # достаточно признака для метки строки, в карточке нужен разбор по позициям.
    feo_mismatch: bool = False
    feo_mismatch_items: List[FeoMismatchItemOut] = []
    # Владелец (2026-09-03): «перекос ветки — предупреждение, не блокировка» —
    # см. app.services.feo_plan.assert_no_unapproved_excess. Список предупреждений
    # о превышении плана ФЭО узла над его финансированием, собранных ИМЕННО этим
    # действием (создание/правка закупки, форвард-переход стадии) — для НЕМЕДЛЕННОЙ
    # обратной связи (тост), тот же паттерн, что excess_warnings в ответах
    # app.routers.wishes (decide/approve/convert). Пусто, если превышения нет —
    # persistent-источник истины на будущее остаётся feo_excess/feo_excess_* выше
    # (считается заново на КАЖДОМ GET независимо от того, кто и когда создал
    # превышение).
    excess_warnings: List[dict] = []
    # Контракт API (PLAN.md шаг 3, п. D, ревью 02.10.2026): `economy` здесь
    # ПЕРЕОПРЕДЕЛЯЕТ одноимённое поле PurchaseCreate (бывшую голую колонку БД)
    # расчётом app.services.purchase_economy (planned_total позиций − факт,
    # только законтрактованные) — null, если закупка не законтрактована или
    # нет ни одной позиции с плановой ценой. Заполняется вызывающим кодом
    # (purchases.py, batch purchase_economy_bulk — без N+1), НЕ здесь.
    economy_no_planned_price_items: int = 0
    # Шаг 3 плана, ИСПРАВЛЕНО 02.10.2026 (база экономии — плановая позиция, не
    # planned_total) — разбивка economy_no_planned_price_items по причине
    # (unlinked/no_plan_price/monthly/no_fact), см. app.services.purchase_economy
    # docstring. None, если вызывающий код ещё не передал economy_map.
    economy_unmeasured_by_reason: Optional[dict] = None
    # Владелец (30.09): «Без ТЗ» — то же послабление, что у авансовых, но
    # проставленное согласующим вручную для мелких закупок (см.
    # app.services.tz_items.tz_required, Wish.tz_not_required). tz_waived_by_name
    # резолвится сериализатором (см. su_map-подобная карта в purchases.py) —
    # ФИО не хранится на закупке, только user_id.
    tz_not_required: bool = False
    tz_waived_by_user_id: Optional[int] = None
    tz_waived_by_name: Optional[str] = None
    # Владелец (19.10.2026, решение по жёсткому потолку субсидии, п.2):
    # «Стоит: план субсидии выше ФЭО на X» — значок для закупок, которые ещё
    # не прошли «Заключён договор» и упрутся в жёсткий гейт
    # (app.services.subsidy_ceiling.assert_subsidy_ceiling) на следующем
    # forward-переходе. ceiling_over_amount — ТА ЖЕ сумма, что у плитки
    # «Запланировано» (plan_over_ceiling_amount, ПРАВИЛО №6). См.
    # app.services.purchase_ceiling_block.
    ceiling_blocked: bool = False
    ceiling_over_amount: Optional[Decimal] = None
    statement_article_mismatch: Optional[dict] = None
    model_config = {"from_attributes": True}

    @model_validator(mode='after')
    def _derive_acceptance_doc_scalars(self):
        """ПРАВИЛО №6 (2026-09-07, группа D4): acceptance_doc_name/date/number/
        amount больше НЕ пишутся в БД (источник истины — JSONB acceptance_docs,
        см. app.services.acceptance_docs) — но фронт продолжает их читать как
        обычные поля закупки, поэтому сериализатор ВЫЧИСЛЯЕТ их здесь из
        acceptance_docs (первый документ), с фолбэком на уже прочитанные из
        ORM legacy-скаляры для немигрированных закупок (acceptance_docs пуст).
        Единая логика с app.services.acceptance_docs.derived_scalars — не
        вторая копия («первый документ»/фолбэк совпадают дословно)."""
        from app.services.acceptance_docs import derived_scalars
        derived = derived_scalars(self)
        self.acceptance_doc_name = derived["name"]
        self.acceptance_doc_number = derived["number"]
        self.acceptance_doc_date = derived["date"]
        self.acceptance_doc_amount = derived["amount"]
        return self

class PurchaseAmountsOut(BaseModel):
    """ПРАВИЛО №6 (2026-09-05): единственный расчёт «суммы закупки» — см.
    app/services/purchase_amounts.py::purchase_amounts. plan/contract/fact/
    paid — сырые колонки Purchase (planned_total_price/contract_price/
    acceptance_doc_amount/payment_amount) БЕЗ фолбэков, для случаев, когда
    фронту нужно показать именно исходное поле, а не итог. effective — сумма
    по цепочке фолбэков владельца (см. докстринг purchase_amounts.py);
    effective_source — имя поля/формулы, откуда взято effective (отладка)."""
    plan: Optional[Decimal] = None
    contract: Optional[Decimal] = None
    fact: Optional[Decimal] = None
    paid: Optional[Decimal] = None
    effective: Optional[Decimal] = None
    effective_source: str


class PurchaseOutFull(PurchaseOut):
    contractor_name: Optional[str] = None
    contractor_inn: Optional[str] = None
    feo_category_name: Optional[str] = None
    subsidy_name: Optional[str] = None
    # «Копия субсидии для экспериментов» (план breezy-mixing-lovelace.md, Часть Б):
    # чип «копия» в реестре закупок.
    subsidy_is_sandbox: Optional[bool] = None
    event_name: Optional[str] = None
    last_receipt_date: Optional[datetime] = None
    reimbursement_user_name: Optional[str] = None
    multi_contractor_label: Optional[str] = None
    # phase26-m: для рамочных закупок — max_amount договора или SUM(contract_price) всех закупок по нему
    framework_contract_total: Optional[Decimal] = None
    # Владелец (2026-09-03): True только для рамочной ГОЛОВЫ договора (см.
    # app/routers/purchases.py::is_framework_head) — фронт использует это,
    # чтобы показать блок «Согласование необходимости договора» независимо
    # от статуса закупки/approval_status (см. CreateOrderView.vue::
    # showApprovalSection).
    is_framework_head: bool = False
    # ПРАВИЛО №6 (2026-09-05): единый расчёт суммы закупки — см. PurchaseAmountsOut.
    # Optional/None только если вызывающий код не передал amounts_map (защита от
    # регрессии на путях, которые ещё не переведены — не должно случаться на
    # GET /api/purchases и GET /api/purchases/{id}, см. _purchase_to_full).
    amounts: Optional[PurchaseAmountsOut] = None

