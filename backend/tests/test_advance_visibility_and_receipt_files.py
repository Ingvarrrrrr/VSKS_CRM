"""Целевые тесты для:
1. Видимости закупок / авансовых отчётов без субсидии (subsidy_id IS NULL)
   в apply_purchase_visibility для account_owner и org-контура;
2. Обогащения списка файлов закупки (GET /api/purchases/{pid}/files и
   _purchase_to_full) полями чека (receipt_seller_name, receipt_total_sum,
   receipt_date);
3. Удаления связанного PurchaseFile (check_*.png) при DELETE чека и единого
   пути /app/uploads по умолчанию в receipts_creation.py / receipts_recompute.py.
"""
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete as sa_delete, select
from sqlalchemy.dialects import sqlite as sqlite_dialect

from app.auth.jwt import get_current_user
from app.database import get_db
from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt
from app.models.user import User
from app.routers import purchase_files as purchase_files_router
from app.routers import purchase_receipts as purchase_receipts_router
from app.services import purchase_list_visibility as plv
from app.services.purchase_file_receipts import (
    build_receipt_file_meta_map,
    find_receipt_for_purchase_file,
)


def _make_user(*, user_id: int, role: str, org_id: int, contour_org_ids: list[int] | None = None) -> User:
    u = MagicMock(spec=User)
    u.id = user_id
    u.role = role
    u.org_id = org_id
    u.username = f"user_{user_id}"
    u.full_name = f"User {user_id}"
    u._contour_org_ids = contour_org_ids if contour_org_ids is not None else [org_id]
    u._uoa_org_ids = []
    u._active_org_ids = None
    return u


def _exec_compiled_against_sqlite(q) -> list[int]:
    """Создаёт in-memory SQLite с минимальной схемой и выполняет скомпилированный SELECT Purchase.id."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY, org_id INTEGER);
        CREATE TABLE subsidies (id INTEGER PRIMARY KEY, org_id INTEGER);
        CREATE TABLE purchases (
            id INTEGER PRIMARY KEY,
            subsidy_id INTEGER,
            assigned_user_id INTEGER,
            reimbursement_user_id INTEGER,
            status TEXT
        );

        INSERT INTO users (id, org_id) VALUES
            (1, 1),   -- account_owner org 1 (Цыганов)
            (2, 1),   -- employee org 1
            (3, 2);   -- user org 2 (чужая орг)

        INSERT INTO subsidies (id, org_id) VALUES
            (10, 1),  -- субсидия org 1
            (20, 2);  -- субсидия org 2

        INSERT INTO purchases (id, subsidy_id, assigned_user_id, reimbursement_user_id, status) VALUES
            (4964, NULL, 1,    1,    'draft'),     -- аванс Цыганова без субсидии
            (4965, NULL, NULL, 2,    'draft'),     -- аванс сотрудника org 1 без assigned_user_id
            (4966, NULL, NULL, NULL, 'draft'),     -- аванс без субсидии и без пользователей
            (5001, NULL, 3,    3,    'draft'),     -- чужая орг 2 (assigned_user_id=3)
            (5002, NULL, NULL, 3,    'draft'),     -- чужая орг 2 (reimbursement_user_id=3)
            (5003, 10,   2,    NULL, 'work_in_progress'), -- субсидия org 1
            (5004, 20,   3,    NULL, 'work_in_progress'), -- субсидия org 2
            (5005, NULL, 1,    1,    'split');     -- разделённая (должна быть скрыта всегда)
        """
    )
    compiled = q.compile(
        dialect=sqlite_dialect.dialect(),
        compile_kwargs={"literal_binds": True},
    )
    rows = conn.execute(str(compiled)).fetchall()
    conn.close()
    return sorted(r[0] for r in rows)


