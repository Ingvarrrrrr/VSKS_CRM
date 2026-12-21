"""Тесты защиты от повторной загрузки чеков из согласованных авансовых отчётов
и документов на согласовании (status='wishes', approval_status in ('approved', 'in_progress')).

Проверяют:
  1. Реальные SQL-предикаты is_active_duplicate_purchase_expr() и
     is_ignored_duplicate_purchase_expr() на движке sqlite3 (включая NULL в
     approval_status).
  2. Блокировку дублей (фискальная тройка, копия по raw_json['qr'], soft-дубль
     inn+dt+sum, QR-запрос _fetch_and_create_receipt_from_qr) для документов со
     status='wishes' и approval_status='approved' или 'in_progress'.
  3. Сохранность фискальной тройки у согласованных/на согласовании документов
     при вызове release_stale_ignored_fiscal_triple.
  4. Разрешение повторной загрузки (и очистку stale-тройки) для обычных
     несогласованных черновиков (approval_status=None / 'rejected') и
     отменённых документов (status='cancelled').
  5. Поведение import_receipt_json при частичных и полных дублях в JSON-файле.
"""
from __future__ import annotations

import io
import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from app.models.purchase import Purchase
from app.models.purchase_receipt import PurchaseReceipt
from app.routers.purchase_receipts_import import (
    _fetch_and_create_receipt_from_qr,
    import_receipt_json,
)
from app.services.receipt_identity import (
    ACTIVE_APPROVAL_STATUSES,
    active_purchase_duplicate_filter,
    find_duplicate_receipt,
    find_soft_duplicate_receipt,
    is_active_duplicate_purchase_expr,
    is_ignored_duplicate_purchase_expr,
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


class _InMemorySQLiteBackedDB:
    """In-memory DB, исполняющая скомпилированный SQLAlchemy-предикат
    против реальной таблицы sqlite3 + эмулирующая uq_receipt_fiscal."""

    def __init__(self, purchases: list[Purchase], receipts: list[PurchaseReceipt]):
        self.purchases = {p.id: p for p in purchases}
        self.receipts = list(receipts)
        self._next_receipt_id = max((r.id or 0 for r in receipts), default=0) + 100
        self._committed_receipt_ids = {r.id for r in receipts}

    async def get(self, model, pk):
        if model is Purchase:
            return self.purchases.get(pk)
        if model is PurchaseReceipt:
            return next((r for r in self.receipts if r.id == pk), None)
        return None

    def add(self, obj):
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
        self._committed_receipt_ids = {r.id for r in self.receipts}

    async def rollback(self):
        self.receipts = [r for r in self.receipts if r.id in self._committed_receipt_ids]

    async def refresh(self, obj):
        return obj

    @asynccontextmanager
    async def begin_nested(self):
        yield

    def _execute_sqlite_filter(self, stmt) -> list[int]:
        """Исполняет реальный WHERE из SQLAlchemy (dialect=sqlite) в sqlite3."""
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE purchases (id INTEGER PRIMARY KEY, status TEXT, approval_status TEXT)")
        conn.execute(
            "CREATE TABLE purchase_receipts ("
            "id INTEGER PRIMARY KEY, purchase_id INTEGER, "
            "fiscal_drive_number TEXT, fiscal_document_number INTEGER, fiscal_sign TEXT, "
            "seller_inn TEXT, receipt_datetime TEXT, total_sum REAL, raw_json TEXT)"
        )
        conn.executemany(
            "INSERT INTO purchases (id, status, approval_status) VALUES (?, ?, ?)",
            [(p.id, p.status, p.approval_status) for p in self.purchases.values()],
        )
        conn.executemany(
            "INSERT INTO purchase_receipts "
            "(id, purchase_id, fiscal_drive_number, fiscal_document_number, fiscal_sign, "
            "seller_inn, receipt_datetime, total_sum, raw_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    r.id, r.purchase_id, r.fiscal_drive_number, r.fiscal_document_number, r.fiscal_sign,
                    r.seller_inn,
                    r.receipt_datetime.strftime("%Y-%m-%d %H:%M:%S.%f") if r.receipt_datetime else None,
                    float(r.total_sum) if r.total_sum is not None else None,
                    json.dumps(r.raw_json or {}, ensure_ascii=False),
                )
                for r in self.receipts
            ],
        )

        sql_pg = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        assert "JOIN purchases" in sql_pg, f"Ожидался JOIN purchases: {sql_pg}"

        if "raw_json ->> 'qr'" in sql_pg:
            q = (
                select(PurchaseReceipt.id)
                .join(Purchase, Purchase.id == PurchaseReceipt.purchase_id)
                .where(PurchaseReceipt.fiscal_drive_number.is_(None), active_purchase_duplicate_filter())
            )
            sql_sqlite = str(q.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
            ids = [row[0] for row in conn.execute(sql_sqlite).fetchall()]
            conn.close()
            return [
                r_id for r_id in ids
                if any(
                    r.id == r_id and f"fn={r.raw_json.get('qr', '').split('fn=')[-1].split('&')[0]}" in (r.raw_json or {}).get("qr", "")
                    for r in self.receipts
                )
            ]

        sql_sqlite = str(
            select(PurchaseReceipt.id)
            .select_from(PurchaseReceipt)
            .join(Purchase, Purchase.id == PurchaseReceipt.purchase_id)
            .where(*stmt._where_criteria)
            .compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True})
        )
        rows = conn.execute(sql_sqlite).fetchall()
        conn.close()
        return [row[0] for row in rows]

    async def execute(self, stmt):
        entity = stmt.column_descriptions[0].get("entity")
        if entity is not PurchaseReceipt:
            if len(stmt.column_descriptions) == 2:
                return _ScalarResult([(0, Decimal("0"))])
            return _ScalarResult([])

        matched_ids = set(self._execute_sqlite_filter(stmt))
        matched = [r for r in self.receipts if r.id in matched_ids]
        return _ScalarResult(matched)


