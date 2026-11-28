"""Purchase items column-mapped import: /items/import-mapped-nopid & /{pid}/items/import-mapped."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, File, Form
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from io import BytesIO
from typing import Optional
from decimal import Decimal
from datetime import datetime

from app.database import get_db
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.product import Product
from app.services.item_amounts import line_total
from app.auth.jwt import get_current_user, get_single_org_id
from app.models.user import User
from app.services.feo_plan import assert_tz_not_over_plan
from app.services.product_catalog_match import (
    index_products_by_name, normalize_product_name,
    find_products_by_normalized_names, effective_photo_url,
)
from app.services.purchase_items_url_loader import (
    load_purchase_items_content,
    extract_file_rows,
    clean_cell,
    is_junk_row,
    parse_row_numbers,
)
from app.services.items_import_catalog import _upsert_product_to_catalog, _apply_import_to_existing_product
from app.services.items_import_limits import apply_import_preview_limit
from app.utils.numbers import to_decimal
from app.services.qty_price_check import check_qty_price_sum, resolve_qty_price_choice
from app.services.request_params import merge_form_over_query
from app.services.items_import_tz_choice import match_catalog_product, resolve_tz_description
import json as _json

router = APIRouter(prefix="/api/purchases", tags=["purchase-items-import"])

@router.post("/items/import-mapped-nopid")
async def import_items_mapped_nopid(
    request: Request,
    file: Optional[UploadFile] = File(None),
    source_url: Optional[str] = Form(None),
    header_row: Optional[int] = Form(None),
    sheet_name: str = Query(""),
    col_item_name: int = Query(-1),
    col_description: int = Query(-1),
    col_quantity: int = Query(-1),
    col_unit_price: int = Query(-1),
    col_total_price: int = Query(-1),
    col_vat: int = Query(-1),
    col_unit: int = Query(-1),
    col_row_num: Optional[int] = Query(default=None),        # import-vat-cols: № строки (info only)
    col_vat_rate: Optional[int] = Query(default=None),       # import-vat-cols: ставка НДС
    col_vat_amount: Optional[int] = Query(default=None),     # import-vat-cols: сумма НДС
    col_total_with_vat: Optional[int] = Query(default=None), # import-vat-cols: стоимость с НДС
    col_category: Optional[int] = Query(default=None),       # Категория товара
    col_product_type: Optional[int] = Query(default=None),   # Вид товара
    header_row_offset: int = Query(0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Like import-mapped but for new-purchase/wish context.

    Returns parsed items (не создаёт PurchaseItem). Владелец (2026-09-04): пока
    закупка/заявка не одобрена, в каталог товаров НИЧЕГО не пишем — ни новых
    карточек, ни обновления цены/категории существующих. product_id всегда
    null; категория и вид — как есть в файле (сопоставление с каталогом на
    этом этапе не делается)."""
    _p = await merge_form_over_query(
        request,
        dict(
            source_url=source_url, header_row=header_row,
            sheet_name=sheet_name, col_item_name=col_item_name, col_description=col_description,
            col_quantity=col_quantity, col_unit_price=col_unit_price, col_total_price=col_total_price,
            col_vat=col_vat, col_unit=col_unit, col_row_num=col_row_num, col_vat_rate=col_vat_rate,
            col_vat_amount=col_vat_amount, col_total_with_vat=col_total_with_vat, col_category=col_category,
            col_product_type=col_product_type, header_row_offset=header_row_offset,
        ),
        int_fields=frozenset({
            "col_item_name", "col_description", "col_quantity", "col_unit_price", "col_total_price",
            "col_vat", "col_unit", "col_row_num", "col_vat_rate", "col_vat_amount", "col_total_with_vat",
            "col_category", "col_product_type", "header_row_offset", "header_row",
        }),
    )
    source_url = _p["source_url"]
    header_row = _p["header_row"]
    sheet_name = _p["sheet_name"]
    col_item_name = _p["col_item_name"]
    col_description = _p["col_description"]
    col_quantity = _p["col_quantity"]
    col_unit_price = _p["col_unit_price"]
    col_total_price = _p["col_total_price"]
    col_vat = _p["col_vat"]
    col_unit = _p["col_unit"]
    col_row_num = _p["col_row_num"]
    col_vat_rate = _p["col_vat_rate"]
    col_vat_amount = _p["col_vat_amount"]
    col_total_with_vat = _p["col_total_with_vat"]
    col_category = _p["col_category"]
    col_product_type = _p["col_product_type"]
    header_row_offset = _p["header_row_offset"]

    if col_item_name < 0:
        raise HTTPException(400, "Не указан столбец Наименование")

    if header_row is not None and header_row >= 1 and (header_row_offset == 0 or header_row_offset is None):
        header_row_offset = header_row - 1

    content, fname, _ = await load_purchase_items_content(file, source_url)
    data_iter, skip = extract_file_rows(content, fname, sheet_name=sheet_name, header_row_offset=header_row_offset)

    items_out = []
    warnings: list[dict] = []
    skipped_empty = 0
    skipped_junk = 0

    for row_num, row in enumerate(data_iter, start=skip + 1):
        item_name = clean_cell(row, col_item_name)
        if not item_name:
            skipped_empty += 1
            continue
        if is_junk_row(item_name):
            skipped_junk += 1
            continue
        description = clean_cell(row, col_description) if col_description >= 0 else None
        quantity_raw, quantity, unit_price, total_price = parse_row_numbers(row, col_quantity, col_unit_price, col_total_price)
        _mismatch = check_qty_price_sum(row_num, item_name, quantity_raw, unit_price, total_price)
        if _mismatch:
            warnings.append(_mismatch)
        unit_raw = clean_cell(row, col_unit) if col_unit >= 0 else None
        unit = unit_raw or 'шт'
        if not total_price and unit_price:
            total_price = line_total(quantity, unit_price)
        elif not unit_price and total_price and quantity:
            unit_price = total_price / quantity
        vat_str = clean_cell(row, col_vat) if col_vat >= 0 else None
        if vat_str and description:
            description = f"{description} (НДС: {vat_str})"
        elif vat_str:
            description = f"НДС: {vat_str}"
        vat_rate_str = clean_cell(row, col_vat_rate) if (col_vat_rate is not None and col_vat_rate >= 0) else None
        vat_amount_dec = to_decimal(clean_cell(row, col_vat_amount)) if (col_vat_amount is not None and col_vat_amount >= 0) else None
        total_with_vat_dec = to_decimal(clean_cell(row, col_total_with_vat)) if (col_total_with_vat is not None and col_total_with_vat >= 0) else None
        row_category = clean_cell(row, col_category) if (col_category is not None and col_category >= 0) else None
        row_product_type = clean_cell(row, col_product_type) if (col_product_type is not None and col_product_type >= 0) else None

        # Владелец (2026-09-04): «на этапе заявки действительно нет смысла вносить
        # в БД. Вдруг не одобрят». На этом пути закупки/заявки ЕЩЁ НЕТ — в каталог
        # ничего не пишем (ни новых карточек, ни обновления цены/категории у
        # существующих). Категория и вид — как есть в файле, пока не перекрыты
        # ниже сопоставлением с каталогом.
        # Владелец (2026-09-16): «для позиций, которые есть в БД, должны
        # подтягиваться картинки» — product_id/photo_url/описание/ед. изм. для
        # строк с ТОЧНЫМ совпадением имени заполняются пакетно ниже, после
        # цикла (find_products_by_normalized_names — Правило №6, тот же
        # exact-match, что и импорт позиций В закупку, второй матчер не заводим).
        product_id = None
        eff_category, eff_product_type = row_category, row_product_type

        items_out.append({
            'row': row_num,
            'item_name': item_name[:500],
            'item_type': 'товар',
            'description': description,
            'quantity': float(quantity) if quantity else None,
            'unit': unit,
            'unit_price': float(unit_price) if unit_price else None,
            'total_price': float(total_price) if total_price else None,
            'vat_rate': vat_rate_str or (vat_str if not description else None),
            'vat_amount': float(vat_amount_dec) if vat_amount_dec else None,
            'total_with_vat': float(total_with_vat_dec) if total_with_vat_dec else None,
            'product_id': product_id,
            'photo_url': None,
            'category': eff_category,
            'product_type': eff_product_type,
        })

    # Точное сопоставление с каталогом — ТОЛЬКО чтение, ничего не пишем
    # (заявка/закупка ещё не существует). Один батч-запрос на все имена
    # (find_products_by_normalized_names, product_catalog_match.py).
    # ПРАВИЛО №6 (владелец, 14.10.2026, план item-tz-description.md): "description"
    # — ТЕКСТ ИЗ ФАЙЛА, больше не затирается/дополняется каталожным — тот
    # отдаётся отдельно как "catalog_description" (окно сравнения на фронте,
    # Этап Б, решает что показать/сохранить).
    _names = [it['item_name'] for it in items_out if it['item_name']]
    if _names:
        _matched_by_name = await find_products_by_normalized_names(db, _names)
        for it in items_out:
            _prod = _matched_by_name.get(normalize_product_name(it['item_name']))
            it['catalog_description'] = (_prod.description or None) if _prod else None
            if not _prod:
                continue
            it['product_id'] = _prod.id
            it['photo_url'] = effective_photo_url(_prod)
            if _prod.unit:
                it['unit'] = _prod.unit
    else:
        for it in items_out:
            it['catalog_description'] = None

    try:
        await db.commit()
    except Exception:
        await db.rollback()

    # Лимит 200 (владелец, 14.10.2026) — ОДНА константа на все пути импорта.
    _limited_items, _total_in_file, _truncated = apply_import_preview_limit(items_out)
    return {
        "items": _limited_items,
        "added": len(_limited_items),
        "total_in_file": _total_in_file,
        "truncated": _truncated,
        "warnings": warnings,
        "debug": {
            "total_rows_after_header": len(data_iter),
            "skipped_empty_name": skipped_empty,
            "skipped_junk_row": skipped_junk,
        },
    }