def _make_test_client(router, db) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: _make_user(user_id=1, role="account_owner", org_id=1)
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def _mock_db_exec(monkeypatch, *, empty_rows: bool = True):
    mock_db = AsyncMock()
    if empty_rows:
        empty_res = MagicMock()
        empty_res.scalars.return_value.all.return_value = []
        mock_db.execute.return_value = empty_res
    monkeypatch.setattr(plv, "build_visibility_clause", AsyncMock(return_value=Purchase.assigned_user_id.in_({1, 2})))
    monkeypatch.setattr(plv, "get_visible_user_ids", AsyncMock(return_value={1, 2}))
    monkeypatch.setattr("app.services.payroll_visibility.exclude_hidden_payroll_purchases", AsyncMock(side_effect=lambda q, _u, _db: q))
    return mock_db


@pytest.mark.asyncio
async def test_apply_purchase_visibility_null_subsidy_for_account_owner_advance_scope(monkeypatch):
    owner = _make_user(user_id=1, role="account_owner", org_id=1, contour_org_ids=[1])
    mock_db = _mock_db_exec(monkeypatch)
    monkeypatch.setattr(plv, "get_visible_subsidy_ids", AsyncMock(return_value={10}))

    q = await plv.apply_purchase_visibility(select(Purchase.id), owner, mock_db, scope="advance_reports", org_id=None)
    assert q is not None
    assert "LEFT OUTER JOIN subsidies" in str(q.compile(dialect=sqlite_dialect.dialect()))

    ids = _exec_compiled_against_sqlite(q)
    assert 4964 in ids and 4965 in ids and 4966 in ids and 5003 in ids
    assert 5001 not in ids and 5002 not in ids and 5004 not in ids and 5005 not in ids


@pytest.mark.asyncio
async def test_apply_purchase_visibility_null_subsidy_with_explicit_org_id(monkeypatch):
    owner = _make_user(user_id=1, role="account_owner", org_id=1, contour_org_ids=[1])
    mock_db = _mock_db_exec(monkeypatch)

    q_org1 = await plv.apply_purchase_visibility(select(Purchase.id), owner, mock_db, scope="advance_reports", org_id=1)
    assert q_org1 is not None
    ids_org1 = _exec_compiled_against_sqlite(q_org1)
    assert 4964 in ids_org1 and 4965 in ids_org1 and 5003 in ids_org1
    assert 5001 not in ids_org1 and 5002 not in ids_org1 and 5004 not in ids_org1

    q_org2 = await plv.apply_purchase_visibility(select(Purchase.id), owner, mock_db, scope="advance_reports", org_id=2)
    assert q_org2 is None


def test_build_receipt_file_meta_map_and_list_purchase_files_endpoint(monkeypatch):
    purchase = MagicMock(spec=Purchase, id=4964, acceptance_docs=[{"type": "Чек", "number": "4320", "receipt_id": 101, "file_id": 11}])
    r1 = MagicMock(spec=PurchaseReceipt, id=101, fiscal_document_number=4320, seller_name='ООО "СнабСервис"', retail_place=None, total_sum=Decimal("3199.00"), receipt_datetime=datetime(2026, 12, 7, 14, 30))
    r2 = MagicMock(spec=PurchaseReceipt, id=102, fiscal_document_number=187311, seller_name='ИП Петров А.В.', retail_place=None, total_sum=Decimal("450.50"), receipt_datetime=datetime(2026, 12, 8, 9, 15))
    pf1 = PurchaseFile(id=11, purchase_id=4964, filename="check_4320.png", mime_type="image/png", size=55000, file_type="acceptance_doc", doc_format="scan", is_active=True, uploaded_by_id=1)
    pf2 = PurchaseFile(id=12, purchase_id=4964, filename="check_187311.png", mime_type="image/png", size=54000, file_type="other", doc_format="scan", is_active=True, uploaded_by_id=1)
    pf3 = PurchaseFile(id=13, purchase_id=4964, filename="contract.pdf", mime_type="application/pdf", size=120000, file_type="contract", doc_format="scan", is_active=True, uploaded_by_id=1)
    pf1.uploaded_by = pf2.uploaded_by = pf3.uploaded_by = None

    meta = build_receipt_file_meta_map(purchase, [r1, r2], [pf1, pf2, pf3])
    assert meta[11] == {"receipt_seller_name": 'ООО "СнабСервис"', "receipt_total_sum": 3199.0, "receipt_date": "2026-12-07"}
    assert meta[12] == {"receipt_seller_name": 'ИП Петров А.В.', "receipt_total_sum": 450.5, "receipt_date": "2026-12-08"}
    assert 13 not in meta

    mock_db = AsyncMock()
    res_files, res_receipts = MagicMock(), MagicMock()
    res_files.scalars.return_value.all.return_value = [pf1, pf2, pf3]
    res_receipts.scalars.return_value.all.return_value = [r1, r2]
    mock_db.execute.side_effect = [res_files, res_receipts]
    monkeypatch.setattr("app.auth.object_visibility.ensure_purchase_visible", AsyncMock(return_value=purchase))

    resp = _make_test_client(purchase_files_router.router, mock_db).get("/api/purchases/4964/files")
    assert resp.status_code == 200
    by_id = {item["id"]: item for item in resp.json()}
    assert len(by_id) == 3
    assert by_id[11]["receipt_seller_name"] == 'ООО "СнабСервис"' and by_id[11]["receipt_total_sum"] == 3199.0 and by_id[11]["receipt_date"] == "2026-12-07"
    assert by_id[12]["receipt_seller_name"] == 'ИП Петров А.В.' and by_id[12]["receipt_total_sum"] == 450.5 and by_id[12]["receipt_date"] == "2026-12-08"
    assert by_id[13]["receipt_seller_name"] is None and by_id[13]["receipt_total_sum"] is None and by_id[13]["receipt_date"] is None