def _make_purchase(
    pid: int, status: str, *, approval_status: str | None = None,
    method: str = "advance", reg: str | None = None,
) -> Purchase:
    return Purchase(
        id=pid, status=status, approval_status=approval_status,
        purchase_method=method, registry_number=reg or f"РЕЕ-2026-{pid:05d}", purchase_number=pid,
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


def _fns_entry(
    *,
    fn: str = "9999000000000001",
    fd: int = 12345,
    fp: str = "1111111111",
    total_kopeks: int = 50000,
    inn: str = "7701234567",
    dt: str = "2026-09-14T12:00:00",
) -> dict:
    return {
        "fiscalDriveNumber": fn,
        "fiscalDocumentNumber": fd,
        "fiscalSign": fp,
        "userInn": inn,
        "user": "ООО Тест",
        "dateTime": dt,
        "totalSum": total_kopeks,
        "items": [],
    }


def test_sql_expressions_truth_table_on_sqlite():
    """Реальный SQL-движок проверяет таблицу истинности (status, approval_status)
    включая SQL NULL в approval_status."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE purchases (id INTEGER PRIMARY KEY, status TEXT, approval_status TEXT)")
    cases = [
        (1, "wishes", "approved"),
        (2, "wishes", "in_progress"),
        (3, "wishes", None),
        (4, "wishes", "rejected"),
        (5, "cancelled", None),
        (6, "cancelled", "approved"),
        (7, "paid", None),
        (8, "work_in_progress", "in_progress"),
    ]
    conn.executemany("INSERT INTO purchases (id, status, approval_status) VALUES (?, ?, ?)", cases)

    active_sql = str(
        select(Purchase.id)
        .where(is_active_duplicate_purchase_expr())
        .compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True})
    )
    ignored_sql = str(
        select(Purchase.id)
        .where(is_ignored_duplicate_purchase_expr())
        .compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True})
    )

    active_ids = {row[0] for row in conn.execute(active_sql).fetchall()}
    ignored_ids = {row[0] for row in conn.execute(ignored_sql).fetchall()}
    conn.close()

    assert active_ids == {1, 2, 7, 8}
    assert ignored_ids == {3, 4, 5, 6}
    assert active_ids.isdisjoint(ignored_ids)
    assert active_ids | ignored_ids == {1, 2, 3, 4, 5, 6, 7, 8}
    assert ACTIVE_APPROVAL_STATUSES == ("in_progress", "approved")


@pytest.mark.asyncio
@pytest.mark.parametrize("approval_status", ["approved", "in_progress"])
async def test_wishes_with_active_approval_blocks_fiscal_and_soft_duplicates_and_protects_triple(
    approval_status: str,
):
    """Авансовый со status='wishes' и approval_status='approved' или 'in_progress'
    ОБЯЗАН блокировать повторную загрузку того же чека (тройка, soft-ключ, QR)
    и НЕ должен терять фискальную тройку при вызове release_stale_ignored_fiscal_triple."""
    p_src = _make_purchase(101, status="wishes", approval_status=approval_status, reg="РЕЕ-2026-00101")
    p_target = _make_purchase(102, status="wishes", approval_status=None)
    src_rcpt = _make_receipt(1, p_src.id)

    db = _InMemorySQLiteBackedDB([p_src, p_target], [src_rcpt])

    # 1) Проверка фискальной тройки при создании чека
    data_triple = {
        "fiscal_drive_number": "9999000000000001",
        "fiscal_document_number": 12345,
        "fiscal_sign": "1111111111",
        "seller_inn": "7701234567",
        "receipt_datetime": datetime(2026, 9, 14, 12, 0),
        "total_sum": Decimal("500.00"),
        "items": [],
    }
    with pytest.raises(HTTPException) as exc_triple:
        await _create_receipt_with_items(p_target.id, dict(data_triple), "json_import", {"qr": src_rcpt.raw_json["qr"]}, db)
    assert exc_triple.value.status_code == 409
    assert exc_triple.value.detail["code"] == "RECEIPT_DUPLICATE"
    assert exc_triple.value.detail["purchase_id"] == p_src.id
    assert "РЕЕ-2026-00101" in exc_triple.value.detail["message"]

    # 2) Проверка soft duplicate (когда новый чек вводится вручную без тройки, но с тем же ИНН+дата+сумма)
    soft_found = await find_soft_duplicate_receipt(
        db, "7701234567", datetime(2026, 9, 14, 12, 0), Decimal("500.00"), current_purchase_id=p_target.id
    )
    assert soft_found is src_rcpt

    data_manual = {
        "seller_inn": "7701234567",
        "receipt_datetime": datetime(2026, 9, 14, 12, 0),
        "total_sum": Decimal("500.00"),
        "items": [],
    }
    with pytest.raises(HTTPException) as exc_soft:
        await _create_receipt_with_items(p_target.id, dict(data_manual), "manual", {}, db)
    assert exc_soft.value.status_code == 409
    assert exc_soft.value.detail["purchase_id"] == p_src.id

    # 3) Проверка QR-загрузки до обращения в proverkacheka.com
    qr = "t=20260914T1200&s=500.00&fn=9999000000000001&i=12345&fp=1111111111&n=1"
    with patch("app.services.proverkacheka_client.fetch_proverkacheka_check", new=AsyncMock(side_effect=AssertionError("FNS must not be called"))):
        with pytest.raises(HTTPException) as exc_qr:
            await _fetch_and_create_receipt_from_qr(p_target.id, qr, db)
    assert exc_qr.value.status_code == 409
    assert exc_qr.value.detail["purchase_id"] == p_src.id

    # 4) release_stale_ignored_fiscal_triple НЕ обнуляет колонки согласованного/на согласовании документа
    released = await release_stale_ignored_fiscal_triple(
        db, "9999000000000001", 12345, "1111111111", exclude_purchase_id=p_target.id
    )
    assert released == 0
    assert src_rcpt.fiscal_drive_number == "9999000000000001"
    assert src_rcpt.fiscal_document_number == 12345
    assert src_rcpt.fiscal_sign == "1111111111"


@pytest.mark.asyncio
@pytest.mark.parametrize("approval_status", ["approved", "in_progress"])
async def test_copy_receipt_in_approved_or_in_progress_wishes_blocks_duplicate(approval_status: str):
    """Копия чека (fiscal_*=NULL, тройка в raw_json['qr']) в согласованном или
    находящемся на согласовании авансовом отчёте тоже блокирует дубликат."""
    p_src = _make_purchase(110, status="wishes", approval_status=approval_status)
    p_target = _make_purchase(111, status="wishes", approval_status=None)
    copy_rcpt = _make_receipt(10, p_src.id, fn=None, fd=None, fp=None)

    db = _InMemorySQLiteBackedDB([p_src, p_target], [copy_rcpt])
    found = await find_duplicate_receipt(
        db, "9999000000000001", 12345, "1111111111", current_purchase_id=p_target.id
    )
    assert found is copy_rcpt


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "approval_status"),
    [
        ("wishes", None),
        ("wishes", "rejected"),
        ("cancelled", None),
        ("cancelled", "approved"),
    ],
)
async def test_unapproved_wishes_and_cancelled_do_not_block_and_release_triple(
    status: str,
    approval_status: str | None,
):
    """Несогласованный черновик (approval_status=None/'rejected') и отменённый
    документ ('cancelled') по-прежнему НЕ блокируют загрузку и освобождают тройку."""
    p_old = _make_purchase(201, status=status, approval_status=approval_status)
    p_new = _make_purchase(202, status="wishes", approval_status=None)
    old_rcpt = _make_receipt(20, p_old.id)

    db = _InMemorySQLiteBackedDB([p_old, p_new], [old_rcpt])

    data = {
        "fiscal_drive_number": "9999000000000001",
        "fiscal_document_number": 12345,
        "fiscal_sign": "1111111111",
        "seller_inn": "7701234567",
        "receipt_datetime": datetime(2026, 9, 14, 12, 0),
        "total_sum": Decimal("500.00"),
        "items": [],
    }
    with patch("app.services.receipts_creation.resolve_or_create_receipt_contractor", new=AsyncMock(return_value=None)):
        created = await _create_receipt_with_items(p_new.id, data, "json_import", {"qr": old_rcpt.raw_json["qr"]}, db)

    assert created.purchase_id == p_new.id
    assert created.fiscal_drive_number == "9999000000000001"
    assert old_rcpt.fiscal_drive_number is None
    assert old_rcpt.fiscal_document_number is None
    assert old_rcpt.fiscal_sign is None


@pytest.mark.asyncio
async def test_import_receipt_json_partial_duplicates_saves_only_new():
    """Если в JSON несколько чеков — часть из согласованного авансового отчёта,
    часть новые — дубликаты НЕ сохраняются, новые сохраняются и возвращаются."""
    p_approved = _make_purchase(301, status="wishes", approval_status="approved", reg="РЕЕ-2026-00301")
    p_target = _make_purchase(302, status="wishes", approval_status=None, reg="РЕЕ-2026-00302")
    dup_rcpt = _make_receipt(30, p_approved.id, fn="9999000000000001", fd=111, fp="1111111111")

    db = _InMemorySQLiteBackedDB([p_approved, p_target], [dup_rcpt])

    payload = [
        _fns_entry(fn="9999000000000001", fd=111, fp="1111111111", total_kopeks=50000),
        _fns_entry(fn="9999000000000002", fd=222, fp="2222222222", total_kopeks=75000),
    ]
    upload = UploadFile(
        filename="receipts.json",
        file=io.BytesIO(json.dumps(payload).encode("utf-8")),
    )
    with patch("app.services.receipts_creation.resolve_or_create_receipt_contractor", new=AsyncMock(return_value=None)):
        out = await import_receipt_json(p_target.id, upload, db=db, _=SimpleNamespace(id=1))

    assert len(out) == 1
    assert out[0].fiscal_drive_number == "9999000000000002"
    assert out[0].fiscal_document_number == 222
    assert out[0].purchase_id == p_target.id
    # В p_target сохранён ровно 1 чек (дубликат не попал)
    target_receipts = [r for r in db.receipts if r.purchase_id == p_target.id]
    assert len(target_receipts) == 1
    assert dup_rcpt.fiscal_drive_number == "9999000000000001"


@pytest.mark.asyncio
async def test_import_receipt_json_new_then_duplicate_in_in_progress_saves_only_new():
    """Если в JSON сначала идёт новый чек, а вторым — дубликат из авансового
    со status='wishes', approval_status='in_progress', сохраняется только первый."""
    p_in_progress = _make_purchase(303, status="wishes", approval_status="in_progress", reg="РЕЕ-2026-00303")
    p_target = _make_purchase(304, status="wishes", approval_status=None, reg="РЕЕ-2026-00304")
    dup_rcpt = _make_receipt(31, p_in_progress.id, fn="9999000000000001", fd=111, fp="1111111111")

    db = _InMemorySQLiteBackedDB([p_in_progress, p_target], [dup_rcpt])

    payload = [
        _fns_entry(fn="9999000000000003", fd=333, fp="3333333333", total_kopeks=90000),
        _fns_entry(fn="9999000000000001", fd=111, fp="1111111111", total_kopeks=50000),
    ]
    upload = UploadFile(
        filename="receipts.json",
        file=io.BytesIO(json.dumps(payload).encode("utf-8")),
    )
    with patch("app.services.receipts_creation.resolve_or_create_receipt_contractor", new=AsyncMock(return_value=None)):
        out = await import_receipt_json(p_target.id, upload, db=db, _=SimpleNamespace(id=1))

    assert len(out) == 1
    assert out[0].fiscal_drive_number == "9999000000000003"
    assert out[0].fiscal_document_number == 333
    target_receipts = [r for r in db.receipts if r.purchase_id == p_target.id]
    assert len(target_receipts) == 1
    assert dup_rcpt.fiscal_drive_number == "9999000000000001"


@pytest.mark.asyncio
@pytest.mark.parametrize("approval_status", ["approved", "in_progress"])
async def test_import_receipt_json_all_duplicates_returns_409(approval_status: str):
    """Если в JSON все чеки уже есть в согласованном или находящемся на
    согласовании авансовом отчёте — возвращается 409 с понятным сообщением."""
    p_approved = _make_purchase(401, status="wishes", approval_status=approval_status, reg="РЕЕ-2026-00401")
    p_target = _make_purchase(402, status="wishes", approval_status=None, reg="РЕЕ-2026-00402")
    dup_rcpt = _make_receipt(40, p_approved.id, fn="9999000000000001", fd=111, fp="1111111111")

    db = _InMemorySQLiteBackedDB([p_approved, p_target], [dup_rcpt])

    payload = [
        _fns_entry(fn="9999000000000001", fd=111, fp="1111111111"),
    ]
    upload = UploadFile(
        filename="receipts.json",
        file=io.BytesIO(json.dumps(payload).encode("utf-8")),
    )
    with pytest.raises(HTTPException) as exc_info:
        await import_receipt_json(p_target.id, upload, db=db, _=SimpleNamespace(id=1))

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["code"] == "RECEIPT_DUPLICATE"
    assert "РЕЕ-2026-00401" in exc_info.value.detail["message"]
    assert [r for r in db.receipts if r.purchase_id == p_target.id] == []
