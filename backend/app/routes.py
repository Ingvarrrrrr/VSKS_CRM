"""Регистрация всех APIRouter'ов на приложении, в фиксированном порядке.

Перенесено из app/__init__.py при разрезании монолитного файла на модули
(Правило №5). Порядок app.include_router(...) сохранён БАЙТ-В-БАЙТ —
многие специфичные суб-роутеры обязаны регистрироваться ДО роутеров с
catch-all путями (`/{id}`), иначе FastAPI отдаёт специфичный путь
catch-all'у. Комментарии про это сохранены на своих местах.
"""
from fastapi import FastAPI

from app.routers import (
    auth, users, contractors, contracts, purchases, payments,
    feo_categories, dashboard, subsidies, products, purchase_files,
    documents, publications, publication_results, subsidy_approvers, responsible_persons,
    commercial_requests, suppliers, purchase_events, user_hierarchy,
    system_incidents, organizations, reports, events, purchase_approvals,
    tasks, departments, delivery_addresses, hierarchy, billing,
    wishes, purchase_export, purchase_items_import, purchase_members,
    permissions as permissions_router,
    staff_directory,
)
# Разрезание purchase_items_import.py (Правило №5, сессия 2026-09-08): mapped-,
# smart- и FEO-import вынесены в соседние роутеры на том же префиксе
# /api/purchases. Все пути литеральные или минимум на 2 сегмента длиннее
# catch-all "/{pid}" purchases.router — порядок регистрации относительно него
# и друг друга не важен, регистрируются рядом с purchase_items_import.router.
from app.routers import organization_director
from app.routers import purchase_items_import_mapped
from app.routers import purchase_items_import_smart
from app.routers import purchase_items_import_feo
# Разрезание departments.py (Правило №5, сессия 2026-09-08): departments_members,
# departments_delegates, departments_import вынесены на тот же префикс
# /api/departments. Ни один их путь не пересекается по путь+метод с catch-all
# `/{dept_id}` ядра (тот несёт только PATCH/DELETE, у соседей другие методы
# либо минимум на сегмент длиннее путь) — порядок регистрации относительно
# departments.router и друг друга не важен, регистрируются рядом для
# единообразия.
from app.routers import departments_members
from app.routers import departments_delegates
from app.routers import departments_import
# Разрезание subsidies.py (Правило №5, сессия 2026-09-07): subsidy_templates,
# subsidy_plan_graph_compare, subsidy_plan_graph_versions, subsidy_plan_graph_export,
# subsidy_finance содержат ТОЛЬКО статические/специфичные литеральные пути на
# префиксе /api/subsidies ("/global-templates/{doc_type}", "/templates/normalize-all",
# ".../versions/compare", ".../versions/export-multi.xlsx", ".../plan-graph/export",
# "/payment-summary", "/financial-plan" и т.д.) — регистрируются РЯДОМ с
# subsidies.router и ДО него (как purchase_* перед purchases.router ниже).
# subsidy_plan_graph_compare — ДО subsidy_plan_graph_versions: ".../versions/compare"
# и ".../versions/export-multi.xlsx" не должны перехватываться int-конвертером
# ".../versions/{version_id:int}" из versions-роутера.
from app.routers import subsidy_templates
from app.routers import subsidy_template_editor
from app.routers import subsidy_plan_graph_compare
from app.routers import subsidy_plan_graph_versions
from app.routers import subsidy_plan_graph_export
from app.routers import subsidy_finance
# Разрезание products.py (Правило №5, сессия 2026-09-08): products_summary
# несёт GET "/summary" — ОДИН литеральный сегмент, ОБЯЗАН регистрироваться
# ДО products.router (несёт GET "/{product_id}" без явного int-конвертера в
# строке пути — совпадает по форме с любым односегментным литералом, иначе
# Starlette матчит "/summary" на catch-all первым и FastAPI падает 422).
# products_match (POST /match, /deduplicate), products_photos (фото),
# products_import (шаблон/импорт/bulk-from-purchase-items), products_price
# (share-price/price-actualization/price-history/verify-tz) конфликтов по
# форме не несут (POST/DELETE-литералы или минимум на сегмент длиннее
# catch-all) — регистрируются рядом для единообразия со всеми products_*
# соседями.
from app.routers import products_summary
from app.routers import products_match
from app.routers import products_merge
from app.routers import products_photos
from app.routers import products_import
from app.routers import products_price
# Серверный поиск/пагинация каталога (владелец, 26.10.2026) — GET "/page",
# один литеральный сегмент, тот же принцип регистрации ДО products.router,
# что и products_summary выше.
from app.routers import products_page
# Подсказки категории/типа товара по всему каталогу (владелец, 22.10.2026) —
# GET "/options", один литеральный сегмент, тот же порядок регистрации, что
# у products_summary (ДО products.router) и остальных products_*-соседей.
from app.routers import products_options
# Средняя цена по региону и партии (план clever-bouncing-lantern.md, Часть 2,
# 14.10.2026): GET "/{product_id}/avg-price", POST "/avg-price/bulk" — оба
# минимум на сегмент длиннее catch-all "/{product_id}" или многосегментные,
# конфликтов по форме с products.router нет (см. комментарий выше).
from app.routers import products_avg_price
# Этап В (план item-tz-description.md, 14.10.2026): история/предложения
# правок описания каталога — GET/POST "/{product_id}/description-history..."
# (минимум на сегмент длиннее catch-all) и GET/POST "/description-proposals..."
# (литерал) — тот же порядок регистрации, что у products_* соседей выше.
from app.routers import product_description
# Предпросмотр ТЗ 44-ФЗ (владелец, 26.10.2026) — POST "/{product_id}/
# tz-44fz/preview", на сегмент длиннее catch-all "/{product_id}", ничего не
# сохраняет (app/services/product_tz_44fz.py). Тот же порядок регистрации,
# что у products_* соседей выше — ДО products.router.
from app.routers import products_tz44
# Разбор вставленного текста в характеристики + предпросмотр техописания
# (владелец, задача «ручное заполнение характеристик», 26.10.2026) — префикс
# "/api/products/characteristics/..." длиннее catch-all "/{product_id}" ровно
# как у products_tz44 выше, тот же порядок регистрации — ДО products.router.
from app.routers import products_characteristics
# Живой поиск товара в магазинах (этап 1, владелец, 28.10.2026) — GET
# "/api/products/store-search", ОДИН литеральный сегмент, тот же порядок
# регистрации, что у products_* соседей выше — ДО products.router.
from app.routers import store_search
from app.routers import product_market_price
# Разрезание feo_categories.py (Правило №5, сессия 2026-09-07): feo_plan_reads,
# feo_import, feo_tree_ops содержат ТОЛЬКО статические/литеральные пути на
# префиксе /api/feo-categories (feo_plan_reads/feo_import — без {cat_id} вовсе;
# feo_tree_ops — "/{cat_id}/<literal>", минимум на сегмент длиннее catch-all) —
# регистрируются рядом с feo_categories.router и ДО него (как subsidy_* выше).
from app.routers import feo_plan_reads
# Волна 3a (2026-09-08, Правило №5): feo_plan_reads.py разросся до 1016 строк —
# feo_plan_reads_tree (/plan-tree, /plan-positions) и feo_plan_reads_budget
# (/leaves, /budget-residuals) вынесены соседями. Те же статичные пути на том
# же префиксе — порядок этих трёх файлов друг относительно друга не важен
# (пути не пересекаются), но ВСЕ обязаны идти до feo_categories.router.
from app.routers import feo_plan_reads_tree
from app.routers import feo_plan_reads_budget
# feo_row_contracted_reads — GET /api/feo-categories/row-contract-totals
# (статичный путь, ДО feo_categories.router) и GET /api/feo-categories/{cat_id}/row-drill
# (на сегмент длиннее catch-all, порядок относительно feo_categories.router не
# важен — тот же принцип, что у feo_tree_ops.router) — план
# .planning/quick/2026-10-06-feo-row-sums/PLAN.md, шаги 2-3.
from app.routers import feo_row_contracted_reads
# feo_card_drill — GET /api/subsidies/{subsidy_id}/card-drill (владелец,
# 07.10.2026, план .planning/quick/2026-10-07-dnr-feo-cards/PLAN.md шаг 4).
# Префикс /api/subsidies, НЕ /api/feo-categories — порядок относительно
# feo_categories.router/subsidies.router не важен (другой путь: "/{subsidy_id}/
# card-drill" не пересекается ни с "/{subsidy_id}" (subsidies.router), ни с
# catch-all "/{cat_id}" (feo_categories.router, другой префикс)).
from app.routers import feo_card_drill
from app.routers import subsidy_not_started
from app.routers import feo_import
# Разрезание feo_import.py (Правило №5, сессия 2026-09-08): файл разросся до
# 1088 строк — feo_import_template (/import/template), feo_import_preview
# (/import-preview) и feo_import_export (/export) вынесены соседями. Те же
# статичные литеральные пути на том же префиксе /api/feo-categories — порядок
# этих трёх файлов и feo_import друг относительно друга не важен (пути не
# пересекаются), но ВСЕ обязаны идти до feo_categories.router, как и выше.
from app.routers import feo_import_template
from app.routers import feo_import_preview
from app.routers import feo_import_export
# Загрузка обратно «Выгрузить ФЭО» (владелец, 20.10.2026) — POST /api/
# feo-categories/roundtrip/preview и /roundtrip/apply, те же статичные
# литеральные пути на /api/feo-categories, та же причина порядка (ДО
# catch-all feo_categories.router).
from app.routers import feo_roundtrip_import
from app.routers import feo_tree_ops
# «Закрыть ФОТ по статье» / «Отменить закрытие» (владелец, 22.10.2026, план
# humble-stirring-emerson.md, шаг 1) — POST "/{cat_id}/payroll-close"/
# "/payroll-reopen", на сегмент длиннее catch-all ядра, тот же принцип
# порядка регистрации, что и feo_tree_ops выше.
from app.routers import feo_payroll_close
# Разрезание purchases.py (Правило №5, сессия 2026-09-06): purchase_duplicates,
# purchase_lists, purchase_payment_matching, purchase_ops содержат статические
# литеральные пути ("/duplicate-check", "/my-tasks", "/payment-groups",
# "/bulk" и т.д.) на префиксе /api/purchases — ОБЯЗАНЫ регистрироваться ДО
# purchases.router (несёт catch-all "/{pid}" без явного int-конвертера в
# строке пути; Starlette матчит первый подходящий по форме путь, а не по
# типу параметра) — иначе тот перехватывает эти литералы и падает 422.
# purchase_items_edit и purchase_comments путей вида "/{pid}" НЕ имеют
# (минимум 2 сегмента сверх pid) — порядок относительно purchases.router
# для них не важен.
from app.routers import purchase_duplicates
from app.routers import purchase_lists
from app.routers import purchase_payment_matching
from app.routers import purchase_ops
from app.routers import purchase_items_edit
from app.routers import purchase_append_from_plan
from app.routers import purchase_split_columns
from app.routers import purchase_comments
# purchase_import_template / purchase_import: разрезаны из purchase_export.py
# (Правило №5, рефакторинг 2026-09) — только статические пути /import*, не
# несут catch-all, порядок относительно purchases.router не важен; включены
# рядом с purchase_export.router ниже, там же, где раньше жил весь модуль.
from app.routers import purchase_import_template
from app.routers import purchase_import
from app.routers import wish_documents
from app.routers import wish_members as wish_members_router
from app.routers import subsidy_members as subsidy_members_router
from app.routers import wish_approvals as wish_approvals_router
# Разрезание wishes.py (Правило №5, сессия 2026-09-06, по образцу purchases.py →
# purchase_ops.py/purchase_*.py): wish_transitions/wish_convert/wish_export несут
# ТОЛЬКО пути "/{wish_id}/<literal segment>" (submit/approve/reject/status/stop/
# execution/convert/convert-to-advance-report/approve-distribution/export.xlsx) —
# минимум 2 сегмента сверх wish_id, поэтому не конфликтуют с catch-all "/{wish_id}"
# в wishes.router (GET/PUT/DELETE) независимо от порядка регистрации; включены
# рядом с wishes.router ниже для читаемости.
from app.routers import wish_transitions as wish_transitions_router
from app.routers import wish_convert as wish_convert_router
from app.routers import wish_export as wish_export_router
# Вторая резка wishes.py (Правило №5, сессия 2026-09-08): wish_lists несёт
# GET "/" и GET "/counts" (статические, 0 сегментов сверх префикса — не
# пересекаются с catch-all "/{wish_id}" структурно, но регистрируется до
# wishes.router тем же защитным принципом, что wish_documents/wish_members
# выше); wish_items несёт "/{wish_id}/items/{item_id}" (на 2 сегмента длиннее
# catch-all, порядок не важен) — оба включены рядом с wishes.router ниже.
from app.routers import wish_lists as wish_lists_router
from app.routers import wish_items as wish_items_router
# wish_append_from_plan (29.10.2026): «Добавить забытое из субсидии» — несёт
# "/{wish_id}/append-from-plan" (на 1 сегмент длиннее catch-all "/{wish_id}",
# порядок не важен, тот же принцип, что wish_items выше).
from app.routers import wish_append_from_plan as wish_append_from_plan_router
from app.routers import user_addresses as user_addresses_router
from app.routers import org_config
from app.routers import purchase_transitions
# purchase_stop (сессия 2026-09-15): POST /{pid}/stop и /{pid}/resume — на
# сегмент длиннее catch-all "/{pid}" purchases.router, порядок регистрации
# относительно него не важен (тот же принцип, что purchase_transitions выше).
from app.routers import purchase_stop
from app.routers import purchase_transfer
# Разрезание feo_planned_items.py (Правило №5, сессия 2026-09-08): matching несёт
# статические пути (product-hint/map/match/confirm-wish-plan-match), reports —
# статические + "/{item_id}/consumers" (на сегмент длиннее catch-all ядра) на
# префиксе /api/feo-planned-items — оба регистрируются рядом с
# feo_planned_items.router и ДО него (catch-all "/{item_id}" — PUT/DELETE),
# как feo_plan_reads/feo_import/feo_tree_ops выше.
from app.routers import feo_planned_items_matching
from app.routers import feo_planned_items_reports
# «Где взять деньги» при превышении плана (план .planning/quick/2026-10-05-
# funding-sources/PLAN.md) — POST .../{item_id}/reduce на сегмент длиннее
# catch-all "/{item_id}" feo_planned_items.router (тот же принцип, что у
# feo_planned_items_reports выше), GET funding-sources/funding-hint — на
# собственных путях (/api/subsidies/{id}/funding-sources,
# /api/purchases/{id}/funding-hint), без catch-all-конфликтов.
from app.routers import plan_funding_sources
from app.routers import feo_planned_items
# Комментарии (мини-чат) к плановым позициям/категориям ФЭО (владелец, Волна 4,
# п.16, 2026-09-13) — собственный префикс /api/feo-comments, не пересекается ни
# с одним catch-all соседних роутеров, порядок регистрации не важен.
from app.routers import feo_comments
from app.routers import plan_excess as plan_excess_router
# Корректировка утверждённой субсидии через проверку (волна 3A, 02.10.2026) —
# собственный префикс /api/subsidy-revisions, без catch-all, порядок не важен.
from app.routers import subsidy_revisions as subsidy_revisions_router
# Подтверждение «Оплачено» согласующими субсидии (план 2026-10-04-fadm-statement,
# п.3) — собственные префиксы /api/subsidies/{id}/paid-confirmations,
# /api/purchases/{pid}/paid-confirmation, /api/paid-confirmations/{id}/*;
# ни один путь не совпадает по форме+методу с catch-all'ами subsidies.router
# (/{sid}, 1 сегмент) или purchases.router (/{pid}, 1 сегмент) — у всех минимум
# на сегмент больше, порядок регистрации не важен.
from app.routers import purchase_paid_confirmations as purchase_paid_confirmations_router
# Перф-доработка 2026-10-06: /check вынесен из purchase_paid_confirmations.py
# отдельным роутером (ПРАВИЛО №5, файл был на границе ~500 строк) — тот же
# префикс /api/subsidies/{id}/paid-confirmations/check, на сегмент глубже
# catch-all'ов, порядок регистрации не важен по той же причине, что и выше.
from app.routers import purchase_paid_confirmations_check as purchase_paid_confirmations_check_router
# Контрольные суммы «выписка ↔ закупки» по субсидии (план
# .planning/quick/2026-10-05-payment-control/PLAN.md) — префикс
# /api/subsidies/{sid}/payment-control/... (минимум на сегмент глубже catch-all
# subsidies.router("/{sid}"), порядок регистрации не важен, тот же принцип,
# что и у paid-confirmations выше).
from app.routers import subsidy_payment_control as subsidy_payment_control_router
from app.routers import telegram_webhook
# Отслеживание местоположения сотрудников (владелец, 2026-09): смены/точки +
# разовый запрос местоположения через мессенджер. Второй роутер тоже висит на
# префиксе /api/staff-location (см. staff_location_requests.py) — это отдельный
# APIRouter в отдельном файле (Правило модульности), не расширение первого.
from app.routers import staff_location as staff_location_router
from app.routers import staff_location_requests as staff_location_requests_router
from app.routers import settings as settings_router
from app.routers import chat as chat_router
from app.routers import push as push_router
from app.routers import purchase_receipts
# Разрезание purchase_receipts.py (Правило №5, сессия 2026-09-08): recompute/dedup,
# import (JSON/QR/QR-fetch) и PDF/PNG-экспорт вынесены в соседние роутеры на том же
# префиксе /api/purchases. Все пути минимум на 2 сегмента длиннее catch-all "/{pid}"
# purchases.router (например "/{pid}/receipts/import-json") — порядок регистрации
# относительно purchases.router и друг друга не важен, но регистрируются рядом с
# purchase_receipts.router (как purchase_* выше) для читаемости.
from app.routers import purchase_receipts_recompute
from app.routers import purchase_receipts_import
from app.routers import purchase_receipts_export
from app.routers import analytics as analytics_router
from app.routers import report_configs as report_configs_router
from app.routers import vehicles_dashboard, vehicles, vehicle_attachments, repair_attachments, vehicle_garage
from app.routers import vehicles_dashboard_drill, vehicles_dashboard_summary, vehicles_dashboard_fines
# Соседи dashboard.router после резки монолита 1641→core (Правило №5, 2026-09-08).
from app.routers import dashboard_charts, dashboard_analytics, dashboard_financial_plan, dashboard_financial_plan_export
from app.routers import vehicle_repairs, vehicle_odometer, fuel_logs, trips
# Соседи trips.router после резки монолита 1204→core (Правило №5, 2026-09-08).
# trips_reports регистрируется ДО trips (см. комментарий у include_router ниже).
from app.routers import trips_reports, trips_status, trips_waybill, trips_telemetry
from app.routers import external_drivers
from app.routers import vehicles_import as vehicles_import_router
from app.routers import vehicle_fields as vehicle_fields_router
from app.routers import body_type_icons as body_type_icons_router
from app.routers import vehicle_fines
from app.routers import fleet_documents as fleet_documents_router
from app.routers import checklists as checklists_router
from app.routers import incidents as incidents_router
from app.routers import vehicle_passes as vehicle_passes_router
from app.routers.documents import guide_router as documents_guide_router
# Phase 27.1: contract_items MUST be registered BEFORE purchases.router
# because purchases has catch-all /{purchase_id} that would intercept /contract-items
from app.routers import contract_items as contract_items_router
from app.routers import delivery_items as delivery_items_router
# bank_statements MUST be registered BEFORE payments.router:
# /imports and /registry/{id}/... must resolve before payments' catch-all /{pid}
# Разрезание bank_statements.py (Правило №5, сессия 2026-09-08): bank_statements
# (ядро, POST /imports + org-скоуп хелперы) остаётся первым по прежней причине;
# bank_statements_imports/_registry регистрируются рядом — их пути не имеют
# формы-конфликта ни друг с другом, ни с payments.router catch-all "/{pid}"
# (минимум 2 сегмента везде, кроме /registry/{bp_id} vs /registry/raw-columns —
# тот порядок сохранён ВНУТРИ bank_statements_registry.py).
from app.routers import bank_statements
from app.routers import bank_statements_imports
from app.routers import bank_statements_registry
from app.routers import price_freshness as price_freshness_router
# Специфичные суб-роутеры /api/tasks/* регистрируются ДО tasks.router,
# иначе catch-all `/{task_id}` ловит `/badges`, `/pending-consent`, `/report/*`
from app.routers import entity_changes as entity_changes_router
from app.routers import entity_changes_restore as entity_changes_restore_router
from app.routers import cell_marks as cell_marks_router
from app.routers import task_badges, task_delegation, task_reports, task_comments
from app.routers import exports as exports_router
from app.routers import okpd2 as okpd2_router
from app.routers import accounting_codes as accounting_codes_router
from app.routers import expense_codes as expense_codes_router
from app.routers import diag as diag_router
from app.routers import games as games_router
from app.routers import dictionaries as dictionaries_router
# 152-ФЗ: согласие на обработку ПДн + обращения субъектов ПДн (2026-09-16).
# Собственный префикс /api/legal, конфликтов по форме пути с catch-all
# других роутеров нет — порядок регистрации не важен.
from app.routers import legal as legal_router
# Закрытый раздел «Документы» админки — внутренние документы 152-ФЗ (решение
# владельца 08.10.2026). Отдельный роутер, не legal_router: там публичные
# согласия/обращения без проверки роли, здесь — только администратору.
from app.routers import admin_legal_docs as admin_legal_docs_router
# Категории закупки товара — отдельный справочник, many-to-many (владелец, 2026-09-16)
from app.routers import purchase_categories as purchase_categories_router
# Разрезание contractors.py (Правило №5, сессия 2026-09-08): contractors_directory,
# contractors_lookup, contractors_enrich, contractors_import несут доп. эндпоинты
# на префиксе /api/contractors. contractors_directory ОБЯЗАН регистрироваться ДО
# contractors.router — его GET /product-categories, /with-stats, /duplicates-by-inn
# односегментные и совпадают по форме с GET /{cid} core-роутера (int-конвертация
# {cid} происходит уже ПОСЛЕ того, как Starlette матчит маршрут по форме пути, а не
# по типу параметра — регистрация раньше literal-путей обязательна, иначе 422).
# contractors_lookup/contractors_enrich/contractors_import конфликтов по форме не
# несут (минимум 2 сегмента либо другой метод), регистрируются рядом для единообразия.
from app.routers import contractors_directory
from app.routers import contractors_lookup
from app.routers import contractors_enrich
from app.routers import contractors_import
# Разрезание contracts.py (Правило №5, сессия 2026-09-08): contracts_approval
# несёт POST "/{contract_id}/approval-purchase", contracts_admin — POST
# "/{cid}/merge/{target_id}", "/migrate-from-purchases",
# "/bulk-enrich-from-purchases", "/backfill-from-receipts", contracts_import —
# POST "/import/preview"/"/import/mapped", contracts_stages — POST
# "/{contract_id}/generate-monthly-stages". Ни один путь не пересекается по
# форме+методу с PUT/DELETE "/{cid}" ядра (contracts.router) — порядок
# регистрации относительно него и друг друга не важен.
from app.routers import contracts_approval
from app.routers import contracts_admin
from app.routers import contracts_import
from app.routers import contracts_stages
# Разрезание users.py (Правило №5, сессия 2026-09-08): users_access, users_me
# несут статические литеральные пути на префиксе /api/users (/assignable-ids,
# /in-my-orgs, /i-can-act-for, /me...) — ОБЯЗАНЫ регистрироваться ДО
# users.router, иначе Starlette матчит их на catch-all GET /{user_id} (int)
# раньше и FastAPI падает 422. users_docs, users_platform_credentials,
# users_dictionaries, users_import конфликтов по форме не несут (минимум на
# сегмент длиннее /{user_id} или другой метод), регистрируются рядом для
# единообразия со всеми users_* siblings.
from app.routers import users_access
from app.routers import users_me
from app.routers import users_docs
from app.routers import users_platform_credentials
from app.routers import users_dictionaries
from app.routers import users_import
from app.routers import budget_forecasts as budget_forecasts_router


