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
import sqlite3
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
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


@pytest.mark.asyncio
async def test_apply_purchase_visibility_null_subsidy_for_account_owner_advance_scope(monkeypatch):
    owner = _make_user(user_id=1, role="account_owner", org_id=1, contour_org_ids=[1])

    mock_db = AsyncMock()
    empty_res = MagicMock()
    empty_res.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = empty_res

    monkeypatch.setattr(
        plv, "get_visible_subsidy_ids",
        AsyncMock(return_value={10}),
    )
    monkeypatch.setattr(
        plv, "build_visibility_clause",
        AsyncMock(return_value=Purchase.assigned_user_id.in_({1, 2})),
    )
    monkeypatch.setattr(
        plv, "get_visible_user_ids",
        AsyncMock(return_value={1, 2}),
    )

    async def _no_payroll_filter(q, _u, _db):
        return q

    monkeypatch.setattr(
        "app.services.payroll_visibility.exclude_hidden_payroll_purchases",
        _no_payroll_filter,
    )

    q = await plv.apply_purchase_visibility(
        select(Purchase.id), owner, mock_db, scope="advance_reports", org_id=None,
    )
    assert q is not None
    sql_str = str(q.compile(dialect=sqlite_dialect.dialect()))
    assert "LEFT OUTER JOIN subsidies" in sql_str

    ids = _exec_compiled_against_sqlite(q)
    assert 4964 in ids
    assert 4965 in ids
    assert 4966 in ids
    assert 5003 in ids
    assert 5001 not in ids  # чужая орг 2 по assigned_user_id
    assert 5002 not in ids  # чужая орг 2 по reimbursement_user_id
    assert 5004 not in ids  # чужая субсидия org 2
    assert 5005 not in ids  # status='split' скрыт


@pytest.mark.asyncio
async def test_apply_purchase_visibility_null_subsidy_with_explicit_org_id(monkeypatch):
    owner = _make_user(user_id=1, role="account_owner", org_id=1, contour_org_ids=[1])

    mock_db = AsyncMock()
    empty_res = MagicMock()
    empty_res.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = empty_res

    monkeypatch.setattr(
        plv, "build_visibility_clause",
        AsyncMock(return_value=Purchase.assigned_user_id.in_({1, 2})),
    )
    monkeypatch.setattr(
        plv, "get_visible_user_ids",
        AsyncMock(return_value={1, 2}),
    )

    async def _no_payroll_filter(q, _u, _db):
        return q

    monkeypatch.setattr(
        "app.services.payroll_visibility.exclude_hidden_payroll_purchases",
        _no_payroll_filter,
    )

    q_org1 = await plv.apply_purchase_visibility(
        select(Purchase.id), owner, mock_db, scope="advance_reports", org_id=1,
    )
    assert q_org1 is not None
    ids_org1 = _exec_compiled_against_sqlite(q_org1)
    assert 4964 in ids_org1
    assert 4965 in ids_org1
    assert 5003 in ids_org1
    assert 5001 not in ids_org1
    assert 5002 not in ids_org1
    assert 5004 not in ids_org1

    # Запрос к чужой организации (org_id=2) должен возвращать None
    q_org2 = await plv.apply_purchase_visibility(
        select(Purchase.id), owner, mock_db, scope="advance_reports", org_id=2,
    )
    assert q_org2 is None


