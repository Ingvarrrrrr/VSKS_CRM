# -*- coding: utf-8 -*-
"""Тесты классификатора позиций Ozon/СДЭК/насосов, порога эмбеддера и пословного сбора кандидатов ОКПД2."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from app.models.okpd2_code import Okpd2Code
from app.services import advance_accounting_codes as ac_service
from app.services.advance_accounting_rules import (
    OKPD2_GENERIC_WORDS,
    heuristic_codes,
    is_generic_okpd2_token,
)
from app.services.item_types import infer_item_type_from_name


class _FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


def test_pickup_cdek_pump_classification_and_embedder_threshold(monkeypatch):
    """Реальные кейсы Ozon/СДЭК/насосы + порог уверенности эмбеддера < 0.55 + пословный сбор кандидатов."""
    assert infer_item_type_from_name("Обработка заказа в пункте выдачи", "товар") == "service"
    assert infer_item_type_from_name("Аванс по накладной №10321594794", "товар") == "service"
    assert infer_item_type_from_name("Выдача заказа в ПВЗ", None) == "service"
    assert infer_item_type_from_name("Циркуляционный насос 20 Вт, 13.5 л/мин, 5 м", None) == "goods"
    assert infer_item_type_from_name("Замок накладной", None) == "goods"

    for w in ("обработк", "выдач", "пункт", "заказ"):
        assert w in OKPD2_GENERIC_WORDS
    for form in ("обработка", "обработке", "выдачи", "пункте", "заказа"):
        assert is_generic_okpd2_token(form)

    k_pick, d_pick, p_pick, _ = heuristic_codes("Обработка заказа в пункте выдачи", "service")
    assert k_pick in ("222", "226") and d_pick == "26" and "53.20" in p_pick and "52.29" in p_pick

    k_cdek, d_cdek, p_cdek, _ = heuristic_codes("Аванс по накладной №10321594794", "service")
    assert k_cdek in ("222", "226") and d_cdek == "26" and "53.20" in p_cdek

    k_pump, d_pump, p_pump, _ = heuristic_codes("Циркуляционный насос 20 Вт, 13.5 л/мин, 5 м", "goods")
    assert k_pump == "346" and d_pump in ("10.05", "10.09") and "28.13" in p_pump

    k_pipe, d_pipe, p_pipe, _ = heuristic_codes("Труба стальная водогазопроводная", "goods")
    assert k_pipe == "344" and d_pipe == "10.08" and "28.13" not in p_pipe

    ac_service.clear_accounting_codes_cache()
    monkeypatch.delenv("MWS_API_KEY", raising=False)
    monkeypatch.delenv("MTS_LLM_API_KEY", raising=False)
    monkeypatch.delenv("MTS_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    weak_row = Okpd2Code(code="96.09.19.128", name="Нарезке стекла и зеркал", section="S")

    class _WeakDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "where" not in sql and "from okpd2_codes" in sql:
                return _FakeResult([weak_row.code])
            return _FakeResult([weak_row])

    monkeypatch.setattr(ac_service, "_is_mts_embedder_active", lambda: True)
    monkeypatch.setattr(
        ac_service,
        "_find_okpd2_candidates",
        AsyncMock(return_value=([(weak_row, 0.54)], True)),
    )
    res_low, prov_low = asyncio.run(
        ac_service.resolve_accounting_codes_for_item(_WeakDb(), "Неизвестная штуковина", "товар")
    )
    assert prov_low == "mts_embedder"
    assert res_low["okpd2_code"] is None

    # Сбор кандидатов ОКПД2 идёт по ВСЕМ значимым словам фразы (не только по первому слову)
    monkeypatch.undo()
    seen_word_queries: list[str] = []
    tail_row = Okpd2Code(code="28.13.14.110", name="Насосы центробежные подачи жидкостей прочие", section="C")
    noise_rows = [
        Okpd2Code(code=f"99.00.00.{100 + i:03d}", name=f"Изделие первичное тестовое {i}", section="C")
        for i in range(30)
    ]

    class _PerWordDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            params = stmt.compile().params
            like_vals = [str(v).strip("%").lower() for v in params.values() if isinstance(v, str)]
            word_vals = [v for v in like_vals if v and not v[0].isdigit()]
            if len(word_vals) == 1 and " or " not in sql:
                seen_word_queries.append(word_vals[0])
                if word_vals[0] == "насос":
                    return _FakeResult([tail_row])
                return _FakeResult(noise_rows[:25])
            return _FakeResult([])

    cands, _ = asyncio.run(
        ac_service._find_okpd2_candidates(
            _PerWordDb(),
            "Первичное тестовое зелёное металлическое изделие циркуляционный насос",
            "goods",
        )
    )
    assert "циркул" in seen_word_queries
    assert "насос" in seen_word_queries
    assert any(row.code == "28.13.14.110" for row, _ in cands)