def register_routes(app: FastAPI) -> None:
    app.include_router(auth.router)
    # Статические/специфичные пути /api/users/* — ДО users.router (см.
    # комментарий у импортов выше); users_access/users_me обязательны здесь,
    # остальные — для единообразия со всеми users_* siblings.
    app.include_router(users_access.router)
    app.include_router(users_me.router)
    app.include_router(users.router)
    app.include_router(users_docs.router)
    app.include_router(users_platform_credentials.router)
    app.include_router(users_dictionaries.router)
    app.include_router(users_import.router)
    app.include_router(staff_directory.router)
    # Статические/специфичные пути /api/contractors/* — ДО contractors.router
    # (см. комментарий у импортов выше); contractors_directory обязателен здесь,
    # остальные — для единообразия со всеми contractors_* siblings.
    app.include_router(contractors_directory.router)
    app.include_router(contractors_lookup.router)
    app.include_router(contractors_enrich.router)
    app.include_router(contractors_import.router)
    app.include_router(contractors.router)
    app.include_router(contracts.router)
    # Разрезание contracts.py (Правило №5, сессия 2026-09-08) — см. комментарий
    # у импортов выше: ни один путь соседей не пересекается по форме+методу с
    # PUT/DELETE "/{cid}" ядра, порядок регистрации не важен.
    app.include_router(contracts_approval.router)
    app.include_router(contracts_admin.router)
    app.include_router(contracts_import.router)
    app.include_router(contracts_stages.router)
    # Phase 27.1: contract_items MUST be registered BEFORE purchases.router
    # because purchases has catch-all /{purchase_id} that would intercept /contract-items
    app.include_router(contract_items_router.router)
    app.include_router(delivery_items_router.router)
    # Статические литеральные пути /api/purchases/* — ДО purchases.router
    # (catch-all "/{pid}"), см. комментарий у импортов выше.
    app.include_router(purchase_duplicates.router)
    app.include_router(purchase_lists.router)
    app.include_router(purchase_payment_matching.router)
    app.include_router(purchase_ops.router)
    app.include_router(purchases.router)
    app.include_router(purchase_items_edit.router)
    app.include_router(purchase_append_from_plan.router)
    app.include_router(purchase_split_columns.router)
    app.include_router(purchase_comments.router)
    app.include_router(purchase_receipts_recompute.router)
    app.include_router(purchase_receipts.router)
    app.include_router(purchase_receipts_import.router)
    app.include_router(purchase_receipts_export.router)
    # bank_statements MUST be registered BEFORE payments.router:
    # /imports and /registry/{id}/... must resolve before payments' catch-all /{pid}
    app.include_router(bank_statements.router)
    app.include_router(bank_statements_imports.router)
    app.include_router(bank_statements_registry.router)
    app.include_router(payments.router)
    # Разрезание feo_categories.py (Правило №5, 2026-09-07) — см. комментарий у
    # импортов выше про порядок: статичные ДО feo_categories.router (catch-all
    # GET/PUT/DELETE "/{cat_id}").
    app.include_router(feo_plan_reads.router)
    app.include_router(feo_plan_reads_tree.router)
    app.include_router(feo_plan_reads_budget.router)
    app.include_router(feo_row_contracted_reads.router)
    app.include_router(feo_import.router)
    app.include_router(feo_import_template.router)
    app.include_router(feo_import_preview.router)
    app.include_router(feo_import_export.router)
    app.include_router(feo_roundtrip_import.router)
    app.include_router(feo_tree_ops.router)
    app.include_router(feo_tree_ops.router_subsidy_feo)
    app.include_router(feo_payroll_close.router)
    app.include_router(feo_categories.router)
    app.include_router(feo_planned_items_matching.router)
    app.include_router(feo_planned_items_reports.router)
    app.include_router(plan_funding_sources.router)
    app.include_router(feo_planned_items.router)
    app.include_router(feo_comments.router)
    app.include_router(plan_excess_router.router)
    app.include_router(subsidy_revisions_router.router)
    app.include_router(purchase_paid_confirmations_router.router)
    app.include_router(purchase_paid_confirmations_check_router.router)
    app.include_router(subsidy_payment_control_router.router)
    app.include_router(settings_router.router)
    app.include_router(dashboard.router)
    # Соседи dashboard.router после резки монолита 1641→core (Правило №5, 2026-09-08):
    # тот же префикс /api/dashboard, все пути статические (нет /{id}) — порядок не критичен.
    app.include_router(dashboard_charts.router)             # /api/dashboard (charts)
    app.include_router(dashboard_analytics.router)           # /api/dashboard (analytics)
    app.include_router(dashboard_financial_plan.router)       # /api/dashboard (financial-plan, financial-plan/details)
    app.include_router(dashboard_financial_plan_export.router)  # /api/dashboard (financial-plan/export.xlsx, .../details/export.xlsx)
    # Разрезание subsidies.py (Правило №5, 2026-09-07) — см. комментарий у импортов
    # выше про порядок: statics/compare ДО subsidies.router (catch-all "/{subsidy_id}").
    app.include_router(subsidy_templates.router)
    app.include_router(subsidy_template_editor.router)
    app.include_router(subsidy_plan_graph_compare.router)
    app.include_router(subsidy_plan_graph_versions.router)
    app.include_router(subsidy_plan_graph_export.router)
    app.include_router(subsidy_finance.router)
    app.include_router(subsidies.router)
    app.include_router(feo_card_drill.router)
    app.include_router(subsidy_not_started.router)
    app.include_router(subsidy_members_router.router)
    # Разрезание products.py (Правило №5, 2026-09-08) — см. комментарий у
    # импортов выше про порядок: products_summary ДО products.router (catch-all
    # "/{product_id}"); products_match/products_photos/products_import/
    # products_price — рядом, конфликтов по форме нет.
    app.include_router(products_summary.router)
    app.include_router(products_match.router)
    app.include_router(products_merge.router)
    app.include_router(products_photos.router)
    app.include_router(products_import.router)
    app.include_router(products_price.router)
    app.include_router(products_page.router)
    app.include_router(products_options.router)
    app.include_router(products_avg_price.router)
    app.include_router(product_description.router)
    app.include_router(products_tz44.router)
    app.include_router(products_characteristics.router)
    app.include_router(store_search.router)
    app.include_router(product_market_price.router)
    app.include_router(products.router)
    app.include_router(price_freshness_router.router)
    app.include_router(purchase_files.router)
    app.include_router(documents.router)
    app.include_router(documents_guide_router)
    app.include_router(publication_results.router)
    app.include_router(publications.router)
    app.include_router(subsidy_approvers.router)
    app.include_router(responsible_persons.router)
    app.include_router(commercial_requests.router)
    app.include_router(suppliers.router)
    # purchase_members.router несёт GET/POST /{pid}/members + DELETE
    # /{pid}/members/{user_id} (перенесены из purchases.py, сессия 2026-09-06).
    # purchase_events.router НИЖЕ определяет ТЕ ЖЕ ТРИ пути (пред-существующий
    # дубль, list_members/add_member/remove_member) — раньше выигрывали
    # purchases.py-версии, т.к. purchases.router стоял РАНЬШЕ purchase_events.router
    # в этом файле; сохраняем то же старшинство явным порядком здесь, иначе после
    # переноса в отдельный файл purchase_events.router оказался бы первым и начал
    # реально отвечать на эти пути вместо purchases.py-версии (поведенческий
    # регресс, найден при сверке OpenAPI-снапшота до/после разрезания).
    app.include_router(purchase_members.router)
    app.include_router(purchase_events.router)
    app.include_router(user_hierarchy.router)
    app.include_router(system_incidents.router)
    app.include_router(organizations.router)
    app.include_router(organization_director.router)
    app.include_router(reports.router)
    app.include_router(events.router)
    app.include_router(purchase_approvals.router)
    app.include_router(purchase_export.router)
    app.include_router(purchase_import_template.router)
    app.include_router(purchase_import.router)
    app.include_router(purchase_items_import.router)
    app.include_router(purchase_items_import_mapped.router)
    app.include_router(purchase_items_import_smart.router)
    app.include_router(purchase_items_import_feo.router)
    app.include_router(purchase_transitions.router)
    app.include_router(purchase_stop.router)
    app.include_router(purchase_transfer.router)
    # Специфичные суб-роутеры /api/tasks/* регистрируются ДО tasks.router,
    # иначе catch-all `/{task_id}` ловит `/badges`, `/pending-consent`, `/report/*`
    app.include_router(entity_changes_restore_router.router)
    app.include_router(entity_changes_router.router)  # /api/entity-changes (Phase 31 diff-tracking)
    app.include_router(cell_marks_router.router)  # /api/cell-marks
    app.include_router(task_badges.router)
    app.include_router(task_delegation.router)
    app.include_router(task_reports.router)
    app.include_router(task_comments.router)
    app.include_router(tasks.router)
    app.include_router(departments.router)
    app.include_router(departments_members.router)
    app.include_router(departments_delegates.router)
    app.include_router(departments_import.router)
    app.include_router(delivery_addresses.router)
    app.include_router(org_config.router)
    app.include_router(hierarchy.router)
    app.include_router(billing.router)
    app.include_router(telegram_webhook.router)
    app.include_router(staff_location_router.router)           # /api/staff-location (смены, точки, трек)
    app.include_router(staff_location_requests_router.router)  # /api/staff-location/requests, /roster
    app.include_router(chat_router.router)    # REST: /api/chat/...
    app.include_router(chat_router.ws_router)  # WS: /api/ws/chat
    # Specific sub-router /api/wishes/*/documents/* registered BEFORE wishes.router
    # so the specific path resolves before the catch-all /{wish_id} in wishes.router
    # (same ordering principle as task_badges/task_delegation before tasks.router, commit 3d37cf9)
    app.include_router(wish_documents.router)
    # wish_members.pending_router (/api/wishes/members/pending-consent) MUST be before wishes.router
    # to avoid /{wish_id:int} swallowing the static "members" segment.
    app.include_router(wish_members_router.pending_router)
    app.include_router(wish_members_router.router)
    # wish_approvals (/api/wishes/{wid}/approvers/*) MUST be before wishes.router
    # so static "approvers" segment resolves before the catch-all /{wish_id:int}.
    app.include_router(wish_approvals_router.router)
    # wish_transitions/wish_convert/wish_export — разрезаны из wishes.py, см.
    # комментарий у импортов выше; порядок относительно wishes.router не важен
    # (их пути минимум на 1 сегмент длиннее catch-all "/{wish_id}"), регистрируем
    # рядом для читаемости.
    app.include_router(wish_transitions_router.router)
    app.include_router(wish_convert_router.router)
    app.include_router(wish_export_router.router)
    # wish_lists (GET "/", GET "/counts") и wish_items (PATCH "/{wish_id}/items/{item_id}")
    # — разрезаны из wishes.py, см. комментарий у импортов выше.
    app.include_router(wish_lists_router.router)
    app.include_router(wish_items_router.router)
    app.include_router(wish_append_from_plan_router.router)
    app.include_router(wishes.router)
    app.include_router(push_router.router)
    app.include_router(permissions_router.router)
    app.include_router(user_addresses_router.router)
    app.include_router(analytics_router.router)
    app.include_router(report_configs_router.router)

    # Phase 29: vehicle fleet routers
    # vehicles_dashboard (/api/vehicles-dashboard) и external_drivers.drivers_router (/api/drivers)
    # регистрируются ПЕРЕД vehicles.router (/api/vehicles/{vehicle_id:int}) — Gotcha 2026-04-20 FastAPI routing
    app.include_router(vehicles_dashboard.router)          # /api/vehicles-dashboard
    # Соседи vehicles_dashboard.router после резки монолита (Правило №5, 2026-09-08):
    # тот же префикс /api/vehicles-dashboard, все пути статические (нет /{id}) —
    # порядок регистрации друг относительно друга не важен для роутинга.
    app.include_router(vehicles_dashboard_drill.router)     # /api/vehicles-dashboard (drill, expiring-docs-drill)
    app.include_router(vehicles_dashboard_summary.router)   # /api/vehicles-dashboard (all-vehicles-summary, by-region, driver-reports, filter-counts)
    app.include_router(vehicles_dashboard_fines.router)     # /api/vehicles-dashboard (fine-leaders, fines-summary, fines-by-filial)
    app.include_router(external_drivers.drivers_router)    # /api/drivers/available
    app.include_router(external_drivers.router)            # /api/external-drivers
    app.include_router(vehicles_import_router.router)      # /api/vehicles-import (BEFORE vehicles catch-all)
    app.include_router(vehicles_import_router.vehicles_template_router)  # /api/vehicles/import-template (BEFORE vehicles catch-all)
    app.include_router(vehicle_fields_router.router)       # /api/vehicle-fields (Автоблок §4)
    app.include_router(body_type_icons_router.router)      # /api/body-type-icons (редактор значков кузова, 2026-09)
    app.include_router(vehicle_garage.router)              # /api/vehicles/{id}/garage (3D-гараж)
    app.include_router(vehicles.router)                    # /api/vehicles (catch-all /{vehicle_id:int})
    app.include_router(vehicle_attachments.router)         # /api/vehicle-attachments
    app.include_router(repair_attachments.router)          # /api/repair-attachments
    app.include_router(vehicle_repairs.router)             # /api/vehicle-repairs
    app.include_router(vehicle_odometer.router)            # /api/vehicle-odometer
    app.include_router(fuel_logs.router)                   # /api/fuel-logs
    # trips_reports ДО trips: /stats и /last-fuel — литералы против catch-all
    # GET /{trip_id} ядра (иначе 422 при попытке привести их к int).
    app.include_router(trips_reports.router)               # /api/trips/stats, /last-fuel
    app.include_router(trips.router)                       # /api/trips
    app.include_router(trips_status.router)                # /api/trips/{trip_id}/tech-inspect...close
    app.include_router(trips_waybill.router)                # /api/trips/{trip_id}/render, waybill.docx|xlsx
    app.include_router(trips_telemetry.router)              # /api/trips/{trip_id}/route-stops, odometer, fuel-refills
    app.include_router(vehicle_fines.router)               # /api/vehicle-fines
    app.include_router(vehicle_passes_router.router)       # /api/vehicle-passes (2026-09)
    app.include_router(fleet_documents_router.router)      # /api/fleet-documents
    app.include_router(checklists_router.router)           # /api/checklists
    app.include_router(incidents_router.router)            # /api/incidents
    app.include_router(exports_router.router)              # /api/exports
    app.include_router(okpd2_router.router)                # /api/okpd2
    app.include_router(accounting_codes_router.catalog_router)   # /api/accounting-codes/catalog
    app.include_router(accounting_codes_router.purchase_router)  # /api/purchases/{id}/...accounting-codes, advance-report-ao1.xlsx
    app.include_router(expense_codes_router.router)         # /api/expense-codes

    app.include_router(diag_router.router)                 # /api/diag/*
    app.include_router(games_router.router)                # /api/games (лидерборды мини-игр, 30.10.2026)
    app.include_router(dictionaries_router.router)         # /api/dictionaries/purchase (Правило №6)
    app.include_router(legal_router.router)                # /api/legal (152-ФЗ, 2026-09-16)
    app.include_router(admin_legal_docs_router.router)      # /api/admin/legal-docs (152-ФЗ, закрытый раздел, 2026-10-08)
    app.include_router(purchase_categories_router.router)  # /api/purchase-categories (2026-09-16)
    app.include_router(budget_forecasts_router.router)     # /api/forecasts (Прогноз расходов)
