"""Persistent multi-worker-safe session store for vehicles Excel import.

Stores preview sessions as JSON files under the shared `/app/uploads` volume
(when available and writable, e.g. shared across `backend_a` and `backend_b` in
Docker Compose) with fallback to the OS temp dir for local runs/tests.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

SESSION_TTL = timedelta(hours=2)
_TMP_FILE_TTL = timedelta(minutes=5)
_DEFAULT_SHARED_UPLOADS = Path("/app/uploads")
_SUBDIR_NAME = "vehicles_import_sessions"


def get_sessions_dir() -> Path:
    """Return directory for import session JSON files (creating it if needed)."""
    env_dir = os.environ.get("VEHICLES_IMPORT_SESSION_DIR")
    if env_dir:
        base = Path(env_dir)
    elif _DEFAULT_SHARED_UPLOADS.is_dir() and os.access(_DEFAULT_SHARED_UPLOADS, os.W_OK):
        base = _DEFAULT_SHARED_UPLOADS / _SUBDIR_NAME
    else:
        base = Path(tempfile.gettempdir()) / f"vsks_{_SUBDIR_NAME}"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _normalize_session_id(session_id: str) -> Optional[str]:
    """Validate UUID format to prevent path traversal; return canonical str or None."""
    if not session_id or not isinstance(session_id, str):
        return None
    try:
        return str(uuid.UUID(session_id.strip()))
    except (ValueError, AttributeError):
        return None


def _session_path(session_id: str) -> Optional[Path]:
    safe_sid = _normalize_session_id(session_id)
    if not safe_sid:
        return None
    return get_sessions_dir() / f"{safe_sid}.json"


def _parse_created_at(raw_value: Any) -> Optional[datetime]:
    if not isinstance(raw_value, str) or not raw_value:
        return None
    try:
        dt = datetime.fromisoformat(raw_value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def cleanup_expired_sessions(now: Optional[datetime] = None) -> int:
    """Delete expired session JSON files and stale temp files. Returns removed count."""
    sessions_dir = get_sessions_dir()
    current_time = now or datetime.now(timezone.utc)
    cutoff_ts = (current_time - SESSION_TTL).timestamp()
    tmp_cutoff_ts = (current_time - _TMP_FILE_TTL).timestamp()
    removed = 0

    try:
        entries = list(os.scandir(sessions_dir))
    except OSError:
        return 0

    for entry in entries:
        if not entry.is_file():
            continue
        name = entry.name
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue

        if name.endswith(".tmp") and name.startswith("."):
            if mtime < tmp_cutoff_ts:
                try:
                    os.unlink(entry.path)
                    removed += 1
                except OSError:
                    pass
            continue

        if not name.endswith(".json"):
            continue

        if mtime < cutoff_ts:
            try:
                os.unlink(entry.path)
                removed += 1
            except OSError:
                pass

    return removed


def save_session(
    session_id: str,
    user_id: int,
    parsed_rows: list[dict[str, Any]],
    created_at: Optional[datetime] = None,
) -> dict[str, Any]:
    """Persist a parsed preview session atomically so any worker can read it."""
    target_path = _session_path(session_id)
    if target_path is None:
        raise ValueError(f"Invalid session_id: {session_id!r}")

    ts = created_at or datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)

    record = {
        "session_id": str(uuid.UUID(session_id)),
        "created_at": ts.isoformat(),
        "user_id": user_id,
        "parsed_rows": parsed_rows,
    }

    tmp_name = f".{target_path.stem}.{os.getpid()}.{threading.get_ident()}.tmp"
    tmp_path = target_path.parent / tmp_name
    payload_text = json.dumps(record, ensure_ascii=False)
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(payload_text)
            fh.flush()
        os.replace(tmp_path, target_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
    return record


def get_session(session_id: str, now: Optional[datetime] = None) -> Optional[dict[str, Any]]:
    """Load session by ID from disk; return None if missing, invalid, or expired."""
    current_time = now or datetime.now(timezone.utc)
    cleanup_expired_sessions(now=current_time)

    target_path = _session_path(session_id)
    if target_path is None or not target_path.is_file():
        return None

    try:
        raw_text = target_path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("Failed to read vehicles import session %s: %s", session_id, exc)
        try:
            target_path.unlink(missing_ok=True)
        except OSError:
            pass
        return None

    if not isinstance(data, dict):
        return None

    created_at = _parse_created_at(data.get("created_at"))
    if created_at is None or created_at < (current_time - SESSION_TTL):
        try:
            target_path.unlink(missing_ok=True)
        except OSError:
            pass
        return None

    return data


def delete_session(session_id: str) -> None:
    """Remove session file if it exists."""
    target_path = _session_path(session_id)
    if target_path is None:
        return
    try:
        target_path.unlink(missing_ok=True)
    except OSError:
        pass
