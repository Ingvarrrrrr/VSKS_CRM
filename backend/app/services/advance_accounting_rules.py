"""Справочники правил, токенизации и совместимости кодов ОКПД2/КОСГУ/счетов для авансовых отчётов."""
from __future__ import annotations

import re
from typing import Any, Optional, Sequence

from app.services.accounting_codes_catalog import KOSGU_BY_CODE

_TOKEN_RE = re.compile(r"[а-яёa-z0-9-]+", re.IGNORECASE)

# Стоп-слова, которые никогда не должны участвовать в поиске по okpd2_codes.name
RU_STOP_WORDS: frozenset[str] = frozenset({
    "для", "при", "под", "над", "без", "про", "или", "либо", "как", "что",
    "через", "после", "перед", "между", "около", "вдоль", "внутри", "кроме",
    "вместо", "ради", "так", "это", "все", "всё", "вся", "всех", "его",
    "них", "свой", "свои", "наш", "ваш", "один", "два", "три", "штук",
    "штука", "упак", "упаковка", "комплект", "набор", "артикул", "модель",
    "цвет", "черный", "чёрный", "белый", "красный", "синий", "серый",
    "зеленый", "зелёный", "новый", "новая", "новые", "прочие", "прочая",
    "товар", "услуга", "интернет", "решения", "ооо", "пао", "зао", "оао",
    "ozon", "wildberries", "green", "keeper", "auto", "pro", "max", "plus",
    "mini", "авто", "автомобиля", "автомобилей", "автомобильный",
})

# Слишком общие слова (не должны участвовать в SQL LIKE-поиске ОКПД2)
OKPD2_GENERIC_WORDS: frozenset[str] = frozenset({
    "устройство", "устройства", "устройств", "прибор", "приборы", "прибора",
    "аппарат", "аппараты", "изделие", "изделия", "средство", "средства",
    "оборудование", "система", "системы", "портативное", "портативный",
    "универсальный", "универсальная", "многофункциональный",
    "обработк", "обработка", "обработки", "обработке", "обработку", "обработкой",
    "выдач", "выдача", "выдачи", "выдаче", "выдачу",
    "пункт", "пункта", "пункте", "пункты", "пунктов",
    "заказ", "заказа", "заказе", "заказу", "заказов", "заказы",
    "аванс", "аванса", "накладн", "накладная", "накладной", "накладную", "накладных",
})

_OKPD2_GENERIC_PREFIXES: tuple[str, ...] = ("обработк", "выдач", "пункт", "заказ", "накладн")

