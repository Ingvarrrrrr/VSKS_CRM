"""Справочники бухгалтерских кодов: КОСГУ (Приказ Минфина №209н) и План счетов РФ (Приказ Минфина №94н).

Единый источник истины (Правило №6) для:
- GET /api/accounting-codes/catalog
- валидации и нормализации кодов при ручном редактировании и автоподборе LLM
- выгрузки АО-1
"""
from __future__ import annotations

from typing import Optional

KOSGU_GROUP_SERVICES = "200 — Расходы на услуги и работы"
KOSGU_GROUP_GOODS = "300 — Поступление товаров, материалов и ОС"

KOSGU_CATALOG: list[dict[str, str]] = [
    {"code": "211", "name": "Заработная плата", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "212", "name": "Прочие несоциальные выплаты персоналу в денежной форме", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "213", "name": "Начисления на выплаты по оплате труда", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "214", "name": "Прочие несоциальные выплаты персоналу в натуральной форме", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "221", "name": "Услуги связи", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "222", "name": "Транспортные услуги", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "223", "name": "Коммунальные услуги", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "224", "name": "Арендная плата за пользование имуществом (за исключением земельных участков и других обособленных природных объектов)", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "225", "name": "Работы, услуги по содержанию имущества", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "226", "name": "Прочие работы, услуги", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "227", "name": "Страхование", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "228", "name": "Услуги, работы для целей капитальных вложений", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "229", "name": "Арендная плата за пользование земельными участками и другими обособленных природных объектов", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "262", "name": "Пособия по социальной помощи населению в денежной форме", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "263", "name": "Пособия по социальной помощи населению в натуральной форме", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "264", "name": "Пенсии, пособия, выплачиваемые работодателями, нанимателями бывшим работникам в денежной форме", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "265", "name": "Пособия по социальной помощи, выплачиваемые работодателями, нанимателями бывшим работникам в натуральной форме", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "266", "name": "Социальные пособия и компенсации персоналу в денежной форме", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "267", "name": "Социальные компенсации персоналу в натуральной форме", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "291", "name": "Налоги, пошлины и сборы", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "292", "name": "Штрафы за нарушение законодательства о налогах и сборах, законодательства о страховых взносах", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "293", "name": "Штрафы за нарушение законодательства о закупках и нарушение условий контрактов (договоров)", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "294", "name": "Штрафные санкции по долговым обязательствам", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "295", "name": "Другие экономические санкции", "item_type": "service", "group": KOSGU_GROUP_SERVICES},
    {"code": "296", "name": "Иные выплаты текущего характера физическим лицам", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "297", "name": "Иные выплаты текущего характера организациям", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "298", "name": "Иные выплаты капитального характера физическим лицам", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "299", "name": "Иные выплаты капитального характера организациям", "item_type": "any", "group": KOSGU_GROUP_SERVICES},
    {"code": "310", "name": "Увеличение стоимости основных средств", "item_type": "goods", "group": KOSGU_GROUP_GOODS},
    {"code": "320", "name": "Увеличение стоимости нематериальных активов", "item_type": "any", "group": KOSGU_GROUP_GOODS},
    {"code": "330", "name": "Увеличение стоимости непроизведенных активов", "item_type": "any", "group": KOSGU_GROUP_GOODS},
    {"code": "341", "name": "Увеличение стоимости лекарственных препаратов и материалов, применяемых в медицинских целях", "item_type": "goods", "group": KOSGU_GROUP_GOODS},
    {"code": "342", "name": "Увеличение стоимости продуктов питания", "item_type": "goods", "group": KOSGU_GROUP_GOODS},
    {"code": "343", "name": "Увеличение стоимости горюче-смазочных материалов", "item_type": "goods", "group": KOSGU_GROUP_GOODS},
    {"code": "344", "name": "Увеличение стоимости строительных материалов", "item_type": "goods", "group": KOSGU_GROUP_GOODS},
    {"code": "345", "name": "Увеличение стоимости мягкого инвентаря", "item_type": "goods", "group": KOSGU_GROUP_GOODS},
    {"code": "346", "name": "Увеличение стоимости прочих оборотных запасов (материалов)", "item_type": "goods", "group": KOSGU_GROUP_GOODS},
    {"code": "347", "name": "Увеличение стоимости материальных запасов для целей капитальных вложений", "item_type": "goods", "group": KOSGU_GROUP_GOODS},
    {"code": "349", "name": "Увеличение стоимости прочих материальных запасов однократного применения", "item_type": "goods", "group": KOSGU_GROUP_GOODS},
    {"code": "352", "name": "Увеличение стоимости неисключительных прав на результаты интеллектуальной деятельности с неопределенным сроком полезного использования", "item_type": "service", "group": KOSGU_GROUP_GOODS},
    {"code": "353", "name": "Увеличение стоимости неисключительных прав на результаты интеллектуальной деятельности с определенным сроком полезного использования", "item_type": "service", "group": KOSGU_GROUP_GOODS},
]

