"""Резолв путей к .docx-шаблонам и pre-render проверки/подсказки.

Зависит только от doc_types.py (константы) — вниз по иерархии модулей."""


import os
import re
from typing import Optional

from fastapi import HTTPException

from .doc_types import (
    TEMPLATES_DIR,
    SUBSIDY_TEMPLATES_DIR,
    RECEIPTS_TABLE_MARKER,
    DOC_TYPES,
    DOC_TYPE_FALLBACK_FILES,
    _PURCHASE_METHOD_LABELS,
    _COMPETITIVE_FORM_LABELS,
    PURCHASE_METHOD_REQUIRED_DOC_TYPES,
    VAT_RATE_PRINTED_DOC_TYPES,
    VAT_EXEMPTION_ARTICLE_NPD,
    VAT_EXEMPTION_ARTICLE_GPH_INDIVIDUAL,
    _GPH_INDIVIDUAL_CONTRACT_FORMS,
)


def _sanitize_subject(text: str, max_len: int = 50) -> str:
    """Очищает произвольный текст для использования в имени файла.

    Убирает управляющие символы, символы \\ / : * ? " < > | и переносы строк,
    схлопывает пробелы в «_», обрезает до max_len символов.
    """
    if not text:
        return ""
    cleaned = re.sub(r"[\x00-\x1f]+", "", text)
    cleaned = re.sub(r'[\\/:*?"<>|]+', "", cleaned)
    cleaned = re.sub(r'\s+', "_", cleaned.strip())
    return cleaned[:max_len].strip("._-")


def build_safe_docx_filename(
    filename_base: str,
    subject: str = "",
    suffix: str = "",
    max_len: int = 100,
) -> str:
    """Собирает безопасное имя .docx-файла (ПРАВИЛО №6: единый источник).

    Ограничивает общую длину (включая `.docx`) до `max_len` (по умолчанию 100),
    чтобы полный путь в Windows (C:\\Users\\...\\Downloads\\...) гарантированно
    укладывался в MAX_PATH (259 символов) и не вызывал отказ Word при открытии.
    """
    def _clean_part(val: str) -> str:
        s = (val or "").replace("/", "-")
        s = re.sub(r"[\x00-\x1f]+", "", s)
        s = re.sub(r'[\\/:*?"<>|]+', "", s)
        s = re.sub(r"\s+", "_", s.strip())
        return s.strip("._-")

    base = _clean_part(filename_base) or "Документ"
    tail_part = _clean_part(suffix)
    tail = f"_{tail_part}" if tail_part else ""
    subj = _sanitize_subject(subject, max_len=50)

    ext = ".docx"
    max_stem = max(20, max_len - len(ext))
    if subj:
        budget_for_subj = max_stem - len(base) - len(tail) - 1
        if budget_for_subj >= 8:
            subj_trimmed = subj[:budget_for_subj].strip("._-")
            stem = f"{base}_{subj_trimmed}{tail}" if subj_trimmed else f"{base}{tail}"
        else:
            stem = f"{base}{tail}"
    else:
        stem = f"{base}{tail}"

    if len(stem) > max_stem:
        stem = stem[:max_stem].strip("._-")
    return f"{stem or 'Документ'}{ext}"


def _insert_receipts_table_if_marker(
    doc,
    png_paths: list,
    *,
    cols: int = 2,
    col_width_cm: float = 8.0,
    img_width_cm: float = 7.5,
) -> bool:
    """Find paragraph containing RECEIPTS_TABLE_MARKER and replace it with
    a real 2-col docx table containing the receipt PNGs.

    Idempotent: if marker not present — no-op. If png_paths empty — marker
    is cleared but no table is inserted. Returns True if table was inserted.

    Why this exists: docxtpl InlineImage in a paragraph creates inline
    images that clip in narrow cells / overlap with surrounding text
    (Word renders very tall pictures behind subsequent paragraphs). A
    proper <w:tbl> with fixed col widths and an InlineShape inside each
    <w:tc> guarantees layout integrity.
    """
    from docx.shared import Cm as _Cm

    target_para = None
    for p in doc.paragraphs:
        if RECEIPTS_TABLE_MARKER in p.text:
            target_para = p
            break
    if target_para is None:
        return False

    if not png_paths:
        # marker present but no receipts — clear marker text and leave para
        for r in target_para.runs:
            if RECEIPTS_TABLE_MARKER in r.text:
                r.text = r.text.replace(RECEIPTS_TABLE_MARKER, "")
        return False

    rows = (len(png_paths) + cols - 1) // cols
    table = doc.add_table(rows=rows, cols=cols)
    table.autofit = False
    for row in table.rows:
        for c_idx in range(cols):
            row.cells[c_idx].width = _Cm(col_width_cm)

    for idx, png_path in enumerate(png_paths):
        r, c = divmod(idx, cols)
        cell = table.rows[r].cells[c]
        # Cell creation always gives one empty paragraph — clear its runs
        # then add the picture inside a fresh run.
        para = cell.paragraphs[0]
        for run in list(para.runs):
            run.text = ""
        para.add_run().add_picture(png_path, width=_Cm(img_width_cm))

    # Move the freshly appended table from end-of-doc to the marker location,
    # then delete the marker paragraph.
    target_xml = target_para._p
    table_xml = table._tbl
    target_xml.addnext(table_xml)
    target_xml.getparent().remove(target_xml)
    return True


