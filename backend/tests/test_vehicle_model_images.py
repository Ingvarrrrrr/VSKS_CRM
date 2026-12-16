"""Unit tests for vehicle 3D model image catalog, schemas, and Excel import mapping."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
PUBLIC_MODELS_DIR = REPO_ROOT / "frontend" / "public" / "vehicle-models"
REAL_XLSX_PATH = Path(r"C:\Users\1\Downloads\МАШИНЫ ВСКС\Машины_ВСКС_сводная.xlsx")

from app.schemas.fleet_document import FleetDocumentOut  # noqa: E402
from app.schemas.vehicle import VehicleListItem, VehicleOut  # noqa: E402
from app.services.fleet_import_coerce import _split_brand_model  # noqa: E402
from app.services.fleet_import_parser import _parse_xlsx_to_rows  # noqa: E402
from app.services.vehicle_model_images import (  # noqa: E402
    VEHICLE_MODEL_CATALOG,
    VEHICLE_MODEL_IMAGE_VERSION,
    resolve_vehicle_model_image_id,
    resolve_vehicle_model_image_payload,
    resolve_vehicle_model_image_url,
    resolve_vehicle_model_spec,
)

# Все 24 модели + варианты/опечатки из preview_gallery.html и Машины_ВСКС_сводная.xlsx
_GALLERY_AND_EXCEL_CASES = [
    ("kamaz_army_tent", "КАМАЗ 43101 (Тентованный)"),
    ("kamaz_army_tent", "КАМАЗ 43105 (Тентованный)"),
    ("kamaz_army_tent", "КАМАЗ 43101 / 43105 (Тентованный)"),
    ("haval_dargo", "HAVAL DARGO"),
    ("haval_dargo", "Haval Dargo"),
    ("mitsubishi_delica_d5", "Митсубиши Делика"),
    ("mitsubishi_delica_d5", "Mitsubishi Delica D:5"),
    ("uaz_patriot", "УАЗ Патриот"),
    ("uaz_390995_buhanka", "УАЗ 390995 (буханка)"),
    ("uaz_390995_buhanka", "УАЗ 396295"),
    ("uaz_390995_buhanka", "УАЗ 390995 (Буханка) / 396295"),
    ("kamaz_565844", "КАМАЗ 565844"),
    ("kamaz_565844", "КАМАЗ 565844 (Автоцистерна)"),
    ("kamaz_4310_kung", "КАМАЗ 4310 ( Кунг)"),
    ("kamaz_4310_kung", "КАМАЗ 4310 (Кунг)"),
    ("kamaz_43101_armored_tent", "КАМАЗ 43101бронированный (Тентованный)"),
    ("kamaz_43101_armored_tent", "КАМАЗ 43101 Бронированный (Тентованный)"),
    ("kamaz_57535_invariant", "КАМАЗ (Инвариант) 57535"),
    ("gaz_279081", "ГАЗ 279081"),
    ("gaz_279081", "ГАЗ 279081 (Фургон 4x4)"),
    ("lexus_lx_armored", "Лексус Эл Икс (Бронированный)"),
    ("lexus_lx_armored", "Lexus LX (Бронированный)"),
    ("chevrolet_niva", "CHEVROLET NIVA, 212300-55"),
    ("chevrolet_niva", "Chevrolet Niva 212300-55"),
    ("lada_2114", "LADA, 211440"),
    ("lada_2114", "LADA 211440"),
    ("lada_niva", "LADA,AGM-HAA-BAAAAA?LADA NIVA"),
    ("lada_niva", "LADA Niva (3-дв.)"),
    ("iveco", "IVECO"),
    ("iveco", "IVECO (Аварийно-спасательный)"),
    ("ford_transit_mobikom", "Автоспектор Мобиком (Форд Транзит)"),
    ("tigr", "ТИГР"),
    ("tigr", "ГАЗ Тигр"),
    ("junfeng_stjf", "JUNFENG STJF 1N"),
    ("junfeng_stjf", "Junfeng STJF18"),
    ("junfeng_stjf", "Junfeng STJFIN"),
    ("junfeng_stjf", "Junfeng 1767JY"),
    ("junfeng_stjf", "Junfeng STJF / 1767JY"),
    ("junfeng_k33_asm", "JUNFENG K33-5661"),
    ("junfeng_k33_asm", "JUNFENG K33-5661 (АСМ)"),
    ("atv_quad_rm500", "Квадроцикл РМ-500"),
    ("atv_quad_rm500", "Снегоболотоход (квадрик)"),
    ("atv_quad_rm500", "Снегоболотоход / Квадроцикл РМ-500"),
    ("atv_fire", "Квадроцикл пожарный"),
    ("trailer_mzsa_817705", "МЗСА 817705"),
    ("trailer_mzsa_817705", "Прицеп МЗСА 817705"),
    ("trailer_mzsa_817731", "МЗСА 817731"),
    ("trailer_mzsa_817731", "M3CA817731"),
    ("trailer_mzsa_817731", "Прицеп МЗСА 817731"),
    ("trailer_mzsa_8221", "МЗСА8221L0"),
    ("trailer_mzsa_8221", "Прицеп МЗСА 8221L0"),
]


def test_catalog_has_24_unique_models_and_png_files_exist():
    assert len(VEHICLE_MODEL_CATALOG) == 24
    ids = [spec.id for spec in VEHICLE_MODEL_CATALOG]
    assert len(set(ids)) == 24

    for spec in VEHICLE_MODEL_CATALOG:
        assert spec.image_url == f"/vehicle-models/{spec.id}.png?v={VEHICLE_MODEL_IMAGE_VERSION}"
        png_path = PUBLIC_MODELS_DIR / f"{spec.id}.png"
        assert png_path.is_file(), f"Не найден PNG файл для модели {spec.id}: {png_path}"
        assert png_path.stat().st_size > 0, f"Пустой PNG файл: {png_path}"


@pytest.mark.parametrize("expected_id,raw_name", _GALLERY_AND_EXCEL_CASES)
def test_all_24_models_and_aliases_resolve(expected_id: str, raw_name: str):
    # 1) Прямое распознавание по raw_brand_model
    spec = resolve_vehicle_model_spec(raw_brand_model=raw_name)
    assert spec is not None, f"Не распознана строка {raw_name!r}"
    assert spec.id == expected_id

    # 2) Распознавание после _split_brand_model (как в парсере Excel / БД)
    brand, model = _split_brand_model(raw_name)
    payload = resolve_vehicle_model_image_payload(brand=brand, model=model)
    assert payload["model_image_id"] == expected_id
    assert payload["model_image_url"] == f"/vehicle-models/{expected_id}.png?v={VEHICLE_MODEL_IMAGE_VERSION}"


def test_every_catalog_title_and_alias_covered():
    for spec in VEHICLE_MODEL_CATALOG:
        for variant in (spec.title, *spec.aliases):
            resolved = resolve_vehicle_model_spec(raw_brand_model=variant)
            assert resolved is not None and resolved.id == spec.id, variant


def test_props_fallback_and_unknown_model():
    assert resolve_vehicle_model_image_id(
        brand="Unknown", model="Custom", props={"model_image_id": "tigr"}
    ) == "tigr"
    assert resolve_vehicle_model_image_url(
        brand="Unknown", model="Custom", props={"model_image_id": "tigr"}
    ) == f"/vehicle-models/tigr.png?v={VEHICLE_MODEL_IMAGE_VERSION}"
    # Старый URL без ?v= (или со старой версией) в props должен обновляться до текущей версии
    assert resolve_vehicle_model_image_url(
        brand="Unknown", model="Custom", props={"model_image_url": "/vehicle-models/tigr.png"}
    ) == f"/vehicle-models/tigr.png?v={VEHICLE_MODEL_IMAGE_VERSION}"
    assert resolve_vehicle_model_image_url(
        brand="Unknown", model="Custom", props={"model_image_url": "/vehicle-models/tigr.png?v=1"}
    ) == f"/vehicle-models/tigr.png?v={VEHICLE_MODEL_IMAGE_VERSION}"
    assert resolve_vehicle_model_image_payload(
        brand="Unknown", model="Custom", props={"model_image_url": "/vehicle-models/tigr.png"}
    ) == {
        "model_image_id": None,
        "model_image_url": f"/vehicle-models/tigr.png?v={VEHICLE_MODEL_IMAGE_VERSION}",
    }
    assert resolve_vehicle_model_image_id(brand="Unknown", model="NoSuchModel") is None
    assert resolve_vehicle_model_image_url(brand="Unknown", model="NoSuchModel") is None


def test_vehicle_and_fleet_document_schemas_accept_model_image_fields():
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    out = VehicleOut(
        id=1,
        owner_org_id=10,
        brand="Митсубиши",
        model="Делика",
        model_image_id="mitsubishi_delica_d5",
        model_image_url="/vehicle-models/mitsubishi_delica_d5.png",
        created_at=now,
        updated_at=now,
    )
    assert out.model_image_id == "mitsubishi_delica_d5"
    assert out.model_image_url == "/vehicle-models/mitsubishi_delica_d5.png"

    item = VehicleListItem(
        id=1,
        owner_org_id=10,
        brand="УАЗ",
        model="Патриот",
        model_image_id="uaz_patriot",
        model_image_url="/vehicle-models/uaz_patriot.png",
        created_at=now,
        updated_at=now,
    )
    assert item.model_image_id == "uaz_patriot"
    assert item.model_image_url == "/vehicle-models/uaz_patriot.png"

    doc = FleetDocumentOut(
        id=1,
        vehicle_id=1,
        type="osago",
        created_at=now,
        vehicle_model_image_url="/vehicle-models/uaz_patriot.png",
    )
    assert doc.vehicle_model_image_url == "/vehicle-models/uaz_patriot.png"


@pytest.mark.skipif(not REAL_XLSX_PATH.is_file(), reason="Сводный Excel-файл ВСКС не найден на диске")
def test_real_vsks_excel_70_rows_100_percent_images():
    rows, _warnings = _parse_xlsx_to_rows(REAL_XLSX_PATH.read_bytes())
    assert len(rows) == 70
    assert sum(1 for r in rows if r.get("_skip")) == 0

    catalog_ids = {spec.id for spec in VEHICLE_MODEL_CATALOG}
    for row in rows:
        props = row.get("props") or {}
        img_id = props.get("model_image_id")
        img_url = props.get("model_image_url")
        assert img_id in catalog_ids, f"Строка {row.get('_row_n')}: нет model_image_id ({row.get('brand')} {row.get('model')})"
        assert img_url == f"/vehicle-models/{img_id}.png?v={VEHICLE_MODEL_IMAGE_VERSION}"

    # Проверка дедупликации из скрипта перезагрузки (52 уникальных ТС, 17 дублей по номеру + 1 по VIN)
    scripts_dir = BACKEND_DIR / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from reload_vsks_vehicles import deduplicate_parsed_rows

    report = deduplicate_parsed_rows(rows)
    assert report["parsed_total"] == 70
    assert report["skipped_total"] == 0
    assert len(report["plate_dups"]) == 17
    assert len(report["vin_dups"]) == 1
    assert len(report["vin_collisions"]) == 1
    assert len(report["unique_rows"]) == 52
    assert len(report["missing_images"]) == 0
