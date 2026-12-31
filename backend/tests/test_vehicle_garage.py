"""Unit and API integration tests for 3D Vehicle Garage backend."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
import uuid

import pytest

from app.models.contractor import Contractor
from app.models.organization import Organization
from app.models.product import Product
from app.models.product_photo import ProductPhoto
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.repair_attachment import RepairAttachment
from app.models.vehicle import Vehicle
from app.models.vehicle_repair import VehicleRepair
from app.services.vehicle_3d_models import (
    VEHICLE_3D_CATALOG,
    resolve_vehicle_3d_model,
)


def _ns_vehicle(**kwargs):
    defaults = {
        "brand": None,
        "model": None,
        "body_type": None,
        "type": None,
        "props": {},
        "assigned_text": None,
        "purchase_info": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_catalog_has_27_models_and_valid_urls():
    assert len(VEHICLE_3D_CATALOG) == 27
    ids = [m["id"] for m in VEHICLE_3D_CATALOG]
    assert len(set(ids)) == 27
    for entry in VEHICLE_3D_CATALOG:
        assert entry["url"] == f"/models/vehicles/{entry['id']}.glb?v=2"
        assert entry["label"]
        assert entry["category"]


@pytest.mark.parametrize(
    "kwargs,expected_id",
    [
        ({"brand": "УАЗ", "model": "Патриот"}, "uaz_patriot"),
        ({"brand": "УАЗ", "model": "390995 (Буханка)"}, "uaz_buhanka"),
        ({"brand": "УАЗ", "model": "2206"}, "uaz_buhanka"),
        ({"brand": "КАМАЗ", "model": "43101", "body_type": "Тентованный"}, "kamaz_truck"),
        ({"brand": "Урал", "model": "4320", "body_type": "Бортовой"}, "kamaz_truck"),
        ({"brand": "ГАЗ", "model": "ГАЗель Next", "body_type": "Фургон"}, "gazelle_van"),
        ({"brand": "Ford", "model": "Transit", "type": "truck_van"}, "gazelle_van"),
        ({"brand": "LADA", "model": "Niva 4x4"}, "lada_niva"),
        ({"brand": "Chevrolet", "model": "Niva"}, "lada_niva"),
        ({"brand": "HAVAL", "model": "Dargo"}, "crossover_dargo"),
        ({"brand": "Mitsubishi", "model": "Delica D:5"}, "delica_minivan"),
        ({"brand": "ГАЗ", "model": "Тигр"}, "hummer_h3_black"),
        ({"brand": "МЗСА", "model": "817705", "type": "trailer"}, "car_trailer"),
        ({"brand": "РМ-500", "model": "Квадроцикл", "type": "quadbike"}, "atv_quad"),
        ({"brand": "ВАЗ", "model": "2104"}, "vaz_2104"),
        ({"brand": "LADA", "model": "211440"}, "vaz_2109"),
        ({"brand": "Kia", "model": "Rio", "type": "car_light"}, "civilian_sedan"),
    ],
)
def test_resolve_vehicle_3d_model_auto_matching(kwargs, expected_id):
    res = resolve_vehicle_3d_model(_ns_vehicle(**kwargs))
    assert res["id"] == expected_id
    assert res["url"] == f"/models/vehicles/{expected_id}.glb?v=2"
    assert res["is_override"] is False


def test_resolve_vehicle_3d_model_override_and_defaults():
    override_veh = _ns_vehicle(
        brand="УАЗ",
        model="Патриот",
        props={"model_3d_id": "sport_coupe"},
    )
    res_ovr = resolve_vehicle_3d_model(override_veh)
    assert res_ovr["id"] == "sport_coupe"
    assert res_ovr["is_override"] is True

    vsks_default = resolve_vehicle_3d_model(_ns_vehicle(brand="Неизвестно", model="X"), owner_org_name="ЦС ВСКС")
    assert vsks_default["id"] == "uaz_patriot"
    assert vsks_default["is_override"] is False

    sedan_default = resolve_vehicle_3d_model(_ns_vehicle(brand="Unknown", model="Y", type="car_light"))
    assert sedan_default["id"] == "civilian_sedan"


@pytest.mark.asyncio
async def test_garage_aggregation_and_parts_dedup(client, db_session, test_org, superadmin_headers):
    vehicle = Vehicle(
        owner_org_id=test_org.id,
        brand="УАЗ",
        model="Патриот",
        plate=f"Т{uuid.uuid4().hex[:5].upper()}77",
        year_of_manufacture=2023,
        current_odometer_km=42500,
        next_to_km=45000,
        fuel_type="AI-92",
        props={},
    )
    db_session.add(vehicle)
    await db_session.flush()

    # Товары: 1 с бинарным фото в product_photos, 1 с внешним photo_url
    prod_bin = Product(name="Фильтр масляный УАЗ", category="Расходники", photo_size=123, photo_mime="image/webp")
    prod_url = Product(
        name="Колодки тормозные",
        category="Тормозная система",
        photo_url="https://example.com/pads.jpg",
    )
    db_session.add_all([prod_bin, prod_url])
    await db_session.flush()

    db_session.add(ProductPhoto(product_id=prod_bin.id, data=b"webpbytes", mime="image/webp", size=9))

    # Закупка 1: привязана напрямую к vehicle_id И к ремонту (проверка дедупликации!)
    p1 = Purchase(
        purchase_number=101,
        status="paid",
        subject="ТО-3 УАЗ Патриот",
        contract_date=date(2026, 11, 10),
        vehicle_id=vehicle.id,
    )
    # Закупка 2: привязана только через VehicleRepair.purchase_id
    p2 = Purchase(
        purchase_number=102,
        status="contracted",
        subject="Замена тормозных колодок",
        order_date=date(2026, 12, 1),
    )
    db_session.add_all([p1, p2])
    await db_session.flush()

    item1 = PurchaseItem(
        purchase_id=p1.id,
        product_id=prod_bin.id,
        item_name="Фильтр масляный",
        quantity=Decimal("2"),
        unit="шт",
        unit_price=Decimal("500.00"),
        total_price=Decimal("1000.00"),
        final_unit_price=Decimal("450.25"),
        final_total=Decimal("900.50"),
    )
    item2 = PurchaseItem(
        purchase_id=p2.id,
        product_id=prod_url.id,
        item_name="Колодки тормозные передние",
        quantity=Decimal("1"),
        unit="компл",
        unit_price=Decimal("3210.75"),
        total_price=Decimal("3210.75"),
    )
    db_session.add_all([item1, item2])

    rep1 = VehicleRepair(
        vehicle_id=vehicle.id,
        date=date(2026, 11, 12),
        description="Плановое ТО-3",
        cost_amount=Decimal("12500.40"),
        performed_by_name="СТО ВСКС",
        mileage_at_repair=40000,
        status="done",
        purchase_id=p1.id,
    )
    rep2 = VehicleRepair(
        vehicle_id=vehicle.id,
        date=date(2026, 12, 5),
        description="Замена колодок",
        cost_amount=Decimal("4500.10"),
        status="in_progress",
        purchase_id=p2.id,
    )
    db_session.add_all([rep1, rep2])
    await db_session.flush()

    db_session.add(
        RepairAttachment(
            repair_id=rep1.id,
            kind="act",
            name="act_to3.pdf",
            file_data=b"%PDF-1.4",
            mime="application/pdf",
            size=8,
        )
    )
    await db_session.commit()

    resp = await client.get(f"/api/vehicles/{vehicle.id}/garage", headers=superadmin_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["vehicle"]["id"] == vehicle.id
    assert data["vehicle"]["model_3d_id"] == "uaz_patriot"
    assert data["vehicle"]["model_3d_is_override"] is False
    assert len(data["catalog_3d"]) == 27

    # Ремонты отсортированы по date DESC
    assert [r["id"] for r in data["repairs"]] == [rep2.id, rep1.id]
    assert data["repairs"][1]["attachments_count"] == 1
    assert data["repairs"][0]["attachments_count"] == 0

    # Запчасти без дублей, суммы с копейками и приоритет final_*
    assert len(data["parts"]) == 2
    parts_by_id = {p["item_id"]: p for p in data["parts"]}
    assert parts_by_id[item1.id]["unit_price"] == 450.25
    assert parts_by_id[item1.id]["total_price"] == 900.50
    assert parts_by_id[item1.id]["product_photo_url"] == f"/api/products/{prod_bin.id}/photo"
    assert parts_by_id[item1.id]["repair_id"] == rep1.id
    assert parts_by_id[item1.id]["category"] == "Расходники"

    assert parts_by_id[item2.id]["unit_price"] == 3210.75
    assert parts_by_id[item2.id]["total_price"] == 3210.75
    assert parts_by_id[item2.id]["product_photo_url"] == "https://example.com/pads.jpg"
    assert parts_by_id[item2.id]["repair_id"] == rep2.id

    summary = data["summary"]
    assert summary["repairs_count"] == 2
    assert summary["repairs_total_cost"] == 17000.50
    assert summary["parts_count"] == 2
    assert summary["parts_total_cost"] == 4111.25
    assert summary["defects_open_count"] == 0
    assert summary["defects_total_count"] == 0
    assert summary["km_to_next_to"] == 2500


@pytest.mark.asyncio
async def test_garage_model_override_and_defects_crud(
    client, db_session, test_org, superadmin_headers, make_user
):
    vehicle = Vehicle(
        owner_org_id=test_org.id,
        brand="УАЗ",
        model="Патриот",
        plate=f"А{uuid.uuid4().hex[:5].upper()}99",
        props={},
    )
    other_vehicle = Vehicle(
        owner_org_id=test_org.id,
        brand="ГАЗ",
        model="ГАЗель",
        plate=f"В{uuid.uuid4().hex[:5].upper()}99",
        props={},
    )
    db_session.add_all([vehicle, other_vehicle])
    await db_session.flush()

    other_repair = VehicleRepair(
        vehicle_id=other_vehicle.id,
        date=date(2026, 12, 1),
        description="Чужой ремонт",
        status="planned",
    )
    db_session.add(other_repair)
    await db_session.commit()

    # 1) Override 3D-модели + сброс
    r_bad_model = await client.patch(
        f"/api/vehicles/{vehicle.id}/garage/model",
        json={"model_3d_id": "non_existent_model"},
        headers=superadmin_headers,
    )
    assert r_bad_model.status_code == 422

    r_ovr = await client.patch(
        f"/api/vehicles/{vehicle.id}/garage/model",
        json={"model_3d_id": "hummer_h3_black"},
        headers=superadmin_headers,
    )
    assert r_ovr.status_code == 200
    assert r_ovr.json()["model_3d_id"] == "hummer_h3_black"
    assert r_ovr.json()["model_3d_is_override"] is True

    r_reset = await client.patch(
        f"/api/vehicles/{vehicle.id}/garage/model",
        json={"model_3d_id": None},
        headers=superadmin_headers,
    )
    assert r_reset.status_code == 200
    assert r_reset.json()["model_3d_id"] == "uaz_patriot"
    assert r_reset.json()["model_3d_is_override"] is False

    # 2) Валидация дефектов (неверный repair_id и severity)
    r_bad_rep = await client.post(
        f"/api/vehicles/{vehicle.id}/garage/defects",
        json={
            "title": "Царапина",
            "pos_x": 0.1,
            "pos_y": 0.5,
            "pos_z": 1.2,
            "linked_repair_id": other_repair.id,
        },
        headers=superadmin_headers,
    )
    assert r_bad_rep.status_code == 422

    r_bad_sev = await client.post(
        f"/api/vehicles/{vehicle.id}/garage/defects",
        json={"title": "Вмятина", "pos_x": 0.0, "pos_y": 0.5, "pos_z": 1.0, "severity": "extreme"},
        headers=superadmin_headers,
    )
    assert r_bad_sev.status_code == 422

    # 3) POST -> GET -> PATCH -> DELETE
    r_create = await client.post(
        f"/api/vehicles/{vehicle.id}/garage/defects",
        json={
            "title": "Вмятина на левом крыле",
            "comment": "При парковке",
            "zone": "Левое переднее крыло",
            "severity": "high",
            "status": "open",
            "pos_x": -0.85,
            "pos_y": 0.72,
            "pos_z": 1.45,
            "normal_x": -1.0,
            "normal_y": 0.0,
            "normal_z": 0.0,
        },
        headers=superadmin_headers,
    )
    assert r_create.status_code == 201, r_create.text
    defect = r_create.json()
    defect_id = defect["id"]
    assert defect["title"] == "Вмятина на левом крыле"
    assert defect["severity"] == "high"
    assert defect["status"] == "open"
    assert defect["created_by_name"]

    r_patch = await client.patch(
        f"/api/vehicles/{vehicle.id}/garage/defects/{defect_id}",
        json={"status": "resolved", "comment": "Выправлено"},
        headers=superadmin_headers,
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["status"] == "resolved"
    assert r_patch.json()["comment"] == "Выправлено"

    r_garage = await client.get(f"/api/vehicles/{vehicle.id}/garage", headers=superadmin_headers)
    assert r_garage.status_code == 200
    g_data = r_garage.json()
    assert g_data["summary"]["defects_total_count"] == 1
    assert g_data["summary"]["defects_open_count"] == 0

    r_del = await client.delete(
        f"/api/vehicles/{vehicle.id}/garage/defects/{defect_id}",
        headers=superadmin_headers,
    )
    assert r_del.status_code == 204

    r_del_again = await client.delete(
        f"/api/vehicles/{vehicle.id}/garage/defects/{defect_id}",
        headers=superadmin_headers,
    )
    assert r_del_again.status_code == 404

    # 4) Проверка видимости по организации (403 чужому пользователю)
    from app.auth.jwt import create_access_token
    c_other = Contractor(name=f"OtherOrg-{uuid.uuid4().hex[:6]}")
    db_session.add(c_other)
    await db_session.flush()
    other_org = Organization(contractor_id=c_other.id)
    db_session.add(other_org)
    await db_session.flush()
    outsider = await make_user(role="admin", org_id=other_org.id)
    outsider_headers = {
        "Authorization": f"Bearer {create_access_token({'sub': outsider.username, 'org_id': other_org.id})}"
    }
    r_forbidden = await client.get(f"/api/vehicles/{vehicle.id}/garage", headers=outsider_headers)
    assert r_forbidden.status_code in (403, 404)


@pytest.mark.asyncio
async def test_garage_paint_update_and_validation(client, db_session, test_org, superadmin_headers):
    vehicle = Vehicle(
        owner_org_id=test_org.id,
        brand="УАЗ",
        model="Патриот",
        plate=f"К{uuid.uuid4().hex[:5].upper()}77",
        props={},
    )
    db_session.add(vehicle)
    await db_session.commit()

    # Невалидный HEX и финиш -> 422
    r_bad_hex = await client.patch(
        f"/api/vehicles/{vehicle.id}/garage/paint",
        json={"paint_color": "red", "paint_finish": "gloss"},
        headers=superadmin_headers,
    )
    assert r_bad_hex.status_code == 422

    r_bad_finish = await client.patch(
        f"/api/vehicles/{vehicle.id}/garage/paint",
        json={"paint_color": "#C23B22", "paint_finish": "chrome"},
        headers=superadmin_headers,
    )
    assert r_bad_finish.status_code == 422

    # Установка цвета и финиша
    r_set = await client.patch(
        f"/api/vehicles/{vehicle.id}/garage/paint",
        json={"paint_color": "#ea580c", "paint_finish": "metallic"},
        headers=superadmin_headers,
    )
    assert r_set.status_code == 200, r_set.text
    assert r_set.json() == {"paint_color": "#EA580C", "paint_finish": "metallic"}

    # Проверка в GET /garage
    r_get = await client.get(f"/api/vehicles/{vehicle.id}/garage", headers=superadmin_headers)
    assert r_get.status_code == 200
    assert r_get.json()["vehicle"]["paint_color"] == "#EA580C"
    assert r_get.json()["vehicle"]["paint_finish"] == "metallic"

    # Сброс цвета на заводской
    r_reset = await client.patch(
        f"/api/vehicles/{vehicle.id}/garage/paint",
        json={"paint_color": None, "paint_finish": "gloss"},
        headers=superadmin_headers,
    )
    assert r_reset.status_code == 200
    assert r_reset.json() == {"paint_color": None, "paint_finish": "gloss"}
