"""Построение docxtpl-контекста: позиции, суммы, ФЭО-пути, роль/отдел.

Зависит от formatting.py (форматирование) и doc_types.py (константы) —
вниз по иерархии модулей."""


import re
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from fastapi import HTTPException

from app.routers.purchases import is_framework_head
from app.services.fio import compose_fio as _compose_fio
from app.services.acceptance_docs import (
    derived_scalars as _acceptance_derived_scalars,
    total_amount as _acceptance_total_amount,
)
from app.services.item_forms import item_form_for_purchase_item
from app.services.item_form_summary import item_form_summary, item_menu_lines
from app.services.item_amounts import effective_vat_on_top as _effective_vat_on_top, document_unit_price as _document_unit_price
from app.services.item_tz import effective_item_tz as _effective_item_tz, effective_item_tz_44fz as _effective_item_tz_44fz

from .doc_types import (
    CONTRACT_DOCUMENT_DOC_TYPES,
    CONTRACT_FAMILY_DOC_TYPES,
    FEO_PATH_UNRESOLVED_LABEL,
)
from .formatting import (
    _fmt_date,
    _fmt_money,
    _fmt_quantity,
    _fio_to_initials,
    _normalize_signatory_position,
    _rubles_to_words,
)
# Склонение ФИО в родительный падеж — ОДИН расчёт (ПРАВИЛО №6): petrovich
# через morphology._to_gen_fio, а не грубая эвристика formatting._fio_to_genitive
# (удалена 14.10.2026 — владелец: «ФИО подписанта в родительном падеже»
# печаталось неправильно эвристикой, особенно для женских имён и отчеств
# на -ична/-овна).
from .morphology import _to_gen_fio as _fio_to_genitive
# build_tz_rows — единственный источник группировки/слияния дублей строк ТЗ
# (Правило №6), преемник удалённой _merge_identical_items. См. докстринг
# app.services.tz_items и _require_tz_duplicates_resolved_for_doc ниже.
from app.services.tz_items import build_tz_rows
from .advance_amount import resolve_advance_acceptance_amount, resolve_advance_items_total
from .advance_events_context import (
    enrich_advance_item_dict,
    load_advance_event_and_contractor_maps,
)


# Инициалы вида "А.Б." или "a.b." — признак того, что в signatory_last_name
# по ошибке попали инициалы вместо самой фамилии (см. комментарий в
# _signatory_split ниже).
_INITIALS_RE = re.compile(r"[A-ZА-ЯЁ]\.[A-ZА-ЯЁ]\.", re.IGNORECASE)