@router.post("/{pid}/items/import-mapped")
async def import_items_mapped(
    request: Request,
    pid: int,
    file: Optional[UploadFile] = File(None),
    source_url: Optional[str] = Form(None),
    header_row: Optional[int] = Form(None),
    sheet_name: str = Query(""),
    col_item_name: int = Query(-1, description="Индекс столбца Наименование (0-based)"),
    col_description: int = Query(-1, description="Индекс столбца Описание"),
    col_quantity: int = Query(-1, description="Индекс столбца Количество"),
    col_unit_price: int = Query(-1, description="Индекс столбца Цена"),
    col_total_price: int = Query(-1, description="Индекс столбца Сумма"),
    col_vat: int = Query(-1, description="Индекс столбца НДС"),
    col_unit: int = Query(-1, description="Индекс столбца Ед. изм."),
    col_row_num: Optional[int] = Query(default=None, description="Индекс столбца № строки (info only)"),
    col_vat_rate: Optional[int] = Query(default=None, description="Индекс столбца Ставка НДС"),
    col_vat_amount: Optional[int] = Query(default=None, description="Индекс столбца Сумма НДС"),
    col_total_with_vat: Optional[int] = Query(default=None, description="Индекс столбца Стоимость с НДС"),
    col_category: Optional[int] = Query(default=None, description="Индекс столбца Категория товара"),
    col_product_type: Optional[int] = Query(default=None, description="Индекс столбца Вид товара"),
    header_row_offset: int = Query(0, description="Сколько строк пропустить до заголовка (авто-определено при preview)"),
    confirm: bool = Query(default=False, description="false — только предпросмотр с предупреждениями, ничего не пишет в БД; true — реальный импорт"),
    resolutions: Optional[str] = Query(default=None, description='JSON {"<row_num>": "recalc_sum"|"recalc_price"|"keep"} — выбор пользователя по строкам с sum_mismatch'),
    tz_choices: Optional[str] = Query(default=None, description='JSON {"<row_num>": "catalog"|"file"} — выбор ТЗ по строке в окне сравнения, по умолчанию "file"'),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Import items using user-specified column mapping.

    Дефект 2 (владелец, 2026-09-14): «5 шт по 99 990» молча сохранялось
    суммой 499.95 вместо 499 950. Теперь эндпоинт двухфазный, как smart-import:
    confirm=false — парсит файл и возвращает предпросмотр + warnings
    (sum_mismatch с номером строки), НИЧЕГО не пишет в БД; confirm=true —
    применяет resolutions (если пользователь выбрал пересчёт) и импортирует
    по-настоящему. Без warnings в файле поведение как раньше — один вызов
    с confirm=true.

    Тот же дефект, что и HTTP 414 на импорте ФЭО (владелец, 2026-09-17,
    см. app/routers/feo_import.py::import_feo_mapped) — `resolutions` на
    файле с большим числом строк sum_mismatch способен раздуть query-строку.
    Параметры ниже теперь приходят через тело multipart-формы вместе с
    файлом (useItemsImport.ts, _requestMappedImportPid); Query(...) в
    сигнатуре — только обратная совместимость со старым фронтом. Один и
    тот же парсер формы/query, что и у импорта ФЭО (Правило №6, см.
    app/services/request_params.py — второй механизм не заводим)."""
    _p = await merge_form_over_query(
        request,
        dict(
            source_url=source_url, header_row=header_row,
            sheet_name=sheet_name, col_item_name=col_item_name, col_description=col_description,
            col_quantity=col_quantity, col_unit_price=col_unit_price, col_total_price=col_total_price,
            col_vat=col_vat, col_unit=col_unit, col_row_num=col_row_num, col_vat_rate=col_vat_rate,
            col_vat_amount=col_vat_amount, col_total_with_vat=col_total_with_vat, col_category=col_category,
            col_product_type=col_product_type, header_row_offset=header_row_offset, confirm=confirm,
            resolutions=resolutions, tz_choices=tz_choices,
        ),
        bool_fields=frozenset({"confirm"}),
        int_fields=frozenset({
            "col_item_name", "col_description", "col_quantity", "col_unit_price", "col_total_price",
            "col_vat", "col_unit", "col_row_num", "col_vat_rate", "col_vat_amount", "col_total_with_vat",
            "col_category", "col_product_type", "header_row_offset", "header_row",
        }),
    )
    source_url = _p["source_url"]
    header_row = _p["header_row"]
    sheet_name = _p["sheet_name"]
    col_item_name = _p["col_item_name"]
    col_description = _p["col_description"]
    col_quantity = _p["col_quantity"]
    col_unit_price = _p["col_unit_price"]
    col_total_price = _p["col_total_price"]
    col_vat = _p["col_vat"]
    col_unit = _p["col_unit"]
    col_row_num = _p["col_row_num"]
    col_vat_rate = _p["col_vat_rate"]
    col_vat_amount = _p["col_vat_amount"]
    col_total_with_vat = _p["col_total_with_vat"]
    col_category = _p["col_category"]
    col_product_type = _p["col_product_type"]
    header_row_offset = _p["header_row_offset"]
    confirm = _p["confirm"]
    resolutions = _p["resolutions"]
    tz_choices = _p["tz_choices"]
    try:
        tz_choices_map: dict[str, str] = _json.loads(tz_choices) if tz_choices else {}
    except Exception:
        tz_choices_map = {}

    if col_item_name < 0:
        raise HTTPException(400, "Не указан столбец Наименование")

    purchase = await db.get(Purchase, pid)
    if not purchase:
        raise HTTPException(404, "Закупка не найдена")

    if header_row is not None and header_row >= 1 and (header_row_offset == 0 or header_row_offset is None):
        header_row_offset = header_row - 1

    content, fname, _ = await load_purchase_items_content(file, source_url)
    data_iter, skip = extract_file_rows(content, fname, sheet_name=sheet_name, header_row_offset=header_row_offset)

    # ── Предпросмотр (confirm=false): парсим файл, считаем warnings по
    # кол-во × цена ≠ сумма, В БД НИЧЕГО НЕ ПИШЕМ — ни PurchaseItem, ни
    # каталог.
    if not confirm:
        preview_items: list[dict] = []
        preview_warnings: list[dict] = []
        _prev_skipped_empty = 0
        _prev_skipped_junk = 0
        for row_num, row in enumerate(data_iter, start=skip + 1):
            item_name = clean_cell(row, col_item_name)
            if not item_name:
                _prev_skipped_empty += 1
                continue
            if is_junk_row(item_name):
                _prev_skipped_junk += 1
                continue
            quantity_raw, quantity, unit_price, total_price = parse_row_numbers(row, col_quantity, col_unit_price, col_total_price)
            _mismatch = check_qty_price_sum(row_num, item_name, quantity_raw, unit_price, total_price)
            if _mismatch:
                preview_warnings.append(_mismatch)
            preview_items.append({
                'row': row_num,
                'item_name': item_name[:500],
                'description': clean_cell(row, col_description) if col_description >= 0 else None,
                'quantity': float(quantity) if quantity else None,
                'unit_price': float(unit_price) if unit_price else None,
                'total_price': float(total_price) if total_price else None,
                'catalog_description': None,
            })
        _limited_preview_items, _total_in_file_mp, _truncated_mp = apply_import_preview_limit(preview_items)
        return {
            "preview": _limited_preview_items,
            "warnings": preview_warnings,
            "total_rows": len(_limited_preview_items),
            "total_in_file": _total_in_file_mp,
            "truncated": _truncated_mp,
            "debug": {
                "total_rows_after_header": len(data_iter),
                "skipped_empty_name": _prev_skipped_empty,
                "skipped_junk_row": _prev_skipped_junk,
            },
        }

    added = 0
    matched_catalog = 0
    new_in_catalog = 0
    errors_list = []
    skipped_empty = 0
    skipped_junk = 0
    total_data_rows = 0

    _user_name = getattr(current_user, 'full_name', None) or getattr(current_user, 'username', '') or ''
    _import_note = (
        f"Импорт из файла «{fname}» (маппинг столбцов в закупке), "
        f"{_user_name}, {datetime.now().strftime('%d.%m.%Y %H:%M')}"
    )

    for row_idx, row in enumerate(data_iter, start=skip + 1):
        try:
            total_data_rows += 1
            item_name = clean_cell(row, col_item_name)
            if not item_name:
                skipped_empty += 1
                continue

            if is_junk_row(item_name):
                skipped_junk += 1
                continue

            description = clean_cell(row, col_description) if col_description >= 0 else None
            quantity_raw, quantity, unit_price, total_price = parse_row_numbers(row, col_quantity, col_unit_price, col_total_price)
            _choice = resolutions_map.get(str(row_idx))
            if _choice and _choice != "keep":
                unit_price, total_price = resolve_qty_price_choice(quantity_raw, unit_price, total_price, _choice)
            unit_raw = clean_cell(row, col_unit) if col_unit >= 0 else None
            unit = unit_raw or 'шт'

            # Calculate missing values
            if not total_price and unit_price:
                total_price = line_total(quantity, unit_price)
            elif not unit_price and total_price and quantity:
                unit_price = total_price / quantity

            # Шаг 5 «цена ТЗ не выше плановой» (владелец, 2026-08-07): позиция
            # импорта наследует ФЭО-категорию закупки (feo_planned_item_id импорт
            # не проставляет). Ловим ИМЕННО эту ошибку до общего `except Exception`
            # ниже — тот делает db.rollback(), который стёр бы уже добавленные
            # (ещё не закоммиченные) строки предыдущих итераций; здесь просто
            # пропускаем строку и продолжаем — агрегация ошибок по строкам.
            try:
                await assert_tz_not_over_plan(
                    db,
                    feo_planned_item_id=None,
                    feo_category_id=purchase.feo_category_id,
                    quantity=quantity,
                    unit_price=unit_price,
                    total_price=total_price,
                    item_name=item_name,
                )
            except HTTPException as _tz_exc:
                errors_list.append(f"Строка {row_idx}: {_tz_exc.detail}")
                continue

            # VAT info → append to description
            vat_str = clean_cell(row, col_vat) if col_vat >= 0 else None
            if vat_str and description:
                description = f"{description} (НДС: {vat_str})"
            elif vat_str:
                description = f"НДС: {vat_str}"

            # import-vat-cols: новые НДС-поля
            vat_rate_val = clean_cell(row, col_vat_rate) if (col_vat_rate is not None and col_vat_rate >= 0) else None
            vat_amount_val = to_decimal(clean_cell(row, col_vat_amount)) if (col_vat_amount is not None and col_vat_amount >= 0) else None
            total_with_vat_val = to_decimal(clean_cell(row, col_total_with_vat)) if (col_total_with_vat is not None and col_total_with_vat >= 0) else None

            row_category = clean_cell(row, col_category) if (col_category is not None and col_category >= 0) else None
            row_product_type = clean_cell(row, col_product_type) if (col_product_type is not None and col_product_type >= 0) else None

            # Auto-match or create in catalog — instant load with matched_product = None
            matched_product = None
            if matched_product:
                pass
            else:
                product_id = None
                new_in_catalog += 1

            item = PurchaseItem(
                purchase_id=pid,
                product_id=product_id,
                item_name=item_name,
                item_type='товар',
                quantity=quantity,
                unit=unit,
                unit_price=unit_price,
                total_price=total_price,
                vat_rate=vat_rate_val or vat_str,
                vat_amount=vat_amount_val,
                total_with_vat=total_with_vat_val,
                # Своё ТЗ позиции (владелец, 14.10.2026, план item-tz-description.md) —
                # текст из файла (колонка «Описание»/характеристики, + суффикс НДС,
                # см. выше) — в саму позицию, НЕ в каталог (см. комментарий у
                # _apply_import_to_existing_product в items_import_catalog.py).
                # tz_choices (окно сравнения) может переключить на NULL →
                # возьмётся каталожное (resolve_tz_description, Правило №6).
                tz_description=resolve_tz_description(description, row_idx, tz_choices_map),
            )
            db.add(item)
            added += 1
        except Exception as e:
            errors_list.append(f"Строка {row_idx}: {e}")
            await db.rollback()
            continue

    try:
        await db.commit()
    except Exception as e:
        raise HTTPException(500, f"Ошибка сохранения: {e}")
    return {
        "added": added,
        "matched_catalog": matched_catalog,
        "new_in_catalog": new_in_catalog,
        "errors": errors_list,
        "debug": {
            "total_rows_after_header": len(data_iter),
            "rows_processed": total_data_rows,
            "skipped_empty_name": skipped_empty,
            "skipped_junk_row": skipped_junk,
            "first_3_rows_sample": [list(r)[:8] for r in data_iter[:3]],
        },
    }
