"""Автоопределение колонок по заголовкам обоих форматов-образцов.
Формат 'columns' (ХО): одна строка заголовков.
Формат 'sections' (ЛНР): две строки заголовков.
ПРАВИЛО №5: этот модуль ТОЛЬКО определяет колонки; разбор строк — rows.py.
"""
from __future__ import annotations

from typing import Optional

from app.services.excel_column_names import (
    COL_CONTRACTOR,
    COL_FEO_L2,
    COL_FEO_L3,
    COL_FEO_L4,
    COL_ITEM_NAME,
    COL_ITEM_TYPE,
    COL_NOTES,
    COL_PAID_AMOUNT_MONEY,
    COL_PLANNED_QTY,
    COL_PLANNED_TOTAL,
    COL_PLANNED_UNIT_PRICE,
    COL_PURCHASE_NUMBER,
    COL_UNIT,
    parse_feo_level_header,
)
from app.services.import_preview_sheets import read_preview_sheets, read_full_sheet_rows

# Хинты для detect_header_row/listing — общий словарь слов обоих форматов,
# достаточно широкий, чтобы найти заголовок независимо от формата файла.
_HEADER_HINTS = (
    "уровень", "план", "факт", "оплач", "оплат", "аванс", "законтракт", "статус", "поставщик",
    "№ закупки", "наименование", "подкатегория", "количество", "сумма",
    "ед. изм", "товар/услуга",
    # Лист GoodsService владельца (16.10.2026) — заголовки стадий Да/Нет,
    # без них header_row_guess листа не находил строку 3 (нет слов
    # "уровень"/"факт"/"законтракт" на этом листе вовсе).
    "закупка провед", "договор заключ", "товар заказ", "товар поставлен",
)

# Канонический заголовок формата 'columns' (как в образце ХО) — используется
# и для разбора (тесты), и для генерации шаблона (template.py), чтобы шаблон
# владельца и наш парсер говорили на одном расположении колонок (ПРАВИЛО №6 —
# один макет, не вторая копия индексов).
TEMPLATE_HEADER: list = [None] * 28
TEMPLATE_HEADER[0] = "Субсидия"
TEMPLATE_HEADER[4] = COL_FEO_L2
TEMPLATE_HEADER[5] = COL_FEO_L3
TEMPLATE_HEADER[6] = COL_FEO_L4
TEMPLATE_HEADER[7] = COL_ITEM_NAME
TEMPLATE_HEADER[8] = COL_ITEM_TYPE
TEMPLATE_HEADER[9] = COL_NOTES
TEMPLATE_HEADER[10] = "План 2026"
TEMPLATE_HEADER[14] = COL_UNIT
TEMPLATE_HEADER[15] = COL_PLANNED_QTY
TEMPLATE_HEADER[16] = COL_PLANNED_UNIT_PRICE
TEMPLATE_HEADER[17] = COL_PLANNED_TOTAL
TEMPLATE_HEADER[18] = "Факт"
TEMPLATE_HEADER[21] = COL_PAID_AMOUNT_MONEY
# Задача 2 (владелец, 05.10.2026) — «Аванс (да/нет)»: оплачено ДО поставки
# (см. statuses.py/commit.py — Аванс=да переводит статус «Оплачено» строки в
# закупку status='ordered', is_prepayment=true, поставлено 0). Вставлена
# СРАЗУ после «Оплачено» (владелец), остальные поля блока сдвинуты на одну
# позицию (22→23 и т.д.) — массив стал на 1 длиннее (29).
TEMPLATE_HEADER.append(None)
TEMPLATE_HEADER[22] = "Аванс (да/нет)"
TEMPLATE_HEADER[23] = "Законтрактовано"
TEMPLATE_HEADER[25] = "Правильный статус"
TEMPLATE_HEADER[26] = COL_PURCHASE_NUMBER
TEMPLATE_HEADER[28] = COL_CONTRACTOR

