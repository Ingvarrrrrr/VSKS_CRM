"""Автоподбор бухгалтерских кодов позиций авансового отчёта (ОКПД2, КОСГУ, Счёт дебета).

Использует LLM МТС (OpenAI-compatible endpoint при наличии ключа в env) с
детерминированным fallback по ключевым словам + поиском ближайшего кода в
таблице `okpd2_codes`. Результат кэшируется в памяти по `(normalized_name, item_type)`.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Optional, Sequence

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.okpd2_code import Okpd2Code
from app.services.accounting_codes_catalog import (
    DEBIT_ACCOUNTS_CATALOG,
    KOSGU_CATALOG,
    normalize_code_str,
    normalize_debit_account,
    normalize_kosgu_code,
)
from app.services.item_types import normalize_item_type

logger = logging.getLogger(__name__)

_CODES_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_MAX_CACHE_SIZE = 4096

_TOKEN_RE = re.compile(r"[а-яёa-z0-9]{2,}", re.IGNORECASE)

# Правила детерминированного подбора (порядок от наиболее специфичных к общим).
# Формат: (stems, kosgu, debit_account, okpd2_search_terms)
_HEURISTIC_RULES: list[tuple[tuple[str, ...], str, str, tuple[str, ...]]] = [
    (
        ("бензин", "дизель", "топлив", "соляр", "гсм", "аи-92", "аи-95", "аи92", "аи95", "аи-98", "масло моторн", "нефтепродукт"),
        "343", "10.03", ("бензин", "топливо", "нефтепродукты"),
    ),
    (
        ("аптеч", "бинт", "пластыр", "антисептик", "лекарств", "перекис", "таблет", "жгут", "маска медицин"),
        "341", "10.01", ("лекарств", "медицинск", "перевязоч"),
    ),
    (
        ("вода", "бутилир", "кофе", "чай", "печень", "сахар", "продукт", "хлеб", "сок", "молоко", "обед", "завтрак", "ужин", "кейтеринг", "питан"),
        "342", "10.01", ("вода", "пищевые", "продукты"),
    ),
    (
        ("краск", "кист", "гвозд", "шуруп", "саморез", "цемент", "доск", "провод", "кабел", "розетк", "выключат", "герметик", "труб", "фитинг", "строительн"),
        "344", "10.08", ("строитель", "краски", "материалы"),
    ),
    (
        ("футболк", "куртк", "форм", "спецодежд", "жилет", "перчат", "полотен", "бель", "плед", "флаг", "одежд", "обув", "кепк"),
        "345", "10.10", ("одежда", "текстиль", "белье"),
    ),
    (
        ("запчаст", "фильтр", "колодк", "свеч", "ремен", "шин", "колес", "аккумулятор", "дворник", "стеклоочист"),
        "346", "10.05", ("части", "автомобил", "шины"),
    ),
    (
        ("ноутбук", "компьютер", "принтер", "мфу", "монитор", "сервер", "телевизор", "проектор", "генератор", "радиостанц", "кресл", "шкаф", "стол"),
        "310", "08.04", ("компьютер", "оборудование", "мебель"),
    ),
    (
        ("пакет", "однораз", "салфет", "стаканчик", "тарелк", "вилка однораз"),
        "349", "10.06", ("изделия пластмасс", "бумажные", "упаков"),
    ),
    (
        ("бумаг", "ручк", "карандаш", "маркер", "папк", "файл", "скреп", "тетрад", "блокнот", "конверт", "картридж", "тонер", "мыло", "порошок", "моющ", "батарей", "лампоч", "скотч", "клей", "канц"),
        "346", "10.06", ("бумага", "канцелярск", "принадлежности"),
    ),
    (
        ("билет", "авиа", "жд", "железнодорож", "проезд", "такси", "перевоз", "доставк", "курьер", "почт", "трансфер", "парков", "транспорт"),
        "222", "26", ("перевозки", "транспорт", "почтов"),
    ),
    (
        ("связ", "интернет", "мобильн", "сим-карт", "тариф", "телефон"),
        "221", "26", ("связи", "телекоммуникац"),
    ),
    (
        ("коммунальн", "электроэнерг", "водоснабж", "отоплен", "теплоэнерг"),
        "223", "26", ("энерг", "коммунальн"),
    ),
    (
        ("аренд", "наем", "наём"),
        "224", "26", ("аренда", "услуги"),
    ),
    (
        ("ремонт", "шиномонтаж", "мойк", "диагностик", "техобслуж", "обслуживан", "заправка картридж", "уборк", "клининг"),
        "225", "26", ("ремонт", "обслуживание"),
    ),
    (
        ("страхован", "осаго", "каско", "полис"),
        "227", "76.09", ("страхован",),
    ),
    (
        ("проживан", "гостиниц", "отел", "хостел", "размещен", "ночлег"),
        "226", "26", ("гостиниц", "проживани"),
    ),
    (
        ("печать", "полиграф", "баннер", "буклет", "листовк", "типограф", "монтаж", "настройк", "оформлен", "консультац"),
        "226", "26", ("печать", "полиграф", "услуги"),
    ),
]


def clear_accounting_codes_cache() -> None:
    """Сбрасывает in-memory кэш автоподбора кодов (удобно в тестах)."""
    _CODES_CACHE.clear()


def _norm_item_name(name: Optional[str]) -> str:
    return " ".join((name or "").strip().lower().split())


def _norm_item_kind(raw_type: Optional[str]) -> str:
    norm = normalize_item_type(raw_type)
    return "service" if norm in ("услуга", "работа") else "goods"


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


def _stem_ru(token: str) -> str:
    return token[:5] if len(token) > 5 else token


def _get_llm_config() -> tuple[Optional[str], str, str]:
    api_key = (
        os.getenv("MWS_API_KEY")
        or os.getenv("MTS_LLM_API_KEY")
        or os.getenv("MTS_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or ""
    ).strip() or None
    base_url = (
        os.getenv("MWS_BASE_URL")
        or os.getenv("MTS_LLM_BASE_URL")
        or os.getenv("OPENAI_BASE_URL")
        or "https://api.gpt.mws.ru/v1"
    ).strip().rstrip("/")
    model = (
        os.getenv("MWS_MODEL")
        or os.getenv("MTS_LLM_MODEL")
        or os.getenv("OPENAI_MODEL")
        or "mts-gpt"
    ).strip()
    return api_key, base_url, model


async def _call_mts_llm(item_name: str, item_kind: str) -> Optional[dict[str, Optional[str]]]:
    """Вызов OpenAI-compatible LLM МТС. При отсутствии ключа или ошибке -> None."""
    api_key, base_url, model = _get_llm_config()
    if not api_key:
        return None

    kosgu_list = ", ".join(f"{r['code']} ({r['name']})" for r in KOSGU_CATALOG)
    debit_list = ", ".join(f"{r['code']} ({r['name']})" for r in DEBIT_ACCOUNTS_CATALOG)
    kind_ru = "услуга/работа" if item_kind == "service" else "товар"

    system_msg = (
        "Ты бухгалтер бюджетного/НКО учреждения РФ. По названию позиции авансового отчёта "
        "подбери код ОКПД2, код КОСГУ (Приказ Минфина 209н) и счёт дебета (План счетов 94н). "
        "Ответь СТРОГО валидным JSON вида "
        '{"okpd2_code": "...", "kosgu_code": "...", "debit_account": "..."} без пояснений.'
    )
    user_msg = (
        f"Позиция: {item_name}\n"
        f"Тип: {kind_ru}\n"
        f"Доступные КОСГУ: {kosgu_list}\n"
        f"Доступные счета дебета: {debit_list}"
    )

    try:
        async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.1,
                    "messages": [
                        {"role": "system", "content": system_msg},
                        {"role": "user", "content": user_msg},
                    ],
                },
            )
            if resp.status_code != 200:
                logger.warning("MTS LLM HTTP %s: %s", resp.status_code, resp.text[:200])
                return None
            payload = resp.json()
            content = (
                payload.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )
            match = re.search(r"\{.*\}", content, re.DOTALL)
            raw_json = match.group(0) if match else content
            parsed = json.loads(raw_json)
            if not isinstance(parsed, dict):
                return None
            return {
                "okpd2_code": normalize_code_str(parsed.get("okpd2_code")),
                "kosgu_code": normalize_code_str(parsed.get("kosgu_code")),
                "debit_account": normalize_code_str(parsed.get("debit_account")),
            }
    except Exception as exc:
        logger.warning("MTS LLM call failed, using fallback: %s", exc)
        return None


def _heuristic_codes(item_name: str, item_kind: str) -> tuple[str, str, tuple[str, ...]]:
    """Детерминированный fallback: возвращает (kosgu_code, debit_account, okpd2_terms)."""
    lowered = _norm_item_name(item_name)
    for stems, kosgu, debit, okpd2_terms in _HEURISTIC_RULES:
        if any(stem in lowered for stem in stems):
            return kosgu, debit, okpd2_terms
    if item_kind == "service":
        return "226", "26", ("услуги",)
    return "346", "10.06", tuple(_tokenize(lowered)[:3])


async def _okpd2_exists(db: AsyncSession, code: str) -> bool:
    try:
        res = await db.execute(select(Okpd2Code.code).where(Okpd2Code.code == code).limit(1))
        return res.scalar_one_or_none() is not None
    except Exception:
        return False


async def _has_any_okpd2_rows(db: AsyncSession) -> bool:
    try:
        res = await db.execute(select(Okpd2Code.code).limit(1))
        return res.scalar_one_or_none() is not None
    except Exception:
        return False


async def _find_best_okpd2_in_db(
    db: AsyncSession,
    item_name: str,
    search_terms: Sequence[str] = (),
    llm_okpd2_hint: Optional[str] = None,
) -> Optional[str]:
    """Ищет ближайший реальный код ОКПД2 в таблице okpd2_codes по токенам и префиксу."""
    tokens = [_stem_ru(t) for t in _tokenize(item_name) if len(t) >= 3]
    for term in search_terms:
        st = _stem_ru(term.lower())
        if st and st not in tokens:
            tokens.append(st)

    prefix_hint = None
    if llm_okpd2_hint:
        parts = [p for p in llm_okpd2_hint.split(".") if p.isdigit()]
        if len(parts) >= 2:
            prefix_hint = f"{parts[0]}.{parts[1]}"
        elif parts:
            prefix_hint = parts[0]

    candidates: list[Okpd2Code] = []
    try:
        clauses = [func.lower(Okpd2Code.name).like(f"%{tok}%") for tok in tokens[:6]]
        if prefix_hint:
            clauses.append(Okpd2Code.code.like(f"{prefix_hint}%"))
        if clauses:
            stmt = select(Okpd2Code).where(or_(*clauses)).limit(60)
            candidates = list((await db.execute(stmt)).scalars().all())
        if not candidates:
            # Фолбэк на первые записи, если по ключевым словам ничего не нашлось
            candidates = list((await db.execute(select(Okpd2Code).order_by(Okpd2Code.code).limit(20))).scalars().all())
    except Exception:
        return None

    if not candidates:
        return None

    name_stems = {_stem_ru(t) for t in _tokenize(item_name)}
    hint_stems = {_stem_ru(t) for t in search_terms}
    best_code = None
    best_score = -1.0
    for row in candidates:
        row_stems = {_stem_ru(t) for t in _tokenize(row.name)}
        overlap = len(name_stems & row_stems) * 3.0 + len(hint_stems & row_stems) * 1.5
        if prefix_hint and row.code.startswith(prefix_hint):
            overlap += 2.0
        # Предпочитаем более детальные коды при равном совпадении
        score = overlap + min(len(row.code), 12) * 0.05
        if score > best_score:
            best_score = score
            best_code = row.code
    return best_code


async def resolve_accounting_codes_for_item(
    db: AsyncSession,
    item_name: str,
    item_type: Optional[str] = None,
) -> tuple[dict[str, Optional[str]], str]:
    """Подбирает и валидирует (okpd2_code, kosgu_code, debit_account) + возвращает provider."""
    norm_name = _norm_item_name(item_name)
    item_kind = _norm_item_kind(item_type)
    api_key_present = "llm" if _get_llm_config()[0] else "fb"
    cache_key = (norm_name, item_kind, api_key_present)

    cached = _CODES_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached["codes"]), cached["provider"]

    fb_kosgu, fb_debit, okpd2_terms = _heuristic_codes(item_name, item_kind)
    llm_raw = await _call_mts_llm(item_name, item_kind)
    provider = "mts_llm" if llm_raw is not None else "fallback"

    raw_okpd2 = (llm_raw or {}).get("okpd2_code")
    raw_kosgu = (llm_raw or {}).get("kosgu_code")
    raw_debit = (llm_raw or {}).get("debit_account")

    kosgu_code = normalize_kosgu_code(raw_kosgu) or fb_kosgu
    debit_account = normalize_debit_account(raw_debit) or fb_debit

    okpd2_code: Optional[str] = None
    has_okpd2_table = await _has_any_okpd2_rows(db)
    if has_okpd2_table:
        if raw_okpd2 and await _okpd2_exists(db, raw_okpd2):
            okpd2_code = raw_okpd2
        else:
            okpd2_code = await _find_best_okpd2_in_db(
                db, item_name, search_terms=okpd2_terms, llm_okpd2_hint=raw_okpd2,
            )
    elif raw_okpd2:
        okpd2_code = raw_okpd2[:32]

    result = {
        "okpd2_code": okpd2_code,
        "kosgu_code": kosgu_code,
        "debit_account": debit_account,
    }
    if len(_CODES_CACHE) >= _MAX_CACHE_SIZE:
        _CODES_CACHE.clear()
    _CODES_CACHE[cache_key] = {"codes": dict(result), "provider": provider}
    return result, provider


async def auto_fill_purchase_accounting_codes(
    db: AsyncSession,
    purchase: Any,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Проставляет бухгалтерские коды позициям закупки, уважая codes_locked_by_user."""
    items = list(getattr(purchase, "items", None) or [])
    updated_count = 0
    skipped_locked = 0
    providers_used: set[str] = set()

    for it in items:
        if getattr(it, "codes_locked_by_user", False) and not force:
            skipped_locked += 1
            continue

        codes, prov = await resolve_accounting_codes_for_item(
            db,
            getattr(it, "item_name", "") or "",
            getattr(it, "item_type", None),
        )
        providers_used.add(prov)
        it.okpd2_code = codes["okpd2_code"]
        it.kosgu_code = codes["kosgu_code"]
        it.debit_account = codes["debit_account"]
        if force:
            it.codes_locked_by_user = False
        updated_count += 1

    provider_out = "mts_llm" if "mts_llm" in providers_used else "fallback"
    return {
        "updated_count": updated_count,
        "skipped_locked": skipped_locked,
        "provider": provider_out,
        "items": [
            {
                "id": getattr(it, "id", None),
                "okpd2_code": getattr(it, "okpd2_code", None),
                "kosgu_code": getattr(it, "kosgu_code", None),
                "debit_account": getattr(it, "debit_account", None),
                "codes_locked_by_user": bool(getattr(it, "codes_locked_by_user", False)),
            }
            for it in items
        ],
    }
