"""Единый источник типа позиции «товар/услуга/работа» (ПРАВИЛО №6, план
corrections-21-09.md, раздел W2 — решение владельца от 21.09: у плановой
позиции ФЭО обязано быть поле «Тип», автозаполняемое из каталога, и при
осознанном выборе человека тип обязан переноситься обратно в товар каталога).

Вынесено из app/routers/feo_planned_items.py (там normalize_item_type жил
раньше и использовался И для FeoPlannedItem.item_type, И как единственный
нормализатор для импорта ФЭО/сверки item_type_split) — теперь это ЕДИНАЯ
точка для обоих потребителей:
  - FeoPlannedItem.item_type (models/feo_planned_item.py) — тип плановой
    позиции, вводится вручную или через импорт ФЭО;
  - Product.item_kind (models/product.py) — тип товара каталога, тот же
    набор значений (раньше комментарий на колонке ограничивал его до
    «товар»/«услуга» — по факту нигде не валидировался, и «работа» проходит
    так же свободно, как и два других значения).

app.routers.feo_planned_items ПРОДОЛЖАЕТ экспортировать имя
`normalize_item_type` (реэкспорт из этого модуля) — другие файлы, которые
импортируют его оттуда (app/services/feo_import_apply.py,
app/services/item_type_split.py), трогать не нужно.
"""
import re as _re
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product import Product
from app.models.feo_planned_item import FeoPlannedItem
from app.services.product_catalog_match import normalize_product_name, _sql_normalized_name_expr

# Единственный источник допустимых значений — FeoPlannedItem.item_type и
# Product.item_kind используют РОВНО этот набор, нигде не дублируется.
ITEM_TYPES: tuple[str, ...] = ("товар", "услуга", "работа")


def normalize_item_type(v: Optional[str]) -> Optional[str]:
    """Признак «Товар/Услуга/Работа» — приводит свободный ввод (в т.ч. импорт
    ФЭО и шаблон импорта каталога) к одному из трёх нижнерегистрных значений
    ITEM_TYPES, как в purchase_items.item_type/wish_items.item_type. Пусто/
    непонятное значение → None (поле необязательное)."""
    if not v:
        return None
    s = str(v).strip().lower()
    if not s:
        return None
    if s.startswith("тов"):
        return "товар"
    if s.startswith("усл"):
        return "услуга"
    if s.startswith("раб"):
        return "работа"
    return None


def derive_purchase_item_type(items, wish=None, contract_form: Optional[str] = None) -> Optional[str]:
    """Единый источник типа закупки (`Purchase.item_type`: 'товар' | 'услуга' | 'mixed' | None).

    Опирается на `normalize_item_type` и `item_type_split.kind_of` (ПРАВИЛО №6):
    - все типизированные позиции товары -> 'товар';
    - все типизированные позиции услуги/работы -> 'услуга';
    - есть и товары, и услуги/работы -> 'mixed';
    - если у позиций нет типов -> fallback на `wish.category` или `contract_form`
      (`goods_single` -> 'товар', сервисные/ремонтные/ГПХ формы -> 'услуга').
    """
    from app.services.item_type_split import KIND_GOODS, KIND_SERVICES, kind_of

    has_goods = False
    has_services = False
    for it in items or ():
        raw_type = it.get("item_type") if isinstance(it, dict) else getattr(it, "item_type", None)
        k = kind_of(raw_type)
        if k == KIND_GOODS:
            has_goods = True
        elif k == KIND_SERVICES:
            has_services = True

    if has_goods and has_services:
        return "mixed"
    if has_goods:
        return "товар"
    if has_services:
        return "услуга"

    if wish is not None:
        cat_type = normalize_item_type(getattr(wish, "category", None))
        if cat_type == "товар":
            return "товар"
        if cat_type in ("услуга", "работа"):
            return "услуга"
        if contract_form is None:
            contract_form = getattr(wish, "contract_form", None)

    if contract_form:
        cf = str(contract_form).strip()
        if cf == "goods_single":
            return "товар"
        if cf.startswith("services") or cf.startswith("repair") or cf.startswith("gph_"):
            return "услуга"

    return None