FIELDS = (
    "path_l2", "path_l3", "path_l4", "path_l5", "plan_item_name", "item_type", "unit",
    "plan_qty", "plan_price", "plan_amount",
    "fact_qty", "fact_price", "fact_amount",
    "paid", "advance", "contracted", "status", "status_raw", "purchase_no", "supplier",
    "comment",
    # Лист GoodsService владельца (16.10.2026) — стадия закупки в НЕСКОЛЬКИХ
    # колонках Да/Нет вместо одной «Статус»/«Правильный статус» — rows.py
    # сводит их в status_raw через statuses.status_label_from_stage_flags,
    # когда колонки status/status_raw в файле нет (см. rows.py).
    "stage_purchase_done", "stage_contracted", "stage_ordered", "stage_delivered", "stage_paid",
    # Группировка по договору (владелец, 16.10.2026, шаг 2) — см. contract_groups.py.
    "contract_kind", "order_no", "inn", "contract_number", "contract_date",
    # Расширенные реквизиты (владелец, задача максимального заполнения)
    "responsible_person", "event_name", "subject", "delivery_date",
    "payment_doc_number", "payment_doc_date", "payment_purpose",
)


def _norm(s) -> str:
    """Нормализация заголовка для сравнения — регистр, \\xa0 (неразрывный
    пробел — лист GoodsService владельца начинает ряд заголовков с него) и
    повторные пробелы внутри текста (владелец набирает заголовки руками,
    «Итоговая цена  за единицу товара» — два пробела) не должны мешать
    совпадению подстроки."""
    if s is None:
        return ""
    text = str(s).replace("\xa0", " ").strip().lower()
    return " ".join(text.split())


def _is_paid_header(h: str) -> bool:
    """Заголовок колонки «оплата по отметке» в ОБОИХ форматах — одно правило,
    один источник истины (ПРАВИЛО №6), вызывается и из _map_columns_format, и
    из _map_sections_format. Повод: файл ЛНР МАО 07.10.2026, лист «Смета
    доходов и расходов 20 (3)», колонка T — заголовок «Оплата» (не
    «Оплачено»), не распознавалась → 35 строк со статусом «Оплачено» давали
    «Оплачено (по отметке) 0,00 ₽» без единого платежа. "оплач" ловит
    «Оплачено»/«Оплачена»; "оплат" (startswith) — «Оплата»/«Оплата факт»;
    "оплач" не начинается с "оплат", поэтому держим оба варианта. Исключение —
    «оплата труда» (ФОТ, не платёж)."""
    if "труд" in h:
        return False
    return "оплач" in h or h.startswith("оплат")


def list_sheets(content: bytes, filename: str, header_row: Optional[int] = None) -> dict:
    """POST /sheets — {sheets: [{name, rows, header_row_guess}]}."""
    raw = read_preview_sheets(content, filename, _HEADER_HINTS, sample_rows=3, header_row=header_row)
    return {
        "sheets": [
            {
                "name": s["name"],
                "rows": s.get("total_rows", 0),
                "header_row_guess": s.get("header_row_offset", 0) + 1,  # 1-based для фронта
            }
            for s in raw["sheets"]
        ]
    }


def _col_letter(idx0: int) -> str:
    """0-based индекс колонки → буква Excel (A, B, ..., Z, AA, AB, ...)."""
    n = idx0 + 1
    letters = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _score_sections_header(all_rows: list, idx: int) -> bool:
    """Строка idx (0-based) — строка ГРУППОВЫХ заголовков формата 'sections'
    («ПЛАН»/«ФАКТ»/«Оплата»/«Законтрактовано»/«Правильный статус»), а idx+1 —
    строка под-заголовков («Количество, ед.»/«Сумма за ед., руб.»/«Всего, руб»)."""
    if idx + 1 >= len(all_rows):
        return False
    group_row = [_norm(c) for c in all_rows[idx]]
    sub_row = [_norm(c) for c in all_rows[idx + 1]]
    has_plan = any("план" == c or c.startswith("план") for c in group_row)
    has_fact = any(c.strip() == "факт" for c in group_row)
    has_sub = any("количество" in c for c in sub_row) and any("всего" in c for c in sub_row)
    return has_plan and has_fact and has_sub