def _subsidy_candidate_filenames(doc_type: str, template_file: str) -> list[str]:
    """Упорядоченный список имён файлов, которые ищутся в папке субсидии
    (uploads/templates/subsidies/<id>/) до отката на глобальные шаблоны:

      1) точное совпадение {doc_type}.docx (например, contract_goods_single.docx),
      2) базовый файл из DOC_TYPES[doc_type] (например, contract_tz.docx для tech_spec),
      3) цепочка фолбэков DOC_TYPE_FALLBACK_FILES внутри ТОЙ ЖЕ субсидии
         (например, contract_goods_single → contract.docx,
          contract_services_accommodation → contract_services.docx → contract.docx,
          tech_spec_contract → contract_tz.docx),
      4) симметричный подхват для общего слота субсидии: если запрошен общий
         'contract', а в субсидии загружен только contract_goods_single.docx
         или contract_services.docx (либо запрошен contract_tz/tech_spec, а
         загружен tech_spec_contract.docx) — берём загруженный шаблон субсидии,
         а не чужой глобальный.
    """
    candidates: list[str] = []

    def _add(fname: Optional[str]) -> None:
        if fname and fname not in candidates:
            candidates.append(fname)

    _add(f"{doc_type}.docx")
    _add(template_file)

    cur_key = doc_type
    for _ in range(4):
        fb_file = DOC_TYPE_FALLBACK_FILES.get(cur_key)
        if not fb_file:
            break
        _add(fb_file)
        next_key = fb_file[:-5] if fb_file.endswith(".docx") else fb_file
        if next_key == cur_key:
            break
        cur_key = next_key

    if doc_type == "contract":
        _add("contract_goods_single.docx")
        _add("contract_services.docx")
    elif doc_type in ("contract_tz", "tech_spec"):
        _add("tech_spec_contract.docx")

    return candidates


def _resolve_doc_template_path(doc_type: str, subsidy_id: Optional[int]) -> tuple[str, str, str]:
    """Резолвит путь к файлу шаблона doc_type с единым приоритетом:

      1) субсидийный override (uploads/templates/subsidies/<id>/<doc_type>.docx),
      2) субсидийный fallback внутри той же субсидии (например, загруженный в
         слот «Договор» contract.docx используется для contract_goods_single /
         contract_services, если для них нет отдельного файла в субсидии;
         contract_tz.docx ↔ tech_spec_contract.docx),
      3) глобальный файл backend/templates/<doc_type>.docx,
      4) глобальный DOC_TYPE_FALLBACK_FILES[doc_type], если глобальный файл отсутствует.

    Используется и для основного документа, и для приклеиваемой методички / ТЗ —
    единственное место с этой логикой, чтобы приоритет «сначала субсидия,
    иначе глобальный» не разъезжался между местами вызова.

    Возвращает (template_path, template_file, filename_base). template_path
    может не существовать — вызывающий код обязан проверить os.path.exists.
    """
    template_file, filename_base = DOC_TYPES[doc_type]
    template_path = os.path.join(TEMPLATES_DIR, template_file)

    if not os.path.exists(template_path):
        fallback = DOC_TYPE_FALLBACK_FILES.get(doc_type)
        if fallback:
            fallback_path = os.path.join(TEMPLATES_DIR, fallback)
            if os.path.exists(fallback_path):
                template_path = fallback_path
                template_file = fallback

    if subsidy_id:
        subsidy_dir = os.path.join(SUBSIDY_TEMPLATES_DIR, "subsidies", str(subsidy_id))
        for cand_file in _subsidy_candidate_filenames(doc_type, DOC_TYPES[doc_type][0]):
            subsidy_template = os.path.join(subsidy_dir, cand_file)
            if os.path.exists(subsidy_template):
                template_path = subsidy_template
                break

    return template_path, template_file, filename_base