# Правила детерминированного подбора (порядок: специфичные -> общие).
# Поля: (kind: "goods"|"service", triggers, kosgu, debit_account, okpd2_prefixes, okpd2_terms)
_HEURISTIC_RULES: list[tuple[str, tuple[str, ...], str, str, tuple[str, ...], tuple[str, ...]]] = [
    (
        "goods",
        ("бензин", "дизель", "топлив", "соляр", "гсм", "аи-92", "аи-95", "аи-98", "аи-100", "аи92", "аи95", "масло моторн", "нефтепродукт"),
        "343", "10.03", ("19.20",), ("бензин", "топливо", "нефтепродукты"),
    ),
    (
        "goods",
        ("аптеч", "бинт", "пластыр", "антисептик", "лекарств", "перекис", "таблет", "жгут", "маска медицин"),
        "341", "10.01", ("21.20", "21.10", "32.50"), ("лекарствен", "перевязоч", "медицин"),
    ),
    (
        "goods",
        ("вода питьев", "вода бутилир", "бутилир", "кофе", "чай", "печень", "сахар", "продукты питан", "хлеб", "сок", "молоко", "конфет"),
        "342", "10.01", ("11.07", "10.8", "10.7", "10.5"), ("вода", "пищевые", "продукты"),
    ),
    (
        "goods",
        ("пусков", "пуско-заряд", "пускозаряд", "бустер", "зарядн", "компрессор", "аккумулятор", "автокомпрессор"),
        "346", "10.09", ("29.31.22", "27.20.21", "27.20.23", "28.13.2", "27.11.5"), ("стартер", "электрическ", "аккумулятор", "компрессор"),
    ),
    (
        "goods",
        ("стеклоочист", "дворник", "восстановител", "точилк", "запчаст", "автозапчаст", "фильтр масл", "фильтр воздуш", "фильтр салон", "фильтр топлив", "колодк", "свеч зажиг", "ремень", "шины", "автошин", "покрышк", "домкрат", "трос буксир"),
        "346", "10.05", ("29.31.23", "29.32.30", "25.73.30"), ("стеклоочистител", "принадлежност", "автотранспорт", "инструмент"),
    ),
    (
        "goods",
        ("инструмент", "отвертк", "молоток", "пассатиж", "плоскогуб", "ключ гаеч", "рулетк", "сверл", "напильник"),
        "346", "10.09", ("25.73",), ("инструмент", "ручной"),
    ),
    (
        "goods",
        ("насос",),
        "346", "10.09", ("28.13.1", "28.13"), ("насосы", "жидкостей"),
    ),
    (
        "goods",
        ("краск", "кист", "гвозд", "шуруп", "саморез", "цемент", "доск", "провод", "кабел", "розетк", "выключат", "герметик", "труб", "фитинг", "строительн"),
        "344", "10.08", ("20.30", "25.94", "27.32", "27.33", "23.51"), ("краски", "строительн", "материалы"),
    ),
    (
        "goods",
        ("футболк", "куртк", "спецодежд", "жилет", "перчат", "полотен", "белье", "плед", "флаг", "одежд", "обув", "кепк", "формен"),
        "345", "10.10", ("14.1", "13.9", "15.20"), ("одежда", "текстильн", "белье"),
    ),
    (
        "goods",
        ("ноутбук", "компьютер", "принтер", "мфу", "монитор", "сервер", "телевизор", "проектор", "генератор", "радиостанц", "кресл", "шкаф", "стол"),
        "310", "08.04", ("26.20", "26.40", "27.11", "26.30", "31.01"), ("компьютер", "оборудован", "мебель"),
    ),
    (
        "goods",
        ("пакет", "однораз", "салфет", "стаканчик", "тарелк", "вилка однораз"),
        "349", "10.06", ("22.22", "17.22"), ("упаковоч", "пластмасс", "бумажн"),
    ),
    (
        "goods",
        ("бумаг", "ручк", "карандаш", "маркер", "папк", "файл", "скреп", "тетрад", "блокнот", "конверт", "картридж", "тонер", "мыло", "порошок", "моющ", "батарей", "лампоч", "скотч", "клей", "канц", "щетк"),
        "346", "10.06", ("17.12", "17.23", "22.29", "20.41", "27.20", "27.40"), ("бумага", "канцелярск", "принадлежност"),
    ),
    (
        "service",
        ("обработка заказ", "обработке заказ", "обработки заказ", "обработк заказ", "пункт выдач", "пункте выдач", "пункта выдач", "выдача заказ", "выдачи заказ", "выдаче заказ"),
        "226", "26", ("53.20", "52.29"), ("курьерск", "рассортировк", "экспедирован", "почтов", "доставке"),
    ),
    (
        "service",
        ("аванс по накладн", "по накладн", "накладной №", "накладная №"),
        "222", "26", ("53.20", "52.29"), ("курьерск", "экспедирован", "почтов", "доставке"),
    ),
    (
        "service",
        ("доставк", "курьер", "пересыл", "почтов", "грузоперевоз", "перевоз", "транспортн", "проезд", "билет", "авиабилет", "ж/д билет", "жд билет", "такси", "трансфер", "парков"),
        "222", "26", ("53.20", "49.41", "49.39", "49.32"), ("курьерск", "доставке", "перевозк", "почтов"),
    ),
    (
        "service",
        ("услуги связ", "мобильн связ", "сим-карт", "тариф", "телефонн связ", "доступ в интернет", "интернет-связ"),
        "221", "26", ("61.10", "61.20", "61.90"), ("телекоммуникац", "связи"),
    ),
    (
        "service",
        ("коммунальн", "электроэнерг", "водоснабж", "отоплен", "теплоэнерг"),
        "223", "26", ("35.1", "35.3", "36.0"), ("электроэнерг", "коммунальн"),
    ),
    (
        "service",
        ("аренд", "наем", "наём"),
        "224", "26", ("68.20", "77.1", "77.3"), ("аренда", "лизинг"),
    ),
    (
        "service",
        ("ремонт", "шиномонтаж", "мойк", "диагностик", "техобслуж", "обслуживан", "заправка картридж", "уборк", "клининг"),
        "225", "26", ("45.20", "95.1", "95.2", "81.2"), ("ремонт", "обслуживан"),
    ),
    (
        "service",
        ("страхован", "осаго", "каско", "полис"),
        "227", "76.09", ("65.1",), ("страхован",),
    ),
    (
        "service",
        ("проживан", "гостиниц", "отел", "хостел", "размещен", "ночлег"),
        "226", "26", ("55.10", "55.20"), ("гостиниц", "проживан"),
    ),
    (
        "service",
        ("печать", "полиграф", "баннер", "буклет", "листовк", "типограф", "монтаж", "настройк", "оформлен", "консультац", "подписк", "комисси", "услуг"),
        "226", "26", ("18.1", "58.1", "63.1", "74.", "82."), ("полиграф", "типограф", "консультац"),
    ),
]


