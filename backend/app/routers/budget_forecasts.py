"""API-роутер модуля «Прогноз расходов» (/api/forecasts)."""
from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import get_current_user, get_org_filter, get_single_org_id
from app.database import get_db
from app.models.budget_forecast import BudgetForecast, BudgetForecastItem, FeoForecastMapping
from app.models.feo_category import FeoCategory
from app.models.subsidy import Subsidy
from app.models.user import User
from app.schemas.budget_forecast import (
    ForecastCreateIn,
    ForecastDetailOut,
    ForecastItemPatchIn,
    ForecastListItemOut,
    ForecastPreviewOut,
    ForecastRecalculateIn,
)
from app.services.forecast_engine import (
    _enforce_contracting_leads_payment,
    build_forecast_response,
    compute_event_months,
    compute_uniform_months,
    distribute_amount,
    recalculate_forecast_items,
    rollup_forecast_groups,
    round2,
)
from app.services.forecast_excel import build_forecast_excel
from app.services.subsidy_cumulative_excel import export_subsidy_cumulative_excel
from app.services.forecast_history import (
    HistoricalProfileData,
    blend_category_profile,
    load_historical_profiles,
)
from app.services.forecast_parsers import (
    load_subsidy_feo_items,
    parse_crm_feo_excel,
    parse_fadm_excel,
)
from app.utils.http import content_disposition
from app.utils.text import normalize_feo_name

router = APIRouter(prefix="/api/forecasts", tags=["forecasts"])


def _check_org_access(forecast: Optional[BudgetForecast], current_user: User) -> BudgetForecast:
    if forecast is None:
        raise HTTPException(404, "Прогноз расходов не найден")
    allowed_orgs = get_org_filter(current_user)
    if allowed_orgs is not None:
        if forecast.org_id is not None and forecast.org_id not in allowed_orgs:
            raise HTTPException(403, "Нет доступа к прогнозу другой организации")
        if forecast.org_id is None and forecast.created_by_id != current_user.id:
            raise HTTPException(403, "Нет доступа к прогнозу")
    return forecast


async def _validate_subsidies_org(db: AsyncSession, subsidy_ids: List[int], current_user: User) -> None:
    if not subsidy_ids:
        return
    allowed_orgs = get_org_filter(current_user)
    if allowed_orgs is None:
        return
    rows = (await db.execute(select(Subsidy.id, Subsidy.org_id).where(Subsidy.id.in_(subsidy_ids)))).all()
    for _, s_org in rows:
        if s_org is not None and s_org not in allowed_orgs:
            raise HTTPException(403, "Нет доступа к субсидии другой организации")


async def _load_forecast_bundle(
    db: AsyncSession,
    forecast: BudgetForecast,
    history: Optional[HistoricalProfileData] = None,
) -> Dict[str, Any]:
    items = (await db.execute(
        select(BudgetForecastItem)
        .where(BudgetForecastItem.forecast_id == forecast.id)
        .order_by(BudgetForecastItem.sort_order, BudgetForecastItem.id)
    )).scalars().all()

    sub_ids = [int(s) for s in (forecast.source_subsidy_ids or []) if s]
    if sub_ids and history is None:
        history = await load_historical_profiles(
            db, sub_ids, dict(forecast.year_weights or {})
        )
    source_subsidies: List[Dict[str, Any]] = []
    if history is not None and history.subsidies:
        source_subsidies = [
            {
                "id": int(s["id"]),
                "name": s["name"],
                "year": int(s["year"]),
                "weight": float(s["weight"]),
            }
            for s in history.subsidies
        ]
    elif sub_ids:
        weights = {str(k): float(v) for k, v in (forecast.year_weights or {}).items()}
        subs = (await db.execute(select(Subsidy).where(Subsidy.id.in_(sub_ids)))).scalars().all()
        for s in subs:
            w = weights.get(str(s.year), weights.get(str(s.id), 1.0))
            source_subsidies.append({"id": s.id, "name": s.name, "year": int(s.year), "weight": float(w)})

    return build_forecast_response(
        forecast, list(items), source_subsidies=source_subsidies, history=history
    )


