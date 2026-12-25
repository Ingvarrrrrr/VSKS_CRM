"""SSOT группировки позиций авансового отчёта по мероприятиям для документов (.docx).

Формирует `advance_event_groups` (с разбивкой на `goods` и `services`),
`advance_items_by_events_text`, `advance_items_by_events_and_kind_text` / `items_description`
и обогащает `items` / `contract_items` полями `type`, `item_kind`, `event_id`,
`event_name`, `contractor_name`, `contractor_full_name` при `purchase_method == 'advance'`.
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import select

from app.services.documents.advance_amount import item_amount
from app.services.documents.formatting import _fmt_money, _fmt_quantity, _rubles_to_words
from app.services.item_types import normalize_item_type

NO_EVENT_LABEL = "Без мероприятия"


def _safe_rel(obj: Any, attr: str) -> Any:
    """Читает relationship без триггера lazy-load (MissingGreenlet) у ORM."""
    if obj is None:
        return None
    if hasattr(obj, "_sa_instance_state"):
        return obj.__dict__.get(attr)
    return getattr(obj, attr, None)


def resolve_advance_item_kind_label(raw_type: Optional[str], *, product: Any = None) -> str:
    """Возвращает 'Услуга' или 'Товар' (дефолт 'Товар')."""
    norm = normalize_item_type(raw_type)
    if norm is None and product is not None:
        norm = normalize_item_type(getattr(product, "item_kind", None))
    return "Услуга" if norm in ("услуга", "работа") else "Товар"


def resolve_item_contractor_full_name(item: Any, *, contractor_names: Optional[dict[int, str]] = None) -> str:
    """Полное наименование контрагента позиции: Contractor.full_name -> name -> item.contractor_name."""
    cid = getattr(item, "contractor_id", None)
    if contractor_names is not None and cid and cid in contractor_names:
        mapped = (contractor_names.get(cid) or "").strip()
        if mapped:
            return mapped
    ctr = _safe_rel(item, "contractor")
    if ctr is not None:
        full_name = (getattr(ctr, "full_name", None) or "").strip()
        short_name = (getattr(ctr, "name", None) or "").strip()
        if full_name or short_name:
            return full_name or short_name
    return (getattr(item, "contractor_name", None) or "").strip()


def resolve_item_event(
    item: Any, p: Any, *, event_names: Optional[dict[int, str]] = None,
) -> tuple[Optional[int], str]:
    """Определяет (event_id, event_name) для позиции с фолбэком на мероприятие закупки."""
    item_ev_id = getattr(item, "event_id", None)
    p_ev_id = getattr(p, "event_id", None)
    eff_ev_id = item_ev_id if item_ev_id is not None else p_ev_id

    ev_name: Optional[str] = None
    if eff_ev_id is not None:
        if event_names is not None and eff_ev_id in event_names:
            ev_name = event_names.get(eff_ev_id)
        if not ev_name and item_ev_id is not None:
            ev_obj = _safe_rel(item, "event")
            ev_name = getattr(ev_obj, "name", None) if ev_obj is not None else getattr(item, "event_name", None)
        if not ev_name and p_ev_id is not None and eff_ev_id == p_ev_id:
            p_ev_obj = _safe_rel(p, "event")
            ev_name = getattr(p_ev_obj, "name", None) if p_ev_obj is not None else getattr(p, "event_name", None)
    else:
        ev_name = getattr(item, "event_name", None) or getattr(p, "event_name", None)

    clean = str(ev_name or "").strip()
    return (eff_ev_id, clean) if clean else (None, NO_EVENT_LABEL)


def enrich_advance_item_dict(
    entry: dict, item: Any, p: Any, *,
    event_names: Optional[dict[int, str]] = None, contractor_names: Optional[dict[int, str]] = None,
) -> dict:
    """Обогащает элемент `items` / `contract_items` полями авансового отчёта."""
    product = _safe_rel(item, "product")
    kind_label = resolve_advance_item_kind_label(getattr(item, "item_type", None), product=product)
    ev_id, ev_name = resolve_item_event(item, p, event_names=event_names)
    contractor_full = resolve_item_contractor_full_name(item, contractor_names=contractor_names)
    entry.update({
        "type": kind_label,
        "item_kind": kind_label,
        "event_id": ev_id,
        "event_name": ev_name if (ev_id is not None or ev_name != NO_EVENT_LABEL) else "",
        "contractor_name": contractor_full,
        "contractor_full_name": contractor_full,
    })
    return entry


def _format_advance_item_line(
    idx: int,
    it: dict,
    *,
    include_type: bool = True,
    indent: str = "  ",
) -> str:
    qty_str = (it.get("quantity") or "").strip()
    unit_str = (it.get("unit") or "").strip()
    unit_price_str = (it.get("unit_price") or "").strip()
    total_str = it.get("total_price") or "0,00"
    qty_part = f"{qty_str} {unit_str}".strip() if qty_str else ""
    if qty_part and unit_price_str:
        calc_part = f"{qty_part} × {unit_price_str} руб. = {total_str} руб."
    elif qty_part:
        calc_part = f"{qty_part} — {total_str} руб."
    else:
        calc_part = f"{total_str} руб."
    contractor = (it.get("contractor_full_name") or "").strip()
    ctr_suffix = f" (Контрагент: {contractor})" if contractor else ""
    type_prefix = f"[{it['type']}] " if include_type else ""
    return f"{indent}{idx}. {type_prefix}{it['name']} — {calc_part}{ctr_suffix}"


def _format_event_kind_block(
    ev_name: str,
    is_no_event: bool,
    goods: list[dict],
    goods_subtotal: str,
    services: list[dict],
    services_subtotal: str,
    subtotal_str: str,
    *,
    with_event_header: bool,
) -> str:
    """Форматирует блок одного мероприятия с разбивкой на «Товары» и «Услуги»."""
    sub_indent = "  " if with_event_header else ""
    item_indent = "    " if with_event_header else "  "
    lines: list[str] = []
    if with_event_header:
        lines.append(NO_EVENT_LABEL if is_no_event else f"Мероприятие: {ev_name}")
    for section_title, section_items, sec_subtotal, total_label in (
        ("Товары:", goods, goods_subtotal, "Итого товары"),
        ("Услуги:", services, services_subtotal, "Итого услуги"),
    ):
        if not section_items:
            continue
        lines.append(f"{sub_indent}{section_title}")
        lines.extend(
            _format_advance_item_line(idx, it, include_type=False, indent=item_indent)
            for idx, it in enumerate(section_items, start=1)
        )
        lines.append(f"{sub_indent}{total_label}: {sec_subtotal} руб.")
    if with_event_header:
        lines.append(
            f"  Итого ({NO_EVENT_LABEL}): {subtotal_str} руб."
            if is_no_event
            else f"  Итого по мероприятию «{ev_name}»: {subtotal_str} руб."
        )
    return "\n".join(lines)


def build_advance_events_context(
    p: Any, *, event_names: Optional[dict[int, str]] = None, contractor_names: Optional[dict[int, str]] = None,
) -> dict[str, Any]:
    """Чистая сборка `advance_event_groups`, `advance_items_by_events_text` и `advance_items_by_events_and_kind_text`."""
    if getattr(p, "purchase_method", None) != "advance":
        return {
            "advance_event_groups": [],
            "advance_items_by_events_text": "",
            "advance_items_by_events_and_kind_text": "",
        }

    grouped_order: list[Any] = []
    grouped_meta: dict[Any, tuple[Optional[int], str, bool]] = {}
    grouped_items: dict[Any, list[dict]] = {}
    for item in (getattr(p, "items", None) or []):
        ev_id, ev_name = resolve_item_event(item, p, event_names=event_names)
        is_no_event = ev_id is None and ev_name == NO_EVENT_LABEL
        g_key: Any = None if is_no_event else (ev_id if ev_id is not None else f"name:{ev_name}")
        if g_key not in grouped_items:
            grouped_items[g_key] = []
            grouped_meta[g_key] = (ev_id, ev_name, is_no_event)
            if not is_no_event:
                grouped_order.append(g_key)
        product = _safe_rel(item, "product")
        kind_label = resolve_advance_item_kind_label(getattr(item, "item_type", None), product=product)
        contractor_full = resolve_item_contractor_full_name(item, contractor_names=contractor_names)
        amt = item_amount(item)
        unit_price_raw, qty_raw = getattr(item, "unit_price", None), getattr(item, "quantity", None)
        grouped_items[g_key].append({
            "num": len(grouped_items[g_key]) + 1, "item_id": getattr(item, "id", None),
            "name": (getattr(item, "item_name", None) or "").strip(),
            "type": kind_label, "item_kind": kind_label,
            "quantity": _fmt_quantity(qty_raw) if qty_raw is not None else "",
            "unit": (getattr(item, "unit", None) or "").strip(),
            "unit_price": _fmt_money(unit_price_raw) if unit_price_raw is not None else "",
            "total_price": _fmt_money(amt), "total": _fmt_money(amt), "total_numeric": amt,
            "contractor_name": contractor_full, "contractor_full_name": contractor_full,
            "event_id": ev_id, "event_name": "" if is_no_event else ev_name,
        })

    if None in grouped_items:
        grouped_order.append(None)

    has_event_header = len(grouped_order) > 1 or (
        len(grouped_order) == 1 and not grouped_meta[grouped_order[0]][2]
    )
    groups: list[dict[str, Any]] = []
    text_blocks: list[str] = []
    kind_text_blocks: list[str] = []
    total_val = 0.0
    for g_idx, g_key in enumerate(grouped_order, start=1):
        ev_id, ev_name, is_no_event = grouped_meta[g_key]
        g_items = grouped_items[g_key]
        subtotal_val = sum(it["total_numeric"] for it in g_items)
        total_val += subtotal_val
        subtotal_str = _fmt_money(subtotal_val)

        goods = [{**it, "num": idx} for idx, it in enumerate((it for it in g_items if it["type"] == "Товар"), start=1)]
        services = [{**it, "num": idx} for idx, it in enumerate((it for it in g_items if it["type"] == "Услуга"), start=1)]
        goods_subtotal_val = sum(it["total_numeric"] for it in goods)
        services_subtotal_val = sum(it["total_numeric"] for it in services)
        goods_subtotal_str = _fmt_money(goods_subtotal_val)
        services_subtotal_str = _fmt_money(services_subtotal_val)

        groups.append({
            "num": g_idx, "event_id": ev_id, "event_name": ev_name, "is_no_event": is_no_event,
            "items": g_items, "items_count": len(g_items),
            "subtotal": subtotal_str, "subtotal_numeric": subtotal_val, "subtotal_words": _rubles_to_words(subtotal_val),
            "goods": goods,
            "goods_subtotal": goods_subtotal_str,
            "goods_subtotal_words": _rubles_to_words(goods_subtotal_val),
            "services": services,
            "services_subtotal": services_subtotal_str,
            "services_subtotal_words": _rubles_to_words(services_subtotal_val),
        })
        header = NO_EVENT_LABEL if is_no_event else f"Мероприятие: {ev_name}"
        lines = [header] + [_format_advance_item_line(idx, it) for idx, it in enumerate(g_items, start=1)]
        lines.append(
            f"  Итого ({NO_EVENT_LABEL}): {subtotal_str} руб."
            if is_no_event
            else f"  Итого по мероприятию «{ev_name}»: {subtotal_str} руб."
        )
        text_blocks.append("\n".join(lines))
        kind_text_blocks.append(_format_event_kind_block(
            ev_name, is_no_event,
            goods, goods_subtotal_str,
            services, services_subtotal_str,
            subtotal_str,
            with_event_header=has_event_header,
        ))

    if text_blocks:
        total_line = f"Общий итог: {_fmt_money(total_val)} руб."
        text_blocks.append(total_line)
        kind_text_blocks.append(total_line)
    return {
        "advance_event_groups": groups,
        "advance_items_by_events_text": "\n\n".join(text_blocks),
        "advance_items_by_events_and_kind_text": "\n\n".join(kind_text_blocks),
        "advance_items_total_numeric": total_val,
        "advance_items_total": _fmt_money(total_val),
    }


async def load_advance_event_and_contractor_maps(p: Any, db: Any) -> tuple[dict[int, str], dict[int, str]]:
    """Batch-загрузка названий Event и полных имён Contractor из БД без N+1."""
    event_names: dict[int, str] = {}
    contractor_names: dict[int, str] = {}
    if db is None:
        return event_names, contractor_names

    items = list(getattr(p, "items", None) or [])
    event_ids = {getattr(it, "event_id", None) for it in items if getattr(it, "event_id", None)}
    if getattr(p, "event_id", None):
        event_ids.add(p.event_id)
    if event_ids:
        from app.models.event import Event
        res = await db.execute(select(Event.id, Event.name).where(Event.id.in_(event_ids)))
        event_names = {eid: ename for eid, ename in res.all() if ename}

    contractor_ids = {getattr(it, "contractor_id", None) for it in items if getattr(it, "contractor_id", None)}
    if contractor_ids:
        from app.models.contractor import Contractor
        res = await db.execute(select(Contractor.id, Contractor.full_name, Contractor.name).where(Contractor.id.in_(contractor_ids)))
        for cid, full_name, short_name in res.all():
            best = (full_name or "").strip() or (short_name or "").strip()
            if best:
                contractor_names[cid] = best
    return event_names, contractor_names


async def apply_advance_events_context(context: dict, p: Any, db: Any) -> dict[str, Any]:
    """Проставляет контекст мероприятий аванса и обогащает items/contract_items."""
    if getattr(p, "purchase_method", None) != "advance":
        context["advance_event_groups"] = []
        context["advance_items_by_events_text"] = ""
        context["advance_items_by_events_and_kind_text"] = ""
        context.setdefault("items_description", "")
        return {
            "advance_event_groups": [],
            "advance_items_by_events_text": "",
            "advance_items_by_events_and_kind_text": "",
        }

    event_names, contractor_names = await load_advance_event_and_contractor_maps(p, db)
    adv_ctx = build_advance_events_context(p, event_names=event_names, contractor_names=contractor_names)
    context["advance_event_groups"] = adv_ctx["advance_event_groups"]
    context["advance_items_by_events_text"] = adv_ctx["advance_items_by_events_text"]
    context["advance_items_by_events_and_kind_text"] = adv_ctx["advance_items_by_events_and_kind_text"]
    context["items_description"] = adv_ctx["advance_items_by_events_text"]

    p_items = list(getattr(p, "items", None) or [])
    items_by_id = {getattr(it, "id", None): it for it in p_items if getattr(it, "id", None) is not None}
    for key in ("items", "items_list", "contract_items"):
        rows = context.get(key)
        if not isinstance(rows, list):
            continue
        for idx, entry in enumerate(rows):
            if not isinstance(entry, dict):
                continue
            src_item = items_by_id.get(entry.get("item_id")) if entry.get("item_id") is not None else None
            if src_item is None and idx < len(p_items):
                src_item = p_items[idx]
            if src_item is not None:
                enrich_advance_item_dict(entry, src_item, p, event_names=event_names, contractor_names=contractor_names)
    return adv_ctx
