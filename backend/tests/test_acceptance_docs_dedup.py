"""Tests for acceptance_docs deduplication and receipt_id/type preservation."""
from decimal import Decimal
import pytest

from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt
import app.services.receipts_recompute as rr_mod
from app.services.acceptance_docs import _doc_key, dedup, find_receipt_doc


def test_doc_key_normalizes_name_and_type():
    a = {"name": "Чек", "number": "123", "amount": 100.0}
    b = {"type": "Чек", "number": "123", "amount": 100.0}
    c = {"name": "  чек ", "number": " 123 ", "amount": "100.00"}
    assert _doc_key(a) == _doc_key(b) == _doc_key(c)


def test_dedup_collapses_45_duplicates_to_15_preserving_metadata():
    """45 дублей (15 без type/receipt_id + 15 с type/receipt_id/file_id + 15 name='чек')
    схлопываются ровно в 15 записей с сохранёнными receipt_id/file_id/type/source."""
    wave1 = [
        {"name": "Чек", "number": str(1000 + i), "date": "2026-03-01", "amount": 100.0 + i, "file_id": None}
        for i in range(15)
    ]
    wave2 = [
        {
            "type": "Чек",
            "number": str(1000 + i),
            "date": "2026-03-01",
            "amount": 100.0 + i,
            "receipt_id": i + 1,
            "file_id": 500 + i,
            "source": "receipt",
        }
        for i in range(15)
    ]
    wave3 = [
        {"name": " чек ", "number": f" {1000 + i} ", "amount": 100.0 + i}
        for i in range(15)
    ]
    docs = wave1 + wave2 + wave3
    assert len(docs) == 45

    out = dedup(docs)
    assert len(out) == 15
    for i, d in enumerate(out):
        assert d["receipt_id"] == i + 1
        assert d["file_id"] == 500 + i
        assert d["type"] == "Чек"
        assert d["source"] == "receipt"
        assert d["name"] == "Чек"
        assert d["date"] == "2026-03-01"

    # Повторный прогон идемпотентен
    assert dedup(out) == out


def test_dedup_collapses_empty_number_by_receipt_id():
    docs = [
        {"type": "Чек", "number": "", "amount": 50.0, "receipt_id": 77, "file_id": None},
        {"type": "Чек", "number": "", "amount": 50.0, "receipt_id": 77, "file_id": 901, "source": "receipt", "name": "Чек", "date": "2026-04-01"},
        {"type": "Чек", "number": "", "amount": 50.0, "receipt_id": 78, "file_id": 902},
    ]
    out = dedup(docs)
    assert len(out) == 2
    assert out[0]["receipt_id"] == 77
    assert out[0]["file_id"] == 901
    assert out[0]["source"] == "receipt"
    assert out[0]["name"] == "Чек"
    assert out[0]["date"] == "2026-04-01"
    assert out[1]["receipt_id"] == 78


def test_dedup_keeps_distinct_receipt_ids_with_same_number_and_amount():
    docs = [
        {"type": "Чек", "number": "10", "amount": 500.0, "receipt_id": 1},
        {"name": "Чек", "number": "10", "amount": 500.0, "receipt_id": 2},
    ]
    out = dedup(docs)
    assert len(out) == 2


def test_find_receipt_doc_matches_legacy_name_without_receipt_id():
    docs = [
        {"name": "Чек", "number": "555", "date": "2026-05-01", "amount": 321.45, "file_id": None},
        {"type": "Чек", "number": "555", "date": "2026-05-01", "amount": 321.45, "receipt_id": 20},
    ]
    # Exact receipt_id wins over earlier legacy row
    found_20 = find_receipt_doc(docs, receipt_id=20, fd_num="555", amount=321.45)
    assert found_20 is docs[1]

    # Legacy row without receipt_id matches for a different receipt_id with matching number/amount
    found_10 = find_receipt_doc(docs, receipt_id=10, fd_num="555", amount=321.45)
    assert found_10 is docs[0]

    # Does not hijack row already bound to receipt_id=20 when searching for receipt_id=30
    docs_bound = [{"type": "Чек", "number": "555", "amount": 321.45, "receipt_id": 20}]
    assert find_receipt_doc(docs_bound, receipt_id=30, fd_num="555", amount=321.45) is None


