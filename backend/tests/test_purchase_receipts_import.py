# -*- coding: utf-8 -*-
"""Тесты импорта JSON-чеков: парсинг форматов ФНС, изоляция ошибок, дедуп и контрагенты."""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.models.contractor import Contractor
from app.models.purchase import Purchase
from app.models.purchase_receipt import PurchaseReceipt
from app.routers import purchase_receipts_import as pri
from app.services import receipts_contractor as rc_mod
from app.services import receipts_creation as rcreate
from app.services.receipts_parsing import _parse_dt, _parse_fns_json_receipt


class _DummyNested:
    def __init__(self, db):
        self.db = db

    async def __aenter__(self):
        self.db.nested_calls += 1
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _DummyUploadFile:
    def __init__(self, filename: str, content: bytes):
        self.filename = filename
        self._content = content

    async def read(self) -> bytes:
        return self._content


class _InMemoryImportDB:
    """Лёгкая модель AsyncSession: отслеживает PendingRollbackError и изоляцию чеков."""

    def __init__(self, purchase: Purchase):
        self.purchase = purchase
        self.receipts: list[PurchaseReceipt] = []
        self.contractors: list[Contractor] = []
        self.pending: list[object] = []
        self.needs_rollback = False
        self.rollback_count = 0
        self.commit_count = 0
        self.nested_calls = 0
        self._next_id = 1
        self.fail_on_fd: int | None = None
        self.raise_contractor_integrity_once = False

    def begin_nested(self):
        return _DummyNested(self)

    def add(self, obj):
        if self.needs_rollback:
            raise RuntimeError("PendingRollbackError: session requires rollback()")
        self.pending.append(obj)

    async def get(self, model, pk):
        if self.needs_rollback:
            raise RuntimeError("PendingRollbackError: session requires rollback()")
        if model is Purchase and pk == self.purchase.id:
            return self.purchase
        return None

    async def flush(self):
        if self.needs_rollback:
            raise RuntimeError("PendingRollbackError: session requires rollback()")
        for obj in list(self.pending):
            if isinstance(obj, PurchaseReceipt):
                if self.fail_on_fd is not None and obj.fiscal_document_number == self.fail_on_fd:
                    self.needs_rollback = True
                    raise ValueError(f"Simulated DB error on fd={obj.fiscal_document_number}")
                if getattr(obj, "id", None) is None:
                    obj.id = self._next_id
                    self._next_id += 1
                if obj not in self.receipts:
                    self.receipts.append(obj)
            elif isinstance(obj, Contractor):
                if self.raise_contractor_integrity_once:
                    self.raise_contractor_integrity_once = False
                    # Эмулируем гонку: контрагент появился в БД, но flush словил UniqueViolation
                    existing = Contractor(id=999, inn=obj.inn, name="Существующий из гонки")
                    self.contractors.append(existing)
                    self.pending.remove(obj)
                    raise IntegrityError("INSERT contractors", {}, Exception("ix_contractors_inn_unique"))
                if getattr(obj, "id", None) is None:
                    obj.id = self._next_id
                    self._next_id += 1
                if obj not in self.contractors:
                    self.contractors.append(obj)
        self.pending.clear()

    async def commit(self):
        await self.flush()
        self.commit_count += 1

    async def rollback(self):
        self.pending.clear()
        self.needs_rollback = False
        self.rollback_count += 1

    async def refresh(self, obj):
        if getattr(obj, "created_at", None) is None:
            obj.created_at = datetime(2026, 12, 15, 12, 0, 0)

    async def execute(self, stmt):
        if self.needs_rollback:
            raise RuntimeError("PendingRollbackError: session requires rollback()")
        sql = str(stmt)
        params = stmt.compile().params

        class _Res:
            def __init__(self, rows):
                self._rows = rows

            def scalar_one_or_none(self):
                return self._rows[0] if self._rows else None

            def scalars(self):
                return self

            def all(self):
                return list(self._rows)

        if "FROM contractors" in sql:
            inn_val = next((str(v).strip() for k, v in params.items() if "trim" in k or "inn" in k), None)
            matched = [c for c in self.contractors if (c.inn or "").strip() == inn_val]
            return _Res(matched)

        if "FROM purchase_receipts" in sql:
            fn = params.get("fiscal_drive_number_1")
            fd = params.get("fiscal_document_number_1")
            fp = params.get("fiscal_sign_1")
            if fn is not None and fd is not None and fp is not None:
                matched = [
                    r for r in self.receipts
                    if r.fiscal_drive_number == fn
                    and r.fiscal_document_number == fd
                    and r.fiscal_sign == fp
                ]
                return _Res(matched)
            inn = params.get("seller_inn_1")
            dt = params.get("receipt_datetime_1")
            total = params.get("total_sum_1")
            if inn is not None and dt is not None and total is not None:
                matched = [
                    r for r in self.receipts
                    if r.seller_inn == inn
                    and r.receipt_datetime == dt
                    and r.total_sum == total
                ]
                return _Res(matched)
        return _Res([])