def _purchase_method_label(p) -> str:
    """Подпись способа закупки для п.2 приказа/листа согласования.

    Если способ — конкурентная процедура и заполнена уточняющая форма
    (competitive_form), подписью становится конкретная форма («Запрос цен» /
    «Аукцион (редукцион)» / «Конкурс»), а не общее «Конкурсная процедура».
    Форма не выбрана — старое поведение (общая подпись способа).
    """
    method = p.purchase_method or ""
    if method == "competitive":
        form = getattr(p, "competitive_form", None)
        form_label = _COMPETITIVE_FORM_LABELS.get(form or "")
        if form_label:
            return form_label
    return _PURCHASE_METHOD_LABELS.get(method, method)


def _resolve_vat_exemption_basis(p) -> str:
    """Основание «НДС не облагается» — введённое человеком ИЛИ определённое
    автоматически по данным закупки. Возвращает "" если основания нет вовсе.

    Приоритет: то, что ввёл человек в поле «Статья НК РФ» (p.vat_exemption_article),
    ВСЕГДА побеждает автоподстановку — автоматика не имеет права затирать
    ручной ввод.

    Автоопределение — только для двух случаев, где основание системе уже
    известно из самих данных закупки:
      - контрагент — самозанятый (Contractor.org_type == 'Самозанятый',
        это уже существующий в проекте, поддерживаемый признак: его
        выставляют вручную в карточке контрагента и автоматически по ответу
        реестра ФНС npd.nalog.ru при проверке ИНН, см. contractors.py::
        _check_npd_status). ИНН длиной 12 цифр сюда НЕ годится — так же
        выглядит и ИП, у которого своего освобождения от НДС может не быть;
      - договор ГПХ с физлицом (Purchase.contract_form in
        _GPH_INDIVIDUAL_CONTRACT_FORMS) — физлицо не является плательщиком НДС.

    Для всех остальных контрагентов (юрлицо/ИП без явно введённой статьи)
    возвращает "" — вызывающий код (см. _require_vat_rate_for_doc) обязан
    расценивать это как «основание не указано» и отказать в генерации.
    """
    manual = (getattr(p, "vat_exemption_article", None) or "").strip()
    if manual:
        return manual
    contractor = getattr(p, "contractor", None)
    if contractor is not None and (getattr(contractor, "org_type", None) or "") == "Самозанятый":
        return VAT_EXEMPTION_ARTICLE_NPD
    if (getattr(p, "contract_form", None) or "") in _GPH_INDIVIDUAL_CONTRACT_FORMS:
        return VAT_EXEMPTION_ARTICLE_GPH_INDIVIDUAL
    return ""


def _require_vat_rate_for_doc(p, doc_type: str) -> None:
    """422, если документ печатает данные о НДС, а они противоречивы или не
    заполнены — единая проверка на оба случая (владелец, 2026-09-04, «вторая
    половина правила»):

      1) НДС облагается (vat_applicable=True), а ставка не указана — раньше
         тихо подставлялась как 20% (`p.vat_rate or 20`, тот же `or` заодно
         подменял и явный 0% на 20%). Ноль — валидная ставка и НЕ считается
         «не указана»; «не указана» — это None.
      2) НДС НЕ облагается (vat_applicable=False, в модели это ещё и default,
         см. Purchase.vat_applicable), а основание освобождения не указано и
         не может быть определено автоматически (см. _resolve_vat_exemption_basis).
         На проде это оказалось массовым: vat_applicable=False почти нигде не
         выставляли осознанно, а документ печатал «НДС не облагается» без
         всякого основания — то же самое «система придумывает за пользователя»,
         только не про ставку, а про сам факт освобождения.

    Оба случая — один и тот же принцип («система ничего не придумывает про
    НДС сама»), поэтому проверка одна, не заводим второй механизм — только
    расширяем эту функцию.

    Владелец (закупка РЕЕ-2026-00918, 2026-09-16): «проставил всем позициям
    5% вручную, но лист согласования требует основание "не облагается"» —
    режим Purchase.vat_mode == 'per_item' («НДС для каждой позиции») ставит
    ставку построчно в PurchaseItem.vat_rate, а эта проверка читала ТОЛЬКО
    шапку (vat_applicable/vat_rate/vat_exemption_article), которая в этом
    режиме не заполняется вовсе — документ отказывал с тем же кодом, что и
    при реально пустом НДС. Ветка на vat_mode ниже — та же самая проверка
    «система ничего не придумывает сама», просто источник данных другой.
    """
    if doc_type not in VAT_RATE_PRINTED_DOC_TYPES:
        return
    if (getattr(p, "vat_mode", None) or "uniform") == "per_item":
        _require_per_item_vat_rate_for_doc(p, doc_type)
        return
    if p.vat_applicable:
        if p.vat_rate is not None:
            return
        raise HTTPException(
            422,
            detail={
                "code": "VAT_RATE_REQUIRED",
                "message": "Не указана ставка НДС",
                "hint": (
                    "Закупка отмечена как облагаемая НДС, но ставка НДС не заполнена. "
                    "Система не вправе подставлять её сама — ставка НДС разная у "
                    "разных поставщиков и договоров, а не всегда 20%.\n\n"
                    "Откройте панель «Позиции закупки» и укажите ставку НДС: "
                    "0, 5, 7, 10, 20 или 22 % (5 и 7 % — для УСН с 2025 года) — "
                    "как указано у поставщика. Если НДС на самом деле не "
                    "облагается — выберите «Не облагается» и укажите статью НК РФ; "
                    "для самозанятых исполнителей и договоров ГПХ с физлицом "
                    "статья подставляется сама."
                ),
                "missing_fields": ["vat_rate"],
                "doc_type": doc_type,
            },
        )
    if _resolve_vat_exemption_basis(p):
        return
    raise HTTPException(
        422,
        detail={
            "code": "VAT_EXEMPTION_ARTICLE_REQUIRED",
            "message": "НДС отмечен как «не облагается», но не указано основание",
            "hint": _vat_exemption_missing_hint(p),
            "missing_fields": ["vat_exemption_article"],
            "doc_type": doc_type,
        },
    )