# Phase 23: split "Президент Козеев Евгений Викторович" into structured parts
def _signatory_split(
    signatory: str,
    last: str | None = None,
    first: str | None = None,
    middle: str | None = None,
    position: str | None = None,
) -> dict:
    """Split signatory string into structured dict.

    If structured parts (last/first/middle) are provided — use them directly
    instead of applying heuristics to *signatory*.  *position* is taken from
    the argument when provided.

    Returns:
        position      — должность подписанта
        name_full     — ФИО (Фамилия Имя Отчество)
        name_genitive — rough genitive form
        name_initials — "Козеев Е.В."
    """
    if last:
        # Структурный путь — по умолчанию частям last/first/middle доверяем.
        # Защита (14.10.2026, ВСКС id 2693, расширена 14.10.2026 — ВСКС id
        # 2693 продолжение): у части контрагентов ФИО в этих полях сдвинуто.
        # Было: сдвиг ловился только когда last оканчивается на ':' либо
        # (без двоеточия/регистра) ЦЕЛИКОМ совпадает с должностью — не ловило
        # случаи, когда должность из двух слов разъехалась по last/first:
        #   last='ГЕНЕРАЛЬНЫЙ', first='ДИРЕКТОР:', middle='Цыганков Сергей
        #   Михайлович' (4 контрагента на проде);
        #   last='ПРЕДСЕДАТЕЛЬ', first='СОВЕТА:' — двоеточие попало в first,
        #   не в last.
        # Признак сдвига теперь: last ИЛИ first оканчивается на ':', ЛИБО
        # должность (без регистра) НАЧИНАЕТСЯ с last (а не только равна ему
        # целиком — покрывает двусловную должность), ЛИБО last — инициалы
        # вида "А.Б." (last='В.Г.', first='Мельничук', middle='' — инициалы
        # в фамилии вместо самой фамилии).
        # Разбор ФИО из исходной строки signatory — тем же правилом, что уже
        # работает для корректных записей (Юрченкова и т.п.): если в
        # signatory есть ':' — ФИО после него; если инициалы в last без
        # двоеточия — пересобрать last+first+middle надёжно нельзя (порядок
        # слов неизвестен), поэтому берём signatory как есть, не выдумывая.
        last_stripped = (last or "").strip()
        first_stripped = (first or "").strip()
        last_core_cf = last_stripped.rstrip(":").strip().casefold()
        position_cf = (position or "").strip().casefold()
        is_initials_last = bool(_INITIALS_RE.fullmatch(last_stripped))
        looks_shifted = bool(last_stripped) and (
            last_stripped.endswith(":")
            or first_stripped.endswith(":")
            or (position_cf and last_core_cf and position_cf.startswith(last_core_cf))
            or is_initials_last
        )
        if looks_shifted and signatory and ":" in signatory:
            pos_part, _, fio_part = signatory.partition(":")
            fio_words = fio_part.strip().split()
            if fio_words:
                last = fio_words[0]
                first = fio_words[1] if len(fio_words) >= 2 else None
                middle = " ".join(fio_words[2:]) if len(fio_words) >= 3 else None
                position = position or pos_part.strip()
        elif looks_shifted and is_initials_last and signatory:
            # Инициалы в фамилии без двоеточия в signatory — переставить
            # last/first/middle в правильном порядке нельзя надёжно (не
            # угадываем порядок слов), берём строку signatory целиком.
            name_full = signatory
            return {
                "position": _normalize_signatory_position(position),
                "name_full": name_full,
                "name_genitive": _fio_to_genitive(name_full),
                "name_initials": _fio_to_initials(name_full),
                "last": "", "first": "", "middle": "",
            }
        name_full = _compose_fio(last, first, middle) or signatory or ""
        return {
            "position": _normalize_signatory_position(position),
            "name_full": name_full,
            "name_genitive": _fio_to_genitive(name_full),
            "name_initials": _fio_to_initials(name_full),
            # ФИО по частям (владелец, 27.10.2026): *_signatory_last_name/
            # _first_name/_middle_name для шаблонов — те же значения, что
            # пошли в name_full выше (после возможной коррекции сдвига,
            # см. looks_shifted), второй разбор не заводим (ПРАВИЛО №6).
            "last": (last or "").strip(), "first": (first or "").strip(), "middle": (middle or "").strip(),
        }

    # Legacy heuristic path (no structured parts available)
    if not signatory:
        return {
            "position": "", "name_full": "", "name_genitive": "", "name_initials": "",
            "last": "", "first": "", "middle": "",
        }
    parts = signatory.strip().split()
    if len(parts) <= 1:
        return {
            "position": "", "name_full": signatory, "name_genitive": signatory, "name_initials": signatory,
            "last": signatory, "first": "", "middle": "",
        }
    # Heuristic: ФИО = last 3 words if ≥4 words total, else last 2
    if len(parts) >= 4:
        pos_words = parts[:-3]
        fio_words = parts[-3:]  # Фамилия Имя Отчество
    elif len(parts) == 3:
        # Could be "Иванов Иван Иванович" (no position) or "Директор Иванов Иван"
        # Heuristic: first word starts with uppercase → probably all ФИО or pos+2
        pos_words = []
        fio_words = parts
    else:
        pos_words = parts[:1]
        fio_words = parts[1:]

    resolved_position = position or " ".join(pos_words)
    name_full = " ".join(fio_words)

    return {
        "position": _normalize_signatory_position(resolved_position),
        "name_full": name_full,
        "name_genitive": _fio_to_genitive(name_full),
        "name_initials": _fio_to_initials(name_full),
        "last": fio_words[0] if fio_words else "",
        "first": fio_words[1] if len(fio_words) >= 2 else "",
        "middle": " ".join(fio_words[2:]) if len(fio_words) >= 3 else "",
    }


def _sum_items_price(p) -> float:
    """Fallback: manually sum item.total_price when p.total_nmck is NULL."""
    items = getattr(p, "items", None) or []
    total = 0.0
    for it in items:
        try:
            total += float(getattr(it, "total_price", 0) or 0)
        except Exception:
            pass
    return total