def detect_format_and_header(
    content: bytes, filename: str, sheet_name: Optional[str], header_row: Optional[int] = None,
) -> dict:
    """Возвращает {format, header_row (1-based, строка С ДАННЫМИ начинается
    сразу после), rows: [[...]]} — все строки листа, уже прочитанные один раз
    (используются и для построения columns[], и дальше для rows.py)."""
    # fill_merged=True — ТОЛЬКО для импорта факта (план lazy-swimming-
    # hollerith.md, п.2): объединённая на несколько строк ячейка уровня —
    # одна и та же Excel-ячейка, её значение честно повторяется во все
    # строки диапазона. Другие вызывающие read_full_sheet_rows (products_
    # import.py, feo_import.py) не передают этот параметр и не меняют
    # поведение.
    all_rows = read_full_sheet_rows(content, filename, sheet_name, fill_merged=True)
    all_rows = [list(r) for r in all_rows]

    # Явно переданный header_row (1-based) имеет высший приоритет
    if header_row is not None and header_row >= 1:
        hdr_idx = header_row - 1
        hdr = all_rows[hdr_idx] if hdr_idx < len(all_rows) else []
        return {"format": "columns", "header_row": header_row, "rows": all_rows, "header": hdr}

    max_scan = min(15, len(all_rows))
    for idx in range(max_scan):
        if _score_sections_header(all_rows, idx):
            return {"format": "sections", "header_row": idx + 2, "rows": all_rows,
                    "group_row": all_rows[idx], "sub_row": all_rows[idx + 1]}

    # Формат 'columns' (ХО) — одна строка заголовка с явными текстами уровней.
    for idx in range(max_scan):
        norm = [_norm(c) for c in all_rows[idx]]
        score = sum(1 for c in norm if c and (any(h in c for h in (
            "уровень", "факт", "законтракт", "правильный статус",
            # Лист GoodsService владельца (16.10.2026) — нет слов "уровень"/
            # "факт"/"законтракт" вовсе, зацепиться за заголовки стадий.
            "закупка провед", "договор заключ", "товар заказ", "товар поставлен",
        )) or _is_paid_header(c)))
        if score >= 3:
            return {"format": "columns", "header_row": idx + 1, "rows": all_rows, "header": all_rows[idx]}

    # Фолбэк: первая непустая строка — заголовок формата 'columns'.
    for idx in range(max_scan):
        if any(c for c in all_rows[idx]):
            return {"format": "columns", "header_row": idx + 1, "rows": all_rows, "header": all_rows[idx]}
    return {"format": "columns", "header_row": 1, "rows": all_rows, "header": all_rows[0] if all_rows else []}