def _require_per_item_vat_rate_for_doc(p, doc_type: str) -> None:
    """Ветка _require_vat_rate_for_doc для Purchase.vat_mode == 'per_item'
    («НДС для каждой позиции») — ставка НДС не в шапке закупки, а построчно
    в PurchaseItem.vat_rate (см. Phase 26-U-3).

    Правило то же самое, что и у шапочной проверки («система ничего не
    придумывает про НДС сама»), просто на уровне позиции: у ВСЕХ позиций
    закупки должна быть заполнена своя ставка (в т.ч. «Без НДС» — см.
    комментарий у ItemsTableFlat.vue/ItemsCardsView.vue/ItemsTableStages.vue
    про VAT_RATE_OPTIONS). Пустых позиций (без названия) в расчёт не берём —
    им ставка не нужна.

    Владелец (30.09, авансовый ФАДМ_2026, много чеков): «ставки указаны с
    чеков, что меня просят заполнить? нет стрелочки» — позиция с нулевой
    ценой (напр. «SIM МТС» 0 ₽ — бонусная строка в чеке) попадала в missing
    наравне с обычными, хотя облагать НДС там физически нечего (тот же
    принцип, что у _item_vat_amount: pct<=0 → 0 НДС, price<=0 — аналогично
    «взять процент не с чего»). Требовать от человека выбрать ставку для
    такой строки — работа без смысла и без поля, на которое можно было бы
    показать стрелку. Позиции с price<=0 из missing исключаем; они всё равно
    не участвуют в _item_vat_amount/vat_amount_val ниже.

    Та же сессия (30.09), продолжение: «если из чека получены данные, что НДС
    нет — это не ошибка, это данные: ставка «без НДС»». Новые чеки пишут
    vat_rate='Без НДС' сразу при парсинге (receipts_parsing.py::
    _nds_code_to_rate_str), но позиции из чеков, сохранённые ДО этой правки,
    могли остаться с vat_rate=None — гейт не вправе требовать от человека
    «выбрать» ставку, которую уже сообщил чек. Позиция с заполненным
    receipt_id (пришла из чека) из missing исключается независимо от
    vat_rate — пустая ставка у такой позиции трактуется как «Без НДС» (см.
    backfill-миграцию purchase_items.vat_rate для receipt_id IS NOT NULL).
    Требовать явного выбора ставки имеет смысл только у позиций БЕЗ чека —
    там её действительно никто не вводил.

    detail["missing_items"] — конкретные позиции без ставки (id/num/name), а
    не только счётчик: чтобы фронт мог навести стрелку-указатель на КАЖДУЮ
    конкретную строку (см. DocErrorDialog.vue), а не на общий блок НДС.
    """
    all_items = list(getattr(p, "items", None) or [])
    named_items = [
        (idx, it) for idx, it in enumerate(all_items, start=1)
        if (getattr(it, "item_name", None) or "").strip()
    ]
    if not named_items:
        return
    missing = [
        (num, it) for num, it in named_items
        if not getattr(it, "vat_rate", None)
        and float(getattr(it, "total_price", None) or 0) > 0
        and not getattr(it, "receipt_id", None)
    ]
    if not missing:
        return
    n = len(missing)
    word = "позиции" if n == 1 else "позиций"
    raise HTTPException(
        422,
        detail={
            "code": "VAT_RATE_REQUIRED",
            "message": f"У {n} {word} не указана ставка НДС",
            "hint": (
                f"Режим «НДС для каждой позиции» — у {n} {word} в панели "
                "«Позиции закупки» не выбрана ставка. Укажите ставку 0, 5, 7, "
                "10, 20 или 22 % в строке позиции (5 и 7 % — для УСН с 2025 "
                "года), либо отметьте «Не облагается»; для самозанятых "
                "исполнителей и договоров ГПХ с физлицом основание "
                "освобождения подставляется само."
            ),
            "missing_fields": ["items.vat_rate"],
            "missing_items": [
                {
                    "id": getattr(it, "id", None),
                    "num": num,
                    "name": getattr(it, "item_name", None) or "",
                    "stage": "ТЗ",
                }
                for num, it in missing
            ],
            "doc_type": doc_type,
        },
    )


