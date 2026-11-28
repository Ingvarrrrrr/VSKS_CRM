"""Оркестратор импорта категорий ФЭО из Excel-подобных строк — `_do_feo_import`.

Разрезано на этапы (Правило №5) из монолитной функции `_do_feo_import`
(~1230 строк, была единственным `def` в этом модуле) по её же явно
размеченным комментариями блокам:

    feo_import_snapshot.py  — снимок дерева категорий ДО импорта
    feo_import_gate.py      — затронутые субсидии + гейт записи по субсидии
    feo_import_apply.py     — снимок версии + основной цикл по строкам файла
    feo_import_plan.py      — collected_plan → FeoPlannedItem, родитель/дети
    feo_import_report.py    — отчёт «несопоставленные узлы» (только анализ)
    feo_import_remap.py     — N2б: переезд + удаление опустевших узлов
    feo_import_common.py    — чистые хелперы разбора ячеек (get_cell/to_dec/...)

Общее состояние между этапами — один `@dataclass FeoImportState` ниже.
Локальные переменные оригинала, которые читались более поздним кодом той же
функции, стали полями state; остальные (нужные только внутри одного этапа)
остались обычными локальными переменными внутри своего файла-этапа. Порядок
вызова этапов и порядок side-effect'ов (flush/commit, накопление
warnings/errors) не менялся — каждый этап делает ровно то же, что и
соответствующий блок оригинала, просто читает свои входы из `state` вместо
замыкания над локальными переменными `_do_feo_import`.

AST-эквивалентность оригиналу здесь недостижима (в отличие от feo_plan, где
резались уже существующие top-level функции) — новые границы функций внутри
одной раньше неделимой функции неизбежно меняют текст. Проверено вместо
этого: (1) построчная AST-эквивалентность каждого перенесённого БЛОКА
(if/for узлы) исходной функции при применении ровно тех текстовых замен,
которые описаны в докстринге каждого файла-этапа (переход от замыканий
`_full_path`/`_get_root_id`/`_subtree_ids_local`/`_canon_path` к модульным
функциям того же имени с явным параметром `existing_by_id`/
`existing_children` из feo_import_snapshot.py); (2) сквозной прогон
реального импорта одного файла до/после разрезания с сравнением снимков
`feo_categories`/`feo_planned_items`/отчёта функции.

`_do_feo_import` ниже сохраняет прежнюю сигнатуру один-в-один — вызывающий
код (app/routers/feo_import.py, app/routers/feo_categories.py через ленивый
ре-экспорт) не видит разницы.
"""
import json
from dataclasses import dataclass, field
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feo_category import FeoCategory
from app.utils.text import normalize_feo_name
from app.routers import feo_categories as fc

from app.services.feo_import_apply import apply_rows, create_version_snapshot
from app.services.feo_import_comments import apply_feo_comments
from app.services.feo_import_budget_conflicts import CATSUM_KEY_PREFIX
from app.services.feo_import_budget_conflicts import KEY_PREFIX as BUDGET_KEY_PREFIX
from app.services.feo_import_duplicates import finalize_lvl5_items, preload_planned_items_by_category
from app.services.feo_import_item_types import ITEM_TYPE_DECISION_VALUES
from app.services.feo_import_gate import assert_write_gate, collect_affected_subsidies
from app.services.feo_import_plan import apply_collected_plan
from app.services.feo_import_remap import remap_and_prune
from app.services.feo_import_report import build_unmatched_report
from app.services.feo_import_snapshot import snapshot_tree_before