def _build_acceptance_doc_context(p, doc_type: str, doc_indices_csv: str | None) -> dict:
    """Phase 27.2-01: build acceptance_doc_* context entries.

    For service_note_payment / service_note_advance:
      - читаем acceptance_docs JSONB (source of truth после Phase 26-H);
      - если doc_indices задан — фильтруем по индексам;
      - first doc → name/number/date; сумма всех selected → amount.
    Для остальных doc_type и при отсутствии JSONB-данных — legacy fallback.
    """
    SZ_TYPES = ("service_note_payment", "service_note_advance")

    def _legacy_amount_val() -> float:
        raw = (
            _acceptance_total_amount(p)
            or p.contract_price
            or p.planned_total_price
            or p.total_nmck
            or _sum_items_price(p)
            or 0
        )
        try:
            return float(raw)
        except (TypeError, ValueError):
            return 0.0

    if doc_type in SZ_TYPES:
        raw_docs: list = p.acceptance_docs or []
        if raw_docs:
            # Filter by doc_indices if provided
            if doc_indices_csv:
                try:
                    indices = [int(i.strip()) for i in doc_indices_csv.split(",") if i.strip().isdigit()]
                    selected = [raw_docs[i] for i in indices if 0 <= i < len(raw_docs)]
                except Exception:
                    selected = raw_docs
            else:
                selected = raw_docs

            if selected:
                def _fmt_doc_date(raw_date) -> str:
                    return _fmt_date(raw_date)

                adv_amount = resolve_advance_acceptance_amount(
                    p, raw_docs, selected, doc_indices_csv
                )
                if adv_amount is not None:
                    amount_val = adv_amount
                else:
                    total_amount = sum(float(d.get("amount") or 0) for d in selected)
                    amount_val = total_amount if total_amount else _legacy_amount_val()
                return {
                    "acceptance_doc_name":   "; ".join(d.get("name") or "" for d in selected),
                    "acceptance_doc_number": "; ".join(d.get("number") or "" for d in selected),
                    "acceptance_doc_date":   "; ".join(_fmt_doc_date(d.get("date") or "") for d in selected),
                    "acceptance_doc_amount": _fmt_money(amount_val),
                    "acceptance_doc_amount_words": _rubles_to_words(amount_val),
                }

    # Legacy fallback (all other doc_types OR no JSONB data)
    # ПРАВИЛО №6 (2026-09-07, группа D4): «одиночный» документ — из
    # app.services.acceptance_docs.derived_scalars (первый JSONB-документ, с
    # фолбэком на legacy-скаляры для немигрированных закупок), не напрямую
    # из скаляров.
    _acc = _acceptance_derived_scalars(p)
    adv_items_total = resolve_advance_items_total(p) if doc_type in SZ_TYPES else None
    if adv_items_total is not None:
        fallback_amount_val = adv_items_total
    elif _acc["amount"]:
        fallback_amount_val = float(_acc["amount"])
    else:
        fallback_amount_val = _legacy_amount_val()
    return {
        "acceptance_doc_name":   _acc["name"] or "",
        "acceptance_doc_number": _acc["number"] or "",
        "acceptance_doc_date":   _fmt_date(_acc["date"]) or "",
        "acceptance_doc_amount": _fmt_money(fallback_amount_val),
        "acceptance_doc_amount_words": _rubles_to_words(fallback_amount_val),
    }


async def _build_contract_items_context(p, db) -> dict:
    """Phase 27.1 CD-5: build docxtpl context entries for {{contract_items}} loop.

    Returns dict with keys:
      - contract_items: list[dict] for loop in template (fields num/name/quantity/unit/unit_price/total)
      - contract_items_total: formatted string like "150 000,00 ₽"
      - contract_items_total_numeric: float for arithmetic in template
      - contract_item_count: int, len of contract_items list

    Fallback (D-08 deprecated alias): if purchase has no contract_items —
    populate from purchase_items so legacy templates keep working.
    """
    from app.models.contract_item import ContractItem as _ContractItem
    ci_query = await db.execute(
        select(_ContractItem)
        .where(_ContractItem.purchase_id == p.id)
        .order_by(_ContractItem.id)
    )
    contract_items_db = ci_query.scalars().all()

    result_list = []
    total_numeric = 0.0
    _vat_mode = getattr(p, "vat_mode", None) or "uniform"
    _is_advance = getattr(p, "purchase_method", None) == "advance"
    _adv_ev_names: dict[int, str] = {}
    _adv_ctr_names: dict[int, str] = {}
    if _is_advance:
        _adv_ev_names, _adv_ctr_names = await load_advance_event_and_contractor_maps(p, db)
    if contract_items_db:
        # Primary path: contract_items exist — use them
        _contract_header_on_top = bool(getattr(p, "contract_vat_on_top", False))
        _p_items_by_id = {
            getattr(it, "id", None): it
            for it in (getattr(p, "items", None) or [])
            if getattr(it, "id", None) is not None
        }
        for idx, ci in enumerate(contract_items_db, start=1):
            tot = float(ci.total) if ci.total else 0.0
            _on_top = _effective_vat_on_top(getattr(ci, "vat_on_top", None), _contract_header_on_top, _vat_mode)
            unit_price_display = _document_unit_price(ci.unit_price, ci.total, ci.quantity, _on_top)
            entry = {
                "num": idx,
                "name": ci.name or "",
                "quantity": _fmt_quantity(ci.quantity),
                "unit": ci.unit or "",
                "unit_price": _fmt_money(unit_price_display),
                "total": _fmt_money(ci.total),
                "total_numeric": tot,
            }
            if _is_advance:
                _src_pi = _p_items_by_id.get(getattr(ci, "source_item_id", None)) or ci
                enrich_advance_item_dict(
                    entry, _src_pi, p,
                    event_names=_adv_ev_names, contractor_names=_adv_ctr_names,
                )
            result_list.append(entry)
            total_numeric += tot
    else:
        # D-08 fallback: contract_items empty — use purchase_items as deprecated alias
        _tz = build_tz_rows(getattr(p, "items", None) or [], getattr(p, "tz_duplicate_decisions", None))
        _tz_header_on_top = bool(getattr(p, "tz_vat_on_top", False))
        for idx, row in enumerate(_tz["rows"], start=1):
            item = row["item"]
            total = row["total_price"]
            tot = float(total) if total else 0.0
            _on_top = _effective_vat_on_top(getattr(item, "vat_on_top", None), _tz_header_on_top, _vat_mode)
            unit_price_display = _document_unit_price(row["unit_price"], total, row["quantity"], _on_top)
            entry = {
                "num": idx,
                "name": item.item_name or "",
                "quantity": _fmt_quantity(row["quantity"]),
                "unit": item.unit or "",
                "unit_price": _fmt_money(unit_price_display),
                "total": _fmt_money(total),
                "total_numeric": tot,
            }
            if _is_advance:
                enrich_advance_item_dict(
                    entry, item, p,
                    event_names=_adv_ev_names, contractor_names=_adv_ctr_names,
                )
            result_list.append(entry)
            total_numeric += tot

    return {
        "contract_items": result_list,
        "contract_items_total": _fmt_money(total_numeric),
        "contract_items_total_numeric": total_numeric,
        "contract_item_count": len(result_list),
    }


