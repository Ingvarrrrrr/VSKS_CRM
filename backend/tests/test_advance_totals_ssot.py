"""Регрессионные тесты SSOT сумм авансового отчёта (кейс закупки 4967):

1. Удаление второго чека (4589.90) через DELETE .../receipts/{rid} пересчитывает
   planned_total_price, total_nmck, nmck, contract_price и acceptance_doc_amount
   к сумме оставшегося чека (4734.00), сбрасывает economy=None и удаляет только
   позиции удалённого чека.
2. Удаление второго чека через DELETE .../files/{fid} даёт тот же результат, а
   последующее удаление последнего оставшегося чека очищает/обнуляет все суммы
   (planned_total_price/total_nmck/nmck=0, contract_price=None,
   acceptance_doc_amount=None, acceptance_docs=[], economy=None).
3. Мульти-чеки (1800 + 2505 + 429 = 4734) в acceptance_docs.derived_scalars(p)
   дают amount == Decimal("4734.00"), а не Decimal("1800.00").
"""
from decimal import Decimal
import re
import sqlite3
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.dialects import sqlite as sqlite_dialect

from app.auth.jwt import get_current_user
from app.database import get_db
from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt
from app.models.user import User
from app.routers import purchase_files as purchase_files_router
from app.routers import purchase_receipts as purchase_receipts_router
from app.services.acceptance_docs import derived_scalars, sync_scalars


def _make_user() -> User:
    u = MagicMock(spec=User)
    u.id = 1
    u.role = "account_owner"
    u.org_id = 1
    u.username = "owner_1"
    u.full_name = "Владелец"
    u._contour_org_ids = [1]
    u._uoa_org_ids = []
    u._active_org_ids = None
    return u


def _make_4967_sqlite_session(tmp_path):
    """In-memory SQLite (PRAGMA foreign_keys=ON) для кейса закупки 4967."""
    f1_path = tmp_path / "check_1001.png"
    f2_path = tmp_path / "check_1002.png"
    f1_path.write_bytes(b"png-1")
    f2_path.write_bytes(b"png-2")

    p = Purchase(
        id=4967,
        status="wishes",
        purchase_method="advance",
        planned_total_price=Decimal("9323.90"),
        total_nmck=Decimal("9323.90"),
        nmck=Decimal("9323.90"),
        contract_price=Decimal("9323.90"),
        acceptance_doc_amount=Decimal("9323.90"),
        economy=Decimal("-4589.90"),
        planned_quantity=Decimal("5"),
        acceptance_docs=[
            {
                "type": "Чек",
                "name": "Чек №1001",
                "number": "1001",
                "date": "2026-12-10",
                "amount": 4734.00,
                "receipt_id": 201,
                "file_id": 21,
            },
            {
                "type": "Чек",
                "name": "Чек №1002",
                "number": "1002",
                "date": "2026-12-11",
                "amount": 4589.90,
                "receipt_id": 202,
                "file_id": 22,
            },
        ],
    )
    r1 = MagicMock(
        spec=PurchaseReceipt,
        id=201,
        purchase_id=4967,
        fiscal_document_number=1001,
        image_path=str(f1_path),
        filepath=None,
    )
    r2 = MagicMock(
        spec=PurchaseReceipt,
        id=202,
        purchase_id=4967,
        fiscal_document_number=1002,
        image_path=str(f2_path),
        filepath=None,
    )
    pf1 = PurchaseFile(
        id=21,
        purchase_id=4967,
        filename="check_1001.png",
        filepath=str(f1_path),
        file_type="acceptance_doc",
    )
    pf2 = PurchaseFile(
        id=22,
        purchase_id=4967,
        filename="check_1002.png",
        filepath=str(f2_path),
        file_type="acceptance_doc",
    )
    items = [
        {"id": 1, "item_name": "Бензин АИ-92", "total_price": 1800.00, "final_unit_price": None, "receipt_id": 201},
        {"id": 2, "item_name": "Масло моторное", "total_price": 2505.00, "final_unit_price": None, "receipt_id": 201},
        {"id": 3, "item_name": "Омыватель", "total_price": 429.00, "final_unit_price": None, "receipt_id": 201},
        {"id": 4, "item_name": "Запчасть А", "total_price": 3000.00, "final_unit_price": None, "receipt_id": 202},
        {"id": 5, "item_name": "Запчасть Б", "total_price": 1589.90, "final_unit_price": None, "receipt_id": 202},
    ]

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY);
        CREATE TABLE purchases (id INTEGER PRIMARY KEY);
        CREATE TABLE purchase_receipts (id INTEGER PRIMARY KEY, purchase_id INTEGER);
        CREATE TABLE purchase_items (
            id INTEGER PRIMARY KEY,
            purchase_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            total_price NUMERIC,
            final_unit_price NUMERIC,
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
            purchase_id INTEGER,
            filename TEXT,
            filepath TEXT,
            file_type TEXT,
            uploaded_by_id INTEGER
        );
        """
    )
    conn.execute("INSERT INTO purchases (id) VALUES (?)", (p.id,))
    conn.executemany(
        "INSERT INTO purchase_receipts (id, purchase_id) VALUES (?, ?)",
        [(r.id, r.purchase_id) for r in (r1, r2)],
    )
    conn.executemany(
        "INSERT INTO purchase_files (id, purchase_id, filename, filepath, file_type) VALUES (?, ?, ?, ?, ?)",
        [(pf.id, pf.purchase_id, pf.filename, pf.filepath, pf.file_type) for pf in (pf1, pf2)],
    )
    conn.executemany(
        """
        INSERT INTO purchase_items
            (id, purchase_id, item_name, total_price, final_unit_price, receipt_id, feo_planned_item_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (it["id"], p.id, it["item_name"], it["total_price"], it["final_unit_price"], it["receipt_id"], None)
            for it in items
        ],
    )

    receipts_by_id = {r1.id: r1, r2.id: r2}
    files_by_id = {pf1.id: pf1, pf2.id: pf2}

    class _Result:
        def __init__(self, rows: list[Any], rowcount: int = 0):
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
        if model is Purchase and pk == p.id:
            return p
        return receipts_by_id.get(pk) if model is PurchaseReceipt else None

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
    return p, db, conn, f1_path, f2_path


