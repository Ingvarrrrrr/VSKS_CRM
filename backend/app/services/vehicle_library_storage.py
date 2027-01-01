"""Файловое хранилище, валидация и извлечение контента для общей библиотеки автомобилей."""
from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.organization import Organization
from app.models.user import User
from app.models.vehicle_library import Vehicle3DScan, VehicleLibraryModel, VehicleManual
from app.schemas.vehicle_library import (
    VehicleLibraryModelDetail,
    VehicleManualOut,
    VehicleScanOut,
)

logger = logging.getLogger(__name__)

MAX_MANUAL_SIZE = 50 * 1024 * 1024  # 50 MB
MAX_SCAN_SIZE = 80 * 1024 * 1024    # 80 MB
_READ_CHUNK_SIZE = 1024 * 1024      # 1 MB

ALLOWED_SCAN_EXTS = {".glb", ".gltf", ".obj"}

_DEFAULT_SHARED_UPLOADS = Path("/app/uploads")
_SUBDIR_NAME = "vehicle_library"


def get_library_base_dir() -> Path:
    """Базовая директория хранения файлов библиотеки (shared volume или temp)."""
    env_dir = os.environ.get("VEHICLE_LIBRARY_UPLOAD_DIR")
    if env_dir:
        base = Path(env_dir)
    elif _DEFAULT_SHARED_UPLOADS.is_dir() and os.access(_DEFAULT_SHARED_UPLOADS, os.W_OK):
        base = _DEFAULT_SHARED_UPLOADS / _SUBDIR_NAME
    else:
        base = Path(tempfile.gettempdir()) / f"vsks_{_SUBDIR_NAME}"
    (base / "manuals").mkdir(parents=True, exist_ok=True)
    (base / "scans").mkdir(parents=True, exist_ok=True)
    return base


def resolve_stored_file(stored_path: str) -> Optional[Path]:
    """Безопасно разрешить путь к файлу строго внутри базовой директории (защита от path traversal)."""
    if not stored_path or "\x00" in stored_path or ".." in Path(stored_path).parts:
        return None
    base = get_library_base_dir().resolve()
    candidate = Path(stored_path)
    target = candidate.resolve() if candidate.is_absolute() else (base / candidate).resolve()
    if not target.is_relative_to(base):
        return None
    return target if target.is_file() else None


def sanitize_display_filename(raw_name: Optional[str], fallback: str) -> str:
    """Очистить отображаемое имя файла от путей и управляющих символов."""
    if not raw_name:
        return fallback
    name_only = raw_name.replace("\\", "/").split("/")[-1]
    cleaned = re.sub(r'[\x00-\x1f\x7f"]+', "_", name_only).strip()
    return (cleaned or fallback)[:255]


async def read_upload_limited(file: UploadFile, max_bytes: int, label: str) -> bytes:
    """Прочитать загружаемый файл с ограничением по размеру (защита от OOM)."""
    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_READ_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            mb = max_bytes // (1024 * 1024)
            raise HTTPException(
                status_code=400,
                detail=f"{label} превышает допустимый размер ({mb} МБ)",
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="Загруженный файл пуст")
    return data


def write_dedup_file(subdir: str, filename: str, content: bytes) -> str:
    """Записать файл в `<base>/<subdir>/<filename>` с дедупликацией и атомарной заменой."""
    base = get_library_base_dir()
    dest = base / subdir / filename
    if not dest.exists():
        fd, tmp_name = tempfile.mkstemp(dir=str(dest.parent), prefix=".tmp_", suffix=".part")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(content)
            os.replace(tmp_name, dest)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
    return f"{subdir}/{filename}"


def extract_pdf_pages(file_bytes: bytes) -> Tuple[int, List[Tuple[int, str]]]:
    """Извлечь текст по страницам из PDF через pdfplumber (без падения на скан-PDF)."""
    try:
        import pdfplumber  # type: ignore

        pages: List[Tuple[int, str]] = []
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            page_count = len(pdf.pages)
            for idx, page in enumerate(pdf.pages, start=1):
                try:
                    text = (page.extract_text() or "").strip()
                except Exception:
                    text = ""
                if text:
                    pages.append((idx, text))
        return page_count, pages
    except Exception as exc:
        logger.warning("PDF text extraction skipped: %s", exc)
        return 0, []


def validate_scan_bytes(ext: str, content: bytes) -> bool:
    """Проверить магические байты/структуру 3D-скана (.glb/.gltf/.obj)."""
    if ext == ".glb":
        return len(content) >= 12 and content[:4] == b"glTF"
    if ext == ".gltf":
        try:
            parsed = json.loads(content.decode("utf-8"))
            return isinstance(parsed, dict)
        except Exception:
            return False
    if ext == ".obj":
        if b"\x00" in content:
            return False
        try:
            content.decode("utf-8")
            return True
        except UnicodeDecodeError:
            try:
                content.decode("latin-1")
                return True
            except Exception:
                return False
    return False