def norm_ru(text: Optional[str]) -> str:
    return " ".join((text or "").strip().lower().replace("ё", "е").split())


def tokenize_ru(text: Optional[str], *, min_len: int = 4, keep_stopwords: bool = False) -> list[str]:
    """Разбивает текст на очищенные лексические токены (без знаков препинания и чистых чисел)."""
    clean = norm_ru(text)
    out: list[str] = []
    for raw in _TOKEN_RE.findall(clean):
        tok = raw.strip("-")
        if len(tok) < min_len:
            continue
        if tok.isdigit() or re.fullmatch(r"\d+[а-яa-z]?", tok):
            continue
        if not keep_stopwords and tok in RU_STOP_WORDS:
            continue
        if tok not in out:
            out.append(tok)
    return out


def stem_ru(token: str) -> str:
    clean = (token or "").lower().replace("ё", "е")
    if len(clean) >= 7:
        return clean[:6]
    if len(clean) >= 5:
        return clean[:5]
    return clean


def _matches_trigger(lowered_text: str, trigger: str) -> bool:
    t = trigger.lower().replace("ё", "е")
    if " " in t:
        return bool(re.search(rf"(?<![а-яa-z0-9]){re.escape(t)}", lowered_text))
    return bool(re.search(rf"(?<![а-яa-z0-9]){re.escape(t)}", lowered_text))


def is_generic_okpd2_token(token: str) -> bool:
    """Проверяет, является ли токен слишком общим для SQL LIKE-поиска ОКПД2."""
    t = (token or "").strip().lower().replace("ё", "е")
    if not t:
        return True
    return (
        t in OKPD2_GENERIC_WORDS
        or stem_ru(t) in OKPD2_GENERIC_WORDS
        or t.startswith(_OKPD2_GENERIC_PREFIXES)
    )


def heuristic_codes(
    item_name: str, item_kind: str,
) -> tuple[str, str, tuple[str, ...], tuple[str, ...]]:
    """Детерминированный подбор: (kosgu_code, debit_account, okpd2_prefixes, okpd2_terms)."""
    lowered = norm_ru(item_name)
    for rule_kind, triggers, kosgu, debit, prefixes, terms in _HEURISTIC_RULES:
        if rule_kind != item_kind:
            continue
        if "насос" in triggers and _matches_trigger(lowered, "труб"):
            continue
        if any(_matches_trigger(lowered, trig) for trig in triggers):
            return kosgu, debit, prefixes, terms

    specific = [t for t in tokenize_ru(lowered) if not is_generic_okpd2_token(t)][:3]
    if item_kind == "service":
        return "226", "26", (), tuple(specific)
    return "346", "10.06", (), tuple(specific)