def _make_receipt_sqlite_session(purchase: Purchase, receipts: list[PurchaseReceipt], files: list[PurchaseFile], items: list[dict], contract_items: list[dict]):
    """In-memory SQLite session with PRAGMA foreign_keys=ON to exercise real FK SET NULL & DELETE order."""
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE purchases (id INTEGER PRIMARY KEY);
        CREATE TABLE purchase_receipts (id INTEGER PRIMARY KEY, purchase_id INTEGER);
        CREATE TABLE purchase_items (
            id INTEGER PRIMARY KEY, purchase_id INTEGER NOT NULL, item_name TEXT NOT NULL,
            total_price NUMERIC, receipt_id INTEGER REFERENCES purchase_receipts(id) ON DELETE SET NULL, feo_planned_item_id INTEGER
        );
        CREATE TABLE contract_items (
            id INTEGER PRIMARY KEY, purchase_id INTEGER NOT NULL,
            source_item_id INTEGER REFERENCES purchase_items(id) ON DELETE SET NULL, total NUMERIC
        );
        CREATE TABLE purchase_files (id INTEGER PRIMARY KEY, purchase_id INTEGER, filepath TEXT);
        """
    )
    conn.execute("INSERT INTO purchases (id) VALUES (?)", (purchase.id,))
    conn.executemany("INSERT INTO purchase_receipts (id, purchase_id) VALUES (?, ?)", [(r.id, r.purchase_id) for r in receipts])
    conn.executemany("INSERT INTO purchase_files (id, purchase_id, filepath) VALUES (?, ?, ?)", [(pf.id, pf.purchase_id, pf.filepath) for pf in files])
    conn.executemany(
        "INSERT INTO purchase_items (id, purchase_id, item_name, total_price, receipt_id, feo_planned_item_id) VALUES (?, ?, ?, ?, ?, ?)",
        [(it["id"], purchase.id, it["item_name"], float(it["total_price"]), it["receipt_id"], None) for it in items],
    )
    conn.executemany(
        "INSERT INTO contract_items (id, purchase_id, source_item_id, total) VALUES (?, ?, ?, ?)",
        [(ci["id"], purchase.id, ci["source_item_id"], float(ci["total"])) for ci in contract_items],
    )

    events: list[str] = []
    receipts_by_id = {r.id: r for r in receipts}
    files_by_id = {pf.id: pf for pf in files}

    class _Result:
        def __init__(self, rows: list[Any], rowcount: int = 0):
            self._rows, self.rowcount = rows, rowcount
        def all(self): return list(self._rows)
        def one(self): return self._rows[0]
        def scalar(self): return self._rows[0][0] if self._rows else 0
        def scalar_one_or_none(self): return self._rows[0][0] if self._rows else None
        def scalars(self):
            m = MagicMock()
            m.all.return_value = [r[0] if isinstance(r, tuple) else r for r in self._rows]
            return m

    async def _get(model, pk):
        if model is Purchase and pk == purchase.id:
            return purchase
        return receipts_by_id.get(pk) if model is PurchaseReceipt else None

    async def _execute(stmt):
        sql = str(stmt.compile(dialect=sqlite_dialect.dialect(), compile_kwargs={"literal_binds": True}))
        sql_up = sql.strip().upper()
        if sql_up.startswith("DELETE FROM PURCHASE_ITEMS"):
            events.append("delete_purchase_items")
        if sql_up.startswith("DELETE"):
            return _Result([], rowcount=conn.execute(sql).rowcount)
        if "FROM PURCHASE_FILES" in sql_up and "COUNT(" not in sql_up:
            m = re.search(r"purchase_files\.id\s*=\s*(\d+)", sql, re.I)
            rows = [(int(m.group(1)),)] if m else conn.execute("SELECT id FROM purchase_files WHERE purchase_id = ?", (purchase.id,)).fetchall()
            return _Result([(files_by_id[r[0]],) for r in rows if r[0] in files_by_id])
        if "FROM PURCHASE_RECEIPTS" in sql_up:
            rows = conn.execute("SELECT id FROM purchase_receipts WHERE purchase_id = ?", (purchase.id,)).fetchall()
            return _Result([(receipts_by_id[r[0]],) for r in rows if r[0] in receipts_by_id])
        return _Result(conn.execute(sql).fetchall())

    async def _delete(obj):
        if obj in receipts_by_id.values():
            events.append(f"delete_receipt:{obj.id}")
            conn.execute("DELETE FROM purchase_receipts WHERE id = ?", (obj.id,))
            receipts_by_id.pop(obj.id, None)
        elif obj in files_by_id.values():
            conn.execute("DELETE FROM purchase_files WHERE id = ?", (obj.id,))
            files_by_id.pop(obj.id, None)

    db = AsyncMock()
    db.get.side_effect = _get
    db.execute.side_effect = _execute
    db.delete.side_effect = _delete
    return db, conn, events


def test_delete_receipt_removes_linked_acceptance_doc_file(tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(purchase_receipts_router.router)
    app.dependency_overrides[get_current_user] = lambda: _make_user(user_id=1, role="account_owner", org_id=1)

    png_path = tmp_path / "check_4320.png"
    png_path.write_bytes(b"fake-png")
    receipt = MagicMock(spec=PurchaseReceipt, id=101, purchase_id=4964, fiscal_document_number=4320)
    purchase = Purchase(
        id=4964, purchase_method="advance",
        acceptance_docs=[{"type": "Чек", "number": "4320", "receipt_id": 101, "file_id": 11}],
    )
    ghost_pf = PurchaseFile(
        id=11, purchase_id=4964, filename="check_4320.png", filepath=str(png_path),
        mime_type="image/png", size=8, file_type="acceptance_doc", doc_format="scan", is_active=True,
    )

    mock_db = AsyncMock()
    mock_db.get.side_effect = lambda m, pk: receipt if (m is PurchaseReceipt and pk == 101) else (purchase if m is Purchase and pk == 4964 else None)
    files_res, pi_res, del_pi_res, ref_res = MagicMock(), MagicMock(), MagicMock(), MagicMock()
    files_res.scalars.return_value.all.return_value = [ghost_pf]
    pi_res.all.return_value = []
    ref_res.scalar.return_value = 0
    mock_db.execute.side_effect = [files_res, pi_res, del_pi_res, ref_res]
    app.dependency_overrides[get_db] = lambda: mock_db
    monkeypatch.setattr(purchase_receipts_router, "_recompute_from_receipts_core", AsyncMock(return_value={"ok": True}))

    resp = TestClient(app).delete("/api/purchases/4964/receipts/101")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    deleted_objs = [call.args[0] for call in mock_db.delete.await_args_list]
    assert ghost_pf in deleted_objs and receipt in deleted_objs
    assert purchase.acceptance_docs == []
    assert not png_path.exists()


def test_receipts_upload_dir_defaults_to_app_uploads():
    creation_src = Path("app/services/receipts_creation.py").read_text(encoding="utf-8")
    recompute_src = Path("app/services/receipts_recompute.py").read_text(encoding="utf-8")
    assert "/data/uploads" not in creation_src and "/data/uploads" not in recompute_src
    assert "'/app/uploads'" in creation_src and "'/app/uploads'" in recompute_src


def test_find_receipt_for_purchase_file_matches_all_link_variants(tmp_path):
    shared_disk = str(tmp_path / "shared_check.png")
    r_fd = MagicMock(spec=PurchaseReceipt, id=101, fiscal_document_number=4320, image_path=str(tmp_path / "receipt_img.jpg"))
    r_no_fd = MagicMock(spec=PurchaseReceipt, id=202, fiscal_document_number=None)
    purchase = Purchase(
        id=4964, purchase_method="advance",
        acceptance_docs=[{"type": "Чек", "number": "4320", "receipt_id": 101, "file_id": 11}],
    )
    pf_acc = PurchaseFile(id=11, purchase_id=4964, filename="scan.png", filepath=shared_disk)
    pf_img = PurchaseFile(id=12, purchase_id=4964, filename="custom.jpg", filepath=str(tmp_path / "receipt_img.jpg"))
    pf_stem = PurchaseFile(id=13, purchase_id=4964, filename="check_4320.pdf", filepath=str(tmp_path / "check_4320.pdf"))
    pf_id_stem = PurchaseFile(id=14, purchase_id=4964, filename="check_202.png", filepath=str(tmp_path / "check_202.png"))
    pf_same_disk = PurchaseFile(id=15, purchase_id=4964, filename="copy.png", filepath=shared_disk)
    pf_contract = PurchaseFile(id=16, purchase_id=4964, filename="contract.pdf", filepath=str(tmp_path / "contract.pdf"))
    all_files = [pf_acc, pf_img, pf_stem, pf_id_stem, pf_same_disk, pf_contract]
    receipts = [r_fd, r_no_fd]

    assert find_receipt_for_purchase_file(purchase, receipts, pf_acc, all_files) is r_fd
    assert find_receipt_for_purchase_file(purchase, receipts, pf_img, all_files) is r_fd
    assert find_receipt_for_purchase_file(purchase, receipts, pf_stem, all_files) is r_fd
    assert find_receipt_for_purchase_file(purchase, receipts, pf_id_stem, all_files) is r_no_fd
    assert find_receipt_for_purchase_file(purchase, receipts, pf_same_disk, all_files) is r_fd
    assert find_receipt_for_purchase_file(purchase, receipts, pf_contract, all_files) is None


def test_delete_file_linked_to_receipt_removes_receipt_and_recomputes(tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(purchase_files_router.router)
    app.dependency_overrides[get_current_user] = lambda: _make_user(user_id=1, role="account_owner", org_id=1)

    png_path = tmp_path / "check_4320.png"
    png_path.write_bytes(b"fake-png")
    receipt = MagicMock(spec=PurchaseReceipt, id=101, purchase_id=4964, fiscal_document_number=4320)
    purchase = Purchase(
        id=4964, purchase_method="advance", acceptance_doc_amount=Decimal("3199.00"),
        acceptance_docs=[{"type": "Чек", "number": "4320", "amount": 3199.0, "receipt_id": 101, "file_id": 11}],
    )
    pf = PurchaseFile(
        id=11, purchase_id=4964, filename="check_4320.png", filepath=str(png_path),
        mime_type="image/png", size=8, file_type="acceptance_doc", doc_format="scan", is_active=True,
    )

    mock_db = AsyncMock()
    mock_db.get.return_value = purchase
    pf_res, receipts_res, all_files_res, pi_res, del_pi_res, ref_res = (MagicMock() for _ in range(6))
    pf_res.scalar_one_or_none.return_value = pf
    receipts_res.scalars.return_value.all.return_value = [receipt]
    all_files_res.scalars.return_value.all.return_value = [pf]
    pi_res.all.return_value = []
    ref_res.scalar.return_value = 0
    mock_db.execute.side_effect = [pf_res, receipts_res, all_files_res, pi_res, del_pi_res, ref_res]
    app.dependency_overrides[get_db] = lambda: mock_db

    monkeypatch.setattr(purchase_files_router, "_check_upload_permission", AsyncMock(return_value=None))
    recompute_mock = AsyncMock(return_value={"ok": True})
    monkeypatch.setattr(purchase_files_router, "_recompute_from_receipts_core", recompute_mock)

    resp = TestClient(app).delete("/api/purchases/4964/files/11")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "deleted_receipt_id": 101}
    deleted_objs = [call.args[0] for call in mock_db.delete.await_args_list]
    assert pf in deleted_objs and receipt in deleted_objs
    recompute_mock.assert_awaited_once_with(4964, mock_db)
    assert purchase.acceptance_docs == [] and purchase.acceptance_doc_amount is None and not png_path.exists()


def test_delete_regular_file_does_not_touch_receipts(tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(purchase_files_router.router)
    app.dependency_overrides[get_current_user] = lambda: _make_user(user_id=1, role="account_owner", org_id=1)

    contract_path = tmp_path / "contract.pdf"
    contract_path.write_bytes(b"%PDF-1.4")
    receipt = MagicMock(spec=PurchaseReceipt, id=101, purchase_id=4964, fiscal_document_number=4320)
    purchase = Purchase(
        id=4964, purchase_method="advance",
        acceptance_docs=[{"type": "Чек", "number": "4320", "receipt_id": 101, "file_id": 11}],
    )
    contract_pf = PurchaseFile(
        id=13, purchase_id=4964, filename="contract.pdf", filepath=str(contract_path),
        mime_type="application/pdf", size=8, file_type="contract", doc_format="scan", is_active=True,
    )

    mock_db = AsyncMock()
    mock_db.get.return_value = purchase
    pf_res, receipts_res, all_files_res, ref_res = (MagicMock() for _ in range(4))
    pf_res.scalar_one_or_none.return_value = contract_pf
    receipts_res.scalars.return_value.all.return_value = [receipt]
    all_files_res.scalars.return_value.all.return_value = [contract_pf]
    ref_res.scalar.return_value = 0
    mock_db.execute.side_effect = [pf_res, receipts_res, all_files_res, ref_res]
    app.dependency_overrides[get_db] = lambda: mock_db

    monkeypatch.setattr(purchase_files_router, "_check_upload_permission", AsyncMock(return_value=None))
    recompute_mock = AsyncMock()
    monkeypatch.setattr(purchase_files_router, "_recompute_from_receipts_core", recompute_mock)

    resp = TestClient(app).delete("/api/purchases/4964/files/13")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "deleted_receipt_id": None}
    assert [call.args[0] for call in mock_db.delete.await_args_list] == [contract_pf]
    recompute_mock.assert_not_awaited()
    assert len(purchase.acceptance_docs) == 1 and not contract_path.exists()


def _setup_cascade_case(tmp_path):
    p = Purchase(
        id=4964, status="draft", purchase_method="advance",
        total_nmck=Decimal("1750.00"), planned_total_price=Decimal("1750.00"),
        nmck=Decimal("1750.00"), contract_price=Decimal("1500.00"),
        acceptance_docs=[
            {"type": "Чек", "number": "4320", "amount": 1000.0, "receipt_id": 101, "file_id": 11},
            {"type": "Чек", "number": "5555", "amount": 500.0, "receipt_id": 102, "file_id": 12},
        ],
    )
    r1 = MagicMock(spec=PurchaseReceipt, id=101, purchase_id=4964, fiscal_document_number=4320, image_path=None, filepath=None)
    r2 = MagicMock(spec=PurchaseReceipt, id=102, purchase_id=4964, fiscal_document_number=5555, image_path=None, filepath=None)
    f1 = tmp_path / "check_4320.png"
    f1.write_bytes(b"png1")
    pf1 = PurchaseFile(id=11, purchase_id=4964, filename="check_4320.png", filepath=str(f1), file_type="acceptance_doc")
    pf2 = PurchaseFile(id=12, purchase_id=4964, filename="check_5555.png", filepath=str(tmp_path / "check_5555.png"), file_type="acceptance_doc")
    items = [
        {"id": 1, "item_name": "Товар чека 101 (А)", "total_price": 600, "receipt_id": 101},
        {"id": 2, "item_name": "Товар чека 101 (Б)", "total_price": 400, "receipt_id": 101},
        {"id": 3, "item_name": "Товар чека 102", "total_price": 500, "receipt_id": 102},
        {"id": 4, "item_name": "Ручная позиция", "total_price": 250, "receipt_id": None},
    ]
    cis = [
        {"id": 11, "source_item_id": 1, "total": 600},
        {"id": 12, "source_item_id": 2, "total": 400},
        {"id": 13, "source_item_id": 3, "total": 500},
    ]
    db, conn, events = _make_receipt_sqlite_session(p, [r1, r2], [pf1, pf2], items, cis)
    return p, db, conn, events


def test_delete_receipt_cascades_items_before_receipt_and_keeps_manual_and_other(tmp_path, monkeypatch):
    p, db, conn, events = _setup_cascade_case(tmp_path)
    app = FastAPI()
    app.include_router(purchase_receipts_router.router)
    app.dependency_overrides[get_current_user] = lambda: _make_user(user_id=1, role="account_owner", org_id=1)
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(purchase_receipts_router, "_recompute_from_receipts_core", AsyncMock(return_value={"ok": True}))

    resp = TestClient(app).delete("/api/purchases/4964/receipts/101")
    assert resp.status_code == 200
    assert events.index("delete_purchase_items") < events.index("delete_receipt:101")
    rem_items = conn.execute("SELECT id, receipt_id FROM purchase_items ORDER BY id").fetchall()
    assert rem_items == [(3, 102), (4, None)]
    assert conn.execute("SELECT id, source_item_id FROM contract_items ORDER BY id").fetchall() == [(13, 3)]
    assert p.total_nmck == Decimal("750") and p.planned_total_price == Decimal("750") and p.contract_price == Decimal("500")
    assert [d["receipt_id"] for d in p.acceptance_docs] == [102]

    # Удаляем последний чек 102: остаётся только ручная позиция #4 (250)
    resp2 = TestClient(app).delete("/api/purchases/4964/receipts/102")
    assert resp2.status_code == 200
    assert conn.execute("SELECT id, receipt_id FROM purchase_items ORDER BY id").fetchall() == [(4, None)]
    assert conn.execute("SELECT id FROM contract_items").fetchall() == []
    assert p.total_nmck == Decimal("250") and p.contract_price is None and p.acceptance_docs == []
    conn.close()


def test_delete_receipt_file_cascades_items_before_receipt_and_keeps_manual_and_other(tmp_path, monkeypatch):
    p, db, conn, events = _setup_cascade_case(tmp_path)
    app = FastAPI()
    app.include_router(purchase_files_router.router)
    app.dependency_overrides[get_current_user] = lambda: _make_user(user_id=1, role="account_owner", org_id=1)
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(purchase_files_router, "_check_upload_permission", AsyncMock(return_value=None))
    monkeypatch.setattr(purchase_files_router, "_recompute_from_receipts_core", AsyncMock(return_value={"ok": True}))

    resp = TestClient(app).delete("/api/purchases/4964/files/11")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "deleted_receipt_id": 101}
    assert events.index("delete_purchase_items") < events.index("delete_receipt:101")
    assert conn.execute("SELECT id, receipt_id FROM purchase_items ORDER BY id").fetchall() == [(3, 102), (4, None)]
    assert conn.execute("SELECT id, source_item_id FROM contract_items ORDER BY id").fetchall() == [(13, 3)]
    assert p.total_nmck == Decimal("750") and p.planned_total_price == Decimal("750") and p.contract_price == Decimal("500")
    conn.close()