def _vat_exemption_missing_hint(p) -> str:
    """Текст подсказки для отказа VAT_EXEMPTION_ARTICLE_REQUIRED — единое
    место, используется и в _require_vat_rate_for_doc, и в per-doc проверке
    fabrikant_contract_project (см. render_fabrikant_package_files), чтобы
    формулировка не разъезжалась по двум местам.

    Владелец (2026-09-04): «человек должен из текста понять, что делать, а
    не искать» — если у контрагента закупки ИНН из 12 цифр, а тип не
    отмечен «Самозанятый», подсказка прямо называет вероятную причину и
    конкретное действие (карточка контрагента → «Проверить в реестре
    самозанятых»), а не просто «заполните поле».
    """
    parts = [
        "Закупка отмечена как НЕ облагаемая НДС, но основание освобождения "
        "не заполнено — система не вправе печатать «НДС не облагается» без "
        "основания. Для самозанятых исполнителей и договоров ГПХ с физлицом "
        "основание подставляется автоматически; для остальных — нужно указать "
        "его самим."
    ]
    contractor = getattr(p, "contractor", None)
    contractor_inn = (getattr(contractor, "inn", None) or "").strip() if contractor else ""
    contractor_org_type = (getattr(contractor, "org_type", None) or "").strip() if contractor else ""
    if len(contractor_inn) == 12 and contractor_org_type != "Самозанятый":
        parts.append(
            "У контрагента этой закупки ИНН из 12 цифр, а тип организации не "
            "отмечен как «Самозанятый» — это похоже на самозанятого или на ИП. "
            "Если это самозанятый: откройте карточку контрагента и нажмите "
            "«Проверить в реестре самозанятых» (или вручную выберите тип "
            "«Самозанятый» в поле «Форма организации») — основание для документа "
            "подставится само. Если это ИП на общей системе налогообложения — он "
            "вправе быть плательщиком НДС, тогда отметьте «Облагается НДС» и "
            "укажите ставку."
        )
    parts.append(
        "Выберите один из двух вариантов в карточке закупки:\n"
        "— укажите статью НК РФ, дающую освобождение от НДС, в поле «Статья НК РФ»;\n"
        "— либо отметьте «Облагается НДС» и заполните ставку (0, 10 или 20)."
    )
    return "\n\n".join(parts)


def _require_purchase_method_for_doc(p, doc_type: str) -> None:
    """422, если запрошен приказ о закупке/лист согласования, а способ закупки не выбран."""
    if doc_type not in PURCHASE_METHOD_REQUIRED_DOC_TYPES:
        return
    if p.purchase_method:
        return
    raise HTTPException(
        422,
        detail={
            "code": "PURCHASE_METHOD_REQUIRED",
            "message": "Не выбран способ закупки",
            "hint": (
                "Способ закупки — обязательный пункт приказа о закупке и листа "
                "согласования: без него документ считается недействительным. "
                "Откройте карточку закупки и заполните поле «Способ закупки». "
                "Если это конкурентная процедура, укажите ещё и её форму — "
                "запрос цен, аукцион или конкурс."
            ),
            "missing_fields": ["purchase_method"],
            "doc_type": doc_type,
        },
    )