@router.get("", response_model=List[ForecastListItemOut])
async def list_forecasts(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = select(BudgetForecast)
    allowed_orgs = get_org_filter(current_user)
    if allowed_orgs is not None:
        q = q.where(
            (BudgetForecast.org_id.in_(allowed_orgs))
            | ((BudgetForecast.org_id.is_(None)) & (BudgetForecast.created_by_id == current_user.id))
        )
    forecasts = (await db.execute(q.order_by(BudgetForecast.updated_at.desc(), BudgetForecast.id.desc()))).scalars().all()
    if not forecasts:
        return []

    f_ids = [f.id for f in forecasts]
    all_items = (await db.execute(
        select(
            BudgetForecastItem.forecast_id,
            BudgetForecastItem.is_group,
            BudgetForecastItem.item_type,
            BudgetForecastItem.annual_plan,
            BudgetForecastItem.contracting_months,
            BudgetForecastItem.payment_months,
        ).where(BudgetForecastItem.forecast_id.in_(f_ids))
    )).all()
    stats: Dict[int, tuple[int, float, float, float]] = {}
    f_exclude = {f.id: bool(f.exclude_payroll) for f in forecasts}
    for row in all_items:
        cnt, t_plan, t_contr, t_pay = stats.get(row.forecast_id, (0, 0.0, 0.0, 0.0))
        cnt += 1
        if not row.is_group and not (f_exclude.get(row.forecast_id) and row.item_type == "payroll"):
            t_plan += float(row.annual_plan or 0)
            t_contr += sum(float(x) for x in (row.contracting_months or []))
            t_pay += sum(float(x) for x in (row.payment_months or []))
        stats[row.forecast_id] = (cnt, t_plan, t_contr, t_pay)

    out: List[ForecastListItemOut] = []
    for f in forecasts:
        cnt, tot, tot_c, tot_p = stats.get(f.id, (0, 0.0, 0.0, 0.0))
        out.append(ForecastListItemOut(
            id=f.id,
            org_id=f.org_id,
            created_by_id=f.created_by_id,
            name=f.name,
            target_year=f.target_year,
            source_type=f.source_type,
            target_subsidy_id=f.target_subsidy_id,
            source_subsidy_ids=list(f.source_subsidy_ids or []),
            year_weights=dict(f.year_weights or {}),
            exclude_payroll=bool(f.exclude_payroll),
            total_annual_plan=round2(tot),
            total_contracting=round2(tot_c),
            total_payment=round2(tot_p),
            items_count=cnt,
            created_at=f.created_at,
            updated_at=f.updated_at,
        ))
    return out


@router.post("/preview-upload", response_model=ForecastPreviewOut)
async def preview_forecast_upload(
    file: UploadFile = File(...),
    source_type: str = Form("fadm_excel"),
    target_year: Optional[int] = Form(None),
    _: User = Depends(get_current_user),
):
    fname = (file.filename or "").lower()
    if not fname.endswith((".xlsx", ".xlsm")):
        raise HTTPException(400, "Поддерживаются только файлы .xlsx / .xlsm")
    content = await file.read()
    try:
        if source_type in ("crm_excel", "crm_feo_excel"):
            parsed = parse_crm_feo_excel(content)
            parsed["target_year"] = target_year or 2027
        else:
            parsed = parse_fadm_excel(content, target_year=target_year)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(400, f"Ошибка разбора файла: {exc}")
    return parsed


@router.post("", response_model=ForecastDetailOut)
async def create_forecast(
    body: ForecastCreateIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sub_check = list(body.source_subsidy_ids or [])
    if body.target_subsidy_id:
        sub_check.append(body.target_subsidy_id)
    await _validate_subsidies_org(db, sub_check, current_user)

    raw_items: List[Dict[str, Any]]
    if body.items is not None:
        raw_items = [it.model_dump() for it in body.items]
    elif body.source_type == "subsidy" and body.target_subsidy_id:
        raw_items = await load_subsidy_feo_items(db, body.target_subsidy_id)
    else:
        raise HTTPException(400, "Необходимо передать список строк items или указать target_subsidy_id")

    if not raw_items:
        raise HTTPException(400, "Список статей ФЭО пуст")

    org_id = get_single_org_id(current_user)
    if org_id is None:
        org_id = current_user.org_id

    forecast = BudgetForecast(
        org_id=org_id,
        created_by_id=current_user.id,
        name=body.name.strip(),
        target_year=body.target_year,
        source_type=body.source_type,
        target_subsidy_id=body.target_subsidy_id,
        source_subsidy_ids=[int(s) for s in body.source_subsidy_ids],
        year_weights=dict(body.year_weights),
        exclude_payroll=bool(body.exclude_payroll),
    )
    db.add(forecast)
    await db.flush()

    temp_to_id: Dict[str, int] = {}
    created_items: List[BudgetForecastItem] = []

    for idx, r in enumerate(raw_items, start=1):
        p_tid = r.get("parent_temp_id")
        parent_id = temp_to_id.get(p_tid) if p_tid else None
        mode = r.get("mode") or r.get("default_mode") or "history"
        plan = round2(float(r.get("annual_plan") or 0))
        c_m = r.get("contracting_months") or [0.0] * 12
        p_m = r.get("payment_months") or [0.0] * 12
        if mode == "event" and (r.get("event_quarter") or r.get("event_month") or r.get("advance_percent") is not None):
            c_m, p_m = compute_event_months(
                plan, r.get("event_quarter"), r.get("event_month"), r.get("advance_percent"),
            )

        item = BudgetForecastItem(
            forecast_id=forecast.id,
            parent_id=parent_id,
            sort_order=int(r.get("sort_order") or idx),
            code=r.get("code"),
            name=str(r.get("name") or "").strip()[:1000] or f"Строка {idx}",
            level=int(r.get("level") or 1),
            is_group=bool(r.get("is_group")),
            item_type=r.get("item_type") or "other",
            annual_plan=Decimal(str(plan)),
            mode=mode,
            matched_category_ids=list(r.get("matched_category_ids") or []),
            matched_category_names=[],
            contracting_months=c_m,
            payment_months=p_m,
            raw_note=r.get("raw_note"),
        )
        db.add(item)
        await db.flush()
        tid = r.get("temp_id")
        if tid:
            temp_to_id[str(tid)] = item.id
        created_items.append(item)

    history = await recalculate_forecast_items(db, forecast, created_items, rematch_all=False)
    await db.commit()
    await db.refresh(forecast)
    return await _load_forecast_bundle(db, forecast, history=history)


@router.get("/{forecast_id}", response_model=ForecastDetailOut)
async def get_forecast(
    forecast_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    forecast = _check_org_access(await db.get(BudgetForecast, forecast_id), current_user)
    return await _load_forecast_bundle(db, forecast)


@router.patch("/{forecast_id}/items/{item_id}", response_model=ForecastDetailOut)
async def patch_forecast_item(
    forecast_id: int,
    item_id: int,
    body: ForecastItemPatchIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    forecast = _check_org_access(await db.get(BudgetForecast, forecast_id), current_user)
    items = (await db.execute(
        select(BudgetForecastItem)
        .where(BudgetForecastItem.forecast_id == forecast.id)
        .order_by(BudgetForecastItem.sort_order, BudgetForecastItem.id)
    )).scalars().all()
    item = next((it for it in items if it.id == item_id), None)
    if item is None:
        raise HTTPException(404, "Строка прогноза не найдена")

    if body.item_type is not None:
        item.item_type = body.item_type
    if body.annual_plan is not None:
        item.annual_plan = Decimal(str(round2(body.annual_plan)))
    if body.mode is not None:
        item.mode = body.mode

    if body.matched_category_ids is not None:
        cat_ids = [int(cid) for cid in body.matched_category_ids]
        cats = (await db.execute(select(FeoCategory).where(FeoCategory.id.in_(cat_ids)))).scalars().all() if cat_ids else []
        cat_names = [c.name for c in cats]
        item.matched_category_ids = cat_ids
        item.matched_category_names = cat_names
        item.match_confidence = 1.0 if cat_ids else 0.0
        item.match_reason = "Ручная привязка пользователя" if cat_ids else "Привязка очищена"

        if body.save_mapping:
            norm_name = normalize_feo_name(item.name)
            q_map = select(FeoForecastMapping).where(FeoForecastMapping.normalized_name == norm_name)
            if forecast.org_id is not None:
                q_map = q_map.where(FeoForecastMapping.org_id == forecast.org_id)
            else:
                q_map = q_map.where(FeoForecastMapping.org_id.is_(None))
            existing_map = (await db.execute(q_map)).scalar_one_or_none()
            if existing_map:
                existing_map.matched_category_ids = cat_ids
                existing_map.matched_category_names = cat_names
                existing_map.item_type = item.item_type
            else:
                db.add(FeoForecastMapping(
                    org_id=forecast.org_id,
                    normalized_name=norm_name,
                    matched_category_ids=cat_ids,
                    matched_category_names=cat_names,
                    item_type=item.item_type,
                ))

    plan = float(item.annual_plan or 0)
    if item.mode == "manual":
        if body.contracting_months is not None:
            item.contracting_months = [round2(x) for x in body.contracting_months]
        if body.payment_months is not None:
            item.payment_months = [round2(x) for x in body.payment_months]
    elif item.mode == "uniform":
        item.contracting_months = compute_uniform_months(plan)
        item.payment_months = compute_uniform_months(plan)
    elif item.mode == "event":
        c_m, p_m = compute_event_months(
            plan,
            event_quarter=body.event_quarter,
            event_month=body.event_month,
            advance_percent=body.advance_percent,
            payment_lag_months=body.payment_lag_months,
        )
        item.contracting_months = c_m
        item.payment_months = p_m
    elif item.mode == "history":
        history = await load_historical_profiles(
            db, list(forecast.source_subsidy_ids or []), dict(forecast.year_weights or {})
        )
        c_prof = blend_category_profile(history, list(item.matched_category_ids or []), "contracting")
        p_prof = blend_category_profile(history, list(item.matched_category_ids or []), "payment")
        item.contracting_months = distribute_amount(plan, c_prof if sum(c_prof) > 0 else (p_prof if sum(p_prof) > 0 else [1.0] * 12))
        item.payment_months = distribute_amount(plan, p_prof if sum(p_prof) > 0 else (c_prof if sum(c_prof) > 0 else [1.0] * 12))

    if item.mode != "manual":
        item.contracting_months = _enforce_contracting_leads_payment(
            item.contracting_months,
            item.payment_months,
        )

    rollup_forecast_groups(list(items), exclude_payroll=bool(forecast.exclude_payroll))
    await db.commit()
    return await _load_forecast_bundle(db, forecast)


@router.post("/{forecast_id}/recalculate", response_model=ForecastDetailOut)
async def recalculate_forecast(
    forecast_id: int,
    body: Optional[ForecastRecalculateIn] = Body(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    forecast = _check_org_access(await db.get(BudgetForecast, forecast_id), current_user)
    if body is not None:
        if body.source_subsidy_ids is not None:
            await _validate_subsidies_org(db, body.source_subsidy_ids, current_user)
            forecast.source_subsidy_ids = [int(s) for s in body.source_subsidy_ids]
        if body.year_weights is not None:
            forecast.year_weights = dict(body.year_weights)
        if body.exclude_payroll is not None:
            forecast.exclude_payroll = bool(body.exclude_payroll)

    items = (await db.execute(
        select(BudgetForecastItem)
        .where(BudgetForecastItem.forecast_id == forecast.id)
        .order_by(BudgetForecastItem.sort_order, BudgetForecastItem.id)
    )).scalars().all()
    rematch = bool(body.rematch_all or body.use_semantic) if body is not None else False
    history = await recalculate_forecast_items(db, forecast, list(items), rematch_all=rematch)
    await db.commit()
    await db.refresh(forecast)
    return await _load_forecast_bundle(db, forecast, history=history)


@router.delete("/{forecast_id}")
async def delete_forecast(
    forecast_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    forecast = _check_org_access(await db.get(BudgetForecast, forecast_id), current_user)
    await db.delete(forecast)
    await db.commit()
    return {"ok": True, "id": forecast_id}


@router.get("/{forecast_id}/export.xlsx")
async def export_forecast_xlsx(
    forecast_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    forecast = _check_org_access(await db.get(BudgetForecast, forecast_id), current_user)
    bundle = await _load_forecast_bundle(db, forecast)
    content = build_forecast_excel(bundle)
    filename = f"Прогноз_расходов_{forecast.target_year}_{forecast.id}.xlsx"
    return StreamingResponse(
        BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition(filename)},
    )


@router.get("/subsidies/{subsidy_id}/cumulative-export.xlsx")
async def export_subsidy_cumulative_xlsx(
    subsidy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _validate_subsidies_org(db, [subsidy_id], current_user)
    filename, content = await export_subsidy_cumulative_excel(db, subsidy_id, org_id=None)
    return StreamingResponse(
        BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition(filename)},
    )