DEBIT_ACCOUNTS_CATALOG: list[dict[str, str]] = [
    {"code": "08.04", "name": "Приобретение объектов основных средств", "group": "08 — Вложения во внеоборотные активы"},
    {"code": "10.01", "name": "Сырье и материалы", "group": "10 — Материалы"},
    {"code": "10.02", "name": "Покупные полуфабрикаты и комплектующие изделия, конструкции и детали", "group": "10 — Материалы"},
    {"code": "10.03", "name": "Топливо", "group": "10 — Материалы"},
    {"code": "10.04", "name": "Тара и тарные материалы", "group": "10 — Материалы"},
    {"code": "10.05", "name": "Запасные части", "group": "10 — Материалы"},
    {"code": "10.06", "name": "Прочие материалы", "group": "10 — Материалы"},
    {"code": "10.08", "name": "Строительные материалы", "group": "10 — Материалы"},
    {"code": "10.09", "name": "Инвентарь и хозяйственные принадлежности", "group": "10 — Материалы"},
    {"code": "10.10", "name": "Специальная оснастка и специальная одежда на складе", "group": "10 — Материалы"},
    {"code": "10.11", "name": "Специальная оснастка и специальная одежда в эксплуатации", "group": "10 — Материалы"},
    {"code": "20", "name": "Основное производство", "group": "20–26 — Затраты"},
    {"code": "23", "name": "Вспомогательные производства", "group": "20–26 — Затраты"},
    {"code": "25", "name": "Общепроизводственные расходы", "group": "20–26 — Затраты"},
    {"code": "26", "name": "Общехозяйственные расходы", "group": "20–26 — Затраты"},
    {"code": "41.01", "name": "Товары на складах", "group": "41–44 — Торговля и продажа"},
    {"code": "44.01", "name": "Издержки обращения в организациях, осуществляющих торговую деятельность", "group": "41–44 — Торговля и продажа"},
    {"code": "44.02", "name": "Коммерческие расходы в организациях, осуществляющих промышленную и иную производственную деятельность", "group": "41–44 — Торговля и продажа"},
    {"code": "60.01", "name": "Расчеты с поставщиками и подрядчиками", "group": "60–76 — Расчёты"},
    {"code": "60.02", "name": "Расчеты по авансам выданным", "group": "60–76 — Расчёты"},
    {"code": "71.01", "name": "Расчеты с подотчетными лицами", "group": "60–76 — Расчёты"},
    {"code": "76.05", "name": "Расчеты с прочими поставщиками и подрядчиками", "group": "60–76 — Расчёты"},
    {"code": "76.09", "name": "Прочие расчеты с разными дебиторами и кредиторами", "group": "60–76 — Расчёты"},
    {"code": "86", "name": "Целевое финансирование", "group": "86 — Целевое финансирование"},
    {"code": "91.02", "name": "Прочие расходы", "group": "91–97 — Прочие"},
    {"code": "97", "name": "Расходы будущих периодов", "group": "91–97 — Прочие"},
]

KOSGU_BY_CODE: dict[str, dict[str, str]] = {row["code"]: row for row in KOSGU_CATALOG}
KOSGU_CODES_SET: set[str] = set(KOSGU_BY_CODE.keys())
DEBIT_ACCOUNTS_BY_CODE: dict[str, dict[str, str]] = {row["code"]: row for row in DEBIT_ACCOUNTS_CATALOG}

_DEBIT_ALIASES: dict[str, str] = {
    "08": "08.04",
    "08.4": "08.04",
    "10": "10.01",
    "10.1": "10.01",
    "10.2": "10.02",
    "10.3": "10.03",
    "10.4": "10.04",
    "10.5": "10.05",
    "10.6": "10.06",
    "10.8": "10.08",
    "10.9": "10.09",
    "20.01": "20",
    "26.01": "26",
    "41": "41.01",
    "41.1": "41.01",
    "44": "44.01",
    "44.1": "44.01",
    "44.2": "44.02",
    "60": "60.01",
    "60.1": "60.01",
    "60.2": "60.02",
    "71": "71.01",
    "71.1": "71.01",
    "76": "76.05",
    "76.5": "76.05",
    "76.9": "76.09",
    "86.01": "86",
    "86.02": "86",
    "91": "91.02",
    "91.2": "91.02",
}


def normalize_code_str(val: Optional[str]) -> Optional[str]:
    """Обрезает пробелы; пустая строка -> None."""
    if val is None:
        return None
    cleaned = str(val).strip()
    return cleaned or None


def normalize_kosgu_code(val: Optional[str]) -> Optional[str]:
    """Нормализует код КОСГУ к 3-значному виду, если он есть в справочнике."""
    cleaned = normalize_code_str(val)
    if not cleaned:
        return None
    digits = "".join(ch for ch in cleaned if ch.isdigit())
    if digits in KOSGU_CODES_SET:
        return digits
    if cleaned in KOSGU_CODES_SET:
        return cleaned
    return None


def normalize_debit_account(val: Optional[str]) -> Optional[str]:
    """Нормализует счёт/субсчёт дебета (например '10.1' -> '10.01', '26.01' -> '26')."""
    cleaned = normalize_code_str(val)
    if not cleaned:
        return None
    cleaned = cleaned.replace(",", ".").replace(" ", "")
    if cleaned in DEBIT_ACCOUNTS_BY_CODE:
        return cleaned
    if cleaned in _DEBIT_ALIASES:
        return _DEBIT_ALIASES[cleaned]
    # Преобразование вида "10.1" -> "10.01"
    if "." in cleaned:
        left, right = cleaned.split(".", 1)
        if left.isdigit() and right.isdigit():
            cand = f"{left.zfill(2)}.{right.zfill(2)}"
            if cand in DEBIT_ACCOUNTS_BY_CODE:
                return cand
            return cand[:32]
    return cleaned[:32]
