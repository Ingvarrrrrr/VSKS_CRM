"""Unit & behavioral tests for receipt duplicate filtering by Purchase.status.

Бизнес-правило: черновики ('wishes') и отменённые ('cancelled') закупки /
авансовые отчёты ещё не ушли в работу или отменены, поэтому чеки в них НЕ
блокируют загрузку того же чека в другой документ. При этом:
  1) повторная загрузка того же чека в ТОТ ЖЕ черновик ('wishes') возвращает
     существующий чек без дублирования строк;
  2) чек в активной закупке/авансовом ('planned', 'plan_schedule', 'contracted',
     'paid', ...) по-прежнему блокируется как 409 RECEIPT_DUPLICATE;
  3) при загрузке чека в новый документ после черновика/отмены старая запись
     освобождает глобальное ограничение uq_receipt_fiscal (fiscal_* = None).
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.models.purchase import Purchase
from app.models.purchase_receipt import PurchaseReceipt
from app.routers.purchase_receipts_import import _fetch_and_create_receipt_from_qr
from app.services.receipt_identity import (
    ACTIVE_APPROVAL_STATUSES,
    IGNORED_DUPLICATE_PURCHASE_STATUSES,
    active_purchase_duplicate_filter,
    find_duplicate_receipt,
    find_soft_duplicate_receipt,
    release_stale_ignored_fiscal_triple,
)
from app.services.receipts_creation import _create_receipt_with_items


class _ScalarResult:
    def __init__(self, items):
        self._items = list(items)

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalars(self):
        return self

    def all(self):
        return list(self._items)

    def one(self):
        return self._items[0] if self._items else (0, Decimal("0"))


class _InMemoryReceiptDB:
    """Лёгкая модель БД для unit-тестов без живого Postgres:
    - хранит Purchase и PurchaseReceipt;
    - проверяет наличие JOIN purchases и фильтров при выполнении Select;
    - эмулирует глобальный uq_receipt_fiscal на flush()/commit().
    """

    def __init__(self, purchases: list[Purchase], receipts: list[PurchaseReceipt]):
        self.purchases = {p.id: p for p in purchases}
        self.receipts = list(receipts)
        self.added: list[object] = []
        self.executed_sql: list[str] = []
        self._next_receipt_id = max((r.id or 0 for r in receipts), default=0) + 100

    async def get(self, model, pk):
        if model is Purchase:
            return self.purchases.get(pk)
        if model is PurchaseReceipt:
            return next((r for r in self.receipts if r.id == pk), None)
        return None

    def add(self, obj):
        self.added.append(obj)
        if isinstance(obj, PurchaseReceipt):
            if not obj.id:
                obj.id = self._next_receipt_id
                self._next_receipt_id += 1
            if obj not in self.receipts:
                self.receipts.append(obj)

    def _check_unique_fiscal(self):
        seen: set[tuple[str, int, str]] = set()
        for r in self.receipts:
            if r.fiscal_drive_number and r.fiscal_document_number is not None and r.fiscal_sign:
                triple = (r.fiscal_drive_number, int(r.fiscal_document_number), r.fiscal_sign)
                if triple in seen:
                    raise AssertionError(f"uq_receipt_fiscal violated for {triple}")
                seen.add(triple)

    async def flush(self):
        self._check_unique_fiscal()

    async def commit(self):
        self._check_unique_fiscal()

    async def refresh(self, obj):
        return obj

    async def rollback(self):
        return None

    async def execute(self, stmt):
        sql = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        self.executed_sql.append(sql)

        entity = stmt.column_descriptions[0].get("entity")
        if entity is not PurchaseReceipt:
            if len(stmt.column_descriptions) == 2:
                return _ScalarResult([(0, Decimal("0"))])
            return _ScalarResult([])

        # Все запросы дублей PurchaseReceipt обязаны джойнить purchases
        assert "JOIN purchases" in sql, f"Ожидался JOIN purchases в запросе: {sql}"

        matched = self._filter_receipts_by_sql(stmt, sql)
        return _ScalarResult(matched)

    def _filter_receipts_by_sql(self, stmt, sql: str) -> list[PurchaseReceipt]:
        """Оценка реального скомпилированного SQL-предиката на строках в памяти."""
        # Извлекаем явные параметры из скомпилированного SQL (literal_binds=True)
        import re

        m_curr = re.search(r"purchase_receipts\.purchase_id\s*=\s*(\d+)", sql)
        current_pid = int(m_curr.group(1)) if m_curr else None

        m_excl = re.search(r"purchase_receipts\.purchase_id\s*!=\s*(\d+)", sql)
        exclude_pid = int(m_excl.group(1)) if m_excl else None

        requires_ignored_status = (
            "purchases.status = 'cancelled'" in sql
            and "purchases.approval_status IS NULL" in sql
            and "purchases.approval_status NOT IN" in sql
        )
        excludes_ignored_status = (
            "purchases.status != 'cancelled'" in sql
            and "purchases.status != 'wishes'" in sql
            and "purchases.approval_status IN" in sql
        )

        m_fn = re.search(r"purchase_receipts\.fiscal_drive_number\s*=\s*'([^']+)'", sql)
        m_fd = re.search(r"purchase_receipts\.fiscal_document_number\s*=\s*(\d+)", sql)
        m_fp = re.search(r"purchase_receipts\.fiscal_sign\s*=\s*'([^']+)'", sql)
        m_inn = re.search(r"purchase_receipts\.seller_inn\s*=\s*'([^']+)'", sql)
        fn_null = "purchase_receipts.fiscal_drive_number IS NULL" in sql
        m_qr_like = re.search(r"LIKE '%fn=([^%]+)%'", sql)

        out = []
        for r in self.receipts:
            p = self.purchases.get(r.purchase_id)
            if p is None:
                continue
            if exclude_pid is not None and r.purchase_id == exclude_pid:
                continue
            is_same = current_pid is not None and r.purchase_id == current_pid
            is_active = (p.status != "cancelled") and (
                p.status != "wishes" or p.approval_status in ACTIVE_APPROVAL_STATUSES
            )
            is_ignored = (p.status == "cancelled") or (
                p.status == "wishes"
                and (p.approval_status is None or p.approval_status not in ACTIVE_APPROVAL_STATUSES)
            )
            if requires_ignored_status and not is_ignored:
                continue
            if excludes_ignored_status and not is_same and not is_active:
                continue
            if fn_null and r.fiscal_drive_number is not None:
                continue
            if m_fn and r.fiscal_drive_number != m_fn.group(1):
                continue
            if m_fd and r.fiscal_document_number != int(m_fd.group(1)):
                continue
            if m_fp and r.fiscal_sign != m_fp.group(1):
                continue
            if m_inn and r.seller_inn != m_inn.group(1):
                continue
            if m_qr_like:
                qr = (r.raw_json or {}).get("qr", "")
                if f"fn={m_qr_like.group(1)}" not in qr:
                    continue
            out.append(r)
        return out


def _make_purchase(pid: int, status: str, *, method: str = "advance", reg: str | None = None) -> Purchase:
    return Purchase(
        id=pid,
        status=status,
        purchase_method=method,
        registry_number=reg or f"РЕЕ-2026-{pid:05d}",
        purchase_number=pid,
    )


def _make_receipt(
    rid: int,
    purchase_id: int,
    *,
    fn: str | None = "9999000000000001",
    fd: int | None = 12345,
    fp: str | None = "1111111111",
    inn: str = "7701234567",
    dt: datetime = datetime(2026, 9, 14, 12, 0),
    total: Decimal = Decimal("500.00"),
    qr: str | None = "t=20260914T1200&s=500.00&fn=9999000000000001&i=12345&fp=1111111111&n=1",
) -> PurchaseReceipt:
    return PurchaseReceipt(
        id=rid,
        purchase_id=purchase_id,
        fiscal_drive_number=fn,
        fiscal_document_number=fd,
        fiscal_sign=fp,
        seller_inn=inn,
        receipt_datetime=dt,
        total_sum=total,
        raw_json={"qr": qr} if qr else {},
    )


def test_active_purchase_duplicate_filter_sql_contains_expected_statuses():
    sql_other = str(
        active_purchase_duplicate_filter(current_purchase_id=42).compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "purchase_receipts.purchase_id = 42" in sql_other
    assert "purchases.status != 'cancelled'" in sql_other
    assert "purchases.status != 'wishes'" in sql_other
    assert "purchases.approval_status IN ('in_progress', 'approved')" in sql_other


@pytest.mark.asyncio
@pytest.mark.parametrize("ignored_status", ["wishes", "cancelled"])
async def test_receipt_in_ignored_purchase_does_not_block_new_advance(ignored_status):
    """Чек в другом авансовом со статусом wishes или cancelled НЕ блокирует
    загрузку этого чека в новый авансовый отчёт (и не падает по uq_receipt_fiscal)."""
    p_old = _make_purchase(10, status=ignored_status)
    p_new = _make_purchase(20, status="wishes")
    old_rcpt = _make_receipt(1, p_old.id)

    db = _InMemoryReceiptDB([p_old, p_new], [old_rcpt])

    data = {
        "fiscal_drive_number": "9999000000000001",
        "fiscal_document_number": 12345,
        "fiscal_sign": "1111111111",
        "receipt_datetime": datetime(2026, 9, 14, 12, 0),
        "total_sum": Decimal("500.00"),
        "items": [],
    }
    created = await _create_receipt_with_items(p_new.id, data, "json_import", {"qr": old_rcpt.raw_json["qr"]}, db)

    assert created.purchase_id == p_new.id
    assert created.fiscal_drive_number == "9999000000000001"
    # Старый чек из черновика/отменённой освободил глобальный uq_receipt_fiscal
    assert old_rcpt.fiscal_drive_number is None
    assert old_rcpt.fiscal_document_number is None
    assert old_rcpt.fiscal_sign is None


@pytest.mark.asyncio
@pytest.mark.parametrize("active_status", ["planned", "plan_schedule", "work_in_progress", "contracted", "paid"])
async def test_receipt_in_active_purchase_blocks_with_409(active_status):
    """Чек в активной закупке/авансовом по-прежнему блокируется как 409 RECEIPT_DUPLICATE."""
    p_active = _make_purchase(11, status=active_status, reg="РЕЕ-2026-04960")
    p_new = _make_purchase(21, status="wishes")
    rcpt = _make_receipt(2, p_active.id)

    db = _InMemoryReceiptDB([p_active, p_new], [rcpt])

    data = {
        "fiscal_drive_number": "9999000000000001",
        "fiscal_document_number": 12345,
        "fiscal_sign": "1111111111",
        "receipt_datetime": datetime(2026, 9, 14, 12, 0),
        "total_sum": Decimal("500.00"),
        "items": [],
    }
    with pytest.raises(HTTPException) as exc_info:
        await _create_receipt_with_items(p_new.id, data, "json_import", {"qr": rcpt.raw_json["qr"]}, db)

    assert exc_info.value.status_code == 409
    detail = exc_info.value.detail
    assert detail["code"] == "RECEIPT_DUPLICATE"
    assert detail["purchase_id"] == p_active.id
    assert "РЕЕ-2026-04960" in detail["message"]


@pytest.mark.asyncio
async def test_reupload_same_receipt_into_same_wishes_draft_returns_existing():
    """Повторная загрузка того же чека в ТОТ ЖЕ самый черновик wishes
    возвращает существующий чек и не плодит дубликаты."""
    p_draft = _make_purchase(30, status="wishes")
    existing_rcpt = _make_receipt(3, p_draft.id)

    db = _InMemoryReceiptDB([p_draft], [existing_rcpt])

    data = {
        "fiscal_drive_number": "9999000000000001",
        "fiscal_document_number": 12345,
        "fiscal_sign": "1111111111",
        "seller_inn": "7701234567",
        "receipt_datetime": datetime(2026, 9, 14, 12, 0),
        "total_sum": Decimal("500.00"),
        "items": [{"name": "Товар", "quantity": 1, "price": 500, "sum": 500}],
    }
    returned = await _create_receipt_with_items(p_draft.id, data, "json_import", {"qr": existing_rcpt.raw_json["qr"]}, db)

    assert returned is existing_rcpt
    assert len(db.receipts) == 1


@pytest.mark.asyncio
async def test_qr_fetch_fallbacks_ignore_wishes_and_cancelled_fn_fd_and_soft_key():
    """Фолбэк-поиски в _fetch_and_create_receipt_from_qr (fn+fd без fp и
    soft-ключ inn+dt+sum) также игнорируют чеки в чужих wishes/cancelled."""
    p_wishes = _make_purchase(40, status="wishes")
    p_cancelled = _make_purchase(41, status="cancelled")
    p_target = _make_purchase(42, status="wishes")

    # Чек без fp (сработал бы fallback fn+fd) в wishes
    r_fn_fd = _make_receipt(4, p_wishes.id, fp=None, qr=None)
    # Чек в cancelled с тем же inn+dt+sum
    r_soft = _make_receipt(5, p_cancelled.id, fn="8888", fd=999, fp="999", qr=None)

    db = _InMemoryReceiptDB([p_wishes, p_cancelled, p_target], [r_fn_fd, r_soft])

    qr = "t=20260914T1200&s=500.00&fn=9999000000000001&i=12345&fp=1111111111&n=1"
    fns_payload = {
        "data": {
            "json": {
                "fiscalDriveNumber": "9999000000000001",
                "fiscalDocumentNumber": 12345,
                "fiscalSign": "1111111111",
                "dateTime": "2026-09-14T12:00:00",
                "totalSum": 50000,
                "items": [],
            }
        }
    }
    with patch("app.services.proverkacheka_client.fetch_proverkacheka_check", new=AsyncMock(return_value=fns_payload)):
        created = await _fetch_and_create_receipt_from_qr(p_target.id, qr, db)

    assert created.purchase_id == p_target.id
    assert len(db.receipts) == 3
    # Проверяем, что ни один SELECT не прошёл без JOIN purchases
    assert any("JOIN purchases" in s for s in db.executed_sql)


@pytest.mark.asyncio
async def test_qr_fetch_blocks_when_same_receipt_already_in_same_wishes_draft():
    """При QR-запросе в тот же самый черновик wishes дубль всё равно ловится
    до обращения в ФНС (экономия квоты proverkacheka)."""
    p_target = _make_purchase(50, status="wishes")
    existing = _make_receipt(6, p_target.id)
    db = _InMemoryReceiptDB([p_target], [existing])

    qr = "t=20260914T1200&s=500.00&fn=9999000000000001&i=12345&fp=1111111111&n=1"
    with patch("app.services.proverkacheka_client.fetch_proverkacheka_check", new=AsyncMock(side_effect=AssertionError("FNS API must not be called"))):
        with pytest.raises(HTTPException) as exc_info:
            await _fetch_and_create_receipt_from_qr(p_target.id, qr, db)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["same_purchase"] is True


@pytest.mark.asyncio
async def test_copy_receipt_in_wishes_ignored_while_copy_in_paid_blocks():
    """Копия чека (fiscal_* = NULL, тройка в raw_json['qr']) в wishes не мешает,
    а такая же копия в paid — блокирует."""
    p_wishes = _make_purchase(60, status="wishes")
    p_paid = _make_purchase(61, status="paid")
    p_new = _make_purchase(62, status="wishes")

    copy_wishes = _make_receipt(7, p_wishes.id, fn=None, fd=None, fp=None)
    db_only_wishes = _InMemoryReceiptDB([p_wishes, p_new], [copy_wishes])
    assert await find_duplicate_receipt(
        db_only_wishes, "9999000000000001", 12345, "1111111111", current_purchase_id=p_new.id
    ) is None

    copy_paid = _make_receipt(8, p_paid.id, fn=None, fd=None, fp=None)
    db_with_paid = _InMemoryReceiptDB([p_wishes, p_paid, p_new], [copy_wishes, copy_paid])
    found = await find_duplicate_receipt(
        db_with_paid, "9999000000000001", 12345, "1111111111", current_purchase_id=p_new.id
    )
    assert found is copy_paid


@pytest.mark.asyncio
async def test_soft_duplicate_and_release_stale_triple_unit():
    p_cancelled = _make_purchase(70, status="cancelled")
    p_new = _make_purchase(71, status="wishes")
    rcpt = _make_receipt(9, p_cancelled.id)
    db = _InMemoryReceiptDB([p_cancelled, p_new], [rcpt])

    assert await find_soft_duplicate_receipt(
        db, "7701234567", datetime(2026, 9, 14, 12, 0), Decimal("500.00"), current_purchase_id=p_new.id
    ) is None

    released = await release_stale_ignored_fiscal_triple(
        db, "9999000000000001", 12345, "1111111111", exclude_purchase_id=p_new.id
    )
    assert released == 1
    assert rcpt.fiscal_drive_number is None
