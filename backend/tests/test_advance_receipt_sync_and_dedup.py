# -*- coding: utf-8 -*-
"""Unit-тесты комплексного исправления авансовых отчётов (CL-49):

1. `collect_purchase_receipts_and_pngs` / `collect_receipt_png_paths_sync`
   игнорирует осиротевшие `check_*.png` из `purchase_files` и не дублирует чеки,
   а `cleanup_orphaned_check_files` чистит осиротевшие `check_*.png`.
2. Сумма в служебке `service_note_advance` (включая `acceptance_doc_amount`,
   `acceptance_doc_amount_words`, `contract_price`, `contract_price_num`,
   `contract_price_words`, `nmck`, `nmck_words`, `receipts_total`,
   `receipts_total_words`, `total_sum`, `contract_items_total`) считается
   строго по фактическим оставшимся `PurchaseItem`.
3. `delete_receipt_cascade` удаляет чек + все его `PurchaseItem` + `PurchaseFile`
   (включая файл на диске) + запись из `acceptance_docs` + пересчитывает
   `nmck`/`contract_price`/`planned_total_price`.
4. `prune_orphaned_receipts_after_items_change` удаляет чек, когда удалены все
   его позиции, но не трогает чек с оставшимися позициями и чек без позиций,
   которого не касались.
"""
from __future__ import annotations

import asyncio
import os
import re
import sqlite3
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import docx
from docxtpl import DocxTemplate
from PIL import Image
from sqlalchemy.dialects import sqlite as sqlite_dialect

from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt
from app.services.documents.contexts import _build_acceptance_doc_context
from app.services.documents.contexts_build import build_base_context_part1, build_base_context_part2
from app.services.documents.receipt_attachments import (
    collect_purchase_receipts_and_pngs,
    collect_receipt_png_paths_sync,
)
from app.services.documents.stages_amounts import compute_amounts_and_vat
from app.services.documents.stages_receipts import build_contract_items_and_receipts_context
from app.services.receipt_sync import (
    cleanup_orphaned_check_files,
    delete_receipt_cascade,
    is_purchase_item_zeroed,
    prune_orphaned_receipts_after_items_change,
    zeroed_receipt_ids_from_items,
)