def _map_columns_format(header: list) -> list:
    """Поколонное сопоставление для формата 'columns' (ХО) — одна строка
    заголовка. Тройка факта (кол-во/цена/сумма) подряд после ячейки «Факт»
    (только первая ячейка тройки содержит текст).

    Лист GoodsService владельца (16.10.2026, тот же формат 'columns', другие
    подписи колонок — НЕ новый формат) — дополнительные заголовки ниже:
    путь ФЭО в 4 уровня («Направление расходов по категориям…»/«Тип расходов
    в соответствии с ФЭО конкретизированный»/«Направление расходов из
    приложений к ФЭО»/«Тип расходов конкретизированный (сам придумываю…)»),
    стадия закупки в 5 колонках Да/Нет вместо одной «Статус»."""
    # «Оплачено в деньгах» (BD) есть на листе → голое «Оплачено» (AW) — это
    # ФЛАГ стадии, не сумма платежа (см. docstring _is_paid_header). Без
    # «Оплачено в деньгах» — старое поведение (ХО/ЛНР/ДНР): «Оплачено» = сумма.
    has_paid_money_header = any("оплачено в деньгах" in _norm(h) for h in header)
    cols = []
    i = 0
    n = len(header)
    while i < n:
        h = _norm(header[i])
        field = None
        lvl_num = parse_feo_level_header(header[i])
        if lvl_num is not None and lvl_num >= 2:
            field = f"path_l{lvl_num}"
        elif "уровень 2" in h or "направление расходов по категориям" in h:
            field = "path_l2"
        elif "уровень 3" in h or ("тип расходов" in h and "соответс" in h):
            # "соответс" (не "соответств") — лист владельца пишет «в
            # соответсвии» (без «т»), ловим и опечатку, и правильное
            # написание одним условием.
            field = "path_l3"
        elif "уровень 4" in h or "направление расходов из приложений" in h:
            field = "path_l4"
        elif "тип расходов" in h:
            # «Тип расходов конкретизированный (сам придумываю…)» (AH) —
            # 4-й (новый) уровень владельца, после l2/l3/l4 выше.
            field = "path_l5"
        elif "плановая позиция" in h or "наименование товара" in h or "наименование позиции" in h:
            field = "plan_item_name"
        elif "товар/услуга" in h or "товар / услуга" in h or "товары или услуги" in h or "тип позиции" in h:
            field = "item_type"
        elif "ед. изм. плана" in h or h == "ед. изм." or "ед. изм" in h:
            field = "unit"
        elif "плановое количество" in h:
            field = "plan_qty"
        elif "плановая цена" in h:
            field = "plan_price"
        elif "сумма плана" in h or "плановая стоимость" in h or "плановая сумма" in h:
            field = "plan_amount"
        elif "закупка провед" in h:
            field = "stage_purchase_done"
        elif "договор заключ" in h:
            field = "stage_contracted"
        elif "товар заказ" in h:
            field = "stage_ordered"
        elif "товар поставлен" in h:
            field = "stage_delivered"
        # Шаблон ФЭО (решение владельца 05.10.2026, app/routers/
        # feo_import_template.py) — необязательный блок «Факт» с явными
        # заголовками «Факт: Количество/Цена/Сумма», В ОТЛИЧИЕ от одноимённой
        # тройки «Факт» (одна ячейка на 3 колонки) образца ХО ниже. Объявлены
        # ПЕРЕД веткой h.strip()=="факт", чтобы "факт: сумма" не пыталась
        # совпасть с ней (там строгое равенство "факт", не совпало бы и так,
        # но порядок рядом — для читаемости).
        elif "факт: количество" in h or "факт количество" in h or "фактическое количество" in h:
            field = "fact_qty"
        elif "факт: цена" in h or "факт цена" in h or "фактическая цена" in h or "итоговая цена за единицу" in h:
            field = "fact_price"
        elif "факт: сумма" in h or "факт сумма" in h or "фактическая сумма" in h or "итоговая цена за объ" in h:
            field = "fact_amount"
        elif h.strip() == "факт":
            cols.append({"index": i, "letter": _col_letter(i), "header": header[i], "field": "fact_qty"})
            if i + 1 < n:
                cols.append({"index": i + 1, "letter": _col_letter(i + 1), "header": header[i + 1], "field": "fact_price"})
            if i + 2 < n:
                cols.append({"index": i + 2, "letter": _col_letter(i + 2), "header": header[i + 2], "field": "fact_amount"})
            i += 3
            continue
        elif _is_paid_header(h):
            if has_paid_money_header and h.strip() == "оплачено":
                # Лист GoodsService владельца — голое «Оплачено» (AW) рядом с
                # «Оплачено в деньгах» (BD) — это стадия (флаг), сумма лежит
                # в BD (см. docstring _is_paid_header).
                field = "stage_paid"
            else:
                field = "paid"
        elif "аванс" in h:
            # Задача 2 (владелец, 05.10.2026) — «Аванс (да/нет)», сразу после
            # «Оплачено» в обоих шаблонах (historical_fact_import/template.py
            # и feo_import_template.py) — см. TEMPLATE_HEADER выше.
            field = "advance"
        elif "законтракт" in h:
            field = "contracted"
        elif "правильный статус" in h:
            field = "status_raw"
        elif h.strip() == "статус":
            field = "status"
        elif "№ закупки" in h or "номер закупки" in h:
            field = "purchase_no"
        elif "инн" in h:
            field = "inn"
        elif "поставщик" in h or "контрагент" in h:
            field = "supplier"
        elif "коммент" in h:
            field = "comment"
        # Группировка по договору (владелец, 16.10.2026, шаг 2) — R «ИНН»,
        # S «Номер договора», T «Дата Договора», E «Номер заказа внутри
        # закупки…». «Тип договора» (C) НЕ ловится здесь — на листе владельца
        # её заголовок перезаписан номером соглашения, см. детект по
        # значениям ниже build_columns().
        elif "тип договора" in h:
            field = "contract_kind"
        elif "номер договора" in h:
            field = "contract_number"
        elif "дата договора" in h:
            field = "contract_date"
        elif "номер заказа" in h or "№ заявки" in h or "номер заявки" in h or "заявка №" in h or "заявка" in h:
            field = "order_no"
        elif "ответственн" in h:
            field = "responsible_person"
        elif "мероприят" in h:
            field = "event_name"
        elif "предмет договора" in h:
            field = "subject"
        elif "дата поставки" in h:
            field = "delivery_date"
        elif "документа платежного" in h or "номер платеж" in h or "платежное поручение" in h:
            field = "payment_doc_number"
        elif "дата платежа" in h:
            field = "payment_doc_date"
        elif "назначение платежа" in h:
            field = "payment_purpose"
        cols.append({"index": i, "letter": _col_letter(i), "header": header[i], "field": field})
        i += 1
    return cols