async def apply_item_type_to_product(
    db: AsyncSession, product_id: Optional[int], item_type: Optional[str]
) -> bool:
    """Единственная точка записи Product.item_kind из плановой позиции ФЭО
    (владелец, 21.09, раздел W2): «если у товара каталога тип пуст/другой и
    пользователь задал тип — записать в товар каталога». Вызывается из
    create_planned_item/create_planned_items_bulk/update_planned_item
    (app/routers/feo_planned_items.py) при явном sync_product_kind=true —
    НЕ дублируется в каждой точке отдельной формулой (ПРАВИЛО №6).

    item_type ожидается уже нормализованным (см. normalize_item_type выше).
    Ничего не делает и возвращает False, если product_id/item_type не
    заданы, item_type не входит в ITEM_TYPES, товар не найден, либо
    item_kind товара УЖЕ равен переданному значению (нечего менять — не
    трогаем updated_at/прочие поля товара впустую).

    Не коммитит — коммит остаётся за вызывающим эндпоинтом (та же
    транзакция, что и запись самой плановой позиции)."""
    if not product_id or not item_type or item_type not in ITEM_TYPES:
        return False
    product = (
        await db.execute(select(Product).where(Product.id == product_id))
    ).scalar_one_or_none()
    if product is None:
        return False
    if product.item_kind == item_type:
        return False
    product.item_kind = item_type
    return True


def item_type_db_label(kind_or_type: Optional[str]) -> str:
    """Переводит ('service'|'goods'|'услуга'|'товар') в каноническое значение колонки item_type ('услуга'|'товар')."""
    s = (kind_or_type or "").strip().lower()
    if s in ("service", "services", "услуга", "работа"):
        return "работа" if s == "работа" else "услуга"
    norm = normalize_item_type(kind_or_type)
    if norm in ("услуга", "работа"):
        return norm
    return "товар"


_EXPLICIT_SERVICE_PREFIX_RE = _re.compile(
    r"^\s*(?:"
    r"услуг[аи]\b|курьерск\w*\s+доставк|доставк[аеиу]?\b|пересылк[аеиу]?\b|"
    r"транспортн\w*\s+услуг|грузоперевозк|перевозк[аеиу]\b|проезд\b|"
    r"авиабилет|ж/?д\s*билет|билет\b|проживани[еяю]|гостиниц|отел[ья]|хостел|"
    r"парковк[аеиу]\b|автомойк|мойк[аеиу]\b|шиномонтаж|аренд[аеу]\b|"
    r"комисси[яию]\b|страховани[еяю]|подписк[аеиу]\b|сервисн\w*\s+сбор|"
    r"монтаж\b|демонтаж\b|установк[аеиу]\s+(?:оборуд|программ|кондиц)|"
    r"настройк[аеиу]\b|обслуживани[еяю]\b|ремонт\b|консультаци[яию]\b|"
    r"утилизаци[яию]\b|организационн\w*\s+взнос|оргвзнос\b|"
    r"обработк[аеиу]\s+заказ|выдач[аеиу]\s+заказ|пункт\w*\s+выдач|"
    r"аванс(?:\s+по)?\s+накладн"
    r")",
    _re.IGNORECASE,
)

_EXPLICIT_SERVICE_WHOLE_RE = _re.compile(
    r"(?<![а-яёa-z0-9])(?:"
    r"услуг[аи]\s+связи|курьерск\w*\s+доставк\w*|транспортн\w*\s+услуг\w*|"
    r"авиабилет\w*|ж/?д\s*билет\w*|шиномонтаж\w*|сервисн\w*\s+сбор\w*|"
    r"обработк[аеиу]\s+заказ\w*|пункт\w*\s+выдач\w*|выдач[аеиу]\s+заказ\w*|"
    r"аванс(?:\s+по)?\s+накладн\w*|по\s+накладн\w*|оплат[аеу]\s+накладн\w*|"
    r"накладн(?:ая|ой|ую)\s*(?:№|n|#|от\s|\d)|^\s*накладн(?:ая|ой)\s*$"
    r")(?![а-яёa-z0-9])",
    _re.IGNORECASE,
)

