"""
Единый источник правды (SSOT, Правило №6) для статусов сроков действия документов ТС
на дашборде автопарка:

- expiring: срок действия истекает в ближайшие N дней (today <= expires_at <= today + N)
- expired: срок действия уже истёк (expires_at < today)

Источники сроков по каждой машине:
  1. Колонки Vehicle: insurance_until (ОСАГО), tech_inspection_until (Техосмотр),
     first_aid_kit_until (Аптечка), tracker_paid_until (Трекер).
     (Даты поверки extinguisher_check_date / tachograph_check_date — даты прошлых поверок,
      а не сроки окончания, поэтому не считаются просроченными документами.)
  2. Таблица FleetDocument (исключая purchase_contract).
  3. Таблица VehicleAttachment (если заполнено expires_at).
  4. Таблица VehiclePass (произвольные пропуска с expires_at).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.organization import Organization
from app.models.user import User
from app.models.vehicle import Vehicle
from app.services.fleet_dashboard_helpers import _apply_visibility
from app.services.vehicle_model_images import resolve_vehicle_model_image_payload

DEFAULT_DOCS_HORIZON_DAYS = 30

FLEET_DOC_TYPE_LABELS: dict[str, str] = {
    "osago": "ОСАГО",
    "sts": "СТС",
    "pts": "ПТС",
    "to": "Техосмотр",
    "tech_inspection": "Техосмотр",
    "tachograph": "Тахограф",
    "fpg": "ФПГ",
    "kasko": "КАСКО",
    "dk": "Диагностическая карта",
    "first_aid_kit": "Аптечка",
    "tracker": "Трекер (оплата)",
}

_CANONICAL_DOC_GROUP: dict[str, str] = {
    "to": "tech_inspection",
}


def _norm_number(value: Optional[str]) -> str:
    return (value or "").strip().lower()


def _format_pass_label(name: Optional[str]) -> str:
    raw = (name or "").strip() or "Пропуск"
    if raw.lower().startswith("пропуск"):
        return raw
    return f"Пропуск {raw}"


def _vehicle_brand_model(vehicle: Any) -> str:
    title = f"{getattr(vehicle, 'brand', None) or ''} {getattr(vehicle, 'model', None) or ''}".strip()
    if title:
        return title
    return getattr(vehicle, "plate", None) or getattr(vehicle, "vin", None) or f"ТС #{vehicle.id}"


def _extract_raw_doc_candidates(vehicle: Any) -> list[dict[str, Any]]:
    """Собирает все документы с датой окончания из полей ТС и связанных таблиц."""
    candidates: list[dict[str, Any]] = []

    field_specs = (
        ("insurance_until", "osago", "osago", "ОСАГО", getattr(vehicle, "insurance_policy_number", None)),
        ("tech_inspection_until", "tech_inspection", "tech_inspection", "Техосмотр", None),
        ("first_aid_kit_until", "first_aid_kit", "first_aid_kit", "Аптечка", None),
        ("tracker_paid_until", "tracker", "tracker", "Трекер (оплата)", None),
    )
    for attr, canon, doc_type, label, number in field_specs:
        exp = getattr(vehicle, attr, None)
        if exp is not None:
            candidates.append({
                "canon": canon,
                "type": doc_type,
                "label": label,
                "number": (number or "").strip() or None,
                "expires_at": exp,
                "source": "vehicle_field",
            })

    for doc in getattr(vehicle, "fleet_documents", None) or ():
        exp = getattr(doc, "expires_at", None)
        dtype = (getattr(doc, "type", None) or "").strip()
        if exp is None or dtype == "purchase_contract":
            continue
        canon = _CANONICAL_DOC_GROUP.get(dtype, dtype or "other")
        candidates.append({
            "canon": canon,
            "type": dtype or "other",
            "label": FLEET_DOC_TYPE_LABELS.get(dtype, dtype or "Документ"),
            "number": (getattr(doc, "number", None) or "").strip() or None,
            "expires_at": exp,
            "source": "fleet_document",
        })

    for att in getattr(vehicle, "attachments", None) or ():
        exp = getattr(att, "expires_at", None)
        if exp is None:
            continue
        kind = (getattr(att, "kind", None) or "").strip()
        canon = _CANONICAL_DOC_GROUP.get(kind, kind or f"att:{getattr(att, 'id', '')}")
        label = FLEET_DOC_TYPE_LABELS.get(kind) or (getattr(att, "name", None) or kind or "Документ")
        candidates.append({
            "canon": canon,
            "type": kind or "attachment",
            "label": label,
            "number": (getattr(att, "policy_number", None) or "").strip() or None,
            "expires_at": exp,
            "source": "vehicle_attachment",
        })

    for vp in getattr(vehicle, "passes", None) or ():
        exp = getattr(vp, "expires_at", None)
        if exp is None:
            continue
        pass_name = (getattr(vp, "name", None) or "").strip()
        candidates.append({
            "canon": f"pass:{pass_name.lower()}",
            "type": "pass",
            "label": _format_pass_label(pass_name),
            "number": None,
            "expires_at": exp,
            "source": "vehicle_pass",
        })

    return candidates


def _deduplicate_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Убирает дубли одного и того же документа между полями Vehicle и таблицами."""
    by_slot: dict[tuple[str, date], list[dict[str, Any]]] = {}
    for item in candidates:
        slot_key = (item["canon"], item["expires_at"])
        bucket = by_slot.setdefault(slot_key, [])
        item_num = _norm_number(item["number"])

        merged = False
        for existing in bucket:
            existing_num = _norm_number(existing["number"])
            if not item_num or not existing_num or item_num == existing_num:
                if not existing_num and item_num:
                    existing["number"] = item["number"]
                merged = True
                break
        if not merged:
            bucket.append(dict(item))

    deduped: list[dict[str, Any]] = []
    for bucket in by_slot.values():
        deduped.extend(bucket)
    return deduped