def _build_contract_item_feo_paths(contract_items, plan_items, feo_path_nodes) -> list:
    """Путь ФЭО по ДОГОВОРНЫМ позициям для листа согласования.

    Требование владельца (2026-08-30): «В "Путь ФЭО" должны прописываться
    договорные категории, они должны совпадать с Плановыми». У ContractItem
    своего поля ФЭО нет — категория берётся у плановой PurchaseItem, из
    которой договорная позиция скопирована (``source_item_id``). Этим
    совпадение договорных категорий с плановыми гарантировано по построению:
    это буквально та же запись категории, а не пересчёт/эвристика.

    Договорная позиция без ``source_item_id`` (заведена вручную, а не
    копированием из плана) не может унаследовать чужую категорию — попадает
    в отдельную группу с меткой :data:`FEO_PATH_UNRESOLVED_LABEL`, чтобы в
    документе было видно, что категория не определена, вместо того чтобы
    либо промолчать, либо подставить произвольную.

    Args:
        contract_items: iterable ContractItem (source_item_id, total).
        plan_items: iterable PurchaseItem (id, feo_category_id) — используется
            только как справочник id → feo_category_id, суммы отсюда не берутся.
        feo_path_nodes: callable(category_id) -> list[FeoCategory] (root → leaf),
            та же функция, что строит feo_path/feo_level_* выше по контексту.

    Returns:
        [(path_str, Decimal total), ...] — по одной строке на категорию, в
        порядке первого появления среди contract_items; группа «не
        определена» (если есть) — последней.
    """
    plan_feo_by_id = {
        it.id: it.feo_category_id for it in (plan_items or []) if getattr(it, "feo_category_id", None)
    }
    cat_sums: dict = {}
    order: list = []
    unresolved_sum = Decimal("0")
    has_unresolved = False
    for ci in (contract_items or []):
        amt = Decimal(str(ci.total)) if ci.total is not None else Decimal("0")
        source_id = getattr(ci, "source_item_id", None)
        cid = plan_feo_by_id.get(source_id) if source_id else None
        if cid:
            if cid not in cat_sums:
                cat_sums[cid] = Decimal("0")
                order.append(cid)
            cat_sums[cid] += amt
        else:
            has_unresolved = True
            unresolved_sum += amt

    item_feo_paths: list = []
    for cid in order:
        cat_path = " → ".join(n.name.strip() for n in feo_path_nodes(cid))
        if cat_path:
            item_feo_paths.append((cat_path, cat_sums[cid]))
    if has_unresolved:
        item_feo_paths.append((FEO_PATH_UNRESOLVED_LABEL, unresolved_sum))
    return item_feo_paths