_GOODS_HEAD_NOUN_RE = _re.compile(
    r"(?<![а-яёa-z0-9])(?:"
    r"восстановител\w*|инструмент\w*|точилк\w*|устройств\w*|прибор\w*|аппарат\w*|"
    r"набор\w*|комплект\w*|приспособлени\w*|станок\w*|ключ\w*|отвертк\w*|"
    r"щетк\w*|щёток|резинк\w*|чехол\w*|кабел\w*|провод\w*|зарядк\w*|бустер\w*|"
    r"компрессор\w*|аккумулятор\w*|подставк\w*|держател\w*|средств\w*\s+для|"
    r"материал\w*\s+для|оборудовани\w*\s+для|жидкост\w*|масл[оа]|смазк\w*"
    r")(?![а-яёa-z0-9])",
    _re.IGNORECASE,
)


def infer_item_type_from_name(name: Optional[str], current_type: Optional[str] = None) -> str:
    """Единая точка автоопределения типа позиции ('service' | 'goods') по названию.

    Явные услуги (доставка, курьерская доставка, пересылка, проезд, билет,
    проживание, гостиница, парковка, мойка, шиномонтаж, аренда, комиссия,
    страхование, услуги связи, подписка и т.д.) всегда возвращают 'service',
    даже если current_type ошибочно был 'goods'/'товар'.
    При этом товары-инструменты (например, «Восстановитель щеток...,
    инструмент для ремонта..., точилка...») не путаются с услугой ремонта.
    """
    raw = (name or "").strip().lower().replace("ё", "е")
    cur = (current_type or "").strip().lower()

    if raw:
        has_goods_head = bool(_GOODS_HEAD_NOUN_RE.search(raw))
        is_explicit_service = bool(_EXPLICIT_SERVICE_PREFIX_RE.search(raw)) or (
            not has_goods_head and bool(_EXPLICIT_SERVICE_WHOLE_RE.search(raw))
        )
        if is_explicit_service and not has_goods_head:
            return "service"
        if raw in ("доставка", "доставка товара", "доставка заказа", "пересылка", "проезд", "парковка", "мойка", "шиномонтаж", "аренда", "комиссия", "страхование", "подписка"):
            return "service"

    if cur in ("service", "services") or normalize_item_type(current_type) in ("услуга", "работа"):
        return "service"
    return "goods"


async def resolve_product_for_planned_item(
    db: AsyncSession, item: FeoPlannedItem
) -> Optional[int]:
    """Плановая позиция ФЭО не хранит product_id (транзитное поле запроса —
    см. докстринг FeoPlannedItemCreate.product_id, backend/app/schemas/feo.py).
    Инлайн-правка типа (useFeoLevel5ItemType.ts) и часть путей диалога правки
    не знают, из какого товара каталога эта позиция когда-то была создана —
    раньше это молча выключало синхронизацию (apply_item_type_to_product
    требует product_id). Здесь — попытка угадать товар БЕЗ гадания: только
    ТОЧНОЕ совпадение нормализованного имени, единая точка нормализации
    каталога (Правило №6) — app.services.product_catalog_match.normalize_product_name
    /_sql_normalized_name_expr, та же формула, что и у find_exact_product.
    НЕ переиспользует find_exact_product напрямую — тот при нескольких дублях
    с одинаковым именем молча выбирает один (pick_preferred, «предпочитает
    запись с ТЗ»); здесь по требованию владельца (21.09, W2) при неоднозначности
    (0 или 2+ совпадений) возвращается None — не трогаем чужой товар вслепую.

    Каталог общий (см. project_products_catalog_shared) — org_id НЕ фильтруется.
    Ничего не пишет и не коммитит — только подбирает id.
    """
    name = getattr(item, "name", None) if item is not None else None
    norm = normalize_product_name(name)
    if not norm:
        return None
    ids = (
        await db.execute(
            select(Product.id).where(_sql_normalized_name_expr() == norm)
        )
    ).scalars().all()
    if len(ids) != 1:
        return None
    return ids[0]
