# -*- coding: utf-8 -*-
"""Тесты CL-54: формат названия авансового отчёта (Субсидия -> Имя -> Сумма -> Предмет)
и SSOT «Кому возмещать» (Purchase.reimbursement_user_id) в документах и именах файлов.
"""
from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import unquote

import pytest
from docx import Document
from fastapi import HTTPException

from app.services.advance_title import (
    build_advance_wish_title,
    format_advance_filename_part,
    format_advance_title,
)
from app.services.documents.stages_finalize import finalize_response
from app.services.documents.stages_relations import resolve_initiator
from app.routers import accounting_codes as ac_router


class _FakeScalarResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def one_or_none(self):
        return self._rows[0] if self._rows else None


def test_format_advance_title_order_and_edge_cases():
    """Строгий порядок: Субсидия -> Имя -> Сумма -> Предмет; пустые/0/None без висячих разделителей."""
    full = format_advance_title("ФАДМ 2026", "Иванов Иван Иванович", Decimal("12559"), "Канцтовары")
    assert full == "ФАДМ 2026 — Иванов Иван Иванович — 12 559,00 ₽ — Канцтовары"

    # Проверка порядка позиций в строке
    assert (
        full.index("ФАДМ 2026")
        < full.index("Иванов Иван Иванович")
        < full.index("12 559,00 ₽")
        < full.index("Канцтовары")
    )

    # Копейки и float/int
    assert format_advance_title("Субсидия", "Петров П.П.", 1000.5, "Топливо") == (
        "Субсидия — Петров П.П. — 1 000,50 ₽ — Топливо"
    )

    # Частичные пустые поля / пробелы
    assert format_advance_title(None, "  Сидоров А.А.  ", 500, "   ") == "Сидоров А.А. — 500,00 ₽"
    assert format_advance_title("ФАДМ", None, None, "Доставка") == "ФАДМ — Доставка"

    # Нулевая, отрицательная и None сумма пропускаются
    assert format_advance_title("ФАДМ", "Иванов", 0, "Расходы") == "ФАДМ — Иванов — Расходы"
    assert format_advance_title("ФАДМ", "Иванов", Decimal("0.00"), "Расходы") == "ФАДМ — Иванов — Расходы"
    assert format_advance_title("ФАДМ", "Иванов", -5, "Расходы") == "ФАДМ — Иванов — Расходы"
    assert format_advance_title(None, "   ", None, "") == ""


def test_format_advance_filename_part_sanitizes_and_preserves_order():
    part = format_advance_filename_part(
        'ФАДМ "2026/1"',
        "Иванов И.И.",
        Decimal("12559"),
        "Канцтовары: бумага*?",
        max_len=120,
    )
    for bad in ('\\', '/', ':', '*', '?', '"', '<', '>', '|'):
        assert bad not in part
    assert "ФАДМ" in part
    assert "Иванов" in part
    assert "12_559,00" in part
    assert "Канцтовары" in part
    assert part.index("ФАДМ") < part.index("Иванов") < part.index("12_559,00") < part.index("Канцтовары")


@pytest.mark.asyncio
async def test_build_advance_wish_title_from_db_and_fallback():
    purchase = SimpleNamespace(
        id=77,
        registry_number="РЕЕ-2026-00077",
        subsidy_id=10,
        reimbursement_user_id=20,
        total_nmck=Decimal("12559.00"),
        subject="Хозяйственные товары",
    )

    class _FakeDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "from subsidies" in sql:
                return _FakeScalarResult(["ФАДМ 2026"])
            if "from users" in sql:
                return _FakeScalarResult([("Иванов Иван", "ivanov")])
            return _FakeScalarResult([])

    title = await build_advance_wish_title(_FakeDb(), purchase)
    assert title == "ФАДМ 2026 — Иванов Иван — 12 559,00 ₽ — Хозяйственные товары"

    empty_purchase = SimpleNamespace(
        id=88,
        registry_number="РЕЕ-2026-00088",
        subsidy_id=None,
        reimbursement_user_id=None,
        total_nmck=None,
        planned_total_price=None,
        contract_price=None,
        subject="",
    )
    fallback_title = await build_advance_wish_title(_FakeDb(), empty_purchase)
    assert fallback_title == "Возмещение по авансовому отчёту РЕЕ-2026-00088"