class _FakeScalars:
    def __init__(self, items):
        self._items = items

    def all(self):
        return list(self._items)


class _FakeResult:
    def __init__(self, items=None, scalar_one_val=None):
        self._items = items or []
        self._scalar_one_val = scalar_one_val

    def scalars(self):
        return _FakeScalars(self._items)

    def scalar_one(self):
        return self._scalar_one_val

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None


class _FakeAsyncSession:
    def __init__(self, purchase: Purchase, receipts: list[PurchaseReceipt]):
        self.purchase = purchase
        self.receipts = receipts
        self.added = []
        self.committed = False
        self._next_file_id = 700

    async def get(self, model, pk):
        if model is Purchase and pk == self.purchase.id:
            return self.purchase
        return None

    async def execute(self, stmt):
        sql = str(stmt)
        if "FROM purchase_receipts" in sql:
            return _FakeResult(items=self.receipts)
        if "count(*)" in sql.lower() and "purchase_items" in sql:
            return _FakeResult(scalar_one_val=0)
        return _FakeResult(items=[])

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        for obj in self.added:
            if isinstance(obj, PurchaseFile) and not obj.id:
                self._next_file_id += 1
                obj.id = self._next_file_id

    async def commit(self):
        self.committed = True


@pytest.mark.asyncio
async def test_recompute_enriches_ui_stripped_doc_instead_of_duplicating(monkeypatch, tmp_path):
    """Если фронт/легаси оставил {'name': 'Чек', ...} без type и receipt_id,
    _recompute_from_receipts_core обновляет запись на месте и не плодит дубли."""
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))

    p = Purchase(
        id=901,
        purchase_method="advance",
        status="delivered",
        acceptance_docs=[
            {"name": "Чек", "number": "8801", "date": "2026-06-01", "amount": 250.0, "file_id": None},
            {"name": "Чек", "number": "8801", "date": "2026-06-01", "amount": 250.0, "file_id": None},
        ],
    )
    rcpt = PurchaseReceipt(
        id=42,
        purchase_id=p.id,
        fiscal_document_number=8801,
        total_sum=Decimal("250.00"),
        source="manual",
    )

    async def _fake_hash(pid, db):
        return "hash-1"

    async def _fake_dedup_items(pid, db):
        return {"deduplicated": 0}

    async def _fake_sync_ci(pid, purchase, db):
        return 0

    async def _fake_recalc(db, purchase, **kwargs):
        return None

    monkeypatch.setattr(rr_mod, "_compute_purchase_snapshot_hash", _fake_hash)
    monkeypatch.setattr(rr_mod, "_dedup_purchase_items_core", _fake_dedup_items)
    monkeypatch.setattr(rr_mod, "_sync_and_relink_contract_items", _fake_sync_ci)
    monkeypatch.setattr(rr_mod, "_render_receipt_png", lambda r: b"fake-png-bytes")
    import app.services.purchase_money_writer as pmw_mod
    monkeypatch.setattr(pmw_mod, "recalc_purchase_money", _fake_recalc)

    db = _FakeAsyncSession(p, [rcpt])
    res = await rr_mod._recompute_from_receipts_core(p.id, db, force=True)

    assert res["ok"] is True
    assert res["acceptance_docs_added"] == 0
    assert db.committed is True
    assert len(p.acceptance_docs) == 1
    doc = p.acceptance_docs[0]
    assert doc["receipt_id"] == 42
    assert doc["type"] == "Чек"
    assert doc["source"] == "receipt"
    assert doc["name"] == "Чек"
    assert doc["file_id"] == 701
