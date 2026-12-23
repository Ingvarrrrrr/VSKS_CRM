"""Автоподбор бухгалтерских кодов позиций авансового отчёта (ОКПД2, КОСГУ, Счёт дебета).

Использует LLM МТС (OpenAI-compatible endpoint при наличии ключа в env) с
детерминированным fallback по ключевым словам + релевантному поиску в таблице
`okpd2_codes` (без мусорных совпадений по стоп-словам и без слепого отката
на `01.*`/`02.*`). Результат кэшируется в памяти по `(normalized_name, item_kind, mode)`.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Optional, Sequence

import httpx
from sqlalchemy import and_, or_, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.okpd2_code import Okpd2Code
from app.services.accounting_codes_catalog import (
    DEBIT_ACCOUNTS_CATALOG,
    KOSGU_CATALOG,
    normalize_code_str,
    normalize_debit_account,
    normalize_kosgu_code,
)
from app.services.advance_accounting_rules import (
    heuristic_codes,
    is_kosgu_compatible_with_kind,
    norm_ru,
    stem_ru,
    tokenize_ru,
)
from app.services.item_types import (
    infer_item_type_from_name,
    item_type_db_label,
    normalize_item_type,
)

logger = logging.getLogger(__name__)

_CODES_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_MAX_CACHE_SIZE = 4096

_AGRO_FOREST_PREFIXES = ("01.", "02.", "03.")
_AGRO_TOKENS = frozenset({
    "зерн", "пшениц", "ячмен", "кукуруз", "боб", "соев", "семен", "растен",
    "овощ", "фрукт", "скот", "молок", "мяс", "рыб", "бревн", "древесин",
    "лес", "саженц", "посев", "корм", "удобрен", "сельскохоз",
})


def clear_accounting_codes_cache() -> None:
    """Сбрасывает in-memory кэш автоподбора кодов (удобно в тестах)."""
    _CODES_CACHE.clear()


def _norm_item_kind(raw_type: Optional[str]) -> str:
    s = (raw_type or "").strip().lower()
    if s in ("service", "services", "услуга", "работа"):
        return "service"
    if s in ("goods", "товар"):
        return "goods"
    norm = normalize_item_type(raw_type)
    return "service" if norm in ("услуга", "работа") else "goods"


def _has_agro_context(item_name: str) -> bool:
    low = norm_ru(item_name)
    return any(tok in low for tok in _AGRO_TOKENS)


def _is_okpd2_sane_for_item(code: str, name: str, item_name: str, item_kind: str) -> bool:
    """Отсекает явный мусор: с/х бобы/бревна для не-с/х позиций и услуги для товаров."""
    if code.startswith(_AGRO_FOREST_PREFIXES) and not _has_agro_context(item_name):
        return False
    low_name = norm_ru(name)
    if item_kind == "goods" and low_name.startswith(("услуги ", "работы ")):
        return False
    return True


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


async def _find_okpd2_candidates(
    db: AsyncSession,
    item_name: str,
    item_kind: str,
    search_terms: Sequence[str] = (),
    prefix_hints: Sequence[str] = (),
    llm_okpd2_hint: Optional[str] = None,
    limit: int = 15,
) -> list[tuple[Okpd2Code, float]]:
    """Ищет и ранжирует кандидатов из `okpd2_codes` по значимым корням и префиксам."""
    name_tokens = tokenize_ru(item_name, min_len=4)
    head_stems = [stem_ru(t) for t in name_tokens[:3]]
    all_name_stems = [stem_ru(t) for t in name_tokens]
    rule_stems = [stem_ru(t) for t in search_terms if len(t) >= 4]

    search_stems: list[str] = []
    for st in head_stems + rule_stems + all_name_stems:
        if len(st) >= 4 and st not in search_stems:
            search_stems.append(st)

    all_prefixes: list[str] = [p for p in prefix_hints if p]
    if llm_okpd2_hint:
        parts = [p for p in llm_okpd2_hint.split(".") if p.isdigit()]
        if len(parts) >= 2:
            hp = f"{parts[0]}.{parts[1]}"
            if hp not in all_prefixes:
                all_prefixes.append(hp)
        elif parts and parts[0] not in all_prefixes:
            all_prefixes.append(parts[0])

    has_agro = _has_agro_context(item_name)
    candidates_map: dict[str, Okpd2Code] = {}
    try:
        if all_prefixes:
            pref_clauses = [Okpd2Code.code.like(f"{p}%") for p in all_prefixes[:6]]
            stmt_pref = select(Okpd2Code).where(or_(*pref_clauses)).order_by(Okpd2Code.code).limit(80)
            for row in (await db.execute(stmt_pref)).scalars().all():
                candidates_map[row.code] = row

        if len(search_stems) >= 2:
            and_clauses = [func.lower(Okpd2Code.name).like(f"%{st}%") for st in search_stems[:2]]
            if not has_agro:
                and_clauses.extend([
                    ~Okpd2Code.code.like("01.%"),
                    ~Okpd2Code.code.like("02.%"),
                    ~Okpd2Code.code.like("03.%"),
                ])
            stmt_and = select(Okpd2Code).where(and_(*and_clauses)).limit(40)
            for row in (await db.execute(stmt_and)).scalars().all():
                candidates_map[row.code] = row

        if search_stems:
            or_clauses = [func.lower(Okpd2Code.name).like(f"%{st}%") for st in search_stems[:6]]
            stmt_or = select(Okpd2Code).where(or_(*or_clauses))
            if not has_agro:
                stmt_or = stmt_or.where(
                    ~Okpd2Code.code.like("01.%"),
                    ~Okpd2Code.code.like("02.%"),
                    ~Okpd2Code.code.like("03.%"),
                )
            for row in (await db.execute(stmt_or.limit(80))).scalars().all():
                candidates_map[row.code] = row
    except Exception as exc:
        logger.warning("okpd2 candidate lookup failed: %s", exc)
        return []

    if not candidates_map:
        return []

    name_stem_set = set(all_name_stems)
    head_stem_set = set(head_stems)
    rule_stem_set = set(rule_stems)

    scored: list[tuple[Okpd2Code, float]] = []
    for row in candidates_map.values():
        if not has_agro and row.code.startswith(_AGRO_FOREST_PREFIXES):
            continue
        row_tokens = tokenize_ru(row.name, min_len=4, keep_stopwords=False)
        row_stems = {stem_ru(t) for t in row_tokens}
        row_low = norm_ru(row.name)

        if item_kind == "goods" and row_low.startswith(("услуги ", "работы ")):
            continue
        if item_kind == "service" and getattr(row, "section", None) in ("A", "B") and not has_agro:
            continue

        head_hits = sum(1 for st in head_stem_set if st in row_stems or st in row_low)
        name_hits = sum(1 for st in name_stem_set if st in row_stems or st in row_low)
        rule_hits = sum(1 for st in rule_stem_set if st in row_stems or st in row_low)

        pref_bonus = 0.0
        for idx, pref in enumerate(prefix_hints):
            if row.code.startswith(pref):
                pref_bonus = max(pref_bonus, 6.0 - idx * 0.6)
        if llm_okpd2_hint and row.code.startswith(llm_okpd2_hint.split(".")[0]):
            pref_bonus = max(pref_bonus, 2.0)

        score = head_hits * 4.0 + name_hits * 2.5 + rule_hits * 2.0 + pref_bonus
        if score <= 0:
            continue
        # При равной релевантности чуть предпочитаем 4-уровневый / 2-3-сегментный код (напр. 29.31.23.120 или 53.20.11)
        depth_bonus = min(len(row.code), 12) * 0.05
        scored.append((row, score + depth_bonus))

    scored.sort(key=lambda pair: (-pair[1], pair[0].code))
    return scored[:limit]


async def _okpd2_exists(db: AsyncSession, code: str) -> Optional[Okpd2Code]:
    try:
        res = await db.execute(select(Okpd2Code).where(Okpd2Code.code == code).limit(1))
        return res.scalar_one_or_none()
    except Exception:
        return None


async def _has_any_okpd2_rows(db: AsyncSession) -> bool:
    try:
        res = await db.execute(select(Okpd2Code.code).limit(1))
        return res.scalar_one_or_none() is not None
    except Exception:
        return False


async def _call_mts_llm(
    item_name: str,
    item_kind: str,
    okpd2_candidates: Sequence[Okpd2Code] = (),
) -> Optional[dict[str, Optional[str]]]:
    """Вызов OpenAI-compatible LLM МТС. При отсутствии ключа или ошибке -> None."""
    api_key, base_url, model = _get_llm_config()
    if not api_key:
        return None

    filtered_kosgu = [
        r for r in KOSGU_CATALOG
        if r["item_type"] == item_kind
    ]
    kosgu_list = ", ".join(f"{r['code']} ({r['name']})" for r in filtered_kosgu)
    debit_list = ", ".join(f"{r['code']} ({r['name']})" for r in DEBIT_ACCOUNTS_CATALOG)
    kind_ru = "Услуга" if item_kind == "service" else "Товар"
    cand_block = (
        "\n".join(f"- {r.code}: {r.name}" for r in okpd2_candidates[:15])
        if okpd2_candidates
        else "(справочник не передан — подбери стандартный код ОКПД2)"
    )

    system_msg = (
        "Ты главный бухгалтер бюджетного/НКО учреждения РФ. По наименованию позиции и её типу "
        "подбери ОКПД2, КОСГУ (Приказ Минфина 209н) и счёт дебета (План счетов 94н).\n"
        "ЖЁСТКИЕ ПРАВИЛА:\n"
        "1. Если тип «Товар» — КОСГУ ТОЛЬКО товарный (310, 341..349). ЗАПРЕЩЕНО 21x/22x/26x/29x (в т.ч. 221).\n"
        "2. Если тип «Услуга» — КОСГУ ТОЛЬКО услуговый (221..229, 212, 29x). ЗАПРЕЩЕНО 310/34x.\n"
        "3. Код ОКПД2 выбирай СТРОГО из списка кандидатов ниже (если есть подходящий). Не подставляй с/х коды 01.*/02.* для товаров техники/доставки.\n"
        'Ответь СТРОГО валидным JSON: {"okpd2_code": "...", "kosgu_code": "...", "debit_account": "..."} без пояснений.'
    )
    user_msg = (
        f"Наименование позиции: {item_name}\n"
        f"Тип: {kind_ru}\n"
        f"Кандидаты ОКПД2:\n{cand_block}\n"
        f"Доступные КОСГУ ({kind_ru}): {kosgu_list}\n"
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


async def resolve_accounting_codes_for_item(
    db: AsyncSession,
    item_name: str,
    item_type: Optional[str] = None,
) -> tuple[dict[str, Optional[str]], str]:
    """Подбирает и валидирует (okpd2_code, kosgu_code, debit_account, item_kind) + provider."""
    norm_name = norm_ru(item_name)
    item_kind = infer_item_type_from_name(item_name, item_type)
    api_key_present = "llm" if _get_llm_config()[0] else "fb"
    cache_key = (norm_name, item_kind, api_key_present)

    cached = _CODES_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached["codes"]), cached["provider"]

    fb_kosgu, fb_debit, okpd2_prefixes, okpd2_terms = heuristic_codes(item_name, item_kind)
    has_okpd2_table = await _has_any_okpd2_rows(db)
    ranked_candidates: list[tuple[Okpd2Code, float]] = []
    if has_okpd2_table:
        ranked_candidates = await _find_okpd2_candidates(
            db, item_name, item_kind,
            search_terms=okpd2_terms,
            prefix_hints=okpd2_prefixes,
            limit=15,
        )

    llm_raw = await _call_mts_llm(
        item_name,
        item_kind,
        okpd2_candidates=[row for row, _ in ranked_candidates],
    )
    provider = "mts_llm" if llm_raw is not None else "fallback"

    raw_okpd2 = (llm_raw or {}).get("okpd2_code")
    raw_kosgu = (llm_raw or {}).get("kosgu_code")
    raw_debit = (llm_raw or {}).get("debit_account")

    norm_llm_kosgu = normalize_kosgu_code(raw_kosgu)
    if norm_llm_kosgu and is_kosgu_compatible_with_kind(norm_llm_kosgu, item_kind):
        kosgu_code = norm_llm_kosgu
    else:
        kosgu_code = fb_kosgu

    debit_account = normalize_debit_account(raw_debit) or fb_debit

    okpd2_code: Optional[str] = None
    if has_okpd2_table:
        if raw_okpd2:
            existing_row = await _okpd2_exists(db, raw_okpd2)
            if existing_row and _is_okpd2_sane_for_item(existing_row.code, existing_row.name, item_name, item_kind):
                okpd2_code = existing_row.code
        if not okpd2_code:
            if raw_okpd2 and (not ranked_candidates):
                ranked_candidates = await _find_okpd2_candidates(
                    db, item_name, item_kind,
                    search_terms=okpd2_terms,
                    prefix_hints=okpd2_prefixes,
                    llm_okpd2_hint=raw_okpd2,
                    limit=15,
                )
            # Минимальный порог релевантности: >= 2.5 (совпадение хотя бы 1 значимого слова/корня или префикса)
            if ranked_candidates and ranked_candidates[0][1] >= 2.5:
                okpd2_code = ranked_candidates[0][0].code
    elif raw_okpd2 and _is_okpd2_sane_for_item(raw_okpd2, "", item_name, item_kind):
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
        item_name = getattr(it, "item_name", "") or ""
        cur_type = getattr(it, "item_type", None)
        inferred_kind = infer_item_type_from_name(item_name, cur_type)

        # Всегда чиним ошибочный item_type для явных услуг (например, «Доставка»: товар -> услуга)
        if inferred_kind == "service":
            if not cur_type or _norm_item_kind(cur_type) == "goods":
                it.item_type = item_type_db_label("service")
        elif not cur_type:
            it.item_type = item_type_db_label("goods")

        if getattr(it, "codes_locked_by_user", False) and not force:
            skipped_locked += 1
            continue

        codes, prov = await resolve_accounting_codes_for_item(
            db,
            item_name,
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
                "item_type": getattr(it, "item_type", None),
                "okpd2_code": getattr(it, "okpd2_code", None),
                "kosgu_code": getattr(it, "kosgu_code", None),
                "debit_account": getattr(it, "debit_account", None),
                "codes_locked_by_user": bool(getattr(it, "codes_locked_by_user", False)),
            }
            for it in items
        ],
    }