def test_build_receipt_file_meta_map_and_list_purchase_files_endpoint(monkeypatch):
    app = FastAPI()
    app.include_router(purchase_files_router.router)

    owner = _make_user(user_id=1, role="account_owner", org_id=1)
    app.dependency_overrides[get_current_user] = lambda: owner

    purchase = MagicMock(spec=Purchase)
    purchase.id = 4964
    purchase.acceptance_docs = [
        {"type": "Чек", "number": "4320", "receipt_id": 101, "file_id": 11},
    ]

    r1 = MagicMock(spec=PurchaseReceipt)
    r1.id = 101
    r1.fiscal_document_number = 4320
    r1.seller_name = 'ООО "СнабСервис"'
    r1.retail_place = None
    r1.total_sum = Decimal("3199.00")
    r1.receipt_datetime = datetime(2026, 12, 7, 14, 30)

    r2 = MagicMock(spec=PurchaseReceipt)
    r2.id = 102
    r2.fiscal_document_number = 187311
    r2.seller_name = 'ИП Петров А.В.'
    r2.retail_place = None
    r2.total_sum = Decimal("450.50")
    r2.receipt_datetime = datetime(2026, 12, 8, 9, 15)

    pf1 = PurchaseFile(
        id=11, purchase_id=4964, filename="check_4320.png",
        mime_type="image/png", size=55000, file_type="acceptance_doc", doc_format="scan",
        is_active=True, uploaded_by_id=1,
    )
    pf1.uploaded_by = None
    pf2 = PurchaseFile(
        id=12, purchase_id=4964, filename="check_187311.png",
        mime_type="image/png", size=54000, file_type="other", doc_format="scan",
        is_active=True, uploaded_by_id=1,
    )
    pf2.uploaded_by = None
    pf3 = PurchaseFile(
        id=13, purchase_id=4964, filename="contract.pdf",
        mime_type="application/pdf", size=120000, file_type="contract", doc_format="scan",
        is_active=True, uploaded_by_id=1,
    )
    pf3.uploaded_by = None

    # Unit check of pure mapper
    meta = build_receipt_file_meta_map(purchase, [r1, r2], [pf1, pf2, pf3])
    assert meta[11] == {
        "receipt_seller_name": 'ООО "СнабСервис"',
        "receipt_total_sum": 3199.0,
        "receipt_date": "2026-12-07",
    }
    assert meta[12] == {
        "receipt_seller_name": 'ИП Петров А.В.',
        "receipt_total_sum": 450.5,
        "receipt_date": "2026-12-08",
    }
    assert 13 not in meta

    # HTTP endpoint check
    mock_db = AsyncMock()
    res_files = MagicMock()
    res_files.scalars.return_value.all.return_value = [pf1, pf2, pf3]
    res_receipts = MagicMock()
    res_receipts.scalars.return_value.all.return_value = [r1, r2]
    mock_db.execute.side_effect = [res_files, res_receipts]
    app.dependency_overrides[get_db] = lambda: mock_db

    monkeypatch.setattr(
        "app.auth.object_visibility.ensure_purchase_visible",
        AsyncMock(return_value=purchase),
    )

    client = TestClient(app)
    resp = client.get("/api/purchases/4964/files")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 3

    by_id = {item["id"]: item for item in body}
    assert by_id[11]["receipt_seller_name"] == 'ООО "СнабСервис"'
    assert by_id[11]["receipt_total_sum"] == 3199.0
    assert by_id[11]["receipt_date"] == "2026-12-07"

    assert by_id[12]["receipt_seller_name"] == 'ИП Петров А.В.'
    assert by_id[12]["receipt_total_sum"] == 450.5
    assert by_id[12]["receipt_date"] == "2026-12-08"

    assert by_id[13]["receipt_seller_name"] is None
    assert by_id[13]["receipt_total_sum"] is None
    assert by_id[13]["receipt_date"] is None


def test_delete_receipt_removes_linked_acceptance_doc_file(tmp_path):
    app = FastAPI()
    app.include_router(purchase_receipts_router.router)

    owner = _make_user(user_id=1, role="account_owner", org_id=1)
    app.dependency_overrides[get_current_user] = lambda: owner

    png_path = tmp_path / "check_4320.png"
    png_path.write_bytes(b"fake-png")

    receipt = MagicMock(spec=PurchaseReceipt)
    receipt.id = 101
    receipt.purchase_id = 4964
    receipt.fiscal_document_number = 4320

    purchase = Purchase(
        id=4964,
        purchase_method="advance",
        acceptance_docs=[
            {"type": "Чек", "number": "4320", "receipt_id": 101, "file_id": 11},
        ],
    )

    ghost_pf = PurchaseFile(
        id=11, purchase_id=4964, filename="check_4320.png",
        filepath=str(png_path), mime_type="image/png", size=8,
        file_type="acceptance_doc", doc_format="scan", is_active=True,
    )

    mock_db = AsyncMock()

    async def _mock_get(model, pk):
        if model is PurchaseReceipt and pk == 101:
            return receipt
        if model is Purchase and pk == 4964:
            return purchase
        return None

    mock_db.get.side_effect = _mock_get

    files_res = MagicMock()
    files_res.scalars.return_value.all.return_value = [ghost_pf]
    ref_res = MagicMock()
    ref_res.scalar.return_value = 0
    mock_db.execute.side_effect = [files_res, ref_res]

    app.dependency_overrides[get_db] = lambda: mock_db

    client = TestClient(app)
    resp = client.delete("/api/purchases/4964/receipts/101")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    deleted_objs = [call.args[0] for call in mock_db.delete.await_args_list]
    assert ghost_pf in deleted_objs
    assert receipt in deleted_objs
    assert purchase.acceptance_docs == []
    assert not png_path.exists()


def test_receipts_upload_dir_defaults_to_app_uploads():
    creation_src = Path("app/services/receipts_creation.py").read_text(encoding="utf-8")
    recompute_src = Path("app/services/receipts_recompute.py").read_text(encoding="utf-8")
    assert "/data/uploads" not in creation_src
    assert "/data/uploads" not in recompute_src
    assert "'/app/uploads'" in creation_src
    assert "'/app/uploads'" in recompute_src