def _map_sections_format(group_row: list, sub_row: list) -> list:
    """Поколонное сопоставление для формата 'sections' (ЛНР) — 2 строки
    заголовка (группа + под-заголовок)."""
    cols = []
    n = max(len(group_row), len(sub_row))
    current_group = ""
    for i in range(n):
        g = _norm(group_row[i]) if i < len(group_row) else ""
        s = _norm(sub_row[i]) if i < len(sub_row) else ""
        if g:
            current_group = g
        header_text = group_row[i] if i < len(group_row) and group_row[i] else (sub_row[i] if i < len(sub_row) else None)
        field = None
        if "№ п/п" in s:
            field = None  # номер раздела — не отдельное поле, читается rows.py напрямую
        elif "наименование статей затрат" in s:
            field = "path_l2"
        elif "подкатегория" in s:
            field = "plan_item_name"
        elif "ед. изм" in s:
            field = "unit"
        elif current_group.startswith("план") and "количество" in s:
            field = "plan_qty"
        elif current_group.startswith("план") and "сумма за ед" in s:
            field = "plan_price"
        elif current_group.startswith("план") and "всего" in s:
            field = "plan_amount"
        elif current_group == "факт" and "количество" in s:
            field = "fact_qty"
        elif current_group == "факт" and "сумма за ед" in s:
            field = "fact_price"
        elif current_group == "факт" and "всего" in s:
            field = "fact_amount"
        elif _is_paid_header(current_group):
            field = "paid"
        elif "законтракт" in current_group:
            field = "contracted"
        elif "правильный статус" in current_group:
            field = "status_raw"
        elif "поставщик" in current_group:
            field = "supplier"
        elif "коммент" in current_group:
            field = "comment"
        elif "ответственн" in current_group or "ответственн" in s:
            field = "responsible_person"
        elif "мероприят" in current_group or "мероприят" in s:
            field = "event_name"
        elif "предмет договора" in current_group or "предмет договора" in s:
            field = "subject"
        elif "дата поставки" in current_group or "дата поставки" in s:
            field = "delivery_date"
        elif any(k in current_group or k in s for k in ("документа платежного", "номер платеж", "платежное поручение")):
            field = "payment_doc_number"
        elif "дата платежа" in current_group or "дата платежа" in s:
            field = "payment_doc_date"
        elif "назначение платежа" in current_group or "назначение платежа" in s:
            field = "payment_purpose"
        elif any(k in current_group or k in s for k in ("номер заказа", "№ заявки", "номер заявки", "заявка №", "заявка")):
            field = "order_no"
        cols.append({"index": i, "letter": _col_letter(i), "header": header_text, "field": field})
    return cols