def _build_items_list_from_contract_items(p, resolve_photo=None) -> list[dict]:
    """items_list для договорных документов — ТОЛЬКО из ContractItem.

    Поля те же, что у items_list из purchase_items (num/name/description/
    type/item_kind/quantity/unit/unit_price/total_price/total/photo/code/
    norm_hours), чтобы существующие шаблоны (contract_tz.docx,
    contract_repair_framework.docx и др.), перебирающие {{items}}, работали
    без правки .docx. Никакого отката на purchase_items здесь нет —
    «Плановые не равно Договор» (требование владельца).
    """
    items_list: list[dict] = []
    _contract_vat_mode = getattr(p, "vat_mode", None) or "uniform"
    _contract_header_on_top = bool(getattr(p, "contract_vat_on_top", False))
    for idx, ci in enumerate(getattr(p, "contract_items", None) or [], start=1):
        product = getattr(ci, "product", None)
        # «Проживание и питание»: форма по строке (ci.item_form), не одна
        # item_form на весь договор — см. item_forms.py::item_form_for_row.
        item_form = item_form_for_purchase_item(p, ci)
        _on_top = _effective_vat_on_top(getattr(ci, "vat_on_top", None), _contract_header_on_top, _contract_vat_mode)
        unit_price_display = _document_unit_price(ci.unit_price, ci.total, ci.quantity, _on_top)
        items_list.append({
            "num": idx,
            "name": ci.name or "",
            # ПРАВИЛО №6: effective_item_tz (владелец 14.10.2026) — ci пока не
            # несёт своего tz_description (ContractItem не входит в Этап А),
            # getattr внутри хелпера безопасно вернёт None и упадёт на product.
            "description": (_effective_item_tz(ci, product) or ""),
            "type": "",
            "item_kind": (getattr(product, "item_kind", None) if product else None) or "товар",
            "quantity": _fmt_quantity(ci.quantity),
            "unit": ci.unit or "",
            "unit_price": _fmt_money(unit_price_display),
            "total_price": _fmt_money(ci.total),
            "total": _fmt_money(ci.total),
            "photo": resolve_photo(product) if resolve_photo else "",
            # Товар-источник фото — для stages_contract_tz.py (ручная сборка
            # ТЗ-таблицы python-docx, добавляется по Правилу №6 через тот же
            # резолвер product_photos.get_product_photo_path, а не через
            # docxtpl-InlineImage выше, который к другому Document привязан).
            "_product": product,
            # Поля для repair_framework (появятся позже, пока заглушки)
            "code": "",
            "norm_hours": "",
            # item-forms-accommodation-transport.md, шаг 4: доп. атрибуты
            # спец-формы и её человекочитаемое описание (Правило №6 —
            # единственный писатель текста, app.services.item_form_summary).
            "extra": dict(getattr(ci, "extra_attrs", None) or {}),
            "form_summary": item_form_summary(ci, item_form),
            # food-menu-editor.md: полная раскладка меню питания по дням
            # (пустой список для всех прочих позиций/форм — Правило №6,
            # единственный писатель app.services.item_form_summary::item_menu_lines).
            "menu_lines": item_menu_lines(ci, item_form),
        })
    return items_list


def _purchase_item_doc_values(p, item, row, description_mode=None) -> dict:
    """Сырые (нефосматированные) числа и текст одной плановой позиции.

    ПРАВИЛО №6: единственный расчёт quantity/unit_price/description/name/unit
    плановой позиции (item_tz._effective_item_tz(_44fz)/item_amounts.
    document_unit_price). _build_items_list_from_purchase_items форматирует
    эти значения для docx-шаблонов (_fmt_money/_fmt_quantity — строки);
    пакет Росэлторг (roseltorg_package.py) берёт отсюда те же сырые числа
    для xlsx напрямую, без второй параллельной сборки.

    `row` — элемент `build_tz_rows(...)["rows"]` (item/quantity/unit_price/
    total_price уже слиты с учётом решений по дублям ТЗ).
    """
    description_mode = description_mode or getattr(p, "description_mode", None) or "exact"
    total = row["total_price"]
    _tz_vat_mode = getattr(p, "vat_mode", None) or "uniform"
    _tz_header_on_top = bool(getattr(p, "tz_vat_on_top", False))
    _on_top = _effective_vat_on_top(getattr(item, "vat_on_top", None), _tz_header_on_top, _tz_vat_mode)
    unit_price_display = _document_unit_price(row["unit_price"], total, row["quantity"], _on_top)
    description = (
        _effective_item_tz_44fz(item, item.product) if description_mode == "44fz"
        else _effective_item_tz(item, item.product)
    ) or ""
    return {
        "name": item.item_name or "",
        "description": description,
        "quantity": row["quantity"],
        "unit": item.unit or "",
        "unit_price": unit_price_display,
        "total": total,
        "product": item.product,
    }