@dataclass
class FeoImportState:
    """Общее состояние между этапами импорта ФЭО (см. докстринг модуля).

    Поля сгруппированы так же, как они были сгруппированы в оригинале:
    вход (параметры `_do_feo_import`) → справочники, посчитанные один раз до
    цикла → снимок дерева → гейт/версия → счётчики и детали → отчёт
    «несопоставленные узлы» → собранный план строки → переезд/удаление.
    """

    # --- вход (параметры _do_feo_import, не меняются после инициализации) ---
    db: AsyncSession
    user: object
    dry_run: bool
    apply_remap: bool
    default_subsidy_id: int | None
    rows: list = field(default_factory=list)
    remap_list: list = field(default_factory=list)

    c_subsidy: int | None = None
    c_lvl2: int | None = None
    c_lvl3: int | None = None
    c_lvl4: int | None = None
    # 🟡 Правка 16.10.2026 (задача 1, лист GoodsService владельца, колонка AH
    # «Тип расходов конкретизированный (свой)») — 4-й настраиваемый уровень
    # категории дерева ФЭО, МЕЖДУ Уровнем 4 (c_lvl4) и «Плановой позицией»
    # (c_lvl5, имя НЕ менялось, см. feo_import_common.py::_LEVEL_LABELS).
    # Опционален, как и c_lvl3/c_lvl4 — пустая ячейка/не сопоставленная
    # колонка пропускается, см. feo_import_apply.py.
    c_lvl4b: int | None = None
    c_lvl5: int | None = None
    c_qty: int | None = None
    c_unit: int | None = None
    c_item_amt: int | None = None
    c_code: int | None = None
    c_appendix: int | None = None
    c_budget: int | None = None
    c_active: int | None = None
    c_qty_lvl2: int | None = None
    c_qty_lvl3: int | None = None
    c_qty_lvl4: int | None = None
    c_unit_lvl2: int | None = None
    c_unit_lvl3: int | None = None
    c_unit_lvl4: int | None = None
    c_amt_lvl2: int | None = None
    c_amt_lvl3: int | None = None
    c_amt_lvl4: int | None = None
    c_feo_qty_lvl2: int | None = None
    c_feo_qty_lvl3: int | None = None
    c_feo_qty_lvl4: int | None = None
    c_feo_unit_lvl2: int | None = None
    c_feo_unit_lvl3: int | None = None
    c_feo_unit_lvl4: int | None = None
    c_feo_amt_lvl2: int | None = None
    c_feo_amt_lvl3: int | None = None
    c_feo_amt_lvl4: int | None = None
    c_feo_sum_lvl2: int | None = None
    c_feo_sum_lvl3: int | None = None
    c_feo_sum_lvl4: int | None = None
    c_plan_sum_lvl2: int | None = None
    c_plan_sum_lvl3: int | None = None
    c_plan_sum_lvl4: int | None = None
    c_item_price: int | None = None
    c_row_feo_qty: int | None = None
    c_row_feo_unit: int | None = None
    c_row_feo_price: int | None = None
    c_row_feo_sum: int | None = None
    c_row_plan_qty: int | None = None
    c_row_plan_unit: int | None = None
    c_row_plan_price: int | None = None
    c_row_plan_sum: int | None = None
    c_item_type: int | None = None
    c_comment: int | None = None
    # Владелец, 2026-10-04: колонка «Нужность» (см. app/services/
    # plan_need_level.py) — тем же порядком, что и c_item_type/c_comment выше.
    c_need_level: int | None = None

    # --- справочники, посчитанные один раз до цикла (feo_import_core.py) ---
    sub_rows: list = field(default_factory=list)
    sub_by_name: dict = field(default_factory=dict)
    existing_cats: list = field(default_factory=list)
    cat_cache: dict = field(default_factory=dict)

    # --- снимок дерева ДО импорта (feo_import_snapshot.py) ---
    existing_by_id: dict = field(default_factory=dict)
    existing_children: dict = field(default_factory=dict)

    # --- гейт/версия (feo_import_gate.py, feo_import_apply.py) ---
    touched_subsidies: set = field(default_factory=set)
    version_created: bool = False

    # --- счётчики и детали (растут в feo_import_apply.py и feo_import_plan.py) ---
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    created_details: list = field(default_factory=list)
    updated_details: list = field(default_factory=list)
    skipped_details: list = field(default_factory=list)

    # --- для отчёта "несопоставленные узлы" (пишет feo_import_apply.py,
    # читают feo_import_report.py и feo_import_remap.py) ---
    seen_ids: set = field(default_factory=set)
    seen_roots: set = field(default_factory=set)
    new_paths: list = field(default_factory=list)
    new_path_cats: dict = field(default_factory=dict)
    unmatched: list = field(default_factory=list)

    # --- собранный план строки → FeoPlannedItem (feo_import_apply.py пишет,
    # feo_import_plan.py читает и обрабатывает) ---
    collected_plan: dict = field(default_factory=dict)
    lvl5_leaves: set = field(default_factory=set)
    lvl5_sum_by_cat: dict = field(default_factory=dict)
    touched_parents: set = field(default_factory=set)

    # --- Правило №6 / задача владельца 2026-09-09: номера строк файла,
    # стоящих за каждым числом предупреждений — единственный источник для
    # feo_import_apply.py (пишет) и feo_import_plan.py (читает при сборке
    # текста parent_sum_mismatch/plan_vs_items_mismatch).
    # cat_id -> [(row_num, value, name), ...] — каждая строка, задавшая
    # Сумму по ФЭО (или легаси «Финансирование») ЭТОЙ категории напрямую.
    budget_writes: dict = field(default_factory=dict)
    # cat_id -> [row_num, ...] — каждая строка, писавшая «план строки»
    # (collected_plan) этой категории (нужно, т.к. collected_plan хранит
    # только последнюю запись, а предупреждение обязано назвать ВСЕ строки).
    plan_writes: dict = field(default_factory=dict)
    # cat_id -> [row_num, ...] — строки, создавшие/обновившие плановую
    # позицию «Товар/услуга» этого листа (для диапазона строк в тексте
    # plan_vs_items_mismatch).
    lvl5_item_rows: dict = field(default_factory=dict)

    # --- Волна 4, п.23 (владелец): полные совпадения имени Ур.5 в одной
    # категории в пределах файла — не объединяются самовольно, решение по
    # каждой группе принимает человек (feo_import_duplicates.py, единственный
    # источник этого механизма — старый warning `duplicate_row_in_file`,
    # молча бравший последнюю строку, убран целиком, Правило №6). ---
    # group_key(...) -> [{row, name, qty, unit, amount, ..., leaf}, ...] —
    # заполняет feo_import_apply.py во время основного цикла, читает и
    # опустошает в FeoPlannedItem feo_import_duplicates.finalize_lvl5_items.
    pending_lvl5_items: dict = field(default_factory=dict)
    # group_key(...) -> "merge" | "keep" — решение человека с фронта (по
    # умолчанию, если группы нет в словаре, — "keep", т.к. владелец явно
    # запретил автоматическое объединение).
    duplicate_resolutions: dict = field(default_factory=dict)
    # Отчёт для предпросмотра мастера (шаг «Проверка», FeoImportWizard.vue) —
    # каждая ГРУППА из 2+ строк с одинаковым (после нормализации) именем в
    # одной категории, с разбивкой по строкам и тем, что получится при
    # объединении (см. _describe_group в feo_import_duplicates.py).
    duplicate_groups: list = field(default_factory=list)

    # --- Задача владельца 2026-09-15 (опрос): та же категория, чью Сумму по
    # ФЭО объявили НЕСКОЛЬКО строк файла с РАЗНЫМИ значениями — решение
    # человека ПО КАЖДОЙ такой категории отдельно (feo_import_budget_
    # conflicts.py), тот же канал `duplicate_resolutions`, что и у групп
    # дублей Ур.5 выше (ключи с префиксом `budget::`, Правило №6 — один канал
    # решений на весь импорт, не два). ---
    # cat.id -> объект FeoCategory, чей .budget нужно будет поправить после
    # цикла по строкам (register_budget_write заполняет вместе с budget_writes).
    budget_write_cats: dict = field(default_factory=dict)
    # cat.id -> (subsidy_id, [имена узлов пути включая саму категорию]) —
    # нужно для стабильного текстового ключа группы (budget_group_key),
    # который, в отличие от id категории, совпадает между dry-run и боевым
    # вызовом.
    budget_write_paths: dict = field(default_factory=dict)
    # Отчёт для предпросмотра мастера — каждая категория, чья Сумма по ФЭО
    # задана 2+ строками с РАЗНЫМИ значениями (см. apply_budget_conflict_
    # resolutions в feo_import_budget_conflicts.py). Одинаковые повторы одного
    # числа сюда не попадают — там нечего выбирать.
    budget_conflict_groups: list = field(default_factory=list)

    # --- Владелец 2026-09-16: категория, у которой в ЭТОМ импорте есть И
    # собственная сумма, И собственные позиции с feo_amount — выбор человека
    # «взять сумму категории / взять сумму позиций» (см. feo_import_budget_
    # conflicts.py::apply_category_sum_conflicts, единственное место
    # построения). Тот же канал `duplicate_resolutions`, ключи с префиксом
    # `catsum::` (CATSUM_KEY_PREFIX). ---
    category_sum_conflict_groups: list = field(default_factory=list)

    # --- Задача владельца 22.09: тип плановой позиции («товар/услуга/
    # работа») из файла vs товар каталога с тем же именем — решение по
    # каждому конфликту принимает человек ОТДЕЛЬНЫМ каналом (не
    # duplicate_resolutions — ключ там текстовый по категории/группе дублей,
    # здесь ключ — номер строки файла, разная природа, см. докстринг
    # feo_import_item_types.py, Правило №6 не смешивать пространства имён). ---
    # str(row_num) -> 'file'|'catalog', с фронта (item_type_decisions).
    item_type_decisions: dict = field(default_factory=dict)
    # Отчёт для предпросмотра мастера — каждая строка, где тип файла и тип
    # каталога РАЗЛИЧАЮТСЯ (см. feo_import_item_types.py::resolve_item_type_for_row).
    item_type_conflicts: list = field(default_factory=list)
    # normalize_product_name(item_name) -> Product|None — кеш поиска товара
    # каталога по точному имени на весь импорт (feo_import_item_types.py).
    item_type_product_cache: dict = field(default_factory=dict)

    # --- Ускорение импорта (задача владельца 12.10.2026, профиль стенда:
    # 1780 SQL-запросов на 487 строк — N+1 построчно) --- cat_id -> [FeoPlannedItem,
    # ...] — прогревается ОДНИМ запросом `preload_planned_items_by_category`
    # (feo_import_duplicates.py) ПОСЛЕ apply_rows, читают `_matching_items`
    # (feo_import_duplicates.py, сопоставление дублей Ур.5) и
    # `apply_collected_plan` (feo_import_plan.py, «план строки» на листе без
    # своих позиций) через общий `get_planned_items_for_category` — Правило
    # №6, один источник вместо построчного запроса в каждом из двух мест.
    planned_items_by_category: dict = field(default_factory=dict)

    # --- Перенос позиции при повторном импорте (владелец, 22.10.2026, ПРАВИЛО
    # №6 — см. docstring app.services.feo_item_source_duplicates): subsidy_id ->
    # {(source_row, нормализованное имя): [{"item_id", "category_id",
    # "category_name"}, ...]} — ОДИН запрос на субсидию (не по каждой строке),
    # прогревается лениво `_cross_category_index` в feo_import_duplicates.py
    # ПЕРЕД finalize_lvl5_items; удаляет из записи элемент, который сам же
    # перенёс (чтобы вторая такая же строка файла не нашла уже перенесённую
    # позицию снова).
    cross_category_source_row_index: dict = field(default_factory=dict)

    # --- Задача владельца 22.09: колонка «Комментарий» шаблона — уходит в
    # ленту комментариев (feo_comments), не в notes (см. app/services/
    # feo_import_comments.py — единственное место, пишущее FeoComment из
    # импорта). Намерения собирает feo_import_apply.py по ходу основного
    # цикла (register_item_comment_intent/register_category_comment_intent),
    # применяет apply_feo_comments ПОСЛЕ finalize_lvl5_items, когда у всех
    # категорий/позиций уже есть реальный id. ---
    # row_num -> текст комментария строки (строка задала «Плановую позицию» —
    # обычную или без-уровневую/orphan).
    comment_item_texts: dict = field(default_factory=dict)
    # row_num -> id итоговой FeoPlannedItem этой строки — заполняется
    # feo_import_duplicates.py сразу после того, как позиция получила
    # реальный id (см. record_item_id) — группировка дублей меняет
    # кардинальность строка↔позиция, второй раз эту логику не пересчитываем.
    comment_item_ids: dict = field(default_factory=dict)
    # [(feo_category_id, row_num, текст), ...] — строка НЕ задала «Плановую
    # позицию»: комментарий относится к категории (leaf уже имеет id —
    # find_or_create_category всегда flush'ит).
    comment_category_intents: list = field(default_factory=list)
    # Для отчёта/предпросмотра мастера — сколько комментариев реально было бы
    # создано (dry_run их не пишет, но считает).
    comments_created: int = 0

    # --- переезд/удаление (feo_import_remap.py) ---
    relinked_count: int = 0
    deleted_count: int = 0
    remap_applied: list = field(default_factory=list)
    deleted_details: list = field(default_factory=list)
    remap_aborted_reason: str | None = None

    # --- Журнал ФЭО (волна 2, 26.09): один FeoImportRun на боевой прогон —
    # см. app/models/feo_import_run.py и app/services/feo_history.py.
    # filename/sheet_name — из вызывающего роутера (app/routers/feo_import.py).
    # import_run_id заполняется feo_import_core.py ДО apply_rows (None при
    # dry_run — предпросмотр не пишет ни прогон, ни историю, см. докстринг
    # feo_history.py и задание волны 2). Все feo_history.record_* по ходу
    # импорта (feo_import_apply.py/feo_import_plan.py/feo_import_duplicates.py/
    # feo_import_remap.py) обязаны проверять `state.import_run_id is not None`
    # перед вызовом — единственный признак «это боевой прогон, не dry_run».
    filename: str | None = None
    sheet_name: str | None = None
    import_run_id: int | None = None