def test_case_4967_delete_second_receipt_via_receipts_endpoint(tmp_path, monkeypatch):
    p, db, conn, f1_path, f2_path = _make_4967_sqlite_session(tmp_path)
    app = FastAPI()
    app.include_router(purchase_receipts_router.router)
    app.dependency_overrides[get_current_user] = _make_user
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(
        purchase_receipts_router, "_recompute_from_receipts_core", AsyncMock(return_value={"ok": True})
    )

    resp = TestClient(app).delete("/api/purchases/4967/receipts/202")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    assert p.planned_total_price == Decimal("4734.00")
    assert p.total_nmck == Decimal("4734.00")
    assert p.nmck == Decimal("4734.00")
    assert p.contract_price == Decimal("4734.00")
    assert p.acceptance_doc_amount == Decimal("4734.00")
    assert p.economy is None

    rem_items = conn.execute(
        "SELECT id, receipt_id, total_price FROM purchase_items ORDER BY id"
    ).fetchall()
    assert rem_items == [(1, 201, 1800), (2, 201, 2505), (3, 201, 429)]
    assert [d["receipt_id"] for d in p.acceptance_docs] == [201]
    assert f1_path.exists() and not f2_path.exists()
    conn.close()


def test_case_4967_delete_receipts_via_files_endpoint_and_clear_on_last(tmp_path, monkeypatch):
    p, db, conn, f1_path, f2_path = _make_4967_sqlite_session(tmp_path)
    app = FastAPI()
    app.include_router(purchase_files_router.router)
    app.dependency_overrides[get_current_user] = _make_user
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(purchase_files_router, "_check_upload_permission", AsyncMock(return_value=None))
    monkeypatch.setattr(
        purchase_files_router, "_recompute_from_receipts_core", AsyncMock(return_value={"ok": True})
    )

    client = TestClient(app)

    # 1. Удаляем файл второго чека (4589.90) → остаются суммы первого (4734.00)
    resp1 = client.delete("/api/purchases/4967/files/22")
    assert resp1.status_code == 200
    assert resp1.json() == {"ok": True, "deleted_receipt_id": 202}

    assert p.planned_total_price == Decimal("4734.00")
    assert p.total_nmck == Decimal("4734.00")
    assert p.nmck == Decimal("4734.00")
    assert p.contract_price == Decimal("4734.00")
    assert p.acceptance_doc_amount == Decimal("4734.00")
    assert p.economy is None
    assert conn.execute("SELECT id FROM purchase_items ORDER BY id").fetchall() == [(1,), (2,), (3,)]
    assert f1_path.exists() and not f2_path.exists()

    # 2. Удаляем файл последнего оставшегося чека (4734.00) → все суммы очищаются/обнуляются
    resp2 = client.delete("/api/purchases/4967/files/21")
    assert resp2.status_code == 200
    assert resp2.json() == {"ok": True, "deleted_receipt_id": 201}

    assert p.planned_total_price == Decimal("0")
    assert p.total_nmck == Decimal("0")
    assert p.nmck == Decimal("0")
    assert p.contract_price is None
    assert p.acceptance_doc_amount is None
    assert p.acceptance_docs == []
    assert p.economy is None
    assert p.planned_quantity == 0
    assert conn.execute("SELECT id FROM purchase_items").fetchall() == []
    assert not f1_path.exists()
    conn.close()


def test_multi_receipt_derived_scalars_sums_all_docs():
    p = Purchase(
        id=4967,
        purchase_method="advance",
        acceptance_docs=[
            {"name": "Чек 1", "number": "101", "date": "2026-12-10", "amount": 1800},
            {"name": "Чек 2", "number": "102", "date": "2026-12-10", "amount": 2505},
            {"name": "Чек 3", "number": "103", "date": "2026-12-10", "amount": 429},
        ],
    )
    scalars = derived_scalars(p)
    assert scalars["name"] == "Чек 1"
    assert scalars["number"] == "101"
    assert scalars["amount"] == Decimal("4734.00")

    sync_scalars(p)
    assert p.acceptance_doc_amount == Decimal("4734.00")
