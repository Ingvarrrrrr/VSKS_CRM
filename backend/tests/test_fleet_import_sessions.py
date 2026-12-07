"""Tests for multi-worker-safe vehicles import session store & endpoints."""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.models.vehicle import Vehicle
from app.services import fleet_import_sessions


def _make_vehicles_xlsx(plate: str, owner_name: str) -> bytes:
    """Build a minimal valid .xlsx workbook for /api/vehicles-import/preview."""
    wb = Workbook()
    ws = wb.active
    ws.append(["Гос. номер", "Марка", "Модель", "Собственник"])
    ws.append([plate, "Лада", "Веста", owner_name])
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


@pytest.mark.asyncio
async def test_preview_and_commit_survive_worker_reload_and_subprocess(
    client,
    db_session,
    superadmin_headers,
    test_org,
    tmp_path,
    monkeypatch,
):
    """Session created by one worker/process is readable & committable by another."""
    monkeypatch.setenv("VEHICLES_IMPORT_SESSION_DIR", str(tmp_path))

    plate = f"Т{uuid.uuid4().hex[:5].upper()}77"
    xlsx_bytes = _make_vehicles_xlsx(plate=plate, owner_name=test_org.name)

    resp = await client.post(
        "/api/vehicles-import/preview",
        headers=superadmin_headers,
        files={
            "file": (
                "vehicles.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    session_id = data["session_id"]
    assert session_id

    session_file = tmp_path / f"{session_id}.json"
    assert session_file.is_file()

    # Verify a completely separate Python process (simulating backend_b worker)
    # can read the persisted session from shared storage.
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import os, sys; "
                "from app.services.fleet_import_sessions import get_session; "
                "s = get_session(sys.argv[1]); "
                "assert s is not None and len(s['parsed_rows']) == 1"
            ),
            session_id,
        ],
        env={**dict(__import__("os").environ), "VEHICLES_IMPORT_SESSION_DIR": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, f"Subprocess failed: {probe.stderr}"

    # Simulate module reload in another worker before GET /preview and POST /commit
    importlib.reload(fleet_import_sessions)

    get_resp = await client.get(
        f"/api/vehicles-import/preview/{session_id}",
        headers=superadmin_headers,
    )
    assert get_resp.status_code == 200, get_resp.text
    assert get_resp.json()["session_id"] == session_id

    commit_resp = await client.post(
        "/api/vehicles-import/commit",
        headers=superadmin_headers,
        json={
            "session_id": session_id,
            "region_mapping": {},
            "owner_mapping": {},
            "conflict_strategy": "skip",
        },
    )
    assert commit_resp.status_code == 200, commit_resp.text
    commit_data = commit_resp.json()
    assert commit_data["inserted"] == 1
    assert commit_data["errors"] == []

    # Session file is cleaned up after successful commit
    assert not session_file.exists()

    # Vehicle persisted in DB
    vehicle = (
        await db_session.execute(select(Vehicle).where(Vehicle.plate == plate))
    ).scalar_one_or_none()
    assert vehicle is not None
    assert vehicle.owner_org_id == test_org.id

    # Second commit with the same session_id returns 404 session_not_found
    # with human-readable message (not fallback "Ошибка запроса").
    second_resp = await client.post(
        "/api/vehicles-import/commit",
        headers=superadmin_headers,
        json={"session_id": session_id, "conflict_strategy": "skip"},
    )
    assert second_resp.status_code == 404
    err_body = second_resp.json()
    assert err_body["code"] == "session_not_found"
    assert "Сессия" in err_body["message"]
    assert err_body["message"] != "Ошибка запроса"


@pytest.mark.asyncio
async def test_expired_and_invalid_sessions_return_clear_404(
    client,
    superadmin_user,
    superadmin_headers,
    tmp_path,
    monkeypatch,
):
    """Expired (>TTL), missing, and malformed session IDs return 404 session_not_found."""
    monkeypatch.setenv("VEHICLES_IMPORT_SESSION_DIR", str(tmp_path))

    expired_sid = str(uuid.uuid4())
    old_created_at = datetime.now(timezone.utc) - (fleet_import_sessions.SESSION_TTL + timedelta(minutes=5))
    fleet_import_sessions.save_session(
        session_id=expired_sid,
        user_id=superadmin_user.id,
        parsed_rows=[{"_row_n": 2, "plate": "А001АА77"}],
        created_at=old_created_at,
    )
    expired_file = tmp_path / f"{expired_sid}.json"
    assert expired_file.is_file()

    # Attempt commit with expired session -> 404 + cleanup
    resp = await client.post(
        "/api/vehicles-import/commit",
        headers=superadmin_headers,
        json={"session_id": expired_sid, "conflict_strategy": "skip"},
    )
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "session_not_found"
    assert "Сессия" in body["message"]
    assert not expired_file.exists()

    # Path traversal / malformed session_id -> safely rejected with 404
    bad_resp = await client.get(
        "/api/vehicles-import/preview/not-a-uuid",
        headers=superadmin_headers,
    )
    assert bad_resp.status_code == 404
    assert bad_resp.json()["code"] == "session_not_found"


@pytest.mark.asyncio
async def test_session_ownership_enforced(
    client,
    superadmin_user,
    make_user,
    db_session,
    tmp_path,
    monkeypatch,
):
    """Non-admin user cannot commit another user's import session."""
    monkeypatch.setenv("VEHICLES_IMPORT_SESSION_DIR", str(tmp_path))

    other_user = await make_user(role="manager")
    # Grant vehicle.import permission to manager or test via superadmin vs non-admin
    # Check if manager has vehicle.import by default; if not, verify 403 either way,
    # or create session for other_user and test with a user who has vehicle.import.
    from app.auth.jwt import create_access_token
    from app.models.permission import RolePermission

    existing_perm = (
        await db_session.execute(
            select(RolePermission).where(
                RolePermission.role_name == "manager",
                RolePermission.key == "vehicle.import",
            )
        )
    ).scalar_one_or_none()
    if existing_perm is None:
        db_session.add(RolePermission(role_name="manager", key="vehicle.import", granted=True))
    else:
        existing_perm.granted = True
    await db_session.commit()

    sid = str(uuid.uuid4())
    fleet_import_sessions.save_session(
        session_id=sid,
        user_id=superadmin_user.id,
        parsed_rows=[{"_row_n": 2, "plate": "В002ВВ77"}],
    )

    token = create_access_token({"sub": other_user.username, "org_id": other_user.org_id})
    resp = await client.post(
        "/api/vehicles-import/commit",
        headers={"Authorization": f"Bearer {token}"},
        json={"session_id": sid, "conflict_strategy": "skip"},
    )
    assert resp.status_code == 403
    body = resp.json()
    assert body["code"] == "session_forbidden"
    assert body["message"] == "Сессия принадлежит другому пользователю"
