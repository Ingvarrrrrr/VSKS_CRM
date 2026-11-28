// feoImportHelpers.ts — вспомогательные функции, типы и маппинги для мастера ФЭО
// Вынесено из useFeoImport.ts для соблюдения Правила №5 (< 500 строк).

import type { FeoWarning } from './types'

export function feoWarnKindLabel(kind: string): string {
  const labels: Record<string, string> = {
    level_gap: 'Пропущенный уровень поднят выше',
    level_duplicate: 'Одинаковые уровни склеены в один узел',
    sum_mismatch: 'Сумма не совпадает с кол-во × цена',
    sum_without_qty: 'Сумма задана без количества',
    parent_sum_mismatch: 'Бюджет родителя ≠ сумма дочерних',
    level_name_in_number_column: 'Название уровня стояло в числовой колонке',
    item_promoted_to_level2: 'Плановая позиция без уровней — создана направлением',
    item_type_unknown: 'Не распознано значение «товар/услуга/работа»',
    column_shift: 'Похоже, колонки сдвинуты — число попало не в ту колонку',
    group_plan_ignored: 'План строки не записан — у категории есть подкатегории',
    plan_vs_items_mismatch: 'План строки не совпадает с суммой плановых позиций',
    plan_skipped_has_items: 'План строки не записан — у категории уже есть позиции',
    subsidy_name_ignored: 'Субсидия из файла проигнорирована — импорт идёт в открытую',
    amount_without_level2: 'Сумма указана, но не заполнен Уровень 2 — строка пропущена',
    duplicate_group_merged: 'Дублирующиеся позиции объединены по вашему выбору',
    budget_overwritten_by_row: 'Сумма по ФЭО узла задана несколькими строками — учтена последняя',
    category_sum_replaced_by_items: 'Взята сумма позиций вместо собственной суммы категории — по вашему выбору',
    item_type_from_catalog: 'Товар/услуга взяты из каталога',
    item_type_conflict_unresolved: 'Товар/услуга расходятся с каталогом — решение не выбрано, взято из файла',
    item_promoted_needs_review: 'Разберите вручную: позиция ниже используется как подраздел',
    item_name_used_as_level: 'Разберите вручную: позиция лежит под чужим подразделом',
    item_promoted_to_level: 'Плановая позиция стала подразделом',
    missing_level_hint: 'Похоже, забыт уровень подкатегории',
  }
  return labels[kind] ?? kind
}

export function feoWarnSubtitle(w: FeoWarning): string {
  return w.row != null ? `Стр. ${w.row} — ${w.message}` : w.message
}

const FEO_WARN_ALERT_KINDS = new Set(['item_promoted_needs_review', 'item_name_used_as_level'])

export function feoWarnKindIsAlert(kind: string): boolean {
  return FEO_WARN_ALERT_KINDS.has(kind)
}

export function feoWarnKinds(warnings: FeoWarning[] | undefined | null): string[] {
  const seen: string[] = []
  for (const w of warnings || []) {
    if (!seen.includes(w.kind)) seen.push(w.kind)
  }
  const alerts = seen.filter(k => feoWarnKindIsAlert(k))
  const rest = seen.filter(k => !feoWarnKindIsAlert(k))
  return [...alerts, ...rest]
}

export const FEO_TARGET_FIELDS = [
  { value: 'subsidy',  title: 'Субсидия (название)',                          required: true },
  { value: 'lvl2',     title: 'Уровень 2',                                    required: true },
  { value: 'lvl3',          title: 'Уровень 3',                               required: false },
  { value: 'lvl4',          title: 'Уровень 4',                               required: false },
  { value: 'lvl4b',         title: 'Уровень 5',                               required: false },
  { value: 'lvl5',          title: 'Наименование позиции',                     required: false },
  { value: 'item_type',       title: 'Тип позиции (Товар/Услуга)',             required: false },
  { value: 'row_feo_qty',     title: 'Количество по ФЭО',                        required: false },
  { value: 'row_feo_unit',    title: 'Ед. изм. по ФЭО',                          required: false },
  { value: 'row_feo_price',   title: 'Цена за ед. по ФЭО',                       required: false },
  { value: 'row_feo_sum',     title: 'Сумма по ФЭО',                             required: false },
  { value: 'row_plan_qty',    title: 'Плановое количество',                      required: false },
  { value: 'row_plan_unit',   title: 'Ед. изм.',                                 required: false },
  { value: 'row_plan_price',  title: 'Плановая цена за ед.',                     required: false },
  { value: 'row_plan_sum',    title: 'Плановая сумма',                           required: false },
  { value: 'code',     title: 'Код',                                        required: false },
  { value: 'appendix', title: 'Приложение',                                 required: false },
  { value: 'active',   title: 'Активна',                                    required: false },
  { value: 'budget',   title: 'Финансирование (устар., можно не заполнять)', required: false },
  { value: 'comment',  title: 'Комментарий',                                 required: false },
  { value: 'need_level', title: 'Нужность',                                  required: false },
  { value: 'fact_status',       title: 'Правильный статус',          required: false, group: 'fact' },
  { value: 'fact_qty',          title: 'Фактическое количество',     required: false, group: 'fact' },
  { value: 'fact_price',        title: 'Фактическая цена за ед.',    required: false, group: 'fact' },
  { value: 'fact_amount',       title: 'Фактическая сумма',          required: false, group: 'fact' },
  { value: 'fact_paid',         title: 'Оплачено в деньгах',         required: false, group: 'fact' },
  { value: 'fact_advance',      title: 'Аванс (да/нет)',             required: false, group: 'fact' },
  { value: 'fact_contracted',   title: 'Законтрактовано',            required: false, group: 'fact' },
  { value: 'fact_supplier',     title: 'Контрагент',                 required: false, group: 'fact' },
  { value: 'fact_purchase_no',  title: 'Номер закупки',              required: false, group: 'fact' },
]

export const FEO_TO_FACT_FIELD_MAP: Record<string, string> = {
  lvl2: 'path_l2', lvl3: 'path_l3', lvl4: 'path_l4', lvl4b: 'path_l5',
  lvl5: 'plan_item_name', item_type: 'item_type',
  row_plan_qty: 'plan_qty', row_plan_unit: 'unit', row_plan_price: 'plan_price', row_plan_sum: 'plan_amount',
  row_feo_qty: 'plan_qty', row_feo_unit: 'unit', row_feo_price: 'plan_price', row_feo_sum: 'plan_amount',
  comment: 'comment',
  fact_status: 'status_raw', fact_qty: 'fact_qty', fact_price: 'fact_price', fact_amount: 'fact_amount',
  fact_paid: 'paid', fact_advance: 'advance', fact_contracted: 'contracted', fact_supplier: 'supplier', fact_purchase_no: 'purchase_no',
}

export function feoPluralRu(n: number, forms: [string, string, string]): string {
  const mod10 = n % 10
  const mod100 = n % 100
  if (mod10 === 1 && mod100 !== 11) return forms[0]
  if ([2, 3, 4].includes(mod10) && ![12, 13, 14].includes(mod100)) return forms[1]
  return forms[2]
}
