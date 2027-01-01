from app.models.organization import Organization
from app.models.user import User
from app.models.contractor import Contractor
from app.models.contract import Contract
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.purchase_file import PurchaseFile
from app.models.payment import Payment
from app.models.feo_category import FeoCategory
from app.models.subsidy import Subsidy
from app.models.product import Product
from app.models.product_photo import ProductPhoto  # noqa: F401 — фото товара, отдельная таблица (26.10.2026)
from app.models.product_barcode import ProductBarcode  # noqa: F401 — штрихкоды товара (27.10.2026)
from app.models.platform_publication import PlatformPublication
from app.models.subsidy_approver import SubsidyApprover
from app.models.responsible_person import ResponsiblePerson
from app.models.commercial_request import CommercialRequest, CommercialRequestRecipient
from app.models.supplier import Supplier, SupplierProduct
from app.models.system_incident import SystemIncident
from app.models.purchase_event import PurchaseMember, PurchaseEvent
from app.models.user_hierarchy import UserHierarchy
from app.models.user_org_access import UserOrgAccess
from app.models.user_subsidy_access import UserSubsidyAccess, UserSubsidyPermissionOverride  # noqa: F401
from app.models.subsidy_contractor_override import SubsidyContractorOverride
from app.models.event import Event
from app.models.purchase_approval import PurchaseApproval
from app.models.approval_signature_key import ApprovalSignatureKey
from app.models.task import Task
from app.models.task_comment import TaskComment
from app.models.department import Department, TaskEditDelegate
from app.models.org_section_config import OrgSectionConfig
from app.models.delivery_address import DeliveryAddress
from app.models.feo_planned_item import FeoPlannedItem
from app.models.system_setting import SystemSetting
from app.models.manager_organization import ManagerOrganization
from app.models.user_organization import UserOrganization
from app.models.task_change import TaskChange, TaskFieldSeen
from app.models.budget_history import BudgetHistory
from app.models.chat_room import ChatRoom, ChatParticipant  # noqa: F401
from app.models.chat_message import ChatMessage, MessageRead  # noqa: F401
from app.models.wish import Wish  # noqa: F401
from app.models.wish_item import WishItem  # noqa: F401
from app.models.wish_member import WishMember  # noqa: F401
from app.models.wish_approval import WishApproval  # noqa: F401
from app.models.push_subscription import PushSubscription  # noqa: F401
from app.models.permission import PermissionTab, PermissionAction, RolePermission, UserOrgPermissionOverride  # noqa: F401
from app.models.purchase_receipt import PurchaseReceipt  # noqa: F401
from app.models.user_address import UserAddress  # noqa: F401
from app.models.report_config import ReportConfig  # noqa: F401
from app.models.contract_item import ContractItem  # noqa: F401 — Phase 27.1: register ContractItem in Base.metadata
from app.models.plan_graph_version import PlanGraphVersion  # noqa: F401 — Phase 12-03: plan-graph versioning
# Phase 29: Vehicle Fleet models
from app.models.vehicle import Vehicle  # noqa: F401
from app.models.vehicle_attachment import VehicleAttachment  # noqa: F401
from app.models.vehicle_repair import VehicleRepair  # noqa: F401
from app.models.repair_attachment import RepairAttachment  # noqa: F401
from app.models.vehicle_field_history import VehicleFieldHistory  # noqa: F401
from app.models.vehicle_odometer import VehicleOdometer  # noqa: F401
from app.models.fuel_log import FuelLog  # noqa: F401
from app.models.external_driver import ExternalDriver  # noqa: F401
from app.models.trip import Trip  # noqa: F401
from app.models.vehicle_transfer_history import VehicleTransferHistory  # noqa: F401 — Phase 29.3
from app.models.vehicle_fine import VehicleFine  # noqa: F401 — Phase 29.3 fines
from app.models.fleet_document import FleetDocument  # noqa: F401 — Phase 30 vehicle documents
from app.models.vehicle_pass import VehiclePass  # noqa: F401 — 2026-09 произвольный набор пропусков
from app.models.vehicle_body_defect import VehicleBodyDefect  # noqa: F401 — 3D-гараж дефекты кузова
from app.models.vehicle_library import (  # noqa: F401 — общая библиотека авто (мануалы, 3D-сканы, 3D-ремонты)
    VehicleLibraryModel,
    VehicleManual,
    VehicleManualPage,
    Vehicle3DScan,
    VehicleRepairGuide,
)
from app.models.waybill_children import RouteStop, OdometerReading, FuelRefill  # noqa: F401 — Phase 30
from app.models.checklist import Checklist, ChecklistItem  # noqa: F401 — Phase 30
from app.models.incident import Incident  # noqa: F401 — Phase 30
from app.models.user_platform_credential import UserPlatformCredential  # noqa: F401 — Phase 31 Fabrikant per-user creds
from app.models.okpd2_code import Okpd2Code  # noqa: F401 — ОКПД2 classifier
from app.models.expense_code import ExpenseCode  # noqa: F401 — Этап 2 справочник КРЦС
# Price freshness (владелец, 2026-08-29): актуализация цены товара
from app.models.product_price_history import ProductPriceHistory  # noqa: F401
from app.models.price_freshness_rule import PriceFreshnessRule  # noqa: F401
from app.models.fx_rate import FxRate  # noqa: F401
from app.models.commercial_request import CommercialRequestOffer  # noqa: F401
# Черновые субсидии (план C1/C2, владелец 2026-09-01)
from app.models.subsidy_member import SubsidyMember  # noqa: F401
# Редактор значков кузова ТС (владелец, 2026-09): переопределения по организации
from app.models.body_type_icon_override import BodyTypeIconOverride  # noqa: F401
# Отслеживание местоположения сотрудников (владелец, 2026-09): смены + точки GPS
from app.models.staff_shift import StaffShift  # noqa: F401
from app.models.staff_location import StaffLocationPoint  # noqa: F401
# Разовый запрос местоположения через мессенджер (владелец, 2026-09)
from app.models.staff_location_request import StaffLocationRequest  # noqa: F401
# Комментарии (мини-чат) к плановым позициям/категориям ФЭО (владелец, Волна 4, п.16, 2026-09-13)
from app.models.feo_comment import FeoComment, FeoCommentsVisibility  # noqa: F401
# 152-ФЗ: согласие на обработку ПДн + обращения субъектов ПДн (2026-09-16)
from app.models.user_consent import UserConsent, PersonalDataRequest  # noqa: F401
# Категории закупки товара — отдельный справочник, many-to-many (владелец, 2026-09-16)
from app.models.purchase_category import PurchaseCategory, product_purchase_categories  # noqa: F401
# Корректировка утверждённой субсидии через проверку, волна 1 (2026-10-02)
from app.models.subsidy_revision import SubsidyRevision, SubsidyRevisionOp  # noqa: F401
# Подтверждение «Оплачено» согласующими субсидии (план 2026-10-04-fadm-statement)
from app.models.purchase_paid_confirmation import PurchasePaidConfirmation  # noqa: F401
from app.models.purchase_paid_confirmation_rejection import PurchasePaidConfirmationRejection  # noqa: F401
from app.models.subsidy_payment_control_code import SubsidyPaymentControlCode  # noqa: F401
# Защита общего каталога товаров, Этап В (план item-tz-description.md, 14.10.2026)
from app.models.product_description_history import ProductDescriptionHistory  # noqa: F401
from app.models.product_description_proposal import ProductDescriptionProposal  # noqa: F401
# Лидерборды мини-игр окна ожидания (владелец, 30.10.2026)
from app.models.game_score import GameScore, GameProfile  # noqa: F401
# Пометки ячеек/строк и привязанные комментарии (cell_marks)
from app.models.cell_mark import CellMark  # noqa: F401
# Прогноз расходов (budget_forecasts, budget_forecast_items, feo_forecast_mappings)
from app.models.budget_forecast import BudgetForecast, BudgetForecastItem, FeoForecastMapping  # noqa: F401