def _build_items_list_from_purchase_items(p, tz_override_mode=None, resolve_photo=None) -> list[dict]:
    """items_list для плановых документов — из purchase_items (как раньше).

    Извлечено без изменения поведения из тела generate_document(), чтобы
    логика выбора источника (план vs договор) была тестируемой чистой
    функцией и переиспользовалась в обоих местах построения контекста.
    """
    description_mode = tz_override_mode or getattr(p, "description_mode", None) or "exact"
    items_list: list[dict] = []
    _is_advance = getattr(p, "purchase_method", None) == "advance"
    _tz = build_tz_rows(getattr(p, "items", None) or [], getattr(p, "tz_duplicate_decisions", None))
    for idx, row in enumerate(_tz["rows"], start=1):
        item = row["item"]
        total = row["total_price"]
        # «Проживание и питание»: форма по строке (item.item_form) — см.
        # комментарий у _build_items_list_from_contract_items выше.
        item_form = item_form_for_purchase_item(p, item)
        # Сырые quantity/unit_price/description — единый расчёт, см.
        # _purchase_item_doc_values выше (ПРАВИЛО №6).
        _raw = _purchase_item_doc_values(p, item, row, description_mode)
        entry = {
            "num": idx,
            "name": _raw["name"],
            "description": _raw["description"],
            "type": item.item_type or "",
            "item_kind": (item.product.item_kind if item.product else None) or "товар",
            "quantity": _fmt_quantity(_raw["quantity"]),
            "unit": _raw["unit"],
            "unit_price": _fmt_money(_raw["unit_price"]),
            "total_price": _fmt_money(total),
            "total": _fmt_money(total),
            "photo": resolve_photo(item.product) if resolve_photo else "",
            # См. комментарий у _build_items_list_from_contract_items выше —
            # товар-источник фото для ручной сборки ТЗ-таблицы (stages_contract_tz.py).
            "_product": item.product,
            # Поля для repair_framework (появятся позже, пока заглушки)
            "code": "",
            "norm_hours": "",
            # item-forms-accommodation-transport.md, шаг 4: доп. атрибуты
            # спец-формы и её человекочитаемое описание (Правило №6 —
            # единственный писатель текста, app.services.item_form_summary).
            "extra": dict(getattr(item, "extra_attrs", None) or {}),
            "form_summary": item_form_summary(item, item_form),
            # food-menu-editor.md: полная раскладка меню питания по дням
            # (пустой список для всех прочих позиций/форм — Правило №6,
            # единственный писатель app.services.item_form_summary::item_menu_lines).
            "menu_lines": item_menu_lines(item, item_form),
        }
        if _is_advance:
            enrich_advance_item_dict(entry, item, p)
        items_list.append(entry)
    return items_list


def _resolve_doc_amount(p, doc_type: str) -> tuple[float, bool]:
    """Вернуть (doc_amount_val, amount_is_planned) — сумму документа.

    Для CONTRACT_FAMILY_DOC_TYPES сумма берётся ТОЛЬКО из p.contract_price
    или суммы ContractItem, БЕЗ отката на НМЦК/план/сумму плановых позиций
    (требование владельца: «Плановые не равно Договор»). total_nmck/nmck
    сюда не входят — они остаются плановыми полями в контексте документа.
    ПРАВИЛО №6 (2026-09-05): эта формула — app.services.purchase_amounts.
    contract_amount(), не вторая копия («цена договора» — сознательно другой
    показатель, чем effective, см. её докстринг).

    Для остальных типов — ПРАВИЛО №6: единый расчёт эффективной суммы
    закупки по стадии, app.services.purchase_amounts.purchase_amounts()
    (раньше здесь была третья по счёту копия цепочки COALESCE/`or`).
    """
    from app.services.purchase_amounts import contract_amount as _contract_amount, purchase_amounts as _purchase_amounts_fn

    if doc_type in CONTRACT_FAMILY_DOC_TYPES:
        _ci = getattr(p, "contract_items", None) or []
        _ci_total = Decimal(str(sum((ci.total or 0) for ci in _ci))) if _ci else None
        amount = _contract_amount(p, contract_items_total=_ci_total)
        return float(amount) if amount is not None else 0.0, False
    _items = getattr(p, "items", None) or []
    _items_total = Decimal(str(sum((it.total_price or 0) for it in _items))) if _items else None
    _ci2 = getattr(p, "contract_items", None) or []
    _ci2_total = Decimal(str(sum((ci.total or 0) for ci in _ci2))) if _ci2 else None
    _amounts = _purchase_amounts_fn(p, contract_items_total=_ci2_total, items_total=_items_total)
    amount_is_planned = _amounts.effective_source in ("planned_total_price", "sum(purchase_items.total_price)")
    return float(_amounts.effective) if _amounts.effective is not None else 0.0, amount_is_planned


