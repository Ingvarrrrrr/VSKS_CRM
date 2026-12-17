"""Tests for Single Source of Truth vehicle document expiration logic & dashboard endpoints."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.jwt import get_current_user
from app.database import get_db
from app.main import app
from app.services.vehicle_docs_status import collect_vehicle_documents, fetch_vehicle_docs_report


def _make_vehicle(**kwargs):
    defaults = {
        "id": 1,
        "plate": "А123ВС797",
        "vin": "XTA21144012345678",
        "brand": "LADA",
        "model": "211440",
        "state": "working",
        "type": "car_light",
        "body_type": "Седан",
        "props": {},
        "location_city": "Москва",
        "insurance_until": None,
        "insurance_policy_number": None,
        "tech_inspection_until": None,
        "first_aid_kit_until": None,
        "tracker_paid_until": None,
        "extinguisher_check_date": None,
        "tachograph_check_date": None,
        "fleet_documents": [],
        "attachments": [],
        "passes": [],
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_collect_vehicle_documents_boundaries_and_sources():
    today = date(2026, 12, 17)
    veh = _make_vehicle(
        id=10,
        insurance_until=today,  # boundary: today -> expiring (0 days_left)
        insurance_policy_number="ХХХ-001",
        tech_inspection_until=today - timedelta(days=5),  # expired (5 days overdue)
        first_aid_kit_until=today + timedelta(days=30),  # boundary: +30 -> expiring
        tracker_paid_until=today + timedelta(days=31),  # > 30 -> valid (excluded)
        # Даты прошлых поверок не должны считаться просрочкой
        extinguisher_check_date=today - timedelta(days=300),
        tachograph_check_date=today - timedelta(days=100),
        fleet_documents=[
            SimpleNamespace(type="sts", number="99 00 123456", expires_at=today + timedelta(days=10)),
            SimpleNamespace(type="purchase_contract", number="Д-1", expires_at=today - timedelta(days=20)),
            SimpleNamespace(type="pts", number="77 УН 111", expires_at=None),
        ],
        attachments=[
            SimpleNamespace(id=5, kind="kasko", name="КАСКО", policy_number="K-77", expires_at=today - timedelta(days=1)),
        ],
        passes=[
            SimpleNamespace(name="ЗО", expires_at=today + timedelta(days=5)),
            SimpleNamespace(name="Пропуск ХО", expires_at=today - timedelta(days=12)),
        ],
    )

    res = collect_vehicle_documents(veh, today=today, horizon_days=30)

    expiring_labels = [(d["label"], d["days_left"], d["number"]) for d in res["expiring"]]
    assert expiring_labels == [
        ("ОСАГО", 0, "ХХХ-001"),
        ("Пропуск ЗО", 5, None),
        ("СТС", 10, "99 00 123456"),
        ("Аптечка", 30, None),
    ]
    assert all(d["status"] == "expiring" and d["days_overdue"] == 0 for d in res["expiring"])

    expired_labels = [(d["label"], d["days_overdue"], d["number"]) for d in res["expired"]]
    assert expired_labels == [
        ("Пропуск ХО", 12, None),
        ("Техосмотр", 5, None),
        ("КАСКО", 1, "K-77"),
    ]
    assert all(d["status"] == "expired" and d["days_left"] < 0 for d in res["expired"])


def test_collect_vehicle_documents_deduplicates_synced_sources():
    today = date(2026, 12, 17)
    exp_date = today + timedelta(days=7)
    veh = _make_vehicle(
        id=11,
        insurance_until=exp_date,
        insurance_policy_number=None,
        tech_inspection_until=exp_date,
        fleet_documents=[
            SimpleNamespace(type="osago", number="POL-555", expires_at=exp_date),
            SimpleNamespace(type="to", number=None, expires_at=exp_date),
        ],
        attachments=[
            SimpleNamespace(id=1, kind="osago", name="ОСАГО скан", policy_number="POL-555", expires_at=exp_date),
            # Другой номер полиса на ту же дату — должен сохраниться отдельно
            SimpleNamespace(id=2, kind="osago", name="ОСАГО доп", policy_number="POL-999", expires_at=exp_date),
        ],
    )

    res = collect_vehicle_documents(veh, today=today, horizon_days=30)
    osago_docs = [d for d in res["expiring"] if d["label"] == "ОСАГО"]
    to_docs = [d for d in res["expiring"] if d["label"] == "Техосмотр"]

    assert len(osago_docs) == 2
    assert {d["number"] for d in osago_docs} == {"POL-555", "POL-999"}
    assert len(to_docs) == 1


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def unique(self):
        return self

    def all(self):
        return list(self._rows)

    def scalars(self):
        return self


class _FakeAsyncSession:
    def __init__(self, vehicle_rows, driver_rows=None):
        self._vehicle_rows = vehicle_rows
        self._driver_rows = driver_rows or []

    async def execute(self, stmt):
        stmt_str = str(stmt)
        if "FROM users" in stmt_str:
            return _FakeResult(self._driver_rows)
        return _FakeResult(self._vehicle_rows)


@pytest.mark.asyncio
async def test_dashboard_docs_summary_and_drill_consistency():
    today = date.today()
    v1 = _make_vehicle(
        id=101,
        plate="Е360МВ797",
        brand="УАЗ",
        model="Патриот",
        insurance_until=today + timedelta(days=6),
        insurance_policy_number="OS-101",
        first_aid_kit_until=today + timedelta(days=15),
    )
    v2 = _make_vehicle(
        id=102,
        plate="Н874МЕ797",
        brand="КАМАЗ",
        model="43101",
        insurance_until=today - timedelta(days=14),
        tech_inspection_until=today + timedelta(days=4),
    )
    v3 = _make_vehicle(
        id=103,
        plate="Х889ВН797",
        brand="HAVAL",
        model="Dargo",
        insurance_until=today + timedelta(days=120),  # valid
    )
    v4 = _make_vehicle(
        id=104,
        plate="",
        vin="ATV12345678901234",
        brand="РМ-500",
        model="",
        passes=[SimpleNamespace(name="ДНР", expires_at=today - timedelta(days=3))],
    )

    fake_db = _FakeAsyncSession([
        (v1, "ЦС ВСКС"),
        (v2, "ДНР Штаб"),
        (v3, "ЦС ВСКС"),
        (v4, "ЛНР Штаб"),
    ])
    fake_user = SimpleNamespace(id=1, role="superadmin", org_id=1, tabs=["vehicles"])

    # 1) Прямая проверка SSOT-сервиса
    report = await fetch_vehicle_docs_report(fake_db, fake_user, horizon_days=30, today=today)
    assert report["summary"]["expiring_vehicles_count"] == 2  # v1, v2
    assert report["summary"]["expiring_docs_count"] == 3      # v1(2) + v2(1)
    assert report["summary"]["expired_vehicles_count"] == 2   # v2, v4
    assert report["summary"]["expired_docs_count"] == 2       # v2(1) + v4(1)

    # 2) Проверка HTTP-эндпоинтов с dependency_overrides (без реальной БД)
    async def _override_db():
        yield fake_db

    async def _override_user():
        return fake_user

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_user
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r_sum = await ac.get("/api/vehicles-dashboard/docs-summary?days=30")
            assert r_sum.status_code == 200
            summary = r_sum.json()

            r_exp = await ac.get("/api/vehicles-dashboard/docs-drill?status=expiring&days=30")
            assert r_exp.status_code == 200
            exp_body = r_exp.json()

            r_ovd = await ac.get("/api/vehicles-dashboard/docs-drill?status=expired&days=30")
            assert r_ovd.status_code == 200
            ovd_body = r_ovd.json()

            r_legacy = await ac.get("/api/vehicles-dashboard/expiring-docs-drill?days=30")
            assert r_legacy.status_code == 200
            legacy_body = r_legacy.json()

            r_drill_exp = await ac.get("/api/vehicles-dashboard/drill?dimension=docs_expiring&value=all")
            r_drill_ovd = await ac.get("/api/vehicles-dashboard/drill?dimension=docs_expired&value=all")
            assert r_drill_exp.status_code == 200
            assert r_drill_ovd.status_code == 200
    finally:
        app.dependency_overrides.clear()

    # 1-в-1 совпадение summary и drill
    assert summary["expiring_vehicles_count"] == exp_body["total_vehicles"] == len(exp_body["vehicles"]) == 2
    assert summary["expiring_docs_count"] == exp_body["total_docs"] == sum(len(v["docs"]) for v in exp_body["vehicles"]) == 3
    assert summary["expired_vehicles_count"] == ovd_body["total_vehicles"] == len(ovd_body["vehicles"]) == 2
    assert summary["expired_docs_count"] == ovd_body["total_docs"] == sum(len(v["docs"]) for v in ovd_body["vehicles"]) == 2

    # В expiring нет просроченных документов, а в expired нет истекающих
    for veh in exp_body["vehicles"]:
        assert all(d["status"] == "expiring" and d["days_left"] >= 0 for d in veh["docs"])
    for veh in ovd_body["vehicles"]:
        assert all(d["status"] == "expired" and d["days_overdue"] > 0 for d in veh["docs"])

    # v2 присутствует в обоих списках, но строго со своими документами в каждом
    v2_exp = next(v for v in exp_body["vehicles"] if v["vehicle_id"] == 102)
    v2_ovd = next(v for v in ovd_body["vehicles"] if v["vehicle_id"] == 102)
    assert [d["label"] for d in v2_exp["docs"]] == ["Техосмотр"]
    assert [d["label"] for d in v2_ovd["docs"]] == ["ОСАГО"]

    # Совместимость /expiring-docs-drill и /drill
    assert len(legacy_body["vehicles"]) == 3  # v1, v2, v4
    assert r_drill_exp.json()["total"] == 2
    assert r_drill_ovd.json()["total"] == 2
