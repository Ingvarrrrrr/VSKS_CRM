"""Unit and router tests for Global Vehicle Library (/api/vehicle-library) and apply-scan."""
from __future__ import annotations

import json
import os
import struct
import uuid

import pytest

from app.auth.jwt import create_access_token
from app.models.contractor import Contractor
from app.models.organization import Organization
from app.models.vehicle import Vehicle
from app.services.vehicle_3d_models import VEHICLE_3D_BY_ID, resolve_vehicle_3d_model


def _build_minimal_pdf(pages_text: list[str]) -> bytes:
    """Собрать минимальный валидный PDF 1.4 с заданным текстом страниц (латиница/ASCII)."""
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages, 3: Font
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids_refs = " ".join(f"{4 + i * 2} 0 R" for i in range(len(pages_text)))
    objects.append(f"<< /Type /Pages /Kids [{kids_refs}] /Count {len(pages_text)} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for i, text in enumerate(pages_text):
        page_obj_num = 4 + i * 2
        content_obj_num = page_obj_num + 1
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_data = f"BT /F1 12 Tf 50 750 Td ({escaped}) Tj ET".encode("ascii")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_num} 0 R >>".encode("ascii")
        )
        objects.append(
            f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _build_minimal_glb(with_draco: bool = False) -> bytes:
    """Собрать минимальный валидный бинарный .glb файл (header + JSON chunk)."""
    payload = {"asset": {"version": "2.0"}}
    if with_draco:
        payload["extensionsUsed"] = ["KHR_draco_mesh_compression"]
    json_bytes = json.dumps(payload).encode("utf-8")
    pad = (4 - (len(json_bytes) % 4)) % 4
    json_bytes += b" " * pad
    total_len = 12 + 8 + len(json_bytes)
    header = struct.pack("<III", 0x46546C67, 2, total_len)  # b"glTF"
    chunk_hdr = struct.pack("<II", len(json_bytes), 0x4E4F534A)  # "JSON"
    return header + chunk_hdr + json_bytes


@pytest.fixture(autouse=True)
def _isolated_library_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("VEHICLE_LIBRARY_UPLOAD_DIR", str(tmp_path / "vehicle_library"))


def test_hummer_tigr_label_updated():
    assert VEHICLE_3D_BY_ID["hummer_h3_black"]["label"] == "ГАЗ Тигр / Бронеавтомобиль"


@pytest.mark.asyncio
async def test_library_model_dedup_and_cross_org_global_access(
    client, db_session, test_org, make_user, make_role_permission
):
    # Создать вторую организацию (org B) и пользователей из org A и org B
    c_b = Contractor(name=f"OrgB-{uuid.uuid4().hex[:6]}")
    db_session.add(c_b)
    await db_session.flush()
    org_b = Organization(contractor_id=c_b.id)
    db_session.add(org_b)
    await db_session.flush()

    user_a = await make_user(role="org_admin", org_id=test_org.id)
    user_b = await make_user(role="manager", org_id=org_b.id)
    emp_b = await make_user(role="employee", org_id=org_b.id)

    veh_b = Vehicle(
        owner_org_id=org_b.id,
        brand="УАЗ",
        model="Патриот",
        plate=f"Р{uuid.uuid4().hex[:5].upper()}77",
        props={},
    )
    db_session.add(veh_b)
    await db_session.commit()

    headers_a = {
        "Authorization": f"Bearer {create_access_token({'sub': user_a.username, 'org_id': test_org.id})}"
    }
    headers_b = {
        "Authorization": f"Bearer {create_access_token({'sub': user_b.username, 'org_id': org_b.id})}"
    }
    headers_emp_b = {
        "Authorization": f"Bearer {create_access_token({'sub': emp_b.username, 'org_id': org_b.id})}"
    }

    # 1) Создание модели из org A + дедупликация по normalized_key при разном регистре/пробелах
    r1 = await client.post(
        "/api/vehicle-library/models",
        json={"brand": "УАЗ", "model": "Патриот", "generation": "2019+", "body_type": "Внедорожник"},
        headers=headers_a,
    )
    assert r1.status_code == 201, r1.text
    model_id = r1.json()["id"]

    r2 = await client.post(
        "/api/vehicle-library/models",
        json={"brand": "  уаз ", "model": "патриот", "generation": "2019+"},
        headers=headers_b,
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["id"] == model_id

    # 2) Глобальная видимость: org B видит модель из org A в общем списке и в автоподборе для своего ТС
    r_list = await client.get("/api/vehicle-library/models?q=патриот", headers=headers_b)
    assert r_list.status_code == 200
    assert any(it["id"] == model_id for it in r_list.json()["items"])

    r_for = await client.get(f"/api/vehicle-library/for-vehicle/{veh_b.id}", headers=headers_b)
    assert r_for.status_code == 200, r_for.text
    for_data = r_for.json()
    assert for_data["vehicle_brand"] == "УАЗ"
    assert for_data["vehicle_model"] == "Патриот"
    assert for_data["matched_model"] is not None
    assert for_data["matched_model"]["id"] == model_id
    assert for_data["all_models_count"] >= 1

    # 3) Загрузка PDF с текстом (от имени user_a из org A) и проверка прав удаления
    pdf_bytes = _build_minimal_pdf([
        "UAZ Patriot Owner Manual Chapter 1",
        "Front brake pads replacement torque 125 Nm",
    ])
    r_man = await client.post(
        f"/api/vehicle-library/models/{model_id}/manuals",
        data={"title": "Руководство УАЗ Патриот", "manual_type": "repair"},
        files={"file": ("../../evil/manual.pdf", pdf_bytes, "application/pdf")},
        headers=headers_a,
    )
    assert r_man.status_code == 201, r_man.text
    man = r_man.json()
    assert man["file_name"] == "manual.pdf"
    assert man["page_count"] == 2
    assert man["uploaded_by_org_id"] == test_org.id

    # Сотрудник другой организации (emp_b) НЕ может удалить чужое руководство (403)
    r_del_forbidden = await client.delete(
        f"/api/vehicle-library/manuals/{man['id']}",
        headers=headers_emp_b,
    )
    assert r_del_forbidden.status_code == 403


@pytest.mark.asyncio
async def test_manual_pdf_validation_extraction_search_and_download(
    client, superadmin_headers
):
    r_mod = await client.post(
        "/api/vehicle-library/models",
        json={"brand": "КАМАЗ", "model": "43101"},
        headers=superadmin_headers,
    )
    assert r_mod.status_code == 201
    model_id = r_mod.json()["id"]

    # Невалидное расширение и невалидные магические байты
    r_bad_ext = await client.post(
        f"/api/vehicle-library/models/{model_id}/manuals",
        data={"title": "Плохой файл", "manual_type": "owner"},
        files={"file": ("notes.txt", b"%PDF-1.4 fake", "text/plain")},
        headers=superadmin_headers,
    )
    assert r_bad_ext.status_code == 400

    r_bad_magic = await client.post(
        f"/api/vehicle-library/models/{model_id}/manuals",
        data={"title": "Битый PDF", "manual_type": "owner"},
        files={"file": ("broken.pdf", b"NOT_A_PDF_BYTES", "application/pdf")},
        headers=superadmin_headers,
    )
    assert r_bad_magic.status_code == 400

    # Скан-PDF без таблицы/структуры страниц не падает
    r_scan_pdf = await client.post(
        f"/api/vehicle-library/models/{model_id}/manuals",
        data={"title": "Скан без OCR", "manual_type": "wiring"},
        files={"file": ("scan.pdf", b"%PDF-1.4\n%binary-scan", "application/pdf")},
        headers=superadmin_headers,
    )
    assert r_scan_pdf.status_code == 201, r_scan_pdf.text
    assert r_scan_pdf.json()["page_count"] == 0

    # Валидный текстовый PDF -> индексация страниц + поиск
    pdf_bytes = _build_minimal_pdf([
        "KAMAZ 43101 Gearbox oil change 12L",
        "Cooling system thermostat check 82C",
    ])
    r_ok = await client.post(
        f"/api/vehicle-library/models/{model_id}/manuals",
        data={"title": "Ремонт КАМАЗ 43101", "manual_type": "repair"},
        files={"file": ("kamaz_43101.pdf", pdf_bytes, "application/pdf")},
        headers=superadmin_headers,
    )
    assert r_ok.status_code == 201, r_ok.text
    man_id = r_ok.json()["id"]
    assert r_ok.json()["page_count"] == 2

    r_search = await client.get(
        f"/api/vehicle-library/manuals/search?library_model_id={model_id}&q=thermostat",
        headers=superadmin_headers,
    )
    assert r_search.status_code == 200
    hits = r_search.json()["items"]
    assert len(hits) == 1
    assert hits[0]["manual_id"] == man_id
    assert hits[0]["page_number"] == 2
    assert "thermostat" in hits[0]["snippet"].lower()

    # Inline & attachment download
    r_inline = await client.get(
        f"/api/vehicle-library/manuals/{man_id}/download?download=0",
        headers=superadmin_headers,
    )
    assert r_inline.status_code == 200
    assert r_inline.headers["content-type"].startswith("application/pdf")
    assert "inline" in r_inline.headers.get("content-disposition", "")
    assert r_inline.content.startswith(b"%PDF-")

    r_att = await client.get(
        f"/api/vehicle-library/manuals/{man_id}/download?download=1",
        headers=superadmin_headers,
    )
    assert r_att.status_code == 200
    assert "attachment" in r_att.headers.get("content-disposition", "")

    r_del = await client.delete(
        f"/api/vehicle-library/manuals/{man_id}",
        headers=superadmin_headers,
    )
    assert r_del.status_code == 200


@pytest.mark.asyncio
async def test_scan_upload_validation_draco_and_apply_scan_in_garage(
    client, db_session, test_org, superadmin_headers
):
    vehicle = Vehicle(
        owner_org_id=test_org.id,
        brand="ГАЗ",
        model="Тигр",
        plate=f"Т{uuid.uuid4().hex[:5].upper()}99",
        props={},
    )
    db_session.add(vehicle)
    await db_session.commit()

    r_mod = await client.post(
        "/api/vehicle-library/models",
        json={"brand": "ГАЗ", "model": "Тигр"},
        headers=superadmin_headers,
    )
    assert r_mod.status_code == 201
    model_id = r_mod.json()["id"]

    # Невалидное расширение / магические байты
    r_bad_ext = await client.post(
        f"/api/vehicle-library/models/{model_id}/scans",
        data={"title": "Bad", "scan_scope": "exterior"},
        files={"file": ("model.stl", b"solid test", "application/octet-stream")},
        headers=superadmin_headers,
    )
    assert r_bad_ext.status_code == 400

    r_bad_magic = await client.post(
        f"/api/vehicle-library/models/{model_id}/scans",
        data={"title": "Bad GLB", "scan_scope": "exterior"},
        files={"file": ("bad.glb", b"FAKE_GLB_HEADER_1234", "model/gltf-binary")},
        headers=superadmin_headers,
    )
    assert r_bad_magic.status_code == 400

    # Обычный GLB (без Draco) и GLB с KHR_draco_mesh_compression
    plain_glb = _build_minimal_glb(with_draco=False)
    draco_glb = _build_minimal_glb(with_draco=True)

    r_plain = await client.post(
        f"/api/vehicle-library/models/{model_id}/scans",
        data={"title": "Скан кузова (обычный)", "scan_scope": "exterior", "source_app": "Polycam"},
        files={"file": ("tigr_plain.glb", plain_glb, "model/gltf-binary")},
        headers=superadmin_headers,
    )
    assert r_plain.status_code == 201, r_plain.text
    assert r_plain.json()["is_draco"] is False
    assert r_plain.json()["compressed_size"] == len(plain_glb)

    r_draco = await client.post(
        f"/api/vehicle-library/models/{model_id}/scans",
        data={"title": "Скан кузова Draco", "scan_scope": "exterior", "source_app": "Luma"},
        files={"file": ("tigr_draco.glb", draco_glb, "model/gltf-binary")},
        headers=superadmin_headers,
    )
    assert r_draco.status_code == 201, r_draco.text
    scan_id = r_draco.json()["id"]
    assert r_draco.json()["is_draco"] is True

    # Скачивание 3D-скана
    r_file = await client.get(
        f"/api/vehicle-library/scans/{scan_id}/file",
        headers=superadmin_headers,
    )
    assert r_file.status_code == 200
    assert r_file.headers["content-type"] == "model/gltf-binary"
    assert r_file.headers.get("cache-control") == "public, max-age=604800"
    assert r_file.content == draco_glb

    # apply-scan с несуществующим scan_id -> 404
    r_apply_404 = await client.post(
        f"/api/vehicles/{vehicle.id}/garage/apply-scan",
        json={"scan_id": 99999999},
        headers=superadmin_headers,
    )
    assert r_apply_404.status_code == 404

    # Применение скана к гаражу ТС
    r_apply = await client.post(
        f"/api/vehicles/{vehicle.id}/garage/apply-scan",
        json={"scan_id": scan_id},
        headers=superadmin_headers,
    )
    assert r_apply.status_code == 200, r_apply.text
    assert r_apply.json()["custom_scan_id"] == scan_id
    assert r_apply.json()["custom_scan_title"] == "Скан кузова Draco"
    assert r_apply.json()["model_3d_url"] == f"/api/vehicle-library/scans/{scan_id}/file"

    # Проверка в GET /api/vehicles/{id}/garage
    r_garage = await client.get(f"/api/vehicles/{vehicle.id}/garage", headers=superadmin_headers)
    assert r_garage.status_code == 200, r_garage.text
    g_data = r_garage.json()
    assert g_data["custom_scan_id"] == scan_id
    assert g_data["custom_scan_title"] == "Скан кузова Draco"
    assert g_data["vehicle"]["custom_scan_id"] == scan_id
    assert g_data["vehicle"]["custom_scan_title"] == "Скан кузова Draco"
    assert g_data["vehicle"]["model_3d_url"] == f"/api/vehicle-library/scans/{scan_id}/file"

    # Сброс скана (scan_id: null)
    r_reset = await client.post(
        f"/api/vehicles/{vehicle.id}/garage/apply-scan",
        json={"scan_id": None},
        headers=superadmin_headers,
    )
    assert r_reset.status_code == 200
    assert r_reset.json()["custom_scan_id"] is None
    assert r_reset.json()["model_3d_url"].startswith("/models/vehicles/hummer_h3_black.glb")


def test_mazda_mx5_3d_model_match():
    class _V:
        brand = "Mazda"
        model = "MX-5 Miata"
        body_type = "Родстер"
        type = "car_light"
        props = {}

    assert resolve_vehicle_3d_model(_V())["id"] == "sport_coupe"


@pytest.mark.asyncio
async def test_demo_mazda_idempotent_and_repair_guides_crud(
    client, db_session, test_org, make_user, superadmin_headers
):
    # 1) Первый и повторный вызов /demo-mazda — идемпотентный сид 4 ремонтов
    r1 = await client.get("/api/vehicle-library/demo-mazda", headers=superadmin_headers)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["preview_3d_url"] == "/models/vehicles/sport_coupe.glb?v=2"
    assert d1["preview_3d_label"] == "2005 Mazda MX-5 Miata (NB)"
    assert d1["model"]["brand"] == "Mazda"
    assert [g["slug"] for g in d1["guides"]] == ["oil-change", "timing-belt", "brake-fluid", "power-window"]
    assert len(d1["guides"][0]["steps"]) >= 5
    assert "30–41 Н·м" in str(d1["guides"][0]["steps"])

    r2 = await client.get("/api/vehicle-library/demo-mazda", headers=superadmin_headers)
    assert r2.status_code == 200
    assert r2.json()["model"]["id"] == d1["model"]["id"]
    assert len(r2.json()["guides"]) == 4

    model_id = d1["model"]["id"]
    r_list = await client.get(f"/api/vehicle-library/models/{model_id}/guides", headers=superadmin_headers)
    assert r_list.status_code == 200 and len(r_list.json()["items"]) == 4

    r_models = await client.get("/api/vehicle-library/models?q=MX-5", headers=superadmin_headers)
    assert r_models.status_code == 200
    assert any(m["id"] == model_id and m["guides_count"] == 4 for m in r_models.json()["items"])

    # 2) Создание пользовательского гайда + проверка 403 для чужой организации при удалении
    c_other = Contractor(name=f"OrgOther-{uuid.uuid4().hex[:6]}")
    db_session.add(c_other)
    await db_session.flush()
    org_other = Organization(contractor_id=c_other.id)
    db_session.add(org_other)
    await db_session.flush()

    user_a = await make_user(role="org_admin", org_id=test_org.id)
    emp_other = await make_user(role="employee", org_id=org_other.id)
    await db_session.commit()
    h_a = {"Authorization": f"Bearer {create_access_token({'sub': user_a.username, 'org_id': test_org.id})}"}
    h_other = {"Authorization": f"Bearer {create_access_token({'sub': emp_other.username, 'org_id': org_other.id})}"}

    r_new = await client.post(
        f"/api/vehicle-library/models/{model_id}/guides",
        json={
            "title": "Замена свечей зажигания",
            "category": "engine",
            "difficulty": "easy",
            "estimated_minutes": 25,
            "tools": ["Свечной ключ 16 мм"],
            "parts": [{"name": "Свеча зажигания", "part_number": "BKR5E-11", "qty": 4, "unit": "шт"}],
            "steps": [{"step_no": 1, "title": "Снятие проводов", "instruction": "Снять наконечники.", "focus_point": [0.76, 0.58, 0.5], "camera_offset": [1.5, 1.0, 1.5], "hide_body": True}],
        },
        headers=h_a,
    )
    assert r_new.status_code == 201, r_new.text
    guide_id = r_new.json()["id"]
    assert r_new.json()["slug"] == "zamena-svechey-zazhiganiya"

    r_del_403 = await client.delete(f"/api/vehicle-library/guides/{guide_id}", headers=h_other)
    assert r_del_403.status_code == 403

    r_del_ok = await client.delete(f"/api/vehicle-library/guides/{guide_id}", headers=h_a)
    assert r_del_ok.status_code == 200 and r_del_ok.json()["ok"] is True