def is_kosgu_compatible_with_kind(kosgu_code: Optional[str], item_kind: str) -> bool:
    """Строгая консистентность: Товар -> 310/34x, Услуга -> 2xx/35x."""
    if not kosgu_code or kosgu_code not in KOSGU_BY_CODE:
        return False
    row_type = KOSGU_BY_CODE[kosgu_code]["item_type"]
    if item_kind == "goods":
        return row_type == "goods"
    if item_kind == "service":
        return row_type == "service"
    return True


AGRO_FOREST_PREFIXES = ("01.", "02.", "03.")
_AGRO_TOKENS = frozenset({
    "зерн", "пшениц", "ячмен", "кукуруз", "боб", "соев", "семен", "растен",
    "овощ", "фрукт", "скот", "молок", "мяс", "рыб", "бревн", "древесин",
    "лес", "саженц", "посев", "корм", "удобрен", "сельскохоз",
})
_NOISE_OKPD2_RE = re.compile(
    r"ускорител|заряжен\w*\s+частиц|радиацион|радионуклид|синхротр|циклотр|бетатр|микротр|"
    r"элементарн\w*\s+частиц|ионизирующ|никотинсодержащ|судов\w*\b|морск\w*\b|аэродром|"
    r"самолет|вертолет|ракетн|ядерн|шахтн|буров\w*\b|скважин|нефтян|тепловоз|локомотив|железнодорож",
    re.IGNORECASE,
)
_FOOD_WATER_DELIVERY_RE = re.compile(r"доставк\w*\s+еды|питьевой\s+воды|на\s+дом", re.IGNORECASE)
_ITEM_FOOD_WATER_RE = re.compile(r"\b(?:ед[аыу]|пицц|обед|завтрак|ужин|вод[аыу])\b", re.IGNORECASE)


def has_agro_context(item_name: str) -> bool:
    low = norm_ru(item_name)
    return any(tok in low for tok in _AGRO_TOKENS)


def is_okpd2_sane_for_item(code: str, name: str, item_name: str, item_kind: str) -> bool:
    """Отсекает с/х бобы/бревна, ускорители частиц (27.90.11), судовую/авиационную экзотику."""
    if code.startswith(AGRO_FOREST_PREFIXES) and not has_agro_context(item_name):
        return False
    q_low = norm_ru(item_name)
    if code.startswith("27.90.11") and not any(
        k in q_low for k in ("ускорит", "радиац", "синхротр", "циклотр", "ядерн", "аэродром")
    ):
        return False
    low_name = norm_ru(name)
    if _NOISE_OKPD2_RE.search(low_name) and not _NOISE_OKPD2_RE.search(q_low):
        return False
    if item_kind == "goods" and low_name.startswith(("услуги ", "работы ")):
        return False
    if "насос" in q_low and "труб" not in q_low and low_name.startswith("трубы "):
        return False
    return True


