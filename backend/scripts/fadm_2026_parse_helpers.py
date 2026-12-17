"""Хелперы парсинга листа GoodsService (нормализация, колонки, даты, env)."""
from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent

LIMIT_MARKER = "установка предельной суммы договора"
_DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
_WS_RE = re.compile(r"\s+")
_PUNCT_WS_RE = re.compile(r"\s+([,.;:)])")
_PLACEHOLDER_TEXT = {
    "", "нет данных", "не обнаружено", "не найден", "#value!", "#ref!", "#n/a", "none",
}


def bootstrap_env() -> None:
    """Подгружает .env и задаёт fallback SECRET_KEY/DATABASE_URL для автономного запуска."""
    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    os.environ.setdefault("SECRET_KEY", "import-fadm-2026-final-script-key")
    if "DATABASE_URL" not in os.environ and os.environ.get("POSTGRES_PASSWORD"):
        user = os.environ.get("POSTGRES_USER", "vsks")
        pw = os.environ["POSTGRES_PASSWORD"]
        db = os.environ.get("POSTGRES_DB", "vsks_crm")
        host = os.environ.get("POSTGRES_HOST", "127.0.0.1")
        port = os.environ.get("POSTGRES_PORT", "5432")
        os.environ["DATABASE_URL"] = f"postgresql+asyncpg://{user}:{pw}@{host}:{port}/{db}"


def clean_text(val: Any) -> str:
    if val is None:
        return ""
    s = _WS_RE.sub(" ", str(val).replace("\xa0", " ").strip())
    return _PUNCT_WS_RE.sub(r"\1", s)


def cat_key(name: str) -> str:
    return clean_text(name).lower().replace("ё", "е")