def try_compress_glb_with_cli(content: bytes) -> Tuple[bytes, bool]:
    """Опциональное сжатие .glb через gltf-transform CLI (если установлен)."""
    cli = shutil.which("gltf-transform")
    if not cli:
        return content, False
    with tempfile.TemporaryDirectory() as tmpdir:
        src = Path(tmpdir) / "in.glb"
        dst = Path(tmpdir) / "out.glb"
        src.write_bytes(content)
        try:
            proc = subprocess.run(
                [cli, "draco", str(src), str(dst)],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and dst.is_file():
                out_bytes = dst.read_bytes()
                if len(out_bytes) >= 12 and out_bytes[:4] == b"glTF" and len(out_bytes) < len(content):
                    return out_bytes, True
        except Exception as exc:
            logger.debug("gltf-transform compression skipped: %s", exc)
    return content, False


def make_search_snippet(text: str, query: str, max_len: int = 180) -> str:
    """Сформировать короткий фрагмент текста вокруг найденного совпадения."""
    collapsed = re.sub(r"\s+", " ", text).strip()
    if len(collapsed) <= max_len:
        return collapsed
    pos = collapsed.casefold().find(query.casefold())
    if pos < 0:
        return collapsed[: max_len - 1] + "…"
    start = max(0, pos - 60)
    end = min(len(collapsed), pos + len(query) + 100)
    snippet = collapsed[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(collapsed):
        snippet = snippet + "…"
    return snippet


def manual_to_out(m: VehicleManual) -> VehicleManualOut:
    return VehicleManualOut(
        id=m.id,
        library_model_id=m.library_model_id,
        title=m.title,
        manual_type=m.manual_type,
        file_name=m.file_name,
        file_size=m.file_size,
        sha256=m.sha256,
        page_count=m.page_count,
        uploaded_by_user_id=m.uploaded_by_user_id,
        uploaded_by_org_id=m.uploaded_by_org_id,
        uploaded_by_org_name=m.uploaded_by_org_name,
        created_at=m.created_at,
        download_url=f"/api/vehicle-library/manuals/{m.id}/download",
    )


def scan_to_out(s: Vehicle3DScan) -> VehicleScanOut:
    return VehicleScanOut(
        id=s.id,
        library_model_id=s.library_model_id,
        title=s.title,
        scan_scope=s.scan_scope,
        source_app=s.source_app,
        file_name=s.file_name,
        original_size=s.original_size,
        compressed_size=s.compressed_size,
        is_draco=s.is_draco,
        sha256=s.sha256,
        uploaded_by_user_id=s.uploaded_by_user_id,
        uploaded_by_org_id=s.uploaded_by_org_id,
        uploaded_by_org_name=s.uploaded_by_org_name,
        created_at=s.created_at,
        file_url=f"/api/vehicle-library/scans/{s.id}/file",
    )


def model_to_detail(m: VehicleLibraryModel) -> VehicleLibraryModelDetail:
    manuals = sorted(m.manuals or [], key=lambda x: (x.created_at, x.id), reverse=True)
    scans = sorted(m.scans or [], key=lambda x: (x.created_at, x.id), reverse=True)
    return VehicleLibraryModelDetail(
        id=m.id,
        brand=m.brand,
        model=m.model,
        generation=m.generation,
        body_type=m.body_type,
        created_by_org_name=m.created_by_org_name,
        created_at=m.created_at,
        manuals=[manual_to_out(x) for x in manuals],
        scans=[scan_to_out(x) for x in scans],
    )


async def resolve_user_org_context(db: AsyncSession, user: User) -> Tuple[Optional[int], Optional[str]]:
    """Определить активную организацию и её название для метаданных автора."""
    org_id = getattr(user, "_active_org_id", None) or user.org_id
    if org_id is None:
        uoa_orgs = getattr(user, "_uoa_org_ids", None) or []
        if uoa_orgs:
            org_id = uoa_orgs[0]
    if org_id is None:
        return None, None
    org_name = (
        await db.execute(select(Organization.name).where(Organization.id == org_id))
    ).scalar_one_or_none()
    return int(org_id), org_name


def check_library_delete_permission(
    uploaded_by_user_id: Optional[int],
    uploaded_by_org_id: Optional[int],
    user: User,
) -> None:
    """Проверить право удаления мануала/скана: автор, та же орг или superadmin/org_admin."""
    is_author = uploaded_by_user_id is not None and uploaded_by_user_id == user.id
    user_orgs = {
        oid
        for oid in (
            user.org_id,
            getattr(user, "_active_org_id", None),
            *(getattr(user, "_uoa_org_ids", None) or []),
        )
        if oid is not None
    }
    same_org = uploaded_by_org_id is not None and uploaded_by_org_id in user_orgs
    is_admin = user.role in ("superadmin", "org_admin", "account_owner", "admin")
    if not (is_author or same_org or is_admin):
        raise HTTPException(
            status_code=403,
            detail="Удалить материал может только автор, его организация или администратор",
        )


async def cleanup_orphan_disk_file(
    db: AsyncSession,
    model_cls,
    stored_path: str,
    excluded_id: int,
) -> None:
    """Удалить файл с диска, если на него больше нет ссылок в БД."""
    other_ref = (
        await db.execute(
            select(model_cls.id)
            .where(model_cls.stored_path == stored_path, model_cls.id != excluded_id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if other_ref is not None:
        return
    disk_path = resolve_stored_file(stored_path)
    if disk_path is not None:
        try:
            disk_path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Failed to unlink %s: %s", disk_path, exc)
