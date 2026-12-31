"""Integration tests for PurchaseItem.vehicle_id, repair attachments, and garage purchase linking."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

import pytest

from app.models.contractor import Contractor
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.repair_attachment import RepairAttachment
from app.models.vehicle import Vehicle
from app.models.vehicle_repair import VehicleRepair


@pytest.mark.asyncio
async def test_purchase_item_vehicle_id_and_garage_sources(
    client, db_session, test_org, superadmin_headers
):
    veh_a = Vehicle(
        owner_org_id=test_org.id,
        brand="УАЗ",
        model="Патриот",
        plate=f"А{uuid.uuid4().hex[:5].upper()}77",
        props={},
    )
    veh_b = Vehicle(
        owner_org_id=test_org.id,
        brand="ГАЗ",
        model="ГАЗель",
        plate=f"В{uuid.uuid4().hex[:5].upper()}77",
        props={},
    )
    db_session.add_all([veh_a, veh_b])
    await db_session.flush()

    # Закупка P1 привязана к машине A, но одну позицию переназначили на машину B
    p1 = Purchase(
        purchase_number=9001,
        status="paid",
        subject="Общая закупка запчастей",
        contract_date=date(2026, 12, 10),
        vehicle_id=veh_a.id,
    )
    # Закупка P2 без vehicle_id, но привязана к ремонту машины A
    p2 = Purchase(
        purchase_number=9002,
        status="contracted",
        subject="Закупка под ремонт",
        order_date=date(2026, 12, 11),
    )
    db_session.add_all([p1, p2])
    await db_session.flush()

    item_a_default = PurchaseItem(
        purchase_id=p1.id,
        item_name="Масло моторное для A",
        quantity=Decimal("1"),
        unit="шт",
        unit_price=Decimal("1000.00"),
        total_price=Decimal("1000.00"),
        vehicle_id=None,
    )
    item_b_reassigned = PurchaseItem(
        purchase_id=p1.id,
        item_name="Ремень ГРМ для B",
        quantity=Decimal("1"),
        unit="шт",
        unit_price=Decimal("2500.00"),
        total_price=Decimal("2500.00"),
        vehicle_id=veh_b.id,
    )
    item_a_explicit = PurchaseItem(
        purchase_id=p1.id,
        item_name="Свечи зажигания для A",
        quantity=Decimal("4"),
        unit="шт",
        unit_price=Decimal("300.00"),
        total_price=Decimal("1200.00"),
        vehicle_id=veh_a.id,
    )
    item_rep_a = PurchaseItem(
        purchase_id=p2.id,
        item_name="Сальник раздатки A",
        quantity=Decimal("1"),
        unit="шт",
        unit_price=Decimal("800.00"),
        total_price=Decimal("800.00"),
        vehicle_id=None,
    )
    item_rep_b = PurchaseItem(
        purchase_id=p2.id,
        item_name="Трос ручника для B",
        quantity=Decimal("1"),
        unit="шт",
        unit_price=Decimal("1500.00"),
        total_price=Decimal("1500.00"),
        vehicle_id=veh_b.id,
    )
    db_session.add_all([item_a_default, item_b_reassigned, item_a_explicit, item_rep_a, item_rep_b])
    await db_session.flush()

    rep_a = VehicleRepair(
        vehicle_id=veh_a.id,
        date=date(2026, 12, 12),
        description="Ремонт A",
        status="done",
        purchase_id=p2.id,
    )
    db_session.add(rep_a)
    await db_session.commit()

    # Проверка гаража A
    r_a = await client.get(f"/api/vehicles/{veh_a.id}/garage", headers=superadmin_headers)
    assert r_a.status_code == 200, r_a.text
    parts_a = {p["item_id"]: p for p in r_a.json()["parts"]}
    assert set(parts_a.keys()) == {item_a_default.id, item_a_explicit.id, item_rep_a.id}
    assert parts_a[item_a_default.id]["item_vehicle_id"] is None
    assert parts_a[item_a_explicit.id]["item_vehicle_id"] == veh_a.id

    # Проверка гаража B — только позиции с vehicle_id == B (без чужих из P1/P2)
    r_b = await client.get(f"/api/vehicles/{veh_b.id}/garage", headers=superadmin_headers)
    assert r_b.status_code == 200, r_b.text
    parts_b = {p["item_id"]: p for p in r_b.json()["parts"]}
    assert set(parts_b.keys()) == {item_b_reassigned.id, item_rep_b.id}
    assert parts_b[item_b_reassigned.id]["item_vehicle_id"] == veh_b.id
    assert parts_b[item_rep_b.id]["item_vehicle_id"] == veh_b.id

    # Проверка PATCH /api/purchases/{pid}/items/{item_id} и GET /api/purchases/{pid}
    r_patch = await client.patch(
        f"/api/purchases/{p1.id}/items/{item_a_default.id}",
        json={"vehicle_id": veh_b.id},
        headers=superadmin_headers,
    )
    assert r_patch.status_code == 200, r_patch.text
    assert r_patch.json()["vehicle_id"] == veh_b.id

    r_purchase = await client.get(f"/api/purchases/{p1.id}", headers=superadmin_headers)
    assert r_purchase.status_code == 200, r_purchase.text
    p_items = {it["id"]: it for it in r_purchase.json()["items"]}
    assert p_items[item_a_default.id]["vehicle_id"] == veh_b.id

    # Теперь item_a_default переехал в гараж B и исчез из гаража A
    r_a2 = await client.get(f"/api/vehicles/{veh_a.id}/garage", headers=superadmin_headers)
    assert set(p["item_id"] for p in r_a2.json()["parts"]) == {item_a_explicit.id, item_rep_a.id}
    r_b2 = await client.get(f"/api/vehicles/{veh_b.id}/garage", headers=superadmin_headers)
    assert set(p["item_id"] for p in r_b2.json()["parts"]) == {
        item_a_default.id,
        item_b_reassigned.id,
        item_rep_b.id,
    }


@pytest.mark.asyncio
async def test_garage_repair_attachments_payload_and_order(
    client, db_session, test_org, superadmin_headers
):
    vehicle = Vehicle(
        owner_org_id=test_org.id,
        brand="УАЗ",
        model="Патриот",
        plate=f"С{uuid.uuid4().hex[:5].upper()}77",
        props={},
    )
    db_session.add(vehicle)
    await db_session.flush()

    repair = VehicleRepair(
        vehicle_id=vehicle.id,
        date=date(2026, 12, 15),
        description="Замена сцепления",
        status="done",
    )
    db_session.add(repair)
    await db_session.flush()

    now = datetime.now(timezone.utc)
    att_old = RepairAttachment(
        repair_id=repair.id,
        kind="order_form",
        name="zakaz_naryad.pdf",
        file_data=b"%PDF-old",
        mime="application/pdf",
        size=8,
        uploaded_at=now - timedelta(hours=2),
    )
    att_new = RepairAttachment(
        repair_id=repair.id,
        kind="act",
        name="akt_vypolnennyh.pdf",
        file_data=b"%PDF-new",
        mime="application/pdf",
        size=8,
        uploaded_at=now,
    )
    db_session.add_all([att_old, att_new])
    await db_session.commit()

    resp = await client.get(f"/api/vehicles/{vehicle.id}/garage", headers=superadmin_headers)
    assert resp.status_code == 200, resp.text
    repairs = resp.json()["repairs"]
    assert len(repairs) == 1
    atts = repairs[0]["attachments"]
    assert repairs[0]["attachments_count"] == 2
    assert [a["id"] for a in atts] == [att_new.id, att_old.id]
    assert atts[0]["kind"] == "act"
    assert atts[0]["filename"] == "akt_vypolnennyh.pdf"
    assert atts[0]["mime_type"] == "application/pdf"
    assert atts[0]["file_size"] == 8
    assert atts[0]["created_at"] is not None
    assert atts[0]["download_url"] == f"/api/repair-attachments/{att_new.id}/download"


@pytest.mark.asyncio
async def test_garage_linkable_purchases_link_and_unlink(
    client, db_session, test_org, superadmin_headers
):
    vehicle = Vehicle(
        owner_org_id=test_org.id,
        brand="УАЗ",
        model="Патриот",
        plate=f"Е{uuid.uuid4().hex[:5].upper()}77",
        current_odometer_km=55000,
        props={},
    )
    other_vehicle = Vehicle(
        owner_org_id=test_org.id,
        brand="ГАЗ",
        model="Соболь",
        plate=f"Н{uuid.uuid4().hex[:5].upper()}77",
        props={},
    )
    contractor = Contractor(name="АвтоТехСервис-Тест")
    db_session.add_all([vehicle, other_vehicle, contractor])
    await db_session.flush()

    p_subject = Purchase(
        purchase_number=9101,
        status="contracted",
        subject="Ремонт двигателя УАЗ",
        contract_price=Decimal("45000.00"),
        contract_date=date(2026, 12, 1),
        contractor_id=contractor.id,
    )
    p_by_item = Purchase(
        purchase_number=9102,
        status="paid",
        subject="Плановые расходы",
        payment_amount=Decimal("12300.50"),
        vehicle_id=other_vehicle.id,
    )
    db_session.add_all([p_subject, p_by_item])
    await db_session.flush()

    it1 = PurchaseItem(
        purchase_id=p_subject.id,
        item_name="Поршневая группа",
        quantity=Decimal("1"),
        total_price=Decimal("45000.00"),
    )
    it2 = PurchaseItem(
        purchase_id=p_by_item.id,
        item_name="УникальнаяДетальКПП9102",
        quantity=Decimal("2"),
        total_price=Decimal("12300.50"),
        vehicle_id=other_vehicle.id,
    )
    db_session.add_all([it1, it2])

    existing_repair = VehicleRepair(
        vehicle_id=vehicle.id,
        date=date(2026, 12, 2),
        description="Существующий ремонт без закупки",
        status="planned",
    )
    db_session.add(existing_repair)
    await db_session.commit()

    # 1) Поиск по subject / contractor / item_name / purchase_number
    r_q_subj = await client.get(
        f"/api/vehicles/{vehicle.id}/garage/linkable-purchases",
        params={"q": "двигателя"},
        headers=superadmin_headers,
    )
    assert r_q_subj.status_code == 200, r_q_subj.text
    ids_subj = [row["id"] for row in r_q_subj.json()]
    assert p_subject.id in ids_subj
    row_subj = next(row for row in r_q_subj.json() if row["id"] == p_subject.id)
    assert row_subj["purchase_number"] == "9101"
    assert row_subj["total_amount"] == 45000.0
    assert row_subj["items_count"] == 1
    assert row_subj["vehicle_id"] is None

    r_q_ctr = await client.get(
        f"/api/vehicles/{vehicle.id}/garage/linkable-purchases",
        params={"q": "АвтоТехСервис-Тест"},
        headers=superadmin_headers,
    )
    assert p_subject.id in [row["id"] for row in r_q_ctr.json()]

    r_q_item = await client.get(
        f"/api/vehicles/{vehicle.id}/garage/linkable-purchases",
        params={"q": "УникальнаяДетальКПП9102"},
        headers=superadmin_headers,
    )
    assert r_q_item.status_code == 200
    row_item = next(row for row in r_q_item.json() if row["id"] == p_by_item.id)
    assert row_item["vehicle_id"] == other_vehicle.id
    assert row_item["vehicle_plate"] == other_vehicle.plate

    r_q_num = await client.get(
        f"/api/vehicles/{vehicle.id}/garage/linkable-purchases",
        params={"q": "9102"},
        headers=superadmin_headers,
    )
    assert p_by_item.id in [row["id"] for row in r_q_num.json()]

    # 2) Обычная привязка + к существующему ремонту
    r_link1 = await client.post(
        f"/api/vehicles/{vehicle.id}/garage/link-purchase",
        json={"purchase_id": p_subject.id, "repair_id": existing_repair.id},
        headers=superadmin_headers,
    )
    assert r_link1.status_code == 200, r_link1.text
    assert r_link1.json() == {"ok": True, "purchase_id": p_subject.id, "repair_id": existing_repair.id}

    # 3) Привязка с create_repair=True
    r_link2 = await client.post(
        f"/api/vehicles/{vehicle.id}/garage/link-purchase",
        json={
            "purchase_id": p_subject.id,
            "create_repair": True,
            "repair_date": "2026-12-20",
        },
        headers=superadmin_headers,
    )
    assert r_link2.status_code == 200, r_link2.text
    created_rep_id = r_link2.json()["repair_id"]
    assert created_rep_id is not None and created_rep_id != existing_repair.id

    r_garage = await client.get(f"/api/vehicles/{vehicle.id}/garage", headers=superadmin_headers)
    assert r_garage.status_code == 200
    reps_by_id = {r["id"]: r for r in r_garage.json()["repairs"]}
    assert reps_by_id[existing_repair.id]["purchase_id"] == p_subject.id
    assert reps_by_id[created_rep_id]["purchase_id"] == p_subject.id
    assert reps_by_id[created_rep_id]["status"] == "done"
    assert reps_by_id[created_rep_id]["cost_amount"] == 45000.0
    assert reps_by_id[created_rep_id]["mileage_at_repair"] == 55000
    assert reps_by_id[created_rep_id]["performed_by_name"] == "АвтоТехСервис-Тест"
    assert reps_by_id[created_rep_id]["description"] == "Ремонт двигателя УАЗ"

    # 4) Отвязка закупки от машины
    r_unlink = await client.delete(
        f"/api/vehicles/{vehicle.id}/garage/unlink-purchase/{p_subject.id}",
        headers=superadmin_headers,
    )
    assert r_unlink.status_code == 200, r_unlink.text
    assert r_unlink.json() == {"ok": True}

    r_garage_after = await client.get(f"/api/vehicles/{vehicle.id}/garage", headers=superadmin_headers)
    assert r_garage_after.status_code == 200
    assert r_garage_after.json()["parts"] == []
    for rep in r_garage_after.json()["repairs"]:
        assert rep["purchase_id"] is None