def test_parse_dt_supports_tz_naive_and_unix_timestamps():
    dt_z = _parse_dt("2026-12-01T10:15:30Z")
    assert dt_z == datetime(2026, 12, 1, 10, 15, 30)
    assert dt_z.tzinfo is None

    dt_tz = _parse_dt("2026-12-01T13:15:30+03:00")
    assert dt_tz == datetime(2026, 12, 1, 13, 15, 30)
    assert dt_tz.tzinfo is None

    ts = 1733050000
    dt_unix = _parse_dt(ts)
    assert dt_unix == datetime.fromtimestamp(ts)
    assert dt_unix.tzinfo is None

    dt_unix_ms = _parse_dt(ts * 1000.0)
    assert dt_unix_ms == datetime.fromtimestamp(ts)
    assert _parse_dt(True) is None
    assert _parse_dt(None) is None


def test_parse_fns_json_receipt_formats_none_safety_and_truncation():
    # None в вложенных ключах не падает
    empty_parsed = _parse_fns_json_receipt({"ticket": None, "receipt": None})
    assert empty_parsed["items"] == []

    # Форматы document.receipt и data.json + обрезка длинных строк + taxation_type
    doc_wrapped = _parse_fns_json_receipt({
        "document": {
            "receipt": {
                "fiscalDriveNumber": "9999000011112222",
                "fiscalDocumentNumber": "42",
                "fiscalSign": "1" * 50,
                "dateTime": "2026-12-05T09:00:00Z",
                "totalSum": 15000,
                "user": "О" * 600,
                "userInn": "7700112233" + "9" * 20,
                "operator": "К" * 250,
                "retailPlace": "М" * 600,
                "retailPlaceAddress": "А" * 1200,
                "appliedTaxationType": "16",
                "items": [{"name": "Бумага А4", "quantity": 2, "price": 7500, "sum": 15000, "nds": 1}],
            }
        }
    })
    assert doc_wrapped["fiscal_document_number"] == 42
    assert doc_wrapped["receipt_datetime"] == datetime(2026, 12, 5, 9, 0, 0)
    assert len(doc_wrapped["fiscal_sign"]) == 32
    assert len(doc_wrapped["seller_inn"]) == 20
    assert len(doc_wrapped["operator"]) == 200
    assert len(doc_wrapped["seller_name"]) == 500
    assert len(doc_wrapped["retail_place"]) == 500
    assert len(doc_wrapped["retail_place_address"]) == 1000
    assert doc_wrapped["taxation_type"] == 16
    assert doc_wrapped["total_sum"] == Decimal("150.00")

    data_json = _parse_fns_json_receipt({
        "data": {
            "json": {
                "fiscalDriveNumber": "8888000011112222",
                "fiscalDocumentNumber": 7,
                "fiscalSign": "777888999",
                "dateTime": 1733390000,
                "totalSum": 5000,
                "taxationType": "invalid",
                "items": [],
            }
        }
    })
    assert data_json["fiscal_document_number"] == 7
    assert data_json["taxation_type"] is None
    assert data_json["receipt_datetime"] == datetime.fromtimestamp(1733390000)