def test_find_receipt_for_purchase_file_matches_all_link_variants(tmp_path):
    shared_disk = str(tmp_path / "shared_check.png")
    r_fd = MagicMock(spec=PurchaseReceipt)
    r_fd.id = 101
    r_fd.fiscal_document_number = 4320
    r_fd.image_path = str(tmp_path / "receipt_img.jpg")

    r_no_fd = MagicMock(spec=PurchaseReceipt)
    r_no_fd.id = 202
    r_no_fd.fiscal_document_number = None

    purchase = Purchase(
        id=4964,
        purchase_method="advance",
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

    owner = _make_user(user_id=1, role="account_owner", org_id=1)
    app.dependency_overrides[get_current_user] = lambda: owner

    png_path = tmp_path / "check_4320.png"
    png_path.write_bytes(b"fake-png")

    receipt = MagicMock(spec=PurchaseReceipt)
    receipt.id = 101
    receipt.purchase_id = 4964
    receipt.fiscal_document_number = 4320

    purchase = Purchase(
        id=4964,
        purchase_method="advance",
        acceptance_doc_amount=Decimal("3199.00"),
        acceptance_docs=[
            {"type": "Чек", "number": "4320", "amount": 3199.0, "receipt_id": 101, "file_id": 11},
        ],
    )
    pf = PurchaseFile(
        id=11, purchase_id=4964, filename="check_4320.png",
        filepath=str(png_path), mime_type="image/png", size=8,
        file_type="acceptance_doc", doc_format="scan", is_active=True,
    )

    mock_db = AsyncMock()
    mock_db.get.return_value = purchase

    pf_res = MagicMock()
    pf_res.scalar_one_or_none.return_value = pf
    receipts_res = MagicMock()
    receipts_res.scalars.return_value.all.return_value = [receipt]
    all_files_res = MagicMock()
    all_files_res.scalars.return_value.all.return_value = [pf]
    ref_res = MagicMock()
    ref_res.scalar.return_value = 0
    mock_db.execute.side_effect = [pf_res, receipts_res, all_files_res, ref_res]
    app.dependency_overrides[get_db] = lambda: mock_db

    monkeypatch.setattr(purchase_files_router, "_check_upload_permission", AsyncMock(return_value=None))
    recompute_mock = AsyncMock(return_value={"ok": True})
    monkeypatch.setattr(purchase_files_router, "_recompute_from_receipts_core", recompute_mock)

    resp = TestClient(app).delete("/api/purchases/4964/files/11")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "deleted_receipt_id": 101}

    deleted_objs = [call.args[0] for call in mock_db.delete.await_args_list]
    assert pf in deleted_objs
    assert receipt in deleted_objs
    recompute_mock.assert_awaited_once_with(4964, mock_db)
    assert purchase.acceptance_docs == []
    assert purchase.acceptance_doc_amount is None
    assert not png_path.exists()


def test_delete_regular_file_does_not_touch_receipts(tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(purchase_files_router.router)

    owner = _make_user(user_id=1, role="account_owner", org_id=1)
    app.dependency_overrides[get_current_user] = lambda: owner

    contract_path = tmp_path / "contract.pdf"
    contract_path.write_bytes(b"%PDF-1.4")

    receipt = MagicMock(spec=PurchaseReceipt)
    receipt.id = 101
    receipt.purchase_id = 4964
    receipt.fiscal_document_number = 4320

    purchase = Purchase(
        id=4964,
        purchase_method="advance",
        acceptance_docs=[{"type": "Чек", "number": "4320", "receipt_id": 101, "file_id": 11}],
    )
    contract_pf = PurchaseFile(
        id=13, purchase_id=4964, filename="contract.pdf",
        filepath=str(contract_path), mime_type="application/pdf", size=8,
        file_type="contract", doc_format="scan", is_active=True,
    )

    mock_db = AsyncMock()
    mock_db.get.return_value = purchase

    pf_res = MagicMock()
    pf_res.scalar_one_or_none.return_value = contract_pf
    receipts_res = MagicMock()
    receipts_res.scalars.return_value.all.return_value = [receipt]
    all_files_res = MagicMock()
    all_files_res.scalars.return_value.all.return_value = [contract_pf]
    ref_res = MagicMock()
    ref_res.scalar.return_value = 0
    mock_db.execute.side_effect = [pf_res, receipts_res, all_files_res, ref_res]
    app.dependency_overrides[get_db] = lambda: mock_db

    monkeypatch.setattr(purchase_files_router, "_check_upload_permission", AsyncMock(return_value=None))
    recompute_mock = AsyncMock()
    monkeypatch.setattr(purchase_files_router, "_recompute_from_receipts_core", recompute_mock)

    resp = TestClient(app).delete("/api/purchases/4964/files/13")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "deleted_receipt_id": None}

    deleted_objs = [call.args[0] for call in mock_db.delete.await_args_list]
    assert deleted_objs == [contract_pf]
    recompute_mock.assert_not_awaited()
    assert len(purchase.acceptance_docs) == 1
    assert not contract_path.exists()