async def _do_feo_import(
    rows: list,
    c_subsidy: int | None,
    c_lvl2: int | None,
    c_lvl3: int | None,
    c_lvl4: int | None,
    c_lvl5: int | None,
    c_qty: int | None,
    c_unit: int | None,
    c_item_amt: int | None,
    c_code: int | None,
    c_appendix: int | None,
    c_budget: int | None,
    c_active: int | None,
    db: AsyncSession,
    c_qty_lvl2: int | None = None,
    c_qty_lvl3: int | None = None,
    c_qty_lvl4: int | None = None,
    c_unit_lvl2: int | None = None,
    c_unit_lvl3: int | None = None,
    c_unit_lvl4: int | None = None,
    c_amt_lvl2: int | None = None,
    c_amt_lvl3: int | None = None,
    c_amt_lvl4: int | None = None,
    c_feo_qty_lvl2: int | None = None,
    c_feo_qty_lvl3: int | None = None,
    c_feo_qty_lvl4: int | None = None,
    c_feo_unit_lvl2: int | None = None,
    c_feo_unit_lvl3: int | None = None,
    c_feo_unit_lvl4: int | None = None,
    c_feo_amt_lvl2: int | None = None,
    c_feo_amt_lvl3: int | None = None,
    c_feo_amt_lvl4: int | None = None,
    c_feo_sum_lvl2: int | None = None,
    c_feo_sum_lvl3: int | None = None,
    c_feo_sum_lvl4: int | None = None,
    c_plan_sum_lvl2: int | None = None,
    c_plan_sum_lvl3: int | None = None,
    c_plan_sum_lvl4: int | None = None,
    c_item_price: int | None = None,
    # Новый 18-колоночный шаблон (2026-08-14): числа «по ФЭО»/«плана» — ОДНА пара
    # колонок на всю строку (не по уровням), см. блок «плоские числа» в
    # feo_import_apply.py.
    c_row_feo_qty: int | None = None,
    c_row_feo_unit: int | None = None,
    c_row_feo_price: int | None = None,
    c_row_feo_sum: int | None = None,
    c_row_plan_qty: int | None = None,
    c_row_plan_unit: int | None = None,
    c_row_plan_price: int | None = None,
    c_row_plan_sum: int | None = None,
    c_item_type: int | None = None,
    # Владелец, 22.09: колонка «Комментарий» — см. докстринг c_comment в
    # FeoImportState выше и app/services/feo_import_comments.py.
    c_comment: int | None = None,
    # Владелец, 2026-10-04: колонка «Нужность» — см. докстринг c_need_level в
    # FeoImportState выше и app/services/plan_need_level.py.
    c_need_level: int | None = None,
    # 🟡 Правка 16.10.2026: 4-й настраиваемый уровень категории (между c_lvl4
    # и c_lvl5), см. докстринг c_lvl4b в FeoImportState выше.
    c_lvl4b: int | None = None,
    default_subsidy_id: int | None = None,
    dry_run: bool = False,
    user=None,
    remap: str = "",
    apply_remap: bool = False,
    # Волна 4, п.23 (владелец): решения человека по группам полных совпадений
    # имени Ур.5 в одной категории — JSON-объект {group_key: "merge"|"keep"},
    # group_key — см. app/services/feo_import_duplicates.py::group_key.
    # Группа, не упомянутая в этом словаре, разбирается как "keep" (владелец
    # запретил автоматическое объединение).
    # Тот же словарь (Правило №6, один канал решений) несёт и решения по
    # конфликтам Суммы по ФЭО (владелец, 2026-09-15) — ключи с префиксом
    # `budget::` (см. feo_import_budget_conflicts.py::budget_group_key),
    # значения "first"|"last"|"sum"; не упомянутая группа — "last" (как было).
    # И решения «сумма категории / сумма позиций» (владелец, 2026-09-16) —
    # ключи с префиксом `catsum::` (см. feo_import_budget_conflicts.py::
    # category_sum_conflict_key), значения "own"|"items"; не упомянутая
    # группа — "own" (прежнее поведение — явная сумма узла главнее).
    duplicate_resolutions: str = "",
    # Задача владельца 22.09: решения человека по конфликтам «тип файла vs
    # тип каталога» — JSON-объект {row_num: "file"|"catalog"}, ОТДЕЛЬНЫЙ канал
    # от duplicate_resolutions (см. FeoImportState.item_type_decisions выше,
    # feo_import_item_types.py). Строка, не упомянутая в этом словаре, —
    # на боевом импорте применяется тип из файла без изменения каталога.
    item_type_decisions: str = "",
    # Журнал ФЭО (волна 2, 26.09) — прокидывается из app/routers/feo_import.py
    # (file.filename / sheet_name запроса), только для FeoImportRun.filename/
    # sheet_name — самому парсингу не нужны, влияют ТОЛЬКО на журнал.
    filename: str | None = None,
    sheet_name: str | None = None,
) -> dict:
    """Core import logic shared by /import и /import-mapped endpoints.

    dry_run=True: вся обработка выполняется, но транзакция откатывается.
    Возвращает {created, updated, skipped, errors, warnings, ...}.

    N2б: `remap` — JSON-список {"old_id": int, "new_path": str} для явного
    переезда несопоставленных узлов на новые (переезд + удаление опустевших
    старых узлов выполняются после основного цикла, см. feo_import_remap.py).
    Фаза переезда/удаления выполняется ТОЛЬКО при apply_remap=True — иначе
    (обычная загрузка без мастера сопоставления) выполняется только анализ.
    """
    if c_lvl2 is None:
        raise HTTPException(400, "Не найден обязательный столбец: 'Уровень 2 (Направление расходов)'")
    if c_subsidy is None and default_subsidy_id is None:
        raise HTTPException(400, "Укажите столбец 'Субсидия' или выберите субсидию назначения")
    if remap and not apply_remap:
        raise HTTPException(400, "Параметр remap передан без apply_remap=true")

    remap_list: list[dict] = []
    if remap:
        try:
            _raw_remap = json.loads(remap)
            if not isinstance(_raw_remap, list):
                raise ValueError("ожидался список")
            for _item in _raw_remap:
                if not isinstance(_item, dict) or "old_id" not in _item or "new_path" not in _item:
                    raise ValueError("каждый элемент должен содержать old_id и new_path")
                remap_list.append({
                    "old_id": int(_item["old_id"]),
                    "new_path": str(_item["new_path"]).strip(),
                })
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(400, f"Неверный формат параметра remap: {e}")

    _dup_resolutions: dict = {}
    if duplicate_resolutions:
        try:
            _raw_dup = json.loads(duplicate_resolutions)
            if not isinstance(_raw_dup, dict):
                raise ValueError("ожидался объект {group_key: 'merge'|'keep'|'first'|'last'|'sum'}")
            for _k, _v in _raw_dup.items():
                _k = str(_k)
                # Три непересекающихся пространства ключей в одном канале
                # (Правило №6): budget:: — конфликты Суммы по ФЭО
                # (feo_import_budget_conflicts.py::apply_budget_conflict_
                # resolutions), catsum:: — выбор «сумма категории / сумма
                # позиций» (feo_import_budget_conflicts.py::apply_category_
                # sum_conflicts), остальное — дубли имени Ур.5
                # (feo_import_duplicates.py). Значения не перепутать.
                if _k.startswith(BUDGET_KEY_PREFIX):
                    # Владелец 2026-09-22: сумм в группе столько же, сколько
                    # строк файла её задают (динамически) — выбор конкретной
                    # строки идёт значением `row:<N>` (N — номер строки,
                    # см. options.rows в feo_import_budget_conflicts.py),
                    # 'first'/'last'/'sum' остаются как отдельные ярлыки.
                    _valid_budget = _v in ("first", "last", "sum") or (
                        isinstance(_v, str) and _v.startswith("row:") and _v[len("row:"):].isdigit()
                    )
                    if not _valid_budget:
                        raise ValueError(f"недопустимое решение для группы {_k!r}: {_v!r}")
                    _dup_resolutions[_k] = _v
                    continue
                elif _k.startswith(CATSUM_KEY_PREFIX):
                    _allowed = ("own", "items")
                else:
                    _allowed = ("merge", "keep")
                if _v not in _allowed:
                    raise ValueError(f"недопустимое решение для группы {_k!r}: {_v!r}")
                _dup_resolutions[_k] = _v
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(400, f"Неверный формат параметра duplicate_resolutions: {e}")

    _item_type_decisions: dict = {}
    if item_type_decisions:
        try:
            _raw_itd = json.loads(item_type_decisions)
            if not isinstance(_raw_itd, dict):
                raise ValueError("ожидался объект {номер_строки: 'file'|'catalog'}")
            for _k, _v in _raw_itd.items():
                if _v not in ITEM_TYPE_DECISION_VALUES:
                    raise ValueError(f"недопустимое решение для строки {_k!r}: {_v!r}")
                _item_type_decisions[str(_k)] = _v
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(400, f"Неверный формат параметра item_type_decisions: {e}")

    # Все ~50 колоночных параметров (c_subsidy, c_lvl2, ..., c_item_type) идут в
    # state 1:1 по имени через locals() — сигнатура функции не меняется для
    # вызывающего кода (app/routers/feo_import.py передаёт их по имени как и
    # раньше), а здесь не приходится дважды перечислять 50 имён вручную.
    column_kwargs = {k: v for k, v in locals().items() if k.startswith("c_")}
    state = FeoImportState(
        db=db, user=user, dry_run=dry_run, apply_remap=apply_remap,
        default_subsidy_id=default_subsidy_id, rows=rows, remap_list=remap_list,
        duplicate_resolutions=_dup_resolutions,
        item_type_decisions=_item_type_decisions,
        filename=filename, sheet_name=sheet_name,
        **column_kwargs,
    )

    # Журнал ФЭО (волна 2) — один FeoImportRun на боевой прогон, СОЗДАЁТСЯ
    # здесь (ДО apply_rows), чтобы record_created/record_updated внутри
    # apply_rows/apply_collected_plan/finalize_lvl5_items/remap_and_prune уже
    # могли сослаться на его id через source_ref. dry_run НЕ создаёт прогон
    # (state.import_run_id остаётся None) — предпросмотр не пишет историю
    # (см. докстринг feo_history.py и задание волны 2). Не коммитим отдельно —
    # живёт в той же транзакции, что и весь импорт (dry_run откатит вместе со
    # всем остальным).
    if not dry_run:
        from app.models.feo_import_run import FeoImportRun
        safe_fname = str(filename)[:500] if filename is not None else None
        safe_sname = str(sheet_name)[:200] if sheet_name is not None else None
        _run = FeoImportRun(
            subsidy_id=default_subsidy_id,
            user_id=getattr(user, "id", None),
            user_name=getattr(user, "full_name", None),
            filename=safe_fname,
            sheet_name=safe_sname,
        )
        db.add(_run)
        await db.flush()
        state.import_run_id = _run.id

    from app.models.subsidy import Subsidy
    state.sub_rows = (await db.execute(select(Subsidy))).scalars().all()
    state.sub_by_name = {s.name.lower().strip(): s.id for s in state.sub_rows}

    # B (баг 2026-09-09, прод): touched_subsidies вычисляется РАНЬШЕ, чем раньше
    # (было после снимка existing_cats) — теперь используется ещё и для того,
    # чтобы existing_cats/cat_cache грузили категории ТОЛЬКО целевых субсидий,
    # а не всей БД. Раньше при default_subsidy_id, заданном для НОВОЙ пустой
    # субсидии, cat_cache всё равно тянул категории ВСЕХ субсидий (в т.ч. чужих
    # с сотнями узлов) — сама привязка find_or_create по (subsidy_id, parent_id,
    # name) не давала им ложно матчиться, но отчёт «несопоставленные узлы»
    # (build_unmatched_report/remap_and_prune) видел чужие деревья целиком.
    # collect_affected_subsidies не имеет побочных эффектов и не зависит от
    # cat_cache/existing_cats — переставить её раньше безопасно.
    collect_affected_subsidies(state)

    state.existing_cats = (await db.execute(
        select(FeoCategory).where(FeoCategory.subsidy_id.in_(state.touched_subsidies))
    )).scalars().all() if state.touched_subsidies else []
    cat_cache: dict[tuple, FeoCategory] = {}
    for c in state.existing_cats:
        cat_cache[(c.subsidy_id, c.parent_id, c.name.lower().strip())] = c
    state.cat_cache = cat_cache

    snapshot_tree_before(state)
    await assert_write_gate(state)
    await create_version_snapshot(state)
    await apply_rows(state)
    # Ускорение импорта (задача владельца 12.10.2026) — один batch-запрос
    # вместо построчного (см. docstring preload_planned_items_by_category в
    # feo_import_duplicates.py); ВЫЗЫВАЕТСЯ ЗДЕСЬ, ПОСЛЕ apply_rows (все
    # leaf.id из pending_lvl5_items уже реальные — find_or_create_category
    # всегда делает flush) и ДО finalize_lvl5_items/apply_collected_plan —
    # оба читают прогретый кеш через get_planned_items_for_category.
    await preload_planned_items_by_category(state)
    await finalize_lvl5_items(state)
    # Владелец, 22.09: комментарии из файла — ПОСЛЕ finalize_lvl5_items (там
    # плановые позиции получают реальный id, record_item_id заполняет
    # state.comment_item_ids) и ДО apply_collected_plan (комментарии
    # категорий не зависят от collected_plan, порядок между ними не важен —
    # но раньше означает, что счётчик comments_created уже готов к отчёту).
    await apply_feo_comments(state)
    await apply_collected_plan(state)
    await build_unmatched_report(state)
    await remap_and_prune(state)

    # Журнал ФЭО (волна 2) — счётчики прогона. Правило №6: те же числа, что
    # уже посчитал импорт и отдаёт в ответе ниже (state.created/updated/
    # skipped/comments_created/len(state.warnings)), НЕ пересчитываем заново.
    if state.import_run_id is not None:
        from datetime import datetime, timezone
        from app.models.feo_import_run import FeoImportRun
        _run = await db.get(FeoImportRun, state.import_run_id)
        if _run is not None:
            _run.finished_at = datetime.now(timezone.utc)
            _run.created_count = state.created
            _run.updated_count = state.updated
            _run.skipped_count = state.skipped
            _run.comments_created = state.comments_created
            _run.warnings_count = len(state.warnings)

    if dry_run:
        await db.rollback()
    else:
        await db.commit()

    # Схлопываем одинаковые предупреждения по ключу (kind, name, message-без-суффикса)
    # Сохраняем номер строки первого вхождения и порядок появления
    _seen: dict[tuple, int] = {}   # ключ → индекс в _dedup_warnings
    _dedup_counts: list[int] = []
    _dedup_warnings: list[dict] = []
    for w in state.warnings:
        key = (w.get("kind"), w.get("name"), w.get("message"))
        if key in _seen:
            _dedup_counts[_seen[key]] += 1
        else:
            _seen[key] = len(_dedup_warnings)
            _dedup_warnings.append(dict(w))
            _dedup_counts.append(1)
    for i, cnt in enumerate(_dedup_counts):
        if cnt > 1:
            _dedup_warnings[i]["message"] = _dedup_warnings[i]["message"] + f" (строк: {cnt})"
    warnings = _dedup_warnings

    return {
        "created": state.created, "updated": state.updated, "skipped": state.skipped,
        "errors": state.errors, "warnings": warnings,
        "created_details": state.created_details,
        "updated_details": state.updated_details, "skipped_details": state.skipped_details,
        "duplicate_groups": state.duplicate_groups,
        "budget_conflict_groups": state.budget_conflict_groups,
        "category_sum_conflict_groups": state.category_sum_conflict_groups,
        "item_type_conflicts": state.item_type_conflicts,
        "comments_created": state.comments_created,
        "dry_run": dry_run,
        "unmatched": state.unmatched,
        "new_paths": state.new_paths,
        "deleted_count": state.deleted_count,
        "relinked_count": state.relinked_count,
        "deleted_details": state.deleted_details,
        "remap_applied": state.remap_applied,
        "remap_aborted_reason": state.remap_aborted_reason,
        "version_created": state.version_created,
        "deletes_applied": bool(apply_remap),
    }