@pytest.mark.asyncio
async def test_import_15_json_receipts_bom_same_minute_and_1_broken_preserves_14(monkeypatch):
    import app.services.contractor_lookup as _cl

    async def _no_egrul(_inn, **kwargs):
        return None

    monkeypatch.setattr(_cl, "fetch_egrul_row", _no_egrul)

    purchase = Purchase(id=101, item_name="Закупка тест", purchase_method="single", status="planned")
    db = _InMemoryImportDB(purchase)
    db.fail_on_fd = 999  # 8-й чек в середине массива упадёт на flush

    def _flat_entry(idx: int, dt_val, fd: int, fp: str, total_kop: int = 10000):
        return {
            "fiscalDriveNumber": "7380440800123456",
            "fiscalDocumentNumber": fd,
            "fiscalSign": fp,
            "dateTime": dt_val,
            "totalSum": total_kop,
            "user": "ООО Поставщик",
            "userInn": "7701234567",
            "items": [{"name": f"Товар {idx}", "quantity": 1, "price": total_kop, "sum": total_kop}],
        }

    # 15 чеков в разных форматах + 2 чека в одну минуту с одинаковой суммой (разные fd/fp) + 1 битый (#8)
    entries = [
        {"ticket": {"document": {"receipt": _flat_entry(1, "2026-12-01T10:00:00Z", 101, "11101")}}},
        {"document": {"receipt": _flat_entry(2, "2026-12-01T10:05:00+03:00", 102, "11102")}},
        {"data": {"json": _flat_entry(3, 1733050000, 103, "11103")}},
        {"receipt": _flat_entry(4, "2026-12-01T10:15:00", 104, "11104")},
        _flat_entry(5, "2026-12-01T10:20:00Z", 105, "11105", 25000),
        # Два разных чека одного продавца на одинаковую сумму в одну минуту (разные fd/fp):
        _flat_entry(6, "2026-12-01T10:25:00+03:00", 106, "11106", 50000),
        _flat_entry(7, "2026-12-01T10:25:00+03:00", 107, "11107", 50000),
        # 8-й чек падает внутри БД (симуляция сбоя flush -> требует rollback):
        _flat_entry(8, "2026-12-01T10:30:00Z", 999, "11999"),
        _flat_entry(9, "2026-12-01T10:35:00Z", 109, "11109"),
        {"document": {"receipt": _flat_entry(10, 1733055000, 110, "11110")}},
        {"data": {"json": _flat_entry(11, "2026-12-01T10:45:00+03:00", 111, "11111")}},
        {"ticket": {"document": {"receipt": _flat_entry(12, "2026-12-01T10:50:00Z", 112, "11112")}}},
        _flat_entry(13, "2026-12-01T10:55:00", 113, "11113"),
        _flat_entry(14, 1733060000, 114, "11114"),
        _flat_entry(15, "2026-12-01T11:05:00Z", 115, "11115"),
    ]
    assert len(entries) == 15

    # UTF-8 BOM + обёртка {"receipts": [...]}
    bom_bytes = json.dumps({"receipts": entries}, ensure_ascii=False).encode("utf-8-sig")
    upload = _DummyUploadFile("fns_export.json", bom_bytes)

    res = await pri.import_receipt_json(
        purchase_id=purchase.id,
        file=upload,
        db=db,
        _=SimpleNamespace(id=1),
    )

    assert len(res) == 14
    saved_fds = [r.fiscal_document_number for r in res]
    assert 106 in saved_fds and 107 in saved_fds
    assert 999 not in saved_fds
    assert db.rollback_count == 1
    assert db.needs_rollback is False


@pytest.mark.asyncio
async def test_contractor_integrity_error_uses_savepoint_and_reads_existing(monkeypatch):
    import app.services.contractor_lookup as _cl

    async def _no_egrul(_inn, **kwargs):
        return None

    monkeypatch.setattr(_cl, "fetch_egrul_row", _no_egrul)

    purchase = Purchase(id=202, item_name="Закупка", purchase_method="single", status="planned")
    db = _InMemoryImportDB(purchase)
    db.raise_contractor_integrity_once = True

    cid = await rc_mod.resolve_or_create_receipt_contractor(" 7700112233 ", "ООО Тест", db)
    assert cid == 999
    assert db.nested_calls == 1


@pytest.mark.asyncio
async def test_soft_duplicate_still_blocks_manual_without_fiscal_triple():
    purchase = Purchase(id=303, item_name="Закупка", purchase_method="single", status="planned")
    db = _InMemoryImportDB(purchase)
    dt = datetime(2026, 12, 2, 12, 0, 0)
    db.receipts.append(PurchaseReceipt(
        id=55,
        purchase_id=303,
        seller_inn="7700112233",
        receipt_datetime=dt,
        total_sum=Decimal("100.00"),
    ))
    with pytest.raises(HTTPException) as exc:
        await rcreate._create_receipt_with_items(
            303,
            {
                "seller_inn": "7700112233",
                "receipt_datetime": dt,
                "total_sum": Decimal("100.00"),
                "items": [],
            },
            "manual",
            {},
            db,
        )
    assert exc.value.status_code == 409
