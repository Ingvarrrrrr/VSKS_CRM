# -*- coding: utf-8 -*-
"""Тесты (CL-53): парсинг JSON ФНС «Проверка чеков», валидация/генерация QR и полный рендер PNG + PDF."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

import cv2
import fitz
import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt
from app.routers import purchase_receipts_import as pri
from app.services import receipts_recompute as rr_mod
from app.services.receipts_ffd import (
    NDS_LABEL_RU,
    QR_UNAVAILABLE_MSG,
    _build_qr_string,
    extract_receipt_ffd_data,
)
from app.services.receipts_parsing import _parse_dt, _parse_fns_json_receipt
from app.services.receipts_render import _render_receipt_pdf, _render_receipt_png


def _full_fns_receipt_payload() -> dict:
    return {
        "_id": "fns-doc-1",
        "metadata": {"receiveDate": "2026-12-10T14:35:12Z"},
        "ticket": {
            "document": {
                "receipt": {
                    "user": "ООО «Тестовый Поставщик»",
                    "userInn": "7704217370",
                    "retailPlace": "Магазин «Центральный»",
                    "retailPlaceAddress": "123112, г. Москва, Пресненская наб., д. 10, стр. 1",
                    "operationType": 2,
                    "requestNumber": 48,
                    "shiftNumber": 19,
                    "dateTime": "2026-12-10T14:35:12+03:00",
                    "operator": "Смирнова А.В.",
                    "operatorInn": "770100000001",
                    "fiscalDocumentFormatVer": 2,  # 1.05 — проверяем отсутствие хардкода 1.2
                    "appliedTaxationType": 4,       # УСН доход-расход
                    "kktRegId": "0001234567009876",
                    "fiscalDriveNumber": "9999078900001234",
                    "fiscalDocumentNumber": 775,
                    "fiscalSign": 2948103451.0,
                    "fnsSite": "www.nalog.gov.ru",
                    "senderAddress": "noreply@ofd-test.ru",
                    "buyerAddress": "buyer@example.com",
                    "internetSign": 1,
                    "machineNumber": "АВТ-07",
                    "totalSum": 355000,
                    "cashTotalSum": 50000,
                    "ecashTotalSum": 200000,
                    "prepaidSum": 50000,
                    "creditSum": 30000,
                    "provisionSum": 25000,
                    "nds22": 18033,
                    "nds20": 16667,
                    "nds10": 9091,
                    "nds7": 654,
                    "nds5": 476,
                    "nds0": 10000,
                    "ndsNo": 20000,
                    "items": [
                        {
                            "name": "Бумага офисная А4",
                            "price": 50000,
                            "quantity": 2,
                            "sum": 100000,
                            "nds": 1,
                            "ndsSum": 16667,
                            "productType": 1,
                            "paymentType": 4,
                            "measure": 0,
                        },
                        {
                            "name": "Доставка курьером",
                            "price": 122000,
                            "quantity": 1,
                            "sum": 122000,
                            "nds": 11,
                            "ndsSum": 22000,
                            "productType": 4,
                            "paymentType": 4,
                        },
                        {
                            "name": "Канцелярский набор без НДС",
                            "price": 133000,
                            "quantity": 1,
                            "sum": 133000,
                            "nds": 6,
                            "productType": 1,
                            "paymentType": 1,
                            "unit": "компл.",
                        },
                    ],
                }
            }
        },
    }


def test_parse_fns_json_wrappers_dates_sums_and_fiscal_sign():
    # 1. ticket.document.receipt с float fiscalSign, operationType=2, ISO с секундами и ndsSum из тегов
    payload = _full_fns_receipt_payload()
    parsed = _parse_fns_json_receipt(payload)
    assert parsed["fiscal_drive_number"] == "9999078900001234"
    assert parsed["fiscal_document_number"] == 775
    assert parsed["fiscal_sign"] == "2948103451"  # без .0!
    assert parsed["receipt_datetime"] == datetime(2026, 12, 10, 14, 35, 12)
    assert parsed["total_sum"] == Decimal("3550.00")
    assert parsed["cash_sum"] == Decimal("500.00")
    assert parsed["ecash_sum"] == Decimal("2000.00")
    assert parsed["prepaid_sum"] == Decimal("500.00")
    assert parsed["taxation_type"] == 4
    assert parsed["nds_sum"] == Decimal("449.21")  # 180.33 + 166.67 + 90.91 + 6.54 + 4.76
    assert parsed["items"][1]["vat_rate"] == "22%"
    assert parsed["items"][2]["vat_rate"] == "Без НДС"

    # 2. proverkacheka.data.json обёртка + fiscalDocumentSign + totalSum в рублях с точкой
    pv_wrapped = {
        "qr": "t=20261211T0915&s=150.50&fn=9999078900001234&i=12&fp=888777666&n=1",
        "proverkacheka": {
            "data": {
                "json": {
                    "fiscalDriveNumber": "9999 0789 0000 1234",
                    "fiscalDocumentNumber": 12.0,
                    "fiscalDocumentSign": "888777666.0",
                    "dateTime": "2026-12-11T09:15",
                    "totalSum": "150.50",
                    "user": "ИП Петров",
                    "userInn": "7701000002",
                    "items": [{"name": "Ручка", "price": 15050, "quantity": 1, "sum": 15050, "nds": 7}],
                }
            }
        },
    }
    parsed_pv = _parse_fns_json_receipt(pv_wrapped)
    assert parsed_pv["fiscal_drive_number"] == "9999078900001234"
    assert parsed_pv["fiscal_document_number"] == 12
    assert parsed_pv["fiscal_sign"] == "888777666"
    assert parsed_pv["receipt_datetime"] == datetime(2026, 12, 11, 9, 15)
    assert parsed_pv["total_sum"] == Decimal("150.50")
    assert parsed_pv["items"][0]["vat_rate"] == "5%"

    # 3. Unix timestamp (int / str) + ISO без секунд
    assert _parse_dt("2026-12-01T10:15") == datetime(2026, 12, 1, 10, 15)
    assert _parse_dt("1733050000") == datetime.fromtimestamp(1733050000)


@pytest.mark.asyncio
async def test_import_receipt_json_supports_array_and_tickets_wrapper(monkeypatch):
    import app.services.contractor_lookup as _cl
    from tests.test_purchase_receipts_import import _DummyUploadFile, _InMemoryImportDB

    async def _no_egrul(_inn, **kwargs):
        return None

    monkeypatch.setattr(_cl, "fetch_egrul_row", _no_egrul)

    purchase = Purchase(id=701, item_name="Закупка JSON", purchase_method="single", status="planned")
    db = _InMemoryImportDB(purchase)
    entry = _full_fns_receipt_payload()
    upload = _DummyUploadFile("check_array.json", json.dumps([entry], ensure_ascii=False).encode("utf-8"))

    res = await pri.import_receipt_json(purchase_id=purchase.id, file=upload, db=db, _=SimpleNamespace(id=1))
    assert len(res) == 1
    saved = db.receipts[0]
    assert saved.fiscal_drive_number == "9999078900001234"
    assert saved.fiscal_document_number == 775
    assert saved.fiscal_sign == "2948103451"
    assert saved.total_sum == Decimal("3550.00")
    assert saved.raw_json == entry


def test_build_qr_string_priority_fallback_and_strict_validation():
    # 1. Приоритет исходной строки raw_json['qr'] с нормализацией
    r_qr = SimpleNamespace(
        fiscal_drive_number=None,
        fiscal_document_number=None,
        fiscal_sign=None,
        receipt_datetime=None,
        total_sum=None,
        raw_json={"qr": "t=20261210T143512&s=3550&fn=9999078900001234&i=775&fp=2948103451.0&n=2"},
    )
    assert _build_qr_string(r_qr) == "t=20261210T143512&s=3550.00&fn=9999078900001234&i=775&fp=2948103451&n=2"

    # 2. Fallback в распакованный raw_json (копия субсидии с NULL-колонками и totalSum в копейках)
    r_copy = SimpleNamespace(
        fiscal_drive_number=None,
        fiscal_document_number=None,
        fiscal_sign=None,
        receipt_datetime=None,
        total_sum=None,
        raw_json=_full_fns_receipt_payload(),
    )
    assert _build_qr_string(r_copy) == "t=20261210T143512&s=3550.00&fn=9999078900001234&i=775&fp=2948103451&n=2"

    # 3. Из колонок (без секунд -> YYYYMMDDTHHMM)
    r_cols = SimpleNamespace(
        fiscal_drive_number="7281440500123456",
        fiscal_document_number=412,
        fiscal_sign="2948103451",
        receipt_datetime=datetime(2026, 5, 13, 14, 25, 0),
        total_sum=Decimal("3000.00"),
        raw_json={},
    )
    assert _build_qr_string(r_cols) == "t=20260513T1425&s=3000.00&fn=7281440500123456&i=412&fp=2948103451&n=1"

    # 4. Недостаточно реквизитов или невалидный FN (<16 цифр) -> пустая строка, НЕ битый QR!
    r_bad_fn = SimpleNamespace(
        fiscal_drive_number="777",
        fiscal_document_number=10,
        fiscal_sign="12345",
        receipt_datetime=datetime(2026, 5, 13, 14, 25),
        total_sum=Decimal("100.00"),
        raw_json={},
    )
    assert _build_qr_string(r_bad_fn) == ""

    r_no_fp = SimpleNamespace(
        fiscal_drive_number="7281440500123456",
        fiscal_document_number=10,
        fiscal_sign=None,
        receipt_datetime=datetime(2026, 5, 13, 14, 25),
        total_sum=Decimal("100.00"),
        raw_json={},
    )
    assert _build_qr_string(r_no_fp) == ""


def test_png_and_pdf_qr_decodable_crisp_and_contain_all_ffd_fields():
    payload = _full_fns_receipt_payload()
    parsed = _parse_fns_json_receipt(payload)
    r = SimpleNamespace(id=501, raw_json=payload, **{k: v for k, v in parsed.items() if k != "items"})
    expected_qr = _build_qr_string(r)
    assert expected_qr == "t=20261210T143512&s=3550.00&fn=9999078900001234&i=775&fp=2948103451&n=2"

    # ── PNG: реальный декодер cv2 + отсутствие полутонов на QR-модулях ──
    png_bytes = _render_receipt_png(r)
    pil_img = Image.open(BytesIO(png_bytes)).convert("RGB")
    arr_bgr = np.array(pil_img)[:, :, ::-1].copy()
    detector = cv2.QRCodeDetector()
    decoded_png, points, _ = detector.detectAndDecode(arr_bgr)
    assert decoded_png == expected_qr
    assert points is not None

    # Проверяем QR-область (включая quiet zone): только чистые (0,0,0) и (255,255,255), без размытия!
    pts = points[0]
    x0 = max(0, int(np.floor(pts[:, 0].min())))
    y0 = max(0, int(np.floor(pts[:, 1].min())))
    x1 = min(pil_img.width, int(np.ceil(pts[:, 0].max())))
    y1 = min(pil_img.height, int(np.ceil(pts[:, 1].max())))
    assert (x1 - x0) >= 180 and (y1 - y0) >= 180
    qr_crop = np.array(pil_img)[y0:y1, x0:x1]
    unique_channels = np.unique(qr_crop)
    assert set(unique_channels.tolist()) <= {0, 255}, f"Обнаружены серые полутона в QR: {unique_channels}"

    # Проверяем quiet zone вокруг QR (border=4 -> >= 24px при box_size=6;
    # pts от cv2 может захватывать крайние чёрные модули, поэтому отступаем 3px от pts)
    img_np = np.array(pil_img)
    assert np.all(img_np[max(0, y0 - 16):max(0, y0 - 3), x0:x1] == 255)
    assert np.all(img_np[min(pil_img.height, y1 + 3):min(pil_img.height, y1 + 16), x0:x1] == 255)
    assert np.all(img_np[y0:y1, max(0, x0 - 16):max(0, x0 - 3)] == 255)
    assert np.all(img_np[y0:y1, min(pil_img.width, x1 + 3):min(pil_img.width, x1 + 16)] == 255)

    # ── PDF: реальный декодер через fitz + наличие ВСЕХ полей ФФД в тексте ──
    pdf_bytes = _render_receipt_pdf(r)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    page = doc[0]
    pdf_text = page.get_text()
    pix = page.get_pixmap(dpi=200, alpha=False)
    pdf_arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)[:, :, ::-1].copy()
    decoded_pdf, _, _ = detector.detectAndDecode(pdf_arr)
    assert decoded_pdf == expected_qr

    for expected_substr in (
        "ООО «Тестовый Поставщик»",
        "7704217370",
        "Магазин «Центральный»",
        "Пресненская наб.",
        "ВОЗВРАТ ПРИХОДА",
        "версия ФФД 1.05",
        "Чек № 48",
        "Смена № 19",
        "Смирнова А.В.",
        "770100000001",
        "Бумага офисная А4",
        "2 шт.",
        "Доставка курьером",
        "НДС 22%",
        "1 компл.",
        "3550.00",
        "Наличными",
        "500.00",
        "Безналичными",
        "2000.00",
        "Предоплата (аванс)",
        "Постоплата (кредит)",
        "300.00",
        "Встречное предоставление",
        "250.00",
        "Сумма НДС 22%",
        "180.33",
        "Сумма НДС 20%",
        "Сумма НДС 10%",
        "Сумма НДС 7%",
        "Сумма НДС 5%",
        "Сумма без НДС",
        "УСН доход-расход",
        "0001234567009876",
        "9999078900001234",
        "775",
        "2948103451",
        "www.nalog.gov.ru",
        "noreply@ofd-test.ru",
        "buyer@example.com",
        "Признак расчёта в «Интернет»: Да",
        "АВТ-07",
    ):
        assert expected_substr in pdf_text, f"В PDF не найдено поле ФФД: {expected_substr!r}"

    # Проверка всех кодов НДС 1..12 в таблице и SSOT
    assert set(NDS_LABEL_RU.keys()) == set(range(1, 13))
    assert NDS_LABEL_RU[11] == "НДС 22%"
    assert NDS_LABEL_RU[12] == "НДС 22/122"
    assert extract_receipt_ffd_data(r)["ffd_version"] == "1.05"


def test_missing_fiscal_data_shows_notice_instead_of_broken_qr():
    r_incomplete = SimpleNamespace(
        id=99,
        fiscal_drive_number="9999078900001234",
        fiscal_document_number=10,
        fiscal_sign=None,
        receipt_datetime=datetime(2026, 12, 10, 12, 0),
        total_sum=Decimal("100.00"),
        raw_json={"items": [{"name": "Тест", "price": 10000, "quantity": 1, "sum": 10000, "nds": 6}]},
    )
    png_bytes = _render_receipt_png(r_incomplete)
    pil_img = Image.open(BytesIO(png_bytes)).convert("RGB")
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(np.array(pil_img)[:, :, ::-1].copy())
    assert decoded == ""

    pdf_bytes = _render_receipt_pdf(r_incomplete)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    assert QR_UNAVAILABLE_MSG in doc[0].get_text()


@pytest.mark.asyncio
async def test_recompute_regenerates_stale_receipt_png_without_duplicates(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    old_path = tmp_path / "901" / "check_775.png"
    old_path.parent.mkdir(parents=True, exist_ok=True)
    old_path.write_bytes(b"old-broken-png")

    payload = _full_fns_receipt_payload()
    parsed = _parse_fns_json_receipt(payload)
    p = Purchase(
        id=901,
        purchase_method="advance",
        status="delivered",
        acceptance_docs=[
            {"type": "Чек", "number": "775", "date": "2026-12-10", "amount": 3550.0, "receipt_id": 42, "file_id": 700}
        ],
    )
    rcpt = PurchaseReceipt(
        id=42,
        purchase_id=p.id,
        raw_json=payload,
        source="json_import",
        **{k: v for k, v in parsed.items() if k != "items"},
    )
    old_pf = PurchaseFile(
        id=700,
        purchase_id=p.id,
        filename="check_775.png",
        filepath=str(old_path),
        file_type="acceptance_doc",
        content_hash="stale-hash",
    )

    class _Res:
        def __init__(self, rows): self._rows = rows
        def scalar_one(self): return self._rows[0] if self._rows else 0
        def scalar_one_or_none(self): return self._rows[0] if self._rows else None
        def scalars(self): return self
        def all(self): return list(self._rows)

    class _FakeDB:
        def __init__(self):
            self.files, self.deleted_files, self.next_id, self.committed = {700: old_pf}, [], 701, False
        async def get(self, model, pk):
            return p if (model is Purchase and pk == p.id) else (self.files.get(pk) if model is PurchaseFile else None)
        def add(self, obj):
            if isinstance(obj, PurchaseFile):
                obj.id = self.next_id; self.next_id += 1; self.files[obj.id] = obj
        async def delete(self, obj):
            if isinstance(obj, PurchaseFile):
                self.files.pop(obj.id, None); self.deleted_files.append(obj.id)
        async def flush(self): return None
        async def commit(self): self.committed = True
        async def execute(self, stmt):
            sql = str(stmt)
            if "count(" in sql.lower(): return _Res([1])
            if "FROM purchase_receipts" in sql: return _Res([rcpt])
            if "FROM purchase_files" in sql:
                hp = next((v for k, v in stmt.compile().params.items() if "content_hash" in k), None)
                return _Res([f for f in self.files.values() if f.content_hash == hp] if hp is not None else list(self.files.values()))
            return _Res([])

    async def _fake_hash(pid, db): return "new-hash"
    async def _fake_dedup(pid, db): return {"deduplicated": 0}
    async def _fake_sync_ci(pid, purchase, db): return 0
    async def _fake_recalc(db, purchase, **kwargs): return None

    monkeypatch.setattr(rr_mod, "_compute_purchase_snapshot_hash", _fake_hash)
    monkeypatch.setattr(rr_mod, "_dedup_purchase_items_core", _fake_dedup)
    monkeypatch.setattr(rr_mod, "_sync_and_relink_contract_items", _fake_sync_ci)
    import app.services.purchase_money_writer as pmw_mod
    monkeypatch.setattr(pmw_mod, "recalc_purchase_money", _fake_recalc)

    db = _FakeDB()
    res = await rr_mod._recompute_from_receipts_core(p.id, db, force=True)
    assert res["ok"] is True and res["acceptance_docs_added"] == 0 and res["files_attached"] == 1
    assert len(p.acceptance_docs) == 1 and p.acceptance_docs[0]["file_id"] == 701
    assert 700 in db.deleted_files and old_path.exists()
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(np.array(Image.open(old_path).convert("RGB"))[:, :, ::-1].copy())
    assert decoded == _build_qr_string(rcpt)


def test_amounts_receipt_nds_2026_and_item_name_cr_cleanup():
    """Поддержка блока ФФД 2026 `amountsReceiptNds.amountsNds` (nds=11/7/12) и очистка \\r/\\n в названиях."""
    from app.services.receipts_parsing import _extract_items

    payload = {
        "ticket": {"document": {"receipt": {
            "user": "АО «РТК»", "userInn": "7709356049", "operationType": 1, "fiscalDocumentFormatVer": 4,
            "dateTime": "2026-09-23T18:44:00", "fiscalDriveNumber": "7380440801462129",
            "fiscalDocumentNumber": 2454, "fiscalSign": 258211342, "totalSum": 180000, "ecashTotalSum": 180000, "nds0": 0,
            "amountsReceiptNds": {"amountsNds": [{"nds": 11, "ndsSum": 27897}, {"nds": 7, "ndsSum": 411}, {"nds": 12, "ndsSum": 30180}]},
            "items": [
                {"name": "\rSIM МТС /РФ", "nds": 11, "price": 0, "quantity": 1, "sum": 0},
                {"name": "\rТариф МТС\r\n\"Для ноутбука\"\n", "nds": 7, "price": 10000, "quantity": 1, "sum": 10000},
            ],
        }}}
    }

    parsed = _parse_fns_json_receipt(payload)
    assert parsed["nds_sum"] == Decimal("584.88")
    assert parsed["items"][0]["name"] == "SIM МТС /РФ" and parsed["items"][1]["name"] == 'Тариф МТС "Для ноутбука"'
    extracted_items = _extract_items(payload)
    assert extracted_items[0]["name"] == "SIM МТС /РФ" and extracted_items[1]["name"] == 'Тариф МТС "Для ноутбука"'

    r = SimpleNamespace(id=777, raw_json=payload, **{k: v for k, v in parsed.items() if k != "items"})
    ffd = extract_receipt_ffd_data(r)
    assert ffd["vat_breakdown"] == [("Сумма НДС 22%", 278.97), ("Сумма НДС 5%", 4.11), ("Сумма НДС 22/122", 301.80)]
    assert ffd["items"][0]["name"] == "SIM МТС /РФ" and ffd["items"][1]["name"] == 'Тариф МТС "Для ноутбука"'

    png_bytes = _render_receipt_png(r)
    assert len(png_bytes) > 1000
    decoded_png, _, _ = cv2.QRCodeDetector().detectAndDecode(np.array(Image.open(BytesIO(png_bytes)).convert("RGB"))[:, :, ::-1].copy())
    assert decoded_png == _build_qr_string(r)

    pdf_text = fitz.open(stream=_render_receipt_pdf(r), filetype="pdf")[0].get_text()
    assert "\r" not in pdf_text
    for expected in ("SIM МТС /РФ", 'Тариф МТС "Для ноутбука"', "Сумма НДС 22%", "278.97", "Сумма НДС 5%", "4.11", "Сумма НДС 22/122", "301.80"):
        assert expected in pdf_text
