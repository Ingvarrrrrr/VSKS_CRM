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
from sqlalchemy import and_, select, func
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
    AGRO_FOREST_PREFIXES,
    OKPD2_GENERIC_WORDS,
    has_agro_context,
    heuristic_codes,
    is_generic_okpd2_token,
    is_kosgu_compatible_with_kind,
    is_okpd2_sane_for_item,
    norm_ru,
    rank_okpd2_pool,
    stem_ru,
    tokenize_ru,
)
from app.services.item_types import (
    infer_item_type_from_name,
    item_type_db_label,
    normalize_item_type,
)
from app.services import semantic_embedder as _semantic_embedder

logger = logging.getLogger(__name__)

_CODES_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_MAX_CACHE_SIZE = 4096


def clear_accounting_codes_cache() -> None:
    """Сбрасывает in-memory кэш автоподбора кодов (удобно в тестах)."""
    _CODES_CACHE.clear()


def _is_mts_embedder_active() -> bool:
    try:
        _semantic_embedder._ensure_backend_loaded()
        return _semantic_embedder._BACKEND_STATE.get("mode") in ("transformers", "sentence_transformers")
    except Exception:
        return False


def _norm_item_kind(raw_type: Optional[str]) -> str:
    s = (raw_type or "").strip().lower()
    if s in ("service", "services", "услуга", "работа"):
        return "service"
    if s in ("goods", "товар"):
        return "goods"
    norm = normalize_item_type(raw_type)
    return "service" if norm in ("услуга", "работа") else "goods"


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
) -> tuple[list[tuple[Okpd2Code, float]], bool]:
    """Собирает пул кандидатов `okpd2_codes` и ранжирует через локальный МТС-эмбеддер (или fallback)."""
    raw_tokens = tokenize_ru(item_name, min_len=4)
    specific_tokens = [t for t in raw_tokens if not is_generic_okpd2_token(t)]
    head_stems = [stem_ru(t) for t in specific_tokens[:3]]
    all_name_stems = [stem_ru(t) for t in specific_tokens]
    rule_stems = [stem_ru(t) for t in search_terms if len(t) >= 4 and not is_generic_okpd2_token(t)]

    # Собираем уникальные основы по ВСЕМ значимым словам фразы (и терминам правил),
    # чтобы ни одно слово в длинном названии не потерялось при отборе пула.
    search_stems: list[str] = []
    for st in all_name_stems + rule_stems:
        if len(st) >= 4 and st not in search_stems:
            search_stems.append(st)

    all_prefixes: list[str] = [p for p in prefix_hints if p]
    if llm_okpd2_hint:
        parts = [p for p in llm_okpd2_hint.split(".") if p.isdigit()]
        hp = f"{parts[0]}.{parts[1]}" if len(parts) >= 2 else (parts[0] if parts else "")
        if hp and hp not in all_prefixes:
            all_prefixes.append(hp)

    has_agro = has_agro_context(item_name)
    candidates_map: dict[str, Okpd2Code] = {}
    try:
        for pref in all_prefixes[:5]:
            stmt_pref = select(Okpd2Code).where(Okpd2Code.code.like(f"{pref}%")).order_by(Okpd2Code.code).limit(30)
            for row in (await db.execute(stmt_pref)).scalars().all():
                candidates_map[row.code] = row

        if len(all_name_stems) >= 2:
            and_clauses = [func.lower(Okpd2Code.name).like(f"%{st}%") for st in all_name_stems[:2]]
            if not has_agro:
                and_clauses.extend([~Okpd2Code.code.like(f"{p}%") for p in AGRO_FOREST_PREFIXES])
            for row in (await db.execute(select(Okpd2Code).where(and_(*and_clauses)).limit(50))).scalars().all():
                candidates_map[row.code] = row

        # Запрашиваем кандидатов ОТДЕЛЬНО по каждому значимому слову фразы,
        # чтобы первое широкое слово не вытеснило остальные слова общим LIMIT.
        for st in search_stems[:12]:
            stmt_word = select(Okpd2Code).where(func.lower(Okpd2Code.name).like(f"%{st}%"))
            if not has_agro:
                stmt_word = stmt_word.where(*[~Okpd2Code.code.like(f"{p}%") for p in AGRO_FOREST_PREFIXES])
            for row in (await db.execute(stmt_word.limit(25))).scalars().all():
                candidates_map[row.code] = row
    except Exception as exc:
        logger.warning("okpd2 candidate lookup failed: %s", exc)
        return [], False

    sane_pool: list[Okpd2Code] = []
    for row in candidates_map.values():
        if not is_okpd2_sane_for_item(row.code, row.name, item_name, item_kind):
            continue
        if item_kind == "service" and getattr(row, "section", None) in ("A", "B") and not has_agro:
            continue
        sane_pool.append(row)

    return rank_okpd2_pool(
        sane_pool,
        item_name,
        item_kind,
        head_stems,
        all_name_stems,
        rule_stems,
        prefix_hints,
        llm_okpd2_hint,
        embedder_mod=_semantic_embedder,
        embedder_active=_is_mts_embedder_active(),
        limit=limit,
    )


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
    has_llm_key = bool(_get_llm_config()[0])
    has_embedder = _is_mts_embedder_active()
    mode_tag = "llm" if has_llm_key else ("emb" if has_embedder else "fb")
    cache_key = (norm_name, item_kind, mode_tag)

    cached = _CODES_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached["codes"]), cached["provider"]

    fb_kosgu, fb_debit, okpd2_prefixes, okpd2_terms = heuristic_codes(item_name, item_kind)
    has_okpd2_table = await _has_any_okpd2_rows(db)
    ranked_candidates: list[tuple[Okpd2Code, float]] = []
    used_embedder = False
    if has_okpd2_table:
        ranked_candidates, used_embedder = await _find_okpd2_candidates(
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
    if llm_raw is not None:
        provider = "mts_llm"
    elif used_embedder or has_embedder:
        provider = "mts_embedder"
    else:
        provider = "fallback"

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
            if existing_row and is_okpd2_sane_for_item(existing_row.code, existing_row.name, item_name, item_kind):
                okpd2_code = existing_row.code
        if not okpd2_code:
            if raw_okpd2 and (not ranked_candidates):
                ranked_candidates, used_embedder = await _find_okpd2_candidates(
                    db, item_name, item_kind,
                    search_terms=okpd2_terms,
                    prefix_hints=okpd2_prefixes,
                    llm_okpd2_hint=raw_okpd2,
                    limit=15,
                )
            has_rule = bool(okpd2_prefixes or raw_okpd2)
            min_threshold = (0.45 if has_rule else 0.55) if used_embedder else 2.5
            if ranked_candidates and ranked_candidates[0][1] >= min_threshold:
                okpd2_code = ranked_candidates[0][0].code
    elif raw_okpd2 and is_okpd2_sane_for_item(raw_okpd2, "", item_name, item_kind):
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

    if "mts_llm" in providers_used:
        provider_out = "mts_llm"
    elif "mts_embedder" in providers_used:
        provider_out = "mts_embedder"
    else:
        provider_out = "fallback"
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
