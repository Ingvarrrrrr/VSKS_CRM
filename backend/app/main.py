"""Точка входа FastAPI-приложения VSKS CRM (uvicorn app.main:app).

Перенесено из app/__init__.py при разрезании монолитного файла (2483
строки) на модули (Правило №5 — модульность кода). Собирает воедино:
  - app.startup.lifespan            — фоновые задачи + идемпотентные миграции/сиды
  - app.errors.register_error_handlers — 3 глобальных exception handler'а
  - app.routes.register_routes         — все APIRouter'ы, порядок сохранён 1:1
"""
import uuid

from fastapi import FastAPI, Request

# Импорты моделей ниже НЕ используются напрямую в этом файле — они нужны
# ТОЛЬКО чтобы зарегистрировать соответствующие таблицы в Base.metadata
# (см. app/__init__.py до разрезания, комментарии "ensure table is
# registered" сохранены как есть).
from app.models import platform_publication  # ensure table is registered
from app.models import subsidy_allocation    # ensure purchase_subsidy_allocations table is created
from app.models import contract_subsidy      # ensure contract_subsidies table is created
from app.models import org_section_config    # ensure org_section_configs table is created
from app.models.task import TaskAssignee, TelegramMessageMap  # ensure tables created
from app.models.task_decline import TaskConsentDecline  # ensure task_consent_declines table is created
from app.models.manager_department import ManagerDepartment  # ensure manager_departments table is created
from app.models.org_billing import OrgBillingPaid  # ensure org_billing_paid table is created
from app.models.purchase_comment import PurchaseComment  # ensure purchase_comments table is created
from app.models import bank_statement  # ensure bank_statement_imports / bank_payments tables registered
from app.models.entity_change import EntityChange, EntityFieldSeen  # ensure entity_changes / entity_field_seen tables registered
from app.models.game_score import GameScore, GameProfile  # ensure game_scores / game_profiles tables registered
from app.models import delivery_item  # ensure delivery_items table registered

from app.startup import lifespan
from app.errors import register_error_handlers
from app.errors_db import register_db_error_handlers
from app.routes import register_routes
from app.routers import vehicle_library
from starlette.middleware.gzip import GZipMiddleware
from app.auth.csrf_protection import CsrfProtectionMiddleware
from app.auth.session_renew import SessionRenewMiddleware
from app.config import settings

# Аудит безопасности 2026-10-20: /docs, /redoc, /openapi.json были доступны
# всем на проде (полная схема API + все пути без входа). ENVIRONMENT — та же
# переменная, что отличает прод от стенда (см. config.py); на стенде и в
# tests/behavior (schemathesis читает openapi.json) документация остаётся.
_docs_enabled = settings.ENVIRONMENT != "production"
app = FastAPI(
    title="VSKS CRM API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)

# JWT теперь в httpOnly-cookie (gala_session, app/auth/session_cookie.py) —
# браузер шлёт её на любой запрос к нашему домену сам, в т.ч. с чужой
# страницы. CSRF-проверка (app/auth/csrf_protection.py) обязана стоять
# раньше роутеров — add_middleware оборачивает в порядке LIFO, значит её
# добавляем ПОСЛЕ add_correlation_id, чтобы correlation_id уже был на 403.
app.add_middleware(CsrfProtectionMiddleware)

# Скользящая сессия: 30 дней с последней активности, не со входа (app/auth/
# session_renew.py — источник истины, что/когда продлевать).
app.add_middleware(SessionRenewMiddleware)

# Сжатие gzip для ответов >= 1000 байт (снимает передачу сырых 4.5 МБ JSON на списках закупок)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def add_correlation_id(request: Request, call_next):
    correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
    request.state.correlation_id = correlation_id
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = correlation_id
    return response


register_error_handlers(app)
register_db_error_handlers(app)
register_routes(app)
app.include_router(vehicle_library.router)


@app.get("/api/health")
async def health_check():
    """Публичный health-пробник для docker healthcheck (compose + Dockerfile).

    Раньше healthcheck проверял GET /docs == 200 — с ENVIRONMENT=production
    /docs выключен (см. выше), и healthcheck вечно считал бы контейнер
    unhealthy. Этот эндпоинт не раскрывает ничего (просто "приложение
    поднято"), доступен независимо от _docs_enabled."""
    return {"status": "ok"}