def to_float(val: Any) -> float:
    if isinstance(val, bool) or val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace("\xa0", "").replace(" ", "").replace(",", ".")
    if not s or s.lower() in _PLACEHOLDER_TEXT or s.startswith("#"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    return clean_text(val).lower() in ("да", "true", "1", "yes", "истина")


def parse_date(val: Any) -> Optional[dt.date]:
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    if isinstance(val, (int, float)) and 40000 < val < 60000:
        return (dt.datetime(1899, 12, 30) + dt.timedelta(days=int(val))).date()
    s = clean_text(val)
    if not s or s.lower() in _PLACEHOLDER_TEXT:
        return None
    m = _DATE_RE.search(s)
    if m:
        try:
            return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def clean_inn(val: Any) -> Optional[str]:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        s = str(int(val))
    else:
        s = re.sub(r"\D", "", str(val or ""))
    return s if len(s) in (10, 12) else None


def detect_columns(header_row: Tuple[Any, ...]) -> Dict[str, int]:
    """Определяет 0-based индексы колонок по заголовкам строки 3 с fallback на эталонную схему."""
    defaults: Dict[str, int] = {
        "row_num": 0, "event": 1, "contract_kind": 2, "purchase_no": 3, "order_no": 4,
        "subject": 5, "item_name": 6, "contractor": 7, "qty": 8, "unit": 9,
        "plan_price": 10, "plan_sum": 11, "confirmed": 12, "final_price": 13, "final_sum": 14,
        "delivery_pay_sum": 15, "inn": 17, "contract_no": 18, "contract_date": 19,
        "payment_doc_no": 20, "payment_purpose": 21, "payment_date": 22, "goods_services": 29,
        "feo_l1": 30, "feo_l2": 31, "feo_l3": 32, "quarter": 37,
        "done": 44, "signed": 45, "ordered": 46, "delivered": 47, "paid": 48,
        "ordered_amt": 50, "paid_amt": 55, "paid_exec_date": 58, "payment_doc_full": 59,
        "planned_pay_month": 60, "pay_month_num": 61, "treasury_code": 68,
        "act_docs": 70, "expense_code": 71,
    }
    patterns = {
        "event": ("мероприятие",),
        "purchase_no": ("номер закупки",),
        "order_no": ("номер заказа",),
        "subject": ("предмет договора",),
        "item_name": ("наименование товара",),
        "contractor": ("контрагент",),
        "qty": ("плановое количество",),
        "unit": ("ед. изм",),
        "plan_price": ("плановая цена",),
        "plan_sum": ("плановая стоимость",),
        "final_price": ("итоговая цена за единицу",),
        "final_sum": ("итоговая цена за объ",),
        "delivery_pay_sum": ("сумма к оплате по конкретной",),
        "inn": ("инн",),
        "contract_no": ("номер договора",),
        "contract_date": ("дата договора",),
        "payment_doc_no": ("номер документа платежного",),
        "payment_purpose": ("назначение платежа",),
        "payment_date": ("дата платежа",),
        "goods_services": ("товары или услуги",),
        "feo_l1": ("направление расходов по категориям",),
        "feo_l2": ("тип расходов в соответсвии с фэо", "тип расходов в соответствии с фэо"),
        "feo_l3": ("направление расходов из приложений",),
        "quarter": ("квартал принятия обязательств",),
        "ordered_amt": ("заказано в деньгах",),
        "paid_amt": ("оплачено в деньгах",),
        "planned_pay_month": ("планируемый месяц платежа",),
        "pay_month_num": ("месяц платежа",),
    }
    headers_norm = [clean_text(c).lower() for c in header_row]
    cols = dict(defaults)
    for key, kws in patterns.items():
        exact_idx = next((i for i, h in enumerate(headers_norm) if h in kws), None)
        if exact_idx is not None:
            cols[key] = exact_idx
            continue
        for idx, h in enumerate(headers_norm):
            if not h:
                continue
            if key == "pay_month_num" and "планируем" in h:
                continue
            if any(kw in h for kw in kws):
                cols[key] = idx
                break
    return cols


def resolve_months(
    raw_c_date: Any,
    raw_quarter: Any,
    raw_act_docs: Any,
    raw_p_date: Any,
    raw_p_exec_date: Any,
    raw_planned_month: Any,
    raw_pay_month_num: Any,
    target_year: int,
) -> Tuple[Optional[int], Optional[dt.date], Optional[int], Optional[dt.date]]:
    """Определяет (contracting_month, contract_date, payment_month, payment_date)."""
    p_dt = parse_date(raw_p_date) or parse_date(raw_p_exec_date)
    p_month = p_dt.month if p_dt else None
    if p_month is None:
        m_num = int(to_float(raw_pay_month_num))
        if 1 <= m_num <= 12:
            p_month = m_num
    planned_dt = parse_date(raw_planned_month)
    if p_month is None and planned_dt and planned_dt.year == target_year:
        p_month = planned_dt.month

    c_dt = parse_date(raw_c_date)
    c_month: Optional[int] = c_dt.month if (c_dt and c_dt.year == target_year) else None
    if c_month is None:
        q_val = int(to_float(raw_quarter))
        if 1 <= q_val <= 4:
            c_month = (q_val - 1) * 3 + 1
    if c_month is None:
        act_dt = parse_date(raw_act_docs)
        if act_dt and act_dt.year == target_year:
            c_month = act_dt.month
    if c_month is None and p_month is not None:
        c_month = p_month
    if c_month is None and planned_dt and planned_dt.year == target_year:
        c_month = planned_dt.month

    return c_month, c_dt, p_month, p_dt


def map_contract_type(raw_kind: str) -> str:
    low = raw_kind.lower()
    if "накопительн" in low:
        return "framework_cumulative"
    if "с суммой" in low:
        return "framework_with_amount"
    return "single"


def map_item_type(raw_gs: str) -> str:
    low = raw_gs.lower()
    if "товар" in low:
        return "товар"
    if "услуг" in low:
        return "услуга"
    return "товар"