def _require_contract_items_for_doc(p, doc_type: str) -> None:
    """422, если запрошен договорной документ, а позиции договора не заполнены.

    Молчаливый откат на purchase_items здесь недопустим — «Плановые не равно
    Договор» (требование владельца). Код ошибки CONTRACT_ITEMS_REQUIRED тот
    же, что и в purchase_transitions.py (переход в «Заключён договор»), для
    единообразия обработки на фронте.

    Рамочная ГОЛОВА договора (is_framework_head — framework_cumulative/
    framework_with_amount, parent_purchase_id IS NULL) исключена: владелец
    (2026-08-31), «рамочные договора без закупок внутри должны согласовываться
    и печататься» — у головы может ещё не быть закупок внутри, а вместо
    позиций договора у неё общая сумма (Purchase.contract_price, см.
    _resolve_doc_amount). Дочерние закупки рамочного (parent_purchase_id
    заполнен) под это исключение НЕ подпадают — для них позиции обязательны
    как обычно.
    """
    if doc_type not in CONTRACT_FAMILY_DOC_TYPES:
        return
    if is_framework_head(p):
        return
    if getattr(p, "contract_items", None):
        return
    raise HTTPException(
        422,
        detail={
            "code": "CONTRACT_ITEMS_REQUIRED",
            "message": "В закупке пока не заполнены позиции договора",
            "hint": (
                "Договор печатается по списку «Как в договоре». Это отдельный список: "
                "в нём стоят наименования, количество и цены, о которых вы договорились "
                "с поставщиком, — они могут отличаться от того, что заявляли изначально. "
                "Сейчас этот список пуст, поэтому подставить в договор нечего.\n\n"
                "Что сделать: в блоке позиций нажмите «Скопировать из заявки» — плановые "
                "строки перенесутся в договорные. Затем поправьте наименования и цены так, "
                "как в подписываемом договоре, и сформируйте документ заново."
            ),
            "missing_fields": ["contract_items"],
            "doc_type": doc_type,
        },
    )


def _require_contract_filled_for_doc(p, doc_type: str) -> None:
    """422, если запрошен документ договора, а ключевые поля договора не заполнены.

    Проверяет только CONTRACT_DOCUMENT_DOC_TYPES (сами формы договора), не блокируя
    служебные записки, ТЗ, авансовые отчёты, приказы и лист согласования.
    """
    if doc_type not in CONTRACT_DOCUMENT_DOC_TYPES:
        return
    missing_fields: list[str] = []
    missing_labels: list[str] = []
    missing_targets: list[dict[str, str]] = []

    if not getattr(p, "contractor_id", None):
        missing_fields.append("contractor_id")
        missing_labels.append("контрагент (поставщик/исполнитель)")
        missing_targets.append({"label": "Контрагент (поставщик / исполнитель)", "target": "contractor"})

    if not (getattr(p, "subject", None) or "").strip():
        missing_fields.append("subject")
        missing_labels.append("предмет договора")
        missing_targets.append({"label": "Предмет договора", "target": "subject"})

    _is_cum_head = is_framework_head(p) and getattr(p, "purchase_contract_type", None) == "framework_cumulative"
    if not _is_cum_head:
        amount_val, _ = _resolve_doc_amount(p, doc_type)
        if amount_val <= 0:
            missing_fields.append("contract_price")
            missing_labels.append("цена / сумма договора")
            missing_targets.append({
                "label": "Ненулевая цена / сумма договора",
                "target": "contract-price" if is_framework_head(p) else "items",
            })

    if not missing_fields:
        return

    raise HTTPException(
        422,
        detail={
            "code": "CONTRACT_FIELDS_REQUIRED",
            "message": f"Для формирования договора заполните: {', '.join(missing_labels)}",
            "hint": (
                "Договор нельзя сформировать без заполненных ключевых данных договора "
                "(контрагент, предмет, позиции и ненулевая сумма договора). "
                "Заполните недостающие поля в карточке закупки и повторите попытку."
            ),
            "missing_fields": missing_fields,
            "missing_targets": missing_targets,
            "doc_type": doc_type,
        },
    )


def _require_tz_duplicates_resolved_for_doc(p) -> None:
    """409, если в ТЗ закупки остались нерешённые дубли строк.

    Правило владельца (21.09, corrections-21-09.md W3): документ ТЗ (и любой
    другой, печатающий строки purchase_items — договор без ContractItem у
    рамочной головы, пакет Фабрикант) нельзя сформировать, пока по каждой
    группе дублей не принято решение merge/keep — см.
    app.services.tz_items.find_duplicate_groups/build_tz_rows.
    """
    from app.services.tz_items import find_duplicate_groups, tz_required

    if not tz_required(p):
        # Владелец (30.09, авансовый ФАДМ_2026, много чеков): «я уже решил» —
        # одинаковые позиции из РАЗНЫХ чеков («19Л ВОДА ARO», купленная
        # дважды в разные дни) — факт покупки, а не дубль ТЗ, требующий
        # осмысленного merge/keep. У авансового отчёта нет единого «ТЗ»,
        # которое пишется один раз и печатается в договор/приёмку (вся идея
        # merge/keep — про это, см. докстринг модуля выше); печатается
        # построчно ровно то, что куплено. Не второй механизм разрешения
        # (вроде decision='keep' по умолчанию) — просто отсутствие самого
        # вопроса для этого способа закупки.
        #
        # Владелец (30.09, расширение): то же самое послабление теперь может
        # выдать согласующий заявки обычной (не авансовой) закупке — галочка
        # «Без ТЗ» при согласовании (Purchase.tz_not_required, единый хелпер
        # tz_required — см. его докстринг, ПРАВИЛО №6).
        return

    dup_groups = find_duplicate_groups(getattr(p, "items", None) or [])
    if not dup_groups:
        return
    decisions = getattr(p, "tz_duplicate_decisions", None) or {}
    unresolved = [g for g in dup_groups if decisions.get(g["key"]) not in ("merge", "keep")]
    if not unresolved:
        return
    names = "; ".join(f"«{g['name']}»" for g in unresolved)
    raise HTTPException(
        409,
        detail={
            "code": "TZ_DUPLICATES_UNRESOLVED",
            "message": f"Решите, что делать с повторяющимися позициями: {names}",
            "duplicate_keys": [g["key"] for g in unresolved],
            # Владелец (28.10.2026): фронту нужна не только сводка по группам,
            # но и id конкретных строк-дублей — чтобы стрелка-указатель
            # (DocErrorDialog.vue → reveal-field → guideArrowTo) могла довести
            # до блока решения дублей в ТЗ закупки (TzRowsSection.vue), а не
            # просто показать текст. group["items"] — PurchaseItem ORM-объекты
            # (см. find_duplicate_groups выше), берём id.
            "duplicate_groups": [
                {
                    "key": g["key"],
                    "name": g["name"],
                    "item_ids": [it.id for it in g["items"] if getattr(it, "id", None) is not None],
                }
                for g in unresolved
            ],
        },
    )