@pytest.mark.asyncio
async def test_resolve_initiator_advance_uses_reimbursement_user_id(monkeypatch):
    """Для авансового отчёта при initiator_id=None автоматически берётся p.reimbursement_user_id."""
    target_user = SimpleNamespace(
        id=55,
        username="reimbursed_user",
        full_name="Козлов Козьма Петрович",
        position="Специалист",
        department="Отдел МТО",
        org_id=1,
    )
    current_user = SimpleNamespace(id=1, role="employee", org_id=1)
    subsidy = SimpleNamespace(id=9, org_id=1)

    class _FakeDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "from subsidy_approvers" in sql:
                return _FakeScalarResult([])
            if "from users" in sql:
                return _FakeScalarResult([target_user])
            if "from user_organizations" in sql:
                return _FakeScalarResult([])
            return _FakeScalarResult([])

    adv_purchase = SimpleNamespace(purchase_method="advance", reimbursement_user_id=55)
    initiator = await resolve_initiator(_FakeDb(), current_user, None, subsidy, None, purchase=adv_purchase)
    assert initiator is not None
    assert initiator.full_name == "Козлов Козьма Петрович"
    assert initiator.user is target_user

    # Если reimbursement_user_id=None -> существующий fallback (None)
    adv_empty = SimpleNamespace(purchase_method="advance", reimbursement_user_id=None)
    assert await resolve_initiator(_FakeDb(), current_user, None, subsidy, None, purchase=adv_empty) is None

    # Для не-авансовой закупки reimbursement_user_id не подставляется
    single_purchase = SimpleNamespace(purchase_method="single", reimbursement_user_id=55)
    assert await resolve_initiator(_FakeDb(), current_user, None, subsidy, None, purchase=single_purchase) is None

    # Явный initiator_id по-прежнему проверяется через initiator_candidate_ids
    from app.services import service_note_initiators
    monkeypatch.setattr(service_note_initiators, "initiator_candidate_ids", AsyncMock(return_value={1}))
    with pytest.raises(HTTPException) as exc:
        await resolve_initiator(_FakeDb(), current_user, 999, subsidy, None, purchase=adv_purchase)
    assert exc.value.status_code == 403


def test_ao1_content_disposition_includes_subsidy_name_amount_subject():
    purchase = SimpleNamespace(
        id=15,
        purchase_number=312,
        purchase_method="advance",
        subject="Канцтовары для офиса",
        total_nmck=Decimal("12559.00"),
        subsidy=SimpleNamespace(name="ФАДМ 2026"),
        reimbursement_user=SimpleNamespace(full_name="Иванов Иван Иванович", username="ivanov"),
    )
    meta = {
        "subsidy_name": "ФАДМ 2026",
        "accountable_fio": "Иванов Иван Иванович",
    }
    headers = ac_router._ao1_content_disposition(purchase, "xlsx", meta=meta)
    cd = headers["Content-Disposition"]
    cd.encode("latin-1")
    decoded = unquote(cd.split("filename*=UTF-8''", 1)[1])

    assert decoded.startswith("АО-1_")
    assert decoded.endswith(".xlsx")
    assert "ФАДМ_2026" in decoded
    assert "Иванов_Иван_Иванович" in decoded
    assert "12_559,00" in decoded
    assert "Канцтовары_для_офиса" in decoded
    assert (
        decoded.index("ФАДМ_2026")
        < decoded.index("Иванов_Иван_Иванович")
        < decoded.index("12_559,00")
        < decoded.index("Канцтовары_для_офиса")
    )


def test_finalize_response_advance_filename_includes_all_four_parts():
    doc = Document()
    doc.add_paragraph("Тест")
    buf = BytesIO()
    doc.save(buf)

    purchase = SimpleNamespace(
        id=44,
        registry_number="РЕЕ-2026-00044",
        purchase_method="advance",
        subject="Расходные материалы",
        total_nmck=Decimal("3400.00"),
        reimbursement_user=SimpleNamespace(full_name="Смирнова Анна Сергеевна", username="smirnova"),
    )
    subsidy = SimpleNamespace(name="Субсидия Грант")

    _, _, headers = finalize_response(
        BytesIO(buf.getvalue()),
        purchase,
        44,
        "Служебная_записка_аванс",
        None,
        subsidy=subsidy,
    )
    cd = headers["Content-Disposition"]
    cd.encode("latin-1")
    decoded = unquote(cd.split("filename*=UTF-8''", 1)[1])

    assert decoded.startswith("Служебная_записка_аванс_")
    assert decoded.endswith(".docx")
    assert "Субсидия_Грант" in decoded
    assert "Смирнова_Анна_Сергеевна" in decoded
    assert "3_400,00" in decoded
    assert "Расходные_материалы" in decoded
    assert (
        decoded.index("Субсидия_Грант")
        < decoded.index("Смирнова_Анна_Сергеевна")
        < decoded.index("3_400,00")
        < decoded.index("Расходные_материалы")
    )