def build_columns(detected: dict) -> list:
    """{format, header_row, header|group_row/sub_row} → columns[] контракта."""
    if detected["format"] == "sections":
        return _map_sections_format(detected["group_row"], detected["sub_row"])
    cols = _map_columns_format(detected["header"])
    if not any(c.get("field") == "contract_kind" for c in cols):
        # Лист GoodsService владельца (16.10.2026, шаг 2) — заголовок колонки
        # «Тип договора» (C) перезаписан номером соглашения, по тексту не
        # найти. Ищем ПО ЗНАЧЕНИЯМ среди колонок, которым заголовок не дал
        # другого смысла (ПРАВИЛО №6 — contract_groups.py, одно определение
        # для мастера «Импорт факта» и для загрузчика ФАДМ).
        from app.services.historical_fact_import.contract_groups import detect_contract_kind_column
        sample_rows = detected["rows"][detected["header_row"]:detected["header_row"] + 200]
        unmapped = [c["index"] for c in cols if not c.get("field")]
        idx = detect_contract_kind_column(sample_rows, unmapped)
        if idx is not None:
            for c in cols:
                if c["index"] == idx:
                    c["field"] = "contract_kind"
                    break
    return cols


def apply_mapping_override(columns: list, mapping: Optional[dict]) -> list:
    """decisions/mapping может переопределить field конкретных колонок —
    фронт дал пользователю исправить автоопределение (шаг 2 мастера «Импорт
    факта», ImportMappingGrid).

    Две формы на входе:
    - старая `{"columns": {индекс: поле}}` — по индексу колонки, прямое
      присвоение field (ключ "columns" — признак этой формы);
    - 20.10.2026 (баг: владелец — «карточки сдвинуты после смены листа»):
      форма, которую реально шлёт фронт, `{поле: индекс|null}`
      (useFactImport.ts::buildFormData) — по ПОЛЮ, а не по индексу колонки;
      старая форма эту не принимала вовсе, ручные перетаскивания терялись.
      Ключи — строки из FIELDS, неизвестные ключи игнорируются. Правило по
      каждому полю f:
        * null — снять f со всех колонок;
        * idx, и колонка index==idx уже имеет field==f (совпало с автоопре-
          делением) — не трогать (не терять вторую колонку того же поля,
          если человек её не трогал);
        * иначе — снять f со всех колонок, поставить колонке index==idx
          field=f (её прежнее поле заменяется).
      Индекс вне диапазона/не int — игнорируется. Сначала выполняются ВСЕ
      null-снятия, потом все назначения (иначе порядок ключей словаря мог
      бы снять поле, которое другой ключ только что назначил)."""
    if not mapping or not isinstance(mapping, dict):
        return columns
    overrides = mapping.get("columns")
    if overrides:
        by_index = {int(k): v for k, v in overrides.items()}
        for c in columns:
            if c["index"] in by_index:
                c["field"] = by_index[c["index"]] or None
        return columns

    by_idx = {c["index"]: c for c in columns}
    nulls = []
    assigns = []
    for field, idx in mapping.items():
        if field == "columns" or (field not in FIELDS and not (isinstance(field, str) and field.startswith("path_l") and field[6:].isdigit())):
            continue
        if idx is None:
            nulls.append(field)
            continue
        if not isinstance(idx, int) or idx not in by_idx:
            continue
        assigns.append((field, idx))

    for field in nulls:
        for c in columns:
            if c.get("field") == field:
                c["field"] = None

    for field, idx in assigns:
        col = by_idx[idx]
        if col.get("field") == field:
            continue  # совпало с автоопределением — вторую колонку того же поля не трогаем
        for c in columns:
            if c.get("field") == field:
                c["field"] = None
        col["field"] = field

    return columns