def collect_vehicle_documents(
    vehicle: Any,
    today: Optional[date] = None,
    horizon_days: int = DEFAULT_DOCS_HORIZON_DAYS,
) -> dict[str, list[dict[str, Any]]]:
    """Возвращает для ТС списки истекающих (`expiring`) и просроченных (`expired`) документов."""
    ref_today = today or date.today()
    horizon_date = ref_today + timedelta(days=horizon_days)

    deduped = _deduplicate_candidates(_extract_raw_doc_candidates(vehicle))
    expiring: list[dict[str, Any]] = []
    expired: list[dict[str, Any]] = []

    for item in deduped:
        exp: date = item["expires_at"]
        days_left = (exp - ref_today).days
        if exp < ref_today:
            expired.append({
                "type": item["type"],
                "label": item["label"],
                "number": item["number"],
                "expires_at": exp.isoformat(),
                "days_left": days_left,
                "days_overdue": -days_left,
                "status": "expired",
                "source": item["source"],
            })
        elif exp <= horizon_date:
            expiring.append({
                "type": item["type"],
                "label": item["label"],
                "number": item["number"],
                "expires_at": exp.isoformat(),
                "days_left": days_left,
                "days_overdue": 0,
                "status": "expiring",
                "source": item["source"],
            })

    expiring.sort(key=lambda d: (d["days_left"], d["label"]))
    expired.sort(key=lambda d: (-d["days_overdue"], d["label"]))
    return {"expiring": expiring, "expired": expired}


def _serialize_vehicle_entry(
    vehicle: Any,
    docs: list[dict[str, Any]],
    owner_org_name: str,
    status: str,
) -> dict[str, Any]:
    img_payload = resolve_vehicle_model_image_payload(
        brand=getattr(vehicle, "brand", None),
        model=getattr(vehicle, "model", None),
        props=getattr(vehicle, "props", None),
    )
    return {
        "id": vehicle.id,
        "vehicle_id": vehicle.id,
        "plate": getattr(vehicle, "plate", None) or "",
        "vin": getattr(vehicle, "vin", None) or "",
        "brand": getattr(vehicle, "brand", None) or "",
        "model": getattr(vehicle, "model", None) or "",
        "brand_model": _vehicle_brand_model(vehicle),
        "state": getattr(vehicle, "state", None) or "unknown",
        "type": getattr(vehicle, "type", None),
        "body_type": getattr(vehicle, "body_type", None),
        "model_image_id": img_payload["model_image_id"],
        "model_image_url": img_payload["model_image_url"],
        "owner_org_name": owner_org_name or "",
        "location_city": getattr(vehicle, "location_city", None) or "",
        "docs": docs,
        "docs_count": len(docs),
        "expiring_docs": docs if status == "expiring" else [],
        "expired_docs": docs if status == "expired" else [],
        "min_days_left": min(d["days_left"] for d in docs),
        "max_days_overdue": max(d["days_overdue"] for d in docs),
    }


async def fetch_vehicle_docs_report(
    db: AsyncSession,
    current_user: User,
    horizon_days: int = DEFAULT_DOCS_HORIZON_DAYS,
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Единый расчёт для summary и drilldown по документам ТС."""
    ref_today = today or date.today()
    horizon_date = ref_today + timedelta(days=horizon_days)

    q = (
        select(Vehicle, Organization.name.label("owner_org_name"))
        .outerjoin(Organization, Organization.id == Vehicle.owner_org_id)
        .options(
            selectinload(Vehicle.fleet_documents),
            selectinload(Vehicle.attachments),
            selectinload(Vehicle.passes),
        )
    )
    q = _apply_visibility(q, current_user)
    res = await db.execute(q)
    rows = (res.unique() if hasattr(res, "unique") else res).all()

    expiring_vehicles: list[dict[str, Any]] = []
    expired_vehicles: list[dict[str, Any]] = []

    for row in rows:
        vehicle = row[0] if isinstance(row, tuple) or hasattr(row, "__getitem__") else row
        owner_org_name = (
            row[1]
            if isinstance(row, tuple) or (hasattr(row, "__len__") and len(row) > 1)
            else getattr(row, "owner_org_name", "")
        ) or ""

        buckets = collect_vehicle_documents(
            vehicle, today=ref_today, horizon_days=horizon_days
        )
        if buckets["expiring"]:
            expiring_vehicles.append(
                _serialize_vehicle_entry(vehicle, buckets["expiring"], owner_org_name, "expiring")
            )
        if buckets["expired"]:
            expired_vehicles.append(
                _serialize_vehicle_entry(vehicle, buckets["expired"], owner_org_name, "expired")
            )

    expiring_vehicles.sort(key=lambda v: (v["min_days_left"], v["plate"] or v["brand_model"]))
    expired_vehicles.sort(key=lambda v: (-v["max_days_overdue"], v["plate"] or v["brand_model"]))

    summary = {
        "horizon_days": horizon_days,
        "horizon_date": horizon_date.isoformat(),
        "expiring_vehicles_count": len(expiring_vehicles),
        "expiring_docs_count": sum(v["docs_count"] for v in expiring_vehicles),
        "expired_vehicles_count": len(expired_vehicles),
        "expired_docs_count": sum(v["docs_count"] for v in expired_vehicles),
    }

    return {
        "summary": summary,
        "expiring_vehicles": expiring_vehicles,
        "expired_vehicles": expired_vehicles,
    }
