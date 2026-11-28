"""Разбор параметров `/api/feo-categories/import-mapped` — вынесено из
`app/routers/feo_import.py` (Правило №5: ~70 параметров эндпоинта плюс
логика приёма формы/query раздували бы роутер).

Единственное место, знающее, какие из ~50 полей `import-mapped` — целые
(`col_*`, `header_row_offset`, `default_subsidy_id`), какие — булевы
(`dry_run`, `apply_remap`), а остальные — строки (`sheet_name`, `remap`,
`duplicate_resolutions`). Использует общий `merge_form_over_query`
(app/services/request_params.py, тот же механизм и у импорта позиций
закупки — Правило №6, второй парсер формы не заводим)."""
from fastapi import Request

from app.services.request_params import merge_form_over_query

# Все int-параметры import-mapped, кроме служебных header_row_offset/
# default_subsidy_id (перечислены отдельно ниже вместе с ними в вызывающем
# коде) — единственное место, где перечислены имена col_*-полей эндпоинта.
_COL_INT_FIELDS = frozenset({
    # col_lvl4b — 🟡 правка 16.10.2026 (задача 1): 4-й настраиваемый уровень
    # категории (см. docstring c_lvl4b в feo_import_core.py).
    "col_subsidy", "col_lvl2", "col_lvl3", "col_lvl4", "col_lvl4b", "col_lvl5",
    "col_code", "col_appendix", "col_budget", "col_quantity", "col_unit",
    "col_item_amt", "col_active",
    "col_qty_lvl2", "col_qty_lvl3", "col_qty_lvl4",
    "col_unit_lvl2", "col_unit_lvl3", "col_unit_lvl4",
    "col_amt_lvl2", "col_amt_lvl3", "col_amt_lvl4",
    "col_feo_qty_lvl2", "col_feo_qty_lvl3", "col_feo_qty_lvl4",
    "col_feo_unit_lvl2", "col_feo_unit_lvl3", "col_feo_unit_lvl4",
    "col_feo_amount_lvl2", "col_feo_amount_lvl3", "col_feo_amount_lvl4",
    "col_feo_sum_lvl2", "col_feo_sum_lvl3", "col_feo_sum_lvl4",
    "col_plan_sum_lvl2", "col_plan_sum_lvl3", "col_plan_sum_lvl4",
    "col_item_price",
    "col_row_feo_qty", "col_row_feo_unit", "col_row_feo_price", "col_row_feo_sum",
    "col_row_plan_qty", "col_row_plan_unit", "col_row_plan_price", "col_row_plan_sum",
    "col_item_type",
    "col_comment",
    # Владелец, 2026-10-04: «Нужность» (см. c_need_level в feo_import_core.py).
    "col_need_level",
    # Владелец, 05.10.2026: блок «Факт» шаблона ФЭО — эти 8 полей в
    # _do_feo_import НЕ передаются (план/дерево не меняют), только
    # перекрывают автоопределение по заголовку в resolve_fact_columns
    # (app/services/feo_import_fact_summary.py) — ручное сопоставление
    # побеждает угадывание по словам в заголовке.
    "col_fact_status", "col_fact_qty", "col_fact_price", "col_fact_amount",
    "col_fact_paid", "col_fact_contracted", "col_fact_supplier", "col_fact_purchase_no",
})

INT_FIELDS = _COL_INT_FIELDS | {"header_row", "header_row_offset", "default_subsidy_id"}
BOOL_FIELDS = frozenset({"dry_run", "apply_remap"})


async def resolve_feo_import_mapped_params(request: Request, **query_values) -> dict:
    """`query_values` — ВСЕ параметры `import_feo_mapped`, уже разобранные
    FastAPI из Query (значения по умолчанию, если фронт ничего не передал).
    Возвращает тот же набор ключей, с приоритетом значений из multipart-формы
    текущего запроса (см. merge_form_over_query).

    Если header_row_offset не передан явно (или оставлен по умолчанию 0),
    но передан header_row >= 1, вычисляется header_row_offset = header_row - 1.
    """
    merged = await merge_form_over_query(
        request, query_values, bool_fields=BOOL_FIELDS, int_fields=INT_FIELDS,
    )
    # Согласование header_row (1-based) и header_row_offset (0-based)
    hr = merged.get("header_row")
    if hr is not None and hr >= 1:
        # Если header_row_offset не был явно задан (>0) или если header_row задан явно
        # проверяем, было ли поле header_row в форме или query
        merged["header_row_offset"] = hr - 1
    return merged
