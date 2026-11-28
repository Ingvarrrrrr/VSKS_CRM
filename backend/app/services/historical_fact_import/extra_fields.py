"""Вспомогательные функции для расширенных полей импорта факта.

ПРАВИЛО №5: < 300 строк.
Обрабатывает:
- парсинг дат (Excel date, datetime, ISO, DD.MM.YYYY),
- поиск/создание Event (мероприятия) в рамках субсидии с сохранением в created_refs,
- безопасное извлечение и обрезка текстовых реквизитов (subject до 500 симв.),
- применение доп. реквизитов к Purchase и Payment.
"""
from __future__ import annotations

import datetime as _dt
from decimal import Decimal
from typing import Optional, Any
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession


def parse_date_safe(v: Any) -> Optional[_dt.date]:
    """Парсинг даты из различных форматов Excel / строк.
    Поддерживает: date, datetime, DD.MM.YYYY, YYYY-MM-DD.
    Возвращает None при невалидном значении или ошибках Excel (#VALUE!)."""
    if v is None:
        return None
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    s = str(v).strip()
    if not s or s.startswith("#"):
        return None
    # Пробуем DD.MM.YYYY
    if "." in s:
        parts = s.split(".")
        if len(parts) == 3:
            try:
                day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
                if year < 100:
                    year += 2000
                return _dt.date(year, month, day)
            except (ValueError, TypeError):
                pass
    # Пробуем YYYY-MM-DD (ISO)
    if "-" in s:
        parts = s.split("-")
        if len(parts) == 3:
            try:
                year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
                return _dt.date(year, month, day)
            except (ValueError, TypeError):
                pass
    return None


def clean_text_field(v: Any, max_len: Optional[int] = None) -> Optional[str]:
    """Очистка текста и защита от ошибок Excel (#VALUE!).
    При превышении max_len обрезает строку."""
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.startswith("#"):
        return None
    if max_len and len(s) > max_len:
        s = s[:max_len]
    return s


async def resolve_or_create_event(
    db: AsyncSession,
    subsidy_id: int,
    event_name_raw: Optional[str],
    created_refs: dict,
) -> Optional[int]:
    """Находит Event в рамках subsidy_id по func.lower(func.trim(Event.name)).
    Если не найден — создает новый Event(subsidy_id=subsidy_id, name=clean_name, is_active=True),
    сохраняя его id в created_refs["event_ids"]."""
    clean_name = clean_text_field(event_name_raw, max_len=500)
    if not clean_name:
        return None

    from app.models.event import Event

    norm_name = clean_name.lower()
    stmt = select(Event).where(
        Event.subsidy_id == subsidy_id,
        func.lower(func.trim(Event.name)) == norm_name,
    )
    existing_event = (await db.execute(stmt)).scalars().first()
    if existing_event:
        return existing_event.id

    new_event = Event(
        subsidy_id=subsidy_id,
        name=clean_name,
        is_active=True,
    )
    db.add(new_event)
    await db.flush()

    if "event_ids" not in created_refs:
        created_refs["event_ids"] = []
    created_refs["event_ids"].append(new_event.id)
    return new_event.id


def extract_row_extra_fields(row: dict) -> dict:
    """Извлекает и валидирует дополнительные реквизиты из строки импорта."""
    subject = clean_text_field(row.get("subject"), max_len=500)
    delivery_date = parse_date_safe(row.get("delivery_date"))
    responsible_person = clean_text_field(row.get("responsible_person"), max_len=200)
    event_name = clean_text_field(row.get("event_name"), max_len=500)
    payment_doc_number = clean_text_field(row.get("payment_doc_number"), max_len=100)
    payment_doc_date = parse_date_safe(row.get("payment_doc_date"))
    payment_purpose = clean_text_field(row.get("payment_purpose"))

    return {
        "subject": subject,
        "delivery_date": delivery_date,
        "responsible_person": responsible_person,
        "event_name": event_name,
        "payment_doc_number": payment_doc_number,
        "payment_doc_date": payment_doc_date,
        "payment_purpose": payment_purpose,
    }


def aggregate_group_extra_fields(group_rows: list[dict]) -> dict:
    """Агрегирует доп. реквизиты по списку строк группы/заказа:
    берет первое непустое значение каждого реквизита среди строк."""
    res = {
        "subject": None,
        "delivery_date": None,
        "responsible_person": None,
        "event_name": None,
        "payment_doc_number": None,
        "payment_doc_date": None,
        "payment_purpose": None,
    }
    for r in group_rows:
        fields = extract_row_extra_fields(r)
        for k, v in fields.items():
            if res[k] is None and v is not None:
                res[k] = v
    return res


def apply_extra_fields_to_purchase(
    purchase: Any,
    extra_fields: dict,
    event_id: Optional[int] = None,
    is_suspect: bool = False,
) -> None:
    """Заполняет Purchase полями responsible_person, event_id, subject,
    delivery_date, payment_doc_number, payment_doc_date (если они еще не заполнены
    или если передано новое непустое значение). Если is_suspect=True, реквизиты
    платежа НЕ переносятся в Purchase (защита от ВПР-клонов)."""
    if extra_fields.get("responsible_person") and not getattr(purchase, "responsible_person", None):
        purchase.responsible_person = extra_fields["responsible_person"]
    if event_id and not getattr(purchase, "event_id", None):
        purchase.event_id = event_id
    if extra_fields.get("subject"):
        purchase.subject = extra_fields["subject"]
    if extra_fields.get("delivery_date") and not getattr(purchase, "delivery_date", None):
        purchase.delivery_date = extra_fields["delivery_date"]
    if not is_suspect:
        if extra_fields.get("payment_doc_number"):
            purchase.payment_doc_number = extra_fields["payment_doc_number"]
        if extra_fields.get("payment_doc_date"):
            purchase.payment_doc_date = extra_fields["payment_doc_date"]


def apply_extra_fields_to_payment(
    payment: Any,
    extra_fields: dict,
    is_suspect: bool = False,
) -> None:
    """Заполняет создаваемый Payment полями document_number, payment_date, payment_purpose,
    а также basis_kind, basis_number, basis_date, basis_label через extract_basis.
    Если is_suspect=True, реквизиты НЕ записываются, оставляя чистую заглушку."""
    if is_suspect:
        payment.document_number = None
        payment.payment_date = None
        payment.payment_purpose = None
        payment.confirmed_by_statement = False
        return

    if extra_fields.get("payment_doc_number"):
        payment.document_number = extra_fields["payment_doc_number"]
    if extra_fields.get("payment_doc_date"):
        payment.payment_date = extra_fields["payment_doc_date"]
    if extra_fields.get("payment_purpose"):
        purpose = extra_fields["payment_purpose"]
        payment.payment_purpose = purpose
        try:
            from app.services.bank_statement_parser_helpers import extract_all_documents
            from app.services.payment_basis import extract_basis, basis_key

            class _PaymentLike:
                def __init__(self, p_text):
                    self.purpose_text = p_text
                    self.parsed_documents = extract_all_documents(p_text)

            pl = _PaymentLike(purpose)
            b = extract_basis(pl)
            if b.kind or b.number:
                payment.basis_kind = b.kind
                payment.basis_number = b.number
                payment.basis_date = b.date
                payment.basis_label = b.label
                payment.basis_key = basis_key(pl)
        except Exception:
            pass