async def _resolve_user_dept(user, db, org_id: Optional[int] = None) -> str:
    """Возвращает название отдела пользователя для шаблона СЗ.

    Бизнес-правило: должность/отдел берутся per-org, по той организации,
    к которой привязана субсидия закупки. Если юзер в этой org в нескольких
    отделах — берём первый (по user_organizations.id).

    Приоритет:
      1) Department.name через user_organizations где org_id == org_id (если задан)
      2) Department.name через user_organizations первая запись (любая org)
      3) User.department (legacy строковое поле)
      4) "" если ничего нет
    """
    if user is None:
        return ""
    try:
        from app.models.user_organization import UserOrganization
        from app.models.department import Department
        from sqlalchemy import select as _sel
        # 1. В пределах org закупки
        if org_id is not None:
            res = await db.execute(
                _sel(Department.name)
                .join(UserOrganization, UserOrganization.dept_id == Department.id)
                .where(
                    UserOrganization.user_id == user.id,
                    UserOrganization.org_id == org_id,
                )
                .order_by(UserOrganization.id)
                .limit(1)
            )
            name = res.scalar_one_or_none()
            if name:
                return name
        # 2. Любая первая
        res = await db.execute(
            _sel(Department.name)
            .join(UserOrganization, UserOrganization.dept_id == Department.id)
            .where(UserOrganization.user_id == user.id)
            .order_by(UserOrganization.id)
            .limit(1)
        )
        name = res.scalar_one_or_none()
        if name:
            return name
    except Exception:
        pass
    # 3. Legacy строковое поле
    return getattr(user, "department", None) or ""


async def _resolve_user_position(user, db, org_id: Optional[int] = None) -> str:
    """Возвращает должность пользователя для шаблона СЗ.

    Тонкая обёртка над app.services.user_position.resolve_user_position —
    единственном источнике правил резолюции (Правило №6: не считать должность
    заново в каждом месте). Приоритет см. в докстринге resolve_user_position:
    UO.position по org_id → единственное/первое членство → User.position (legacy,
    только когда членств нет вовсе).
    """
    if user is None:
        return ""
    from app.services.user_position import resolve_user_position
    try:
        from app.models.user_organization import UserOrganization
        from sqlalchemy import select as _sel
        rows = (
            await db.execute(
                _sel(UserOrganization)
                .where(UserOrganization.user_id == user.id)
                .order_by(UserOrganization.id)
            )
        ).scalars().all()
    except Exception:
        rows = []
    return resolve_user_position(user, org_id=org_id, memberships=rows) or ""


def _format_service_term(p) -> str:
    """Build the human-readable service-term string for docx templates.

    Phase 19 — three modes:
      - range:    "с 01.05.2026 по 31.05.2026"
      - duration: "в течение 30 календарных дней после заключения договора"
      - deadline: "до 30.06.2026 включительно"
    """
    mode = getattr(p, "service_term_mode", None)
    if mode == "range" and p.service_start_date and p.service_end_date:
        return (
            f"с {_fmt_date(p.service_start_date)} "
            f"по {_fmt_date(p.service_end_date)}"
        )
    if mode == "duration" and getattr(p, "service_term_days", None):
        type_name = {
            "calendar": "календарных",
            "working":  "рабочих",
        }.get(getattr(p, "service_term_type", None) or "calendar", "календарных")
        return f"в течение {p.service_term_days} {type_name} дней после заключения договора"
    if mode == "deadline" and getattr(p, "service_deadline_date", None):
        return f"до {_fmt_date(p.service_deadline_date)} включительно"
    return ""
