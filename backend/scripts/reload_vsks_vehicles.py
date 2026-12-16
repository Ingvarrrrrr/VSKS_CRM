"""Перезагрузка автопарка ВСКС из сводного Excel-файла с привязкой 3D-картинок моделей.

По умолчанию работает в режиме `--dry-run` (только парсинг, дедупликация и
сводка, без изменений в БД). Для реальной очистки таблицы `vehicles` и
программной загрузки передайте `--yes`.

Использование:
    python scripts/reload_vsks_vehicles.py --dry-run
    python scripts/reload_vsks_vehicles.py --yes
    python scripts/reload_vsks_vehicles.py --xlsx "C:\\path\\to\\file.xlsx" --yes
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
DEFAULT_XLSX_PATH = Path(r"C:\Users\1\Downloads\МАШИНЫ ВСКС\Машины_ВСКС_сводная.xlsx")

sys.path.insert(0, str(BACKEND_DIR))  # noqa: E402


def _bootstrap_env() -> None:
    """Подгружает переменные из корневого .env, если они ещё не заданы."""
    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val

    os.environ.setdefault("SECRET_KEY", "reload-vsks-vehicles-script-key")
    if "DATABASE_URL" not in os.environ and os.environ.get("POSTGRES_PASSWORD"):
        user = os.environ.get("POSTGRES_USER", "vsks")
        pw = os.environ["POSTGRES_PASSWORD"]
        db = os.environ.get("POSTGRES_DB", "vsks_crm")
        host = os.environ.get("POSTGRES_HOST", "127.0.0.1")
        port = os.environ.get("POSTGRES_PORT", "5432")
        os.environ["DATABASE_URL"] = f"postgresql+asyncpg://{user}:{pw}@{host}:{port}/{db}"


_bootstrap_env()

from sqlalchemy import delete, func, select, text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

from app.models.organization import Organization  # noqa: E402
from app.models.vehicle import Vehicle  # noqa: E402
from app.services.fleet_import_columns import _DATE_COLS  # noqa: E402
from app.services.fleet_import_matching import _apply_row_passes, _build_org_indexes  # noqa: E402
from app.services.fleet_import_parser import _parse_xlsx_to_rows  # noqa: E402
from app.services.vehicle_model_images import resolve_vehicle_model_image_payload  # noqa: E402
from app.services.vehicle_org_matching import normalize_inn, resolve_org_for_text  # noqa: E402

_VEHICLE_FIELDS = {
    "brand", "model", "color", "vin", "plate", "type", "state",
    "fuel_type", "fuel_norm_summer", "fuel_norm_winter", "next_to_km",
    "has_tracker", "akb_ok", "has_radio", "mirrors_ok",
    "has_keys", "has_first_aid_kit", "has_spare_wheel", "has_extinguisher",
    "registered_at", "insurance_until",
    "year_of_manufacture", "last_to_mileage_km", "last_to_date",
    "pts_number", "sts_number", "tech_inspection_until", "purchase_info",
    "assignment_basis", "assignment_doc_number", "assignment_doc_date",
    "engine_power_hp", "engine_volume_l",
    "body_type", "pts_category",
    "insurance_company", "insurance_policy_number",
    "ownership_basis", "ownership_doc_number", "ownership_doc_date", "owner_since",
    "location_city", "location_address", "home_base_city", "responsible_name",
    "pts_kind", "sts_issued_at",
    "tech_inspection_status", "tech_inspection_last_date",
    "has_spare_tires", "tires_condition", "has_mirrors",
    "first_aid_kit_until", "extinguisher_check_date", "tracker_paid_until",
    "has_tachograph", "tachograph_check_date",
    "repair_required", "tech_condition_info",
    "current_odometer_km",
    "has_branding",
    "tires_summer_radius", "tires_summer_profile", "tires_summer_condition",
    "tires_winter_radius", "tires_winter_profile", "tires_winter_condition",
}


def _clone_row(row: dict) -> dict:
    cloned = dict(row)
    if "props" in row and isinstance(row["props"], dict):
        cloned["props"] = dict(row["props"])
    if "passes" in row and isinstance(row["passes"], dict):
        cloned["passes"] = {k: dict(v) for k, v in row["passes"].items()}
    return cloned


def _merge_duplicate_row(target: dict, dup: dict) -> None:
    """Дозаполняет пустые поля основной записи из дубля (не затирая заполненные)."""
    for key, val in dup.items():
        if key.startswith("_") or key in ("props", "passes"):
            continue
        cur = target.get(key)
        if (cur is None or cur == "") and val is not None and val != "":
            target[key] = val

    if not target.get("state") and dup.get("state"):
        target["state"] = dup["state"]
        target.pop("_state_unrecognized", None)

    dup_props = dup.get("props") or {}
    if dup_props:
        t_props = target.setdefault("props", {})
        for pk, pv in dup_props.items():
            if (t_props.get(pk) is None or t_props.get(pk) == "") and pv not in (None, ""):
                t_props[pk] = pv

    dup_passes = dup.get("passes") or {}
    if dup_passes:
        t_passes = target.setdefault("passes", {})
        for pname, pdata in dup_passes.items():
            dst = t_passes.setdefault(pname, {})
            for pk, pv in pdata.items():
                if dst.get(pk) is None and pv is not None:
                    dst[pk] = pv

    target.setdefault("_merged_rows", []).append(dup.get("_row_n"))


def deduplicate_parsed_rows(parsed_rows: List[dict]) -> Dict[str, Any]:
    """Дедуплицирует распарсенные строки Excel по госномеру, а без номера — по VIN.

    Разделяет реальные дубли (одинаковый госномер или запись без номера с тем же VIN)
    и коллизии VIN при РАЗНЫХ госномерах (опечатка copy-paste VIN в исходной таблице),
    чтобы не потерять уникальную машину с отдельным госномером и ПТС.
    """
    valid_rows = [r for r in parsed_rows if not r.get("_skip")]
    skipped_rows = [r for r in parsed_rows if r.get("_skip")]

    unique_rows: List[dict] = []
    by_plate: Dict[str, int] = {}
    by_vin: Dict[str, int] = {}

    plate_dups: List[dict] = []
    vin_dups: List[dict] = []
    vin_collisions: List[dict] = []

    for raw_row in valid_rows:
        row = _clone_row(raw_row)
        plate = row.get("plate")
        vin = row.get("vin")
        vin_key = vin.upper() if isinstance(vin, str) and vin else None

        if plate and plate in by_plate:
            orig_idx = by_plate[plate]
            orig = unique_rows[orig_idx]
            plate_dups.append({"reason": "plate", "dup": row, "orig": orig})
            _merge_duplicate_row(orig, row)
            if vin_key and vin_key not in by_vin:
                by_vin[vin_key] = orig_idx
            continue

        if not plate and vin_key and vin_key in by_vin:
            orig_idx = by_vin[vin_key]
            orig = unique_rows[orig_idx]
            vin_dups.append({"reason": "vin_without_plate", "dup": row, "orig": orig})
            _merge_duplicate_row(orig, row)
            continue

        if plate and vin_key and vin_key in by_vin:
            orig_idx = by_vin[vin_key]
            orig = unique_rows[orig_idx]
            vin_collisions.append({"dup": row, "orig": orig})

        idx = len(unique_rows)
        row["_merged_rows"] = [row.get("_row_n")]
        unique_rows.append(row)
        if plate:
            by_plate[plate] = idx
        if vin_key and vin_key not in by_vin:
            by_vin[vin_key] = idx

    # Гарантируем model_image_id / model_image_url в props каждой уникальной машины
    missing_images: List[dict] = []
    for row in unique_rows:
        img = resolve_vehicle_model_image_payload(
            brand=row.get("brand"),
            model=row.get("model"),
            props=row.get("props"),
        )
        props = row.setdefault("props", {})
        if img["model_image_id"]:
            props["model_image_id"] = img["model_image_id"]
            props["model_image_url"] = img["model_image_url"]
        else:
            missing_images.append(row)

    return {
        "parsed_total": len(parsed_rows),
        "valid_total": len(valid_rows),
        "skipped_total": len(skipped_rows),
        "unique_rows": unique_rows,
        "plate_dups": plate_dups,
        "vin_dups": vin_dups,
        "vin_collisions": vin_collisions,
        "missing_images": missing_images,
    }


def _fmt_row_short(r: dict) -> str:
    return (
        f"стр.{r.get('_row_n')} | "
        f"госномер={r.get('plate') or '—'} | "
        f"VIN={r.get('vin') or '—'} | "
        f"{r.get('brand') or ''} {r.get('model') or ''} | "
        f"собств={r.get('owner_text') or '—'} | "
        f"экспл={r.get('assigned_text') or '—'} | "
        f"город={r.get('location_city') or '—'}"
    ).strip()


def print_summary(report: Dict[str, Any], warnings: List[str], xlsx_path: Path) -> None:
    unique_rows = report["unique_rows"]
    plate_dups = report["plate_dups"]
    vin_dups = report["vin_dups"]
    vin_collisions = report["vin_collisions"]
    missing_images = report["missing_images"]

    print(f"=== Сводка парсинга: {xlsx_path} ===")
    print(f"Всего строк распарсено:    {report['parsed_total']}")
    print(f"Пропущено (_skip):         {report['skipped_total']}")
    print(f"Предупреждений парсера:    {len(warnings)}")
    print(f"Дублей по госномеру:       {len(plate_dups)}")
    print(f"Дублей по VIN (без ном.):  {len(vin_dups)}")
    print(f"Коллизий VIN (разн. номера): {len(vin_collisions)}")
    print(f"Уникальных машин в БД:     {len(unique_rows)}")
    print(f"С 3D-картинкой модели:     {len(unique_rows) - len(missing_images)}/{len(unique_rows)}")

    if plate_dups or vin_dups:
        print("\n--- Объединённые дубли (между регионами / МГО / ВСКС) ---")
        for i, item in enumerate(plate_dups + vin_dups, 1):
            print(f"  {i:2d}. [{item['reason']}] {_fmt_row_short(item['dup'])}")
            print(f"      -> объединено с {_fmt_row_short(item['orig'])}")

    if vin_collisions:
        print("\n--- Коллизии VIN при разных госномерах (оставлены отдельными ТС) ---")
        for i, item in enumerate(vin_collisions, 1):
            print(f"  {i:2d}. {_fmt_row_short(item['dup'])} (ПТС={item['dup'].get('pts_number')})")
            print(f"      vs {_fmt_row_short(item['orig'])} (ПТС={item['orig'].get('pts_number')})")

    if missing_images:
        print("\n--- Машины без привязанной картинки модели ---")
        for r in missing_images:
            print(f"  - {_fmt_row_short(r)}")


async def _find_fallback_owner_org_id(
    db: AsyncSession,
    explicit_id: Optional[int],
    inn_index: Dict[str, int],
    name_index: Dict[str, int],
) -> Optional[int]:
    if explicit_id is not None:
        return explicit_id
    # Стандартный ИНН ВСКС из сводной таблицы / сидов
    if "7731178803" in inn_index:
        return inn_index["7731178803"]
    if "вскс" in name_index:
        return name_index["вскс"]
    row = (await db.execute(select(Organization.id).order_by(Organization.id).limit(1))).first()
    return row[0] if row else None


def _resolve_owner_fallback_text(owner_text: str) -> str:
    """Нормализует частые варианты ВСКС из сводной таблицы ('ВСКС на учете не стоит')."""
    s = re.sub(r"\s+", " ", (owner_text or "").strip())
    if s.lower().startswith("вскс"):
        return "ВСКС"
    return s


async def _run_db_phase(
    report: Dict[str, Any],
    database_url: str,
    apply_changes: bool,
    default_owner_org_id: Optional[int],
) -> Tuple[bool, str]:
    engine = create_async_engine(database_url, echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with session_factory() as db:
            # Проверка доступности БД
            existing_count = await db.scalar(select(func.count(Vehicle.id)))
            inn_index, name_index = await _build_org_indexes(db)
            fallback_owner_id = await _find_fallback_owner_org_id(
                db, default_owner_org_id, inn_index, name_index
            )

            print(f"\nБД доступна: {database_url.split('@')[-1]}")
            print(f"Текущее количество записей в vehicles: {existing_count}")
            print(f"Организаций в индексе: ИНН={len(inn_index)}, названий={len(name_index)}, fallback_owner_org_id={fallback_owner_id}")

            if not apply_changes:
                unresolved_owners: Dict[str, int] = {}
                for row in report["unique_rows"]:
                    ot = row.get("owner_text") or ""
                    oid, _ = resolve_org_for_text(_resolve_owner_fallback_text(ot), row.get("owner_inn"), inn_index, name_index)
                    if oid is None:
                        label = ot or "(пусто)"
                        unresolved_owners[label] = unresolved_owners.get(label, 0) + 1
                if unresolved_owners:
                    print(f"Несопоставленные собственники (уйдут в fallback org_id={fallback_owner_id}): {unresolved_owners}")
                return True, "dry-run"

            if fallback_owner_id is None:
                return False, "Не найдена ни одна организация в таблице organizations (owner_org_id NOT NULL)."

            # Реальная перезагрузка: очищаем vehicles и загружаем уникальные записи
            deleted_res = await db.execute(delete(Vehicle))
            deleted_count = deleted_res.rowcount or 0

            pending_null_state: List[Vehicle] = []
            pending_passes: List[Tuple[Vehicle, dict]] = []
            fallback_used: List[str] = []

            for row in report["unique_rows"]:
                owner_text = row.get("owner_text") or ""
                auto_owner_id, _ = resolve_org_for_text(
                    _resolve_owner_fallback_text(owner_text),
                    row.get("owner_inn"),
                    inn_index,
                    name_index,
                )
                owner_org_id = auto_owner_id or fallback_owner_id
                if auto_owner_id is None:
                    fallback_used.append(
                        f"стр.{row.get('_row_n')} ({row.get('plate') or row.get('vin') or row.get('model')}): "
                        f"owner='{owner_text or '(пусто)'}' -> org_id={owner_org_id}"
                    )

                assigned_text = row.get("assigned_text") or ""
                assigned_org_id, _ = resolve_org_for_text(
                    assigned_text, row.get("assigned_inn"), inn_index, name_index
                )

                fields: Dict[str, Any] = {}
                for fname in _VEHICLE_FIELDS:
                    val = row.get(fname)
                    if val is not None:
                        fields[fname] = val

                fields["owner_org_id"] = owner_org_id
                fields["assigned_org_id"] = assigned_org_id
                fields["assigned_text"] = assigned_text or None

                for dcol in _DATE_COLS:
                    v = fields.get(dcol)
                    if isinstance(v, str) and v:
                        try:
                            fields[dcol] = dt.datetime.strptime(v, "%Y-%m-%d").date()
                        except ValueError:
                            fields.pop(dcol, None)

                props = dict(row.get("props") or {})
                img = resolve_vehicle_model_image_payload(
                    brand=fields.get("brand"), model=fields.get("model"), props=props
                )
                if img["model_image_id"]:
                    props["model_image_id"] = img["model_image_id"]
                    props["model_image_url"] = img["model_image_url"]
                if props:
                    fields["props"] = props

                vehicle = Vehicle(**fields)
                db.add(vehicle)
                if row.get("_state_unrecognized"):
                    pending_null_state.append(vehicle)
                if row.get("passes"):
                    pending_passes.append((vehicle, row["passes"]))

            if pending_null_state or pending_passes:
                await db.flush()
                for v in pending_null_state:
                    v.state = None
                for v, row_passes in pending_passes:
                    await _apply_row_passes(db, v.id, row_passes)

            await db.commit()

            total_after = await db.scalar(select(func.count(Vehicle.id)))
            no_img_sql = text(
                "SELECT count(*) FROM vehicles "
                "WHERE coalesce(props->>'model_image_id', '') = '' "
                "OR coalesce(props->>'model_image_url', '') = ''"
            )
            no_img_after = (await db.execute(no_img_sql)).scalar_one()

            print(f"\nУдалено из vehicles: {deleted_count}")
            print(f"Загружено в vehicles: {total_after}")
            print(f"Машин без model_image_id/url в БД: {no_img_after}")
            if fallback_used:
                print(f"Использован fallback owner_org_id={fallback_owner_id} для {len(fallback_used)} ТС:")
                for line in fallback_used:
                    print(f"  - {line}")
            return True, f"loaded={total_after}, missing_img={no_img_after}"

    except Exception as exc:
        msg = (
            f"БД недоступна ({database_url.split('@')[-1]}): {type(exc).__name__}: {exc}\n"
            "Убедитесь, что запущен Docker Desktop и контейнер PostgreSQL "
            "`vsks-crm-db-1` (docker compose up -d db) либо укажите --database-url."
        )
        return False, msg
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Перезагрузка машин ВСКС из сводного Excel.")
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX_PATH, help="Путь к Excel-файлу")
    parser.add_argument("--dry-run", action="store_true", help="Только парсинг и сводка (по умолчанию)")
    parser.add_argument("--yes", action="store_true", help="Выполнить DELETE FROM vehicles и импорт")
    parser.add_argument("--default-owner-org-id", type=int, default=None, help="Fallback owner_org_id")
    parser.add_argument("--database-url", type=str, default=None, help="Override DATABASE_URL")
    args = parser.parse_args()

    if not args.xlsx.is_file():
        print(f"Файл не найден: {args.xlsx}", file=sys.stderr)
        return 2

    raw_bytes = args.xlsx.read_bytes()
    parsed_rows, warnings = _parse_xlsx_to_rows(raw_bytes)
    report = deduplicate_parsed_rows(parsed_rows)
    print_summary(report, warnings, args.xlsx)

    database_url = args.database_url or os.environ.get("DATABASE_URL")
    if not database_url:
        from app.config import settings
        database_url = settings.DATABASE_URL

    apply_changes = bool(args.yes and not args.dry_run)
    if args.yes and args.dry_run:
        print("\nПереданы одновременно --yes и --dry-run -> выполнен безопасный режим --dry-run.")

    ok, info = asyncio.run(_run_db_phase(report, database_url, apply_changes, args.default_owner_org_id))
    if not ok:
        print(f"\n[DB STATUS] {info}")
        if apply_changes:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