def _make_sqlite_sync_session(purchase: Purchase, receipts: list, files: list, items: list, contract_items: list = ()):
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY);
        CREATE TABLE purchases (id INTEGER PRIMARY KEY);
        CREATE TABLE purchase_receipts (
            id INTEGER PRIMARY KEY,
            purchase_id INTEGER NOT NULL,
            fiscal_document_number INTEGER
        );
        CREATE TABLE purchase_items (
            id INTEGER PRIMARY KEY,
            purchase_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            quantity NUMERIC,
            unit_price NUMERIC,
            total_price NUMERIC,
            receipt_id INTEGER REFERENCES purchase_receipts(id) ON DELETE SET NULL,
            feo_planned_item_id INTEGER
        );
        CREATE TABLE contract_items (
            id INTEGER PRIMARY KEY,
            purchase_id INTEGER NOT NULL,
            source_item_id INTEGER REFERENCES purchase_items(id) ON DELETE SET NULL,
            total NUMERIC
        );
        CREATE TABLE purchase_files (
            id INTEGER PRIMARY KEY,
            purchase_id INTEGER NOT NULL,
            filename TEXT,
            filepath TEXT,
            file_type TEXT,
            content_hash TEXT,
            uploaded_by_id INTEGER
        );
        """
    )
    conn.execute("INSERT INTO purchases (id) VALUES (?)", (purchase.id,))
    conn.executemany(
        "INSERT INTO purchase_receipts (id, purchase_id, fiscal_document_number) VALUES (?, ?, ?)",
        [(r.id, r.purchase_id, getattr(r, "fiscal_document_number", None)) for r in receipts],
    )
    conn.executemany(
        "INSERT INTO purchase_files (id, purchase_id, filename, filepath, file_type, content_hash) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                pf.id, pf.purchase_id, pf.filename, pf.filepath,
                getattr(pf, "file_type", "acceptance_doc"), getattr(pf, "content_hash", None),
            )
            for pf in files
        ],
    )
    conn.executemany(
        "INSERT INTO purchase_items (id, purchase_id, item_name, quantity, unit_price, total_price, receipt_id, feo_planned_item_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                it["id"], purchase.id, it["item_name"],
                it.get("quantity"), it.get("unit_price"),
                it["total_price"], it["receipt_id"], None,
            )
            for it in items
        ],
    )
    conn.executemany(
        "INSERT INTO contract_items (id, purchase_id, source_item_id, total) VALUES (?, ?, ?, ?)",
        [(ci["id"], purchase.id, ci["source_item_id"], ci["total"]) for ci in contract_items],
    )

    receipts_by_id = {r.id: r for r in receipts}
    files_by_id = {pf.id: pf for pf in files}

    class _Result:
        def __init__(self, rows, rowcount=0):
            self._rows = rows
            self.rowcount = rowcount

        def all(self):
            return list(self._rows)

        def one(self):
            return self._rows[0]

        def scalar(self):
            return self._rows[0][0] if self._rows else 0

        def scalar_one_or_none(self):
            return self._rows[0][0] if self._rows else None

        def scalars(self):
            m = MagicMock()
            m.all.return_value = [r[0] if isinstance(r, tuple) else r for r in self._rows]
            return m

    async def _get(model, pk):
        if model is Purchase and pk == purchase.id:
            return purchase
        if model is PurchaseReceipt:
            return receipts_by_id.get(pk)
        return None

    async def _execute(stmt):
        sql = str(stmt.compile(dialect=sqlite_dialect.dialect(), compile_kwargs={"literal_binds": True}))
        sql_up = sql.strip().upper()
        if sql_up.startswith("DELETE"):
            return _Result([], rowcount=conn.execute(sql).rowcount)
        if "FROM PURCHASE_FILES" in sql_up and "COUNT(" not in sql_up:
            id_sql = re.sub(
                r"^SELECT\s+.*?\s+FROM\s+purchase_files",
                "SELECT purchase_files.id FROM purchase_files",
                sql,
                flags=re.I | re.S,
            )
            rows = conn.execute(id_sql).fetchall()
            return _Result([(files_by_id[r[0]],) for r in rows if r[0] in files_by_id])
        if "FROM PURCHASE_RECEIPTS" in sql_up:
            id_sql = re.sub(
                r"^SELECT\s+.*?\s+FROM\s+purchase_receipts",
                "SELECT purchase_receipts.id FROM purchase_receipts",
                sql,
                flags=re.I | re.S,
            )
            rows = conn.execute(id_sql).fetchall()
            return _Result([(receipts_by_id[r[0]],) for r in rows if r[0] in receipts_by_id])
        return _Result(conn.execute(sql).fetchall())

    async def _delete(obj):
        if obj in receipts_by_id.values():
            conn.execute("DELETE FROM purchase_receipts WHERE id = ?", (obj.id,))
            receipts_by_id.pop(obj.id, None)
        elif obj in files_by_id.values():
            conn.execute("DELETE FROM purchase_files WHERE id = ?", (obj.id,))
            files_by_id.pop(obj.id, None)

    db = AsyncMock()
    db.get.side_effect = _get
    db.execute.side_effect = _execute
    db.delete.side_effect = _delete
    return db, conn, receipts_by_id, files_by_id


# ---------------------------------------------------------------------------
# 1) collect_purchase_receipts_and_pngs: игнор осиротевших check_*.png и дедуп
# ---------------------------------------------------------------------------

def test_collect_receipts_ignores_orphaned_check_pngs_and_dedups(tmp_path):
    orphan_acc = tmp_path / "check_261.png"
    orphan_rcpt = tmp_path / "check_262.png"
    linked_png = tmp_path / "check_1001.png"
    photo_jpg = tmp_path / "photo_scan.jpg"
    for p in (orphan_acc, orphan_rcpt, linked_png):
        Image.new("RGB", (60, 80), "white").save(p)
    Image.new("RGB", (90, 90), "navy").save(photo_jpg, format="JPEG")

    purchase = SimpleNamespace(
        id=3193,
        purchase_method="advance",
        acceptance_docs=[{"type": "Чек", "number": "1001", "receipt_id": 10, "file_id": 201}],
    )
    r1 = SimpleNamespace(
        id=10,
        fiscal_drive_number="777",
        fiscal_document_number=1001,
        fiscal_sign="999",
        raw_json={"ticket": {"document": None}},
        seller_name="ООО «Магазин»",
        seller_inn="7701234567",
    )
    # Дубль того же чека (тот же id или та же фискальная тройка)
    r1_dup = SimpleNamespace(
        id=11,
        fiscal_drive_number="777",
        fiscal_document_number=1001,
        fiscal_sign="999",
        raw_json={"ticket": {"document": None}},
        seller_name="ООО «Магазин»",
        seller_inn="7701234567",
    )

    files = [
        SimpleNamespace(id=201, filepath=str(linked_png), filename="check_1001.png", file_type="acceptance_doc", mime_type="image/png", content_hash="h1"),
        SimpleNamespace(id=261, filepath=str(orphan_acc), filename="check_261.png", file_type="acceptance_doc", mime_type="image/png", content_hash="h2"),
        SimpleNamespace(id=262, filepath=str(orphan_rcpt), filename="check_262.png", file_type="receipt", mime_type="image/png", content_hash="h3"),
        SimpleNamespace(id=263, filepath=str(tmp_path / "missing.jpg"), filename="missing.jpg", file_type="receipt", mime_type="image/jpeg", content_hash="h4"),
        SimpleNamespace(id=264, filepath=str(photo_jpg), filename="photo_scan.jpg", file_type="receipt", mime_type="image/jpeg", content_hash="h5"),
        SimpleNamespace(id=265, filepath=str(photo_jpg), filename="photo_scan_copy.jpg", file_type="receipt", mime_type="image/jpeg", content_hash="h5"),
    ]

    pngs = collect_receipt_png_paths_sync(purchase, [r1, r1_dup], files)
    try:
        # Должно быть ровно 2 изображения: 1 от r1 (дубль r1_dup отброшен) + 1 от photo_scan.jpg.
        # Осиротевшие check_261.png / check_262.png, дубль check_1001.png и missing.jpg игнорируются.
        assert len(pngs) == 2
    finally:
        for fp in pngs:
            if os.path.exists(fp):
                os.unlink(fp)

    class _FakeDB:
        async def execute(self, q):
            sql = str(q)
            rows = [r1, r1_dup] if "purchase_receipts" in sql else ([f for f in files if f.file_type in ("receipt", "receipt_scan")] if "purchase_files" in sql else [])
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    async_receipts, async_pngs = asyncio.run(collect_purchase_receipts_and_pngs(purchase, _FakeDB()))
    try:
        assert len(async_receipts) == 2
        assert len(async_pngs) == 2
    finally:
        for fp in async_pngs:
            if os.path.exists(fp):
                os.unlink(fp)


def test_cleanup_orphaned_check_files_removes_stale_pngs(tmp_path):
    live_path = tmp_path / "check_1001.png"
    orphan_path = tmp_path / "check_999.png"
    live_path.write_bytes(b"live")
    orphan_path.write_bytes(b"orphan")

    p = Purchase(
        id=3193,
        purchase_method="advance",
        acceptance_docs=[{"type": "Чек", "number": "1001", "receipt_id": 10, "file_id": 201}],
    )
    r1 = PurchaseReceipt(id=10, purchase_id=3193, fiscal_document_number=1001)
    pf_live = PurchaseFile(id=201, purchase_id=3193, filename="check_1001.png", filepath=str(live_path), file_type="acceptance_doc")
    pf_orphan = PurchaseFile(id=261, purchase_id=3193, filename="check_999.png", filepath=str(orphan_path), file_type="acceptance_doc")

    db, conn, _, _ = _make_sqlite_sync_session(p, [r1], [pf_live, pf_orphan], [])
    deleted = asyncio.run(cleanup_orphaned_check_files(db, p, receipts=[r1]))
    assert deleted == [261]
    assert live_path.exists()
    assert not orphan_path.exists()
    assert conn.execute("SELECT id FROM purchase_files").fetchall() == [(201,)]
    conn.close()


# ---------------------------------------------------------------------------
# 2) Сумма в service_note_advance = СТРОГО сумма оставшихся PurchaseItem
# ---------------------------------------------------------------------------

def test_service_note_advance_all_totals_strictly_follow_remaining_purchase_items():
    """Даже при устаревших receipt.total_sum / acceptance_docs / contract_price / planned_total_price / ContractItem
    все итоговые переменные и пропись в service_note_advance берутся из оставшихся PurchaseItem."""
    remaining_items = [
        SimpleNamespace(id=1, item_name="Товар А", quantity=Decimal("2"), unit="Штука", unit_price=Decimal("500.00"), total_price=Decimal("1000.00"), receipt_id=10, vat_rate=None, vat_on_top=None, product=None, contractor=None, contractor_name="ООО «А»", contractor_inn="7701000001"),
        SimpleNamespace(id=2, item_name="Товар Б", quantity=Decimal("1"), unit="Штука", unit_price=Decimal("500.50"), total_price=Decimal("500.50"), receipt_id=10, vat_rate=None, vat_on_top=None, product=None, contractor=None, contractor_name="ООО «А»", contractor_inn="7701000001"),
    ]
    stale_contract_items = [
        SimpleNamespace(id=11, name="Товар А", quantity=Decimal("2"), unit="Штука", unit_price=Decimal("500.00"), total=Decimal("1000.00"), vat_on_top=None, product=None),
        SimpleNamespace(id=12, name="Удалённый товар", quantity=Decimal("1"), unit="Штука", unit_price=Decimal("8500.00"), total=Decimal("8500.00"), vat_on_top=None, product=None),
    ]
    p = SimpleNamespace(
        id=3193,
        purchase_number=3193,
        registry_number="РЕЕ-2026-03193",
        purchase_method="advance",
        status="delivered",
        purchase_basis="service_note",
        purchase_contract_type="single",
        parent_purchase_id=None,
        subject="Хозтовары",
        contract_price=Decimal("9500.50"),
        planned_total_price=Decimal("9500.50"),
        total_nmck=Decimal("9500.50"),
        nmck=Decimal("9500.50"),
        acceptance_doc_amount=Decimal("9500.50"),
        acceptance_docs=[{"type": "Чек", "name": "Чек", "number": "1001", "date": "2026-12-10", "amount": 9500.50, "receipt_id": 10}],
        items=remaining_items,
        contract_items=stale_contract_items,
        contractor=None,
        feo_category=None,
        vat_applicable=False,
        vat_rate=None,
        vat_mode="uniform",
        contract_date=None,
        execution_term=None,
        execution_term_changed=None,
        delivery_date=None,
        country_origin=None,
        payment_doc_number=None,
        payment_doc_date=None,
        payment_amount=None,
        payment_federal=None,
        price_increase=None,
        service_period_type=None,
        service_start_date=None,
        service_end_date=None,
        service_term_mode=None,
        service_term_days=None,
        service_term_type=None,
        service_deadline_date=None,
        contract_end_date=None,
        submission_deadline=None,
        delivery_location=None,
        third_party_involved=False,
        contract_number=None,
    )

    amounts = compute_amounts_and_vat(p, "service_note_advance")
    assert amounts["items_sum_val"] == 1500.50
    assert amounts["doc_amount_val"] == 1500.50
    assert amounts["plan_amount_val"] == 1500.50
    assert amounts["contract_amount_val"] == 1500.50

    ctx = build_base_context_part1(
        p, None, None, None, "service_note_advance",
        "ФЭО", "L1", "L2", "L3", "Иванов И.И.", "Иванов Иван Иванович",
        [], "", amounts,
    )
    assert ctx["acceptance_doc_amount"] == "1 500,50"
    assert "одна тысяча пятьсот рублей 50 копеек" in ctx["acceptance_doc_amount_words"]
    assert ctx["contract_price"] == "1 500,50"
    assert ctx["nmck"] == "1 500,50"
    assert ctx["total_nmck"] == "1 500,50"
    assert "одна тысяча пятьсот рублей 50 копеек" in ctx["nmck_words"]

    class _FakeStageDB:
        async def execute(self, q):
            sql = str(q)
            if "contract_items" in sql:
                rows = stale_contract_items
            elif "purchase_receipts" in sql:
                rows = [SimpleNamespace(id=10, total_sum=Decimal("9500.50"), seller_name="ООО «А»", seller_inn="7701000001", raw_json={"ticket": {"document": None}})]
            else:
                rows = []
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    async def _run():
        await build_base_context_part2(ctx, p, None, _FakeStageDB(), [], None, None, "", "", "", None, "товары", amounts)
        d = docx.Document()
        buf = BytesIO()
        d.save(buf)
        buf.seek(0)
        tpl = DocxTemplate(buf)
        out = await build_contract_items_and_receipts_context(ctx, p, _FakeStageDB(), tpl, 3193, "service_note_advance")
        for fp in out:
            if os.path.exists(fp):
                os.unlink(fp)

    asyncio.run(_run())
    assert ctx["contract_price_num"] == "1 500,50"
    assert "одна тысяча пятьсот рублей 50 копеек" in ctx["contract_price_words"]
    assert ctx["doc_amount_num"] == "1 500,50"
    assert "одна тысяча пятьсот рублей 50 копеек" in ctx["doc_amount_words"]
    assert ctx["receipts_total"] == "1 500,50"
    assert "одна тысяча пятьсот рублей 50 копеек" in ctx["receipts_total_words"]
    assert ctx["total_sum"] == "1 500,50"
    assert ctx["contract_items_total"] == "1 500,50"

    # Проверка _build_acceptance_doc_context даже при пустых acceptance_docs
    p_no_docs = SimpleNamespace(**{**p.__dict__, "acceptance_docs": []})
    acc_ctx = _build_acceptance_doc_context(p_no_docs, "service_note_advance", None)
    assert acc_ctx["acceptance_doc_amount"] == "1 500,50"
    assert "одна тысяча пятьсот рублей 50 копеек" in acc_ctx["acceptance_doc_amount_words"]


# ---------------------------------------------------------------------------
# 3) delete_receipt_cascade: чек + позиции + файл + acceptance_docs + пересчёт
# ---------------------------------------------------------------------------

def test_delete_receipt_cascade_removes_items_files_docs_and_recalculates(tmp_path):
    f1 = tmp_path / "check_101.png"
    f2 = tmp_path / "check_102.png"
    f1.write_bytes(b"png1")
    f2.write_bytes(b"png2")

    p = Purchase(
        id=5010,
        status="delivered",
        purchase_method="advance",
        planned_total_price=Decimal("3000.00"),
        total_nmck=Decimal("3000.00"),
        nmck=Decimal("3000.00"),
        contract_price=Decimal("3000.00"),
        acceptance_doc_amount=Decimal("3000.00"),
        acceptance_docs=[
            {"type": "Чек", "number": "101", "amount": 2000.0, "receipt_id": 1, "file_id": 11},
            {"type": "Чек", "number": "102", "amount": 1000.0, "receipt_id": 2, "file_id": 12},
        ],
    )
    r1 = PurchaseReceipt(id=1, purchase_id=5010, fiscal_document_number=101, total_sum=Decimal("2000.00"))
    r2 = PurchaseReceipt(id=2, purchase_id=5010, fiscal_document_number=102, total_sum=Decimal("1000.00"))
    pf1 = PurchaseFile(id=11, purchase_id=5010, filename="check_101.png", filepath=str(f1), file_type="acceptance_doc")
    pf2 = PurchaseFile(id=12, purchase_id=5010, filename="check_102.png", filepath=str(f2), file_type="acceptance_doc")
    items = [
        {"id": 101, "item_name": "Поз 1А", "total_price": 1200.0, "receipt_id": 1},
        {"id": 102, "item_name": "Поз 1Б", "total_price": 800.0, "receipt_id": 1},
        {"id": 103, "item_name": "Поз 2", "total_price": 1000.0, "receipt_id": 2},
    ]
    cis = [
        {"id": 201, "source_item_id": 101, "total": 1200.0},
        {"id": 202, "source_item_id": 102, "total": 800.0},
        {"id": 203, "source_item_id": 103, "total": 1000.0},
    ]
    db, conn, receipts_by_id, _ = _make_sqlite_sync_session(p, [r1, r2], [pf1, pf2], items, cis)

    asyncio.run(delete_receipt_cascade(db, p, r1))

    assert 1 not in receipts_by_id and 2 in receipts_by_id
    assert conn.execute("SELECT id, receipt_id FROM purchase_items").fetchall() == [(103, 2)]
    assert conn.execute("SELECT id, source_item_id FROM contract_items").fetchall() == [(203, 103)]
    assert conn.execute("SELECT id FROM purchase_files").fetchall() == [(12,)]
    assert not f1.exists() and f2.exists()
    assert [d["receipt_id"] for d in p.acceptance_docs] == [2]
    assert p.planned_total_price == Decimal("1000.00")
    assert p.total_nmck == Decimal("1000.00")
    assert p.nmck == Decimal("1000.00")
    assert p.contract_price == Decimal("1000.00")
    assert p.acceptance_doc_amount == Decimal("1000.00")
    conn.close()


# ---------------------------------------------------------------------------
# 4) prune_orphaned_receipts_after_items_change: обратная синхронизация
# ---------------------------------------------------------------------------

def test_prune_orphaned_receipts_deletes_only_emptied_previously_linked_receipts(tmp_path):
    f1 = tmp_path / "check_101.png"
    f2 = tmp_path / "check_102.png"
    f3 = tmp_path / "check_103.png"
    for fp in (f1, f2, f3):
        fp.write_bytes(b"png")

    p = Purchase(
        id=5020,
        status="delivered",
        purchase_method="advance",
        planned_total_price=Decimal("3000.00"),
        total_nmck=Decimal("3000.00"),
        nmck=Decimal("3000.00"),
        contract_price=Decimal("3000.00"),
        acceptance_docs=[
            {"type": "Чек", "number": "101", "amount": 1500.0, "receipt_id": 1, "file_id": 11},
            {"type": "Чек", "number": "102", "amount": 1000.0, "receipt_id": 2, "file_id": 12},
            {"type": "Чек", "number": "103", "amount": 500.0, "receipt_id": 3, "file_id": 13},
        ],
    )
    r1 = PurchaseReceipt(id=1, purchase_id=5020, fiscal_document_number=101, total_sum=Decimal("1500.00"))
    r2 = PurchaseReceipt(id=2, purchase_id=5020, fiscal_document_number=102, total_sum=Decimal("1000.00"))
    r3 = PurchaseReceipt(id=3, purchase_id=5020, fiscal_document_number=103, total_sum=Decimal("500.00"))
    pf1 = PurchaseFile(id=11, purchase_id=5020, filename="check_101.png", filepath=str(f1), file_type="acceptance_doc")
    pf2 = PurchaseFile(id=12, purchase_id=5020, filename="check_102.png", filepath=str(f2), file_type="acceptance_doc")
    pf3 = PurchaseFile(id=13, purchase_id=5020, filename="check_103.png", filepath=str(f3), file_type="acceptance_doc")

    # После удаления позиций:
    # - у чека 1 осталось 0 позиций (все удалены);
    # - у чека 2 осталась 1 позиция (1000 ₽);
    # - у чека 3 изначально не было позиций (он НЕ в previously_linked_receipt_ids).
    items_after_change = [
        {"id": 103, "item_name": "Поз 2", "total_price": 1000.0, "receipt_id": 2},
    ]
    cis_after_change = [
        {"id": 203, "source_item_id": 103, "total": 1000.0},
    ]
    db, conn, receipts_by_id, _ = _make_sqlite_sync_session(
        p, [r1, r2, r3], [pf1, pf2, pf3], items_after_change, cis_after_change
    )

    deleted_ids = asyncio.run(prune_orphaned_receipts_after_items_change(db, p, {1, 2}))

    assert deleted_ids == [1]
    assert 1 not in receipts_by_id
    assert 2 in receipts_by_id  # осталась позиция → жив
    assert 3 in receipts_by_id  # изначально без позиций → не тронут
    assert not f1.exists() and f2.exists() and f3.exists()
    assert [d["receipt_id"] for d in p.acceptance_docs] == [2, 3]
    assert p.planned_total_price == Decimal("1000.00")
    assert p.contract_price == Decimal("1000.00")
    conn.close()


# ---------------------------------------------------------------------------
# 5) Обнуление всех позиций чека в авансовом отчёте → удаление чека и позиций
# ---------------------------------------------------------------------------

def test_is_purchase_item_zeroed_and_zeroed_receipt_ids_from_items():
    from app.schemas.purchases import PurchaseItemCreate

    assert is_purchase_item_zeroed(PurchaseItemCreate(item_name="A", quantity=Decimal("0"), unit_price=Decimal("100"), total_price=Decimal("0"), receipt_id=1))
    assert is_purchase_item_zeroed(PurchaseItemCreate(item_name="B", quantity=Decimal("2"), unit_price=Decimal("0"), total_price=Decimal("0"), receipt_id=1))
    assert is_purchase_item_zeroed(PurchaseItemCreate(item_name="C", quantity=Decimal("2"), unit_price=Decimal("50"), total_price=Decimal("0"), receipt_id=1))
    assert is_purchase_item_zeroed({"quantity": None, "unit_price": None, "total_price": None})
    assert not is_purchase_item_zeroed(PurchaseItemCreate(item_name="D", quantity=Decimal("1"), unit_price=Decimal("100"), total_price=Decimal("100"), receipt_id=2))
    assert not is_purchase_item_zeroed({"quantity": None, "unit_price": None, "total_price": Decimal("250.00")})

    batch = [
        PurchaseItemCreate(item_name="R1-A", quantity=Decimal("0"), unit_price=Decimal("100"), total_price=Decimal("0"), receipt_id=1),
        PurchaseItemCreate(item_name="R1-B", quantity=Decimal("2"), unit_price=Decimal("0"), total_price=Decimal("0"), receipt_id=1),
        PurchaseItemCreate(item_name="R2-A", quantity=Decimal("0"), unit_price=Decimal("100"), total_price=Decimal("0"), receipt_id=2),
        PurchaseItemCreate(item_name="R2-B", quantity=Decimal("1"), unit_price=Decimal("500"), total_price=Decimal("500"), receipt_id=2),
        PurchaseItemCreate(item_name="Manual", quantity=Decimal("0"), unit_price=Decimal("0"), total_price=Decimal("0"), receipt_id=None),
    ]
    assert zeroed_receipt_ids_from_items(batch) == {1}


def test_prune_orphaned_receipts_deletes_zeroed_receipt_and_its_items_in_advance(tmp_path):
    f1 = tmp_path / "check_201.png"
    f2 = tmp_path / "check_202.png"
    f3 = tmp_path / "check_203.png"
    for fp in (f1, f2, f3):
        fp.write_bytes(b"png")

    p = Purchase(
        id=5030,
        status="wishes",
        purchase_method="advance",
        planned_total_price=Decimal("1300.00"),
        total_nmck=Decimal("1300.00"),
        nmck=Decimal("1300.00"),
        contract_price=Decimal("1300.00"),
        acceptance_docs=[
            {"type": "Чек", "number": "201", "amount": 500.0, "receipt_id": 1, "file_id": 11},
            {"type": "Чек", "number": "202", "amount": 500.0, "receipt_id": 2, "file_id": 12},
            {"type": "Чек", "number": "203", "amount": 300.0, "receipt_id": 3, "file_id": 13},
        ],
    )
    r1 = PurchaseReceipt(id=1, purchase_id=5030, fiscal_document_number=201, total_sum=Decimal("500.00"))
    r2 = PurchaseReceipt(id=2, purchase_id=5030, fiscal_document_number=202, total_sum=Decimal("500.00"))
    r3 = PurchaseReceipt(id=3, purchase_id=5030, fiscal_document_number=203, total_sum=Decimal("300.00"))
    pf1 = PurchaseFile(id=11, purchase_id=5030, filename="check_201.png", filepath=str(f1), file_type="acceptance_doc")
    pf2 = PurchaseFile(id=12, purchase_id=5030, filename="check_202.png", filepath=str(f2), file_type="acceptance_doc")
    pf3 = PurchaseFile(id=13, purchase_id=5030, filename="check_203.png", filepath=str(f3), file_type="acceptance_doc")

    # Чек 1: обе позиции приравнены к нулю (кол-во=0 и цена=0) → удалить и чек 1, и обе его позиции.
    # Чек 2: одна позиция обнулена, вторая ненулевая (500 ₽) → чек 2 остаётся!
    # Чек 3: ненулевая позиция (300 ₽) → чек 3 остаётся.
    items = [
        {"id": 101, "item_name": "Поз 1А", "quantity": 0, "unit_price": 300.0, "total_price": 0.0, "receipt_id": 1},
        {"id": 102, "item_name": "Поз 1Б", "quantity": 2, "unit_price": 0.0, "total_price": 0.0, "receipt_id": 1},
        {"id": 103, "item_name": "Поз 2А", "quantity": 0, "unit_price": 100.0, "total_price": 0.0, "receipt_id": 2},
        {"id": 104, "item_name": "Поз 2Б", "quantity": 1, "unit_price": 500.0, "total_price": 500.0, "receipt_id": 2},
        {"id": 105, "item_name": "Поз 3", "quantity": 1, "unit_price": 300.0, "total_price": 300.0, "receipt_id": 3},
    ]
    cis = [
        {"id": 201, "source_item_id": 101, "total": 0.0},
        {"id": 202, "source_item_id": 102, "total": 0.0},
        {"id": 203, "source_item_id": 103, "total": 0.0},
        {"id": 204, "source_item_id": 104, "total": 500.0},
        {"id": 205, "source_item_id": 105, "total": 300.0},
    ]
    db, conn, receipts_by_id, _ = _make_sqlite_sync_session(p, [r1, r2, r3], [pf1, pf2, pf3], items, cis)

    deleted_ids = asyncio.run(prune_orphaned_receipts_after_items_change(db, p, {1, 2, 3}))

    assert deleted_ids == [1]
    assert 1 not in receipts_by_id
    assert 2 in receipts_by_id
    assert 3 in receipts_by_id
    assert conn.execute("SELECT id, receipt_id FROM purchase_items ORDER BY id").fetchall() == [
        (103, 2), (104, 2), (105, 3),
    ]
    assert conn.execute("SELECT id, source_item_id FROM contract_items ORDER BY id").fetchall() == [
        (203, 103), (204, 104), (205, 105),
    ]
    assert not f1.exists() and f2.exists() and f3.exists()
    assert [d["receipt_id"] for d in p.acceptance_docs] == [2, 3]
    assert p.planned_total_price == Decimal("800.00")
    assert p.total_nmck == Decimal("800.00")
    assert p.contract_price == Decimal("800.00")
    conn.close()


def test_prune_orphaned_receipts_deletes_last_zeroed_receipt_and_resets_advance_money(tmp_path):
    f1 = tmp_path / "check_301.png"
    f1.write_bytes(b"png")

    p = Purchase(
        id=5031,
        status="wishes",
        purchase_method="advance",
        planned_total_price=Decimal("400.00"),
        total_nmck=Decimal("400.00"),
        nmck=Decimal("400.00"),
        contract_price=Decimal("400.00"),
        planned_quantity=2,
        acceptance_docs=[
            {"type": "Чек", "number": "301", "amount": 400.0, "receipt_id": 1, "file_id": 11},
        ],
    )
    r1 = PurchaseReceipt(id=1, purchase_id=5031, fiscal_document_number=301, total_sum=Decimal("400.00"))
    pf1 = PurchaseFile(id=11, purchase_id=5031, filename="check_301.png", filepath=str(f1), file_type="acceptance_doc")
    items = [
        {"id": 101, "item_name": "Поз 1", "quantity": 0, "unit_price": 200.0, "total_price": 0.0, "receipt_id": 1},
    ]
    cis = [
        {"id": 201, "source_item_id": 101, "total": 0.0},
    ]
    db, conn, receipts_by_id, _ = _make_sqlite_sync_session(p, [r1], [pf1], items, cis)

    deleted_ids = asyncio.run(prune_orphaned_receipts_after_items_change(db, p, {1}))

    assert deleted_ids == [1]
    assert receipts_by_id == {}
    assert conn.execute("SELECT id FROM purchase_items").fetchall() == []
    assert conn.execute("SELECT id FROM contract_items").fetchall() == []
    assert not f1.exists()
    assert p.acceptance_docs == []
    assert p.planned_total_price == Decimal("0")
    assert p.total_nmck == Decimal("0")
    assert p.contract_price is None
    assert p.planned_quantity == 0
    conn.close()


def test_prune_orphaned_receipts_keeps_zeroed_items_for_non_advance(tmp_path):
    f1 = tmp_path / "check_401.png"
    f1.write_bytes(b"png")

    p = Purchase(
        id=5032,
        status="wishes",
        purchase_method="single",
        planned_total_price=Decimal("0"),
        total_nmck=Decimal("0"),
        nmck=Decimal("0"),
    )
    r1 = PurchaseReceipt(id=1, purchase_id=5032, fiscal_document_number=401, total_sum=Decimal("100.00"))
    pf1 = PurchaseFile(id=11, purchase_id=5032, filename="check_401.png", filepath=str(f1), file_type="acceptance_doc")
    items = [
        {"id": 101, "item_name": "Поз 1", "quantity": 0, "unit_price": 100.0, "total_price": 0.0, "receipt_id": 1},
    ]
    db, conn, receipts_by_id, _ = _make_sqlite_sync_session(p, [r1], [pf1], items)

    deleted_ids = asyncio.run(prune_orphaned_receipts_after_items_change(db, p, {1}))

    assert deleted_ids == []
    assert 1 in receipts_by_id
    assert conn.execute("SELECT id FROM purchase_items").fetchall() == [(101,)]
    assert f1.exists()
    conn.close()