def rank_okpd2_pool(
    sane_pool: list[Any],
    item_name: str,
    item_kind: str,
    head_stems: Sequence[str],
    all_name_stems: Sequence[str],
    rule_stems: Sequence[str],
    prefix_hints: Sequence[str],
    llm_okpd2_hint: Optional[str],
    *,
    embedder_mod: Any = None,
    embedder_active: bool = False,
    limit: int = 15,
) -> tuple[list[tuple[Any, float]], bool]:
    """Ранжирует отфильтрованный пул ОКПД2 локальным МТС-эмбеддером или лексическим fallback."""
    if not sane_pool:
        return [], False
    if any(len(r.code) > 5 for r in sane_pool):
        sane_pool = [r for r in sane_pool if len(r.code) > 5]

    name_stem_set = set(all_name_stems)
    head_stem_set = set(head_stems)
    rule_stem_set = set(rule_stems)
    item_has_food = bool(_ITEM_FOOD_WATER_RE.search(norm_ru(item_name)))

    def _lex_stats(row: Any) -> tuple[float, float, float]:
        row_tokens = tokenize_ru(row.name, min_len=4, keep_stopwords=False)
        row_stems = {stem_ru(t) for t in row_tokens}
        row_low = norm_ru(row.name)
        head_hits = sum(1 for st in head_stem_set if st in row_stems or st in row_low)
        name_hits = sum(1 for st in name_stem_set if st in row_stems or st in row_low)
        rule_hits = sum(1 for st in rule_stem_set if st in row_stems or st in row_low)
        pref_bonus = 0.0
        for idx, pref in enumerate(prefix_hints):
            if row.code.startswith(pref):
                pref_bonus = max(pref_bonus, 6.0 - idx * 0.6)
        if llm_okpd2_hint and row.code.startswith(llm_okpd2_hint.split(".")[0]):
            pref_bonus = max(pref_bonus, 2.0)
        lex_raw = head_hits * 4.0 + name_hits * 2.5 + rule_hits * 2.0 + pref_bonus
        penalty = 1.0 if (item_kind == "service" and not item_has_food and _FOOD_WATER_DELIVERY_RE.search(row_low)) else 0.0
        return lex_raw, pref_bonus, penalty

    sane_pool.sort(key=lambda r: (-_lex_stats(r)[0], -len(r.code), r.code))
    top_pool = sane_pool[:150]

    if embedder_active and embedder_mod is not None:
        vecs = embedder_mod.embed_texts([item_name] + [r.name for r in top_pool])
        q_vec, c_vecs = vecs[0], vecs[1:]
        use_center = len(top_pool) >= 6 and bool(q_vec)
        if use_center:
            dim = len(q_vec)
            mean_v = [sum(cv[d] for cv in c_vecs) / len(c_vecs) for d in range(dim)]
            q_cen = embedder_mod._center_and_normalize(q_vec, mean_v)
            c_cens = [embedder_mod._center_and_normalize(cv, mean_v) for cv in c_vecs]
        else:
            q_cen, c_cens = q_vec, c_vecs

        emb_scored: list[tuple[Any, float]] = []
        for idx_r, row in enumerate(top_pool):
            cos_raw = embedder_mod._cosine(q_vec, c_vecs[idx_r])
            if use_center:
                sem_norm = min(1.0, max(0.0, embedder_mod._cosine(q_cen, c_cens[idx_r])) / 0.50)
            else:
                sem_norm = max(0.0, min(1.0, (cos_raw - 0.92) / 0.08))
            _, pref_bonus, penalty = _lex_stats(row)
            row_low = norm_ru(row.name)
            matched_q = sum(1 for st in name_stem_set if st in row_low)
            lex_norm = min(1.0, matched_q / max(1, min(len(name_stem_set), 3)))
            rule_bonus = 0.08 if any(st in row_low for st in rule_stem_set) else 0.0
            pref_norm = 0.18 if pref_bonus >= 5.0 else (0.10 if pref_bonus > 0 else 0.0)
            svc_bonus = 0.05 if (item_kind == "service" and row_low.startswith(("услуги ", "работы "))) else 0.0
            score = (
                0.55 * sem_norm + 0.25 * lex_norm + pref_norm + rule_bonus + svc_bonus
                + min(len(row.code), 12) * 0.002 - (0.25 if penalty else 0.0)
            )
            emb_scored.append((row, score))
        emb_scored.sort(key=lambda pair: (-pair[1], pair[0].code))
        return emb_scored[:limit], True

    fb_scored: list[tuple[Any, float]] = []
    for row in top_pool:
        lex_raw, _, penalty = _lex_stats(row)
        score = lex_raw - penalty * 2.5
        if score <= 0:
            continue
        fb_scored.append((row, score + min(len(row.code), 12) * 0.05))
    fb_scored.sort(key=lambda pair: (-pair[1], pair[0].code))
    return fb_scored[:limit], False
