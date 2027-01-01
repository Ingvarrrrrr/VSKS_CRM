"""Сид и CRUD пошаговых 3D-ремонтов (2005 Mazda MX-5 Miata NB из iprotsiuk/garage и ТО УАЗ Патриот)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Set

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.user import User
from app.models.vehicle_library import VehicleLibraryModel, VehicleRepairGuide
from app.schemas.vehicle_library import (
    DemoMazdaOut,
    RepairGuideCreate,
    RepairGuideOut,
    RepairGuidePart,
    RepairGuideStep,
)
from app.services.vehicle_3d_models import build_vehicle_3d_url
from app.services.vehicle_library_storage import resolve_user_org_context

MAZDA_SOURCE_LABEL = "iprotsiuk/garage · 2005 Mazda MX-5 (NB)"
UAZ_SOURCE_LABEL = "Регламент ТО УАЗ Патриот"
VALID_GUIDE_CATEGORIES = {"fluids", "engine", "brakes", "electrical", "suspension", "body", "other"}
VALID_GUIDE_DIFFICULTIES = {"easy", "medium", "hard"}


def _s(
    no: int, title: str, instruction: str, zone_id: str, part_label: str,
    focus: List[float], cam: List[float], tools: List[str] | None = None,
    torque: str | None = None, warn: str | None = None, hide: bool = False,
) -> Dict[str, Any]:
    return {
        "step_no": no, "title": title, "instruction": instruction,
        "zone_id": zone_id, "part_label": part_label,
        "focus_point": focus, "camera_offset": cam,
        "tools": tools or [], "torque_nm": torque, "warning": warn, "hide_body": hide,
    }


def _p(name: str, num: str | None, qty: float, unit: str, note: str) -> Dict[str, Any]:
    return {"name": name, "part_number": num, "qty": qty, "unit": unit, "note": note}


MAZDA_NB_GUIDES: List[Dict[str, Any]] = [
    {
        "slug": "oil-change",
        "title": "Замена моторного масла и масляного фильтра",
        "category": "fluids",
        "difficulty": "easy",
        "estimated_minutes": 45,
        "summary": "Замена моторного масла 5W-20 (4.0 qt / ~3.8 л), фильтра B6Y1-14-3029A и шайбы сливной пробки 9956-41-400 (каждые 5 000 миль / ~8 000 км).",
        "source_label": MAZDA_SOURCE_LABEL,
        "tools": [
            "Подкатной домкрат и страховочные стойки",
            "Поддон для слива масла",
            "Головка 17 мм (или 19 мм) с трещоткой",
            "Съёмник масляного фильтра и динамометрический ключ",
            "Воронка, ветошь и фонарик",
        ],
        "parts": [
            _p("Моторное масло SAE 5W-20", "SAE 5W-20", 3.8, "л", "4.0 qt при замене с фильтром"),
            _p("Масляный фильтр", "B6Y1-14-3029A", 1, "шт", "Замена каждые 5 000 миль (~8 000 км)"),
            _p("Шайба сливной пробки 14 мм", "9956-41-400", 1, "шт", "Менять при каждой замене масла"),
        ],
        "steps": [
            _s(1, "Подъём передней части и снятие крышки горловины",
               "Установите переднюю ось на стойки, откройте капот. Открутите маслозаливную крышку против часовой стрелки и накройте горловину чистой ветошью.",
               "engine_top", "Маслозаливная крышка", [0.76, 0.56, 0.50], [1.5, 1.0, 1.6], ["Подкатной домкрат", "Страховочные стойки"]),
            _s(2, "Слив отработанного масла",
               "Установите поддон под картер. Головкой 17 мм (или 19 мм) выверните сливную пробку (резьба 14 мм, со стороны пассажира) и дайте маслу полностью стечь.",
               "underbody_oil_pan", "Сливная пробка поддона", [0.74, 0.16, 0.58], [1.4, -0.15, 1.9],
               ["Головка 17 мм / 19 мм", "Трещотка", "Поддон для слива"], "30–41 Н·м (при затяжке)",
               "Дайте двигателю остыть перед сливом. Убедитесь, что старая шайба не прилипла к поддону.", True),
            _s(3, "Демонтаж старого масляного фильтра",
               "Подставьте поддон под фильтр под впускным коллектором (доступ через правую арку или снизу). Отверните фильтр съёмником и выведите горловиной вверх.",
               "engine_side", "Масляный фильтр (демонтаж)", [0.72, 0.34, 0.65], [1.2, 0.3, 1.8],
               ["Съёмник масляного фильтра", "Ветошь"], None,
               "Проверьте, что старое уплотнительное кольцо не осталось на привалочной плоскости теплообменника.", True),
            _s(4, "Установка нового фильтра B6Y1-14-3029A",
               "Смажьте кольцо нового фильтра чистым маслом. Закрутите фильтр от руки до касания, затем доверните на 1 1/6 оборота (или динамометрическим ключом).",
               "engine_side", "Масляный фильтр B6Y1-14-3029A", [0.72, 0.34, 0.65], [1.2, 0.3, 1.8],
               ["Съёмник фильтра", "Динамометрический ключ"], "11.7–15.7 Н·м (1 1/6 оборота)", None, True),
            _s(5, "Затяжка пробки с новой шайбой и заливка 5W-20",
               "Установите новую шайбу 9956-41-400 на пробку и затяните её. Через воронку залейте ~3.8 л (4.0 qt) масла 5W-20 и закройте крышку горловины.",
               "engine_top", "Горловина ДВС и сливная пробка", [0.76, 0.56, 0.48], [1.4, 1.0, 1.5],
               ["Динамометрический ключ", "Воронка"], "30–41 Н·м (сливная пробка)", None, True),
            _s(6, "Контроль давления и уровня масла по щупу",
               "Запустите ДВС на холостых, проверьте давление и отсутствие течей. Заглушите двигатель, подождите 5 минут и проверьте уровень между метками L и F.",
               "engine_dipstick", "Масляный щуп", [0.78, 0.58, 0.42], [1.5, 1.1, 1.4],
               ["Фонарик", "Ветошь"], None, "Остерегайтесь горячего выпускного коллектора рядом со щупом. Не переливайте выше F.", True),
        ],
    },
    {
        "slug": "timing-belt",
        "title": "Замена ремня ГРМ и водяной помпы",
        "category": "engine",
        "difficulty": "hard",
        "estimated_minutes": 300,
        "summary": "Замена ремня ГРМ B6S7-12-205D9U (60 000 миль), роликов B660-12-700F / B660-12-730C, помпы 8ABB-15-010A и прокладки клапанной крышки BP8J-10-235.",
        "source_label": MAZDA_SOURCE_LABEL,
        "tools": [
            "Фиксатор шкива Mazda 49 D011 102",
            "Головки 10, 12, 21 мм, трещотка и вороток",
            "Динамометрический ключ",
            "Клещи для хомутов, скребок и маркер",
            "Ёмкость для слива ОЖ",
        ],
        "parts": [
            _p("Ремень ГРМ", "B6S7-12-205D9U", 1, "шт", "Прогиб 8.5–11.5 мм при 10 кг (22 lb)"),
            _p("Ролик-натяжитель ГРМ", "B660-12-700F", 1, "шт", "Болт 38–51 Н·м"),
            _p("Обводной ролик ГРМ", "B660-12-730C", 1, "шт", "Болт 38–51 Н·м"),
            _p("Водяной насос (помпа)", "8ABB-15-010A", 1, "шт", "С прокладкой B6BF-15-116"),
            _p("Прокладка клапанной крышки", "BP8J-10-235", 1, "шт", "Герметик в углы крышек распредвалов"),
        ],
        "steps": [
            _s(1, "Отключение АКБ, слив ОЖ и снятие распорки",
               "Отсоедините минусовую клемму АКБ, поднимите переднюю ось, снимите нижнюю защиту и слейте ОЖ. Демонтируйте впускной патрубок и переднюю распорку стоек.",
               "engine_bay", "Распорка и патрубок впуска", [0.80, 0.58, 0.50], [1.8, 1.1, 1.6],
               ["Головка 10 мм", "Головка 14 мм", "Ёмкость для ОЖ"], "16–22 Н·м (гайки распорки)", None, True),
            _s(2, "Снятие ремней, катушек и клапанной крышки",
               "Снимите ремни ГУР и генератора, отсоедините верхний шланг радиатора, катушки и свечи. Открутите 11 болтов клапанной крышки от краёв к центру и снимите её.",
               "engine_top", "Клапанная крышка BP8J-10-235", [0.76, 0.58, 0.50], [1.4, 1.2, 1.5],
               ["Головка 10 мм", "Трещотка"], None, "Ослабляйте 11 болтов клапанной крышки постепенно от краёв к центру.", True),
            _s(3, "Снятие шкивов водяной помпы и коленвала",
               "Снимите 3 болта шкива помпы (10 мм), 4 болта шкива коленвала (10 мм) и диск ДПКВ. Удерживая ступицу фиксатором Mazda 49 D011 102, выверните центральный болт головкой 21 мм.",
               "engine_front_crank", "Шкив коленвала BPD4-11-401", [0.83, 0.36, 0.50], [1.8, 0.4, 1.3],
               ["Фиксатор Mazda 49 D011 102", "Головка 21 мм", "Головка 10 мм"], "157–166 Н·м (центр. болт при сборке)",
               "Не погните зубчатый диск ДПКВ и пометьте его переднюю сторону маркером.", True),
            _s(4, "Снятие крышек ГРМ и выставление меток ВМТ",
               "Отсоедините ДПРВ, снимите верхнюю, среднюю и нижнюю крышки ГРМ. Вращайте коленвал строго по часовой стрелке до совмещения шпонки вверх и меток E и I на рёбрах щитка.",
               "engine_timing", "Метки шкивов ГРМ", [0.82, 0.45, 0.50], [1.7, 0.6, 1.2],
               ["Головка 10 мм", "Головка 21 мм"], None, "Вращайте коленвал ТОЛЬКО по часовой стрелке. Сделайте фото совмещённых меток.", True),
            _s(5, "Замена водяного насоса 8ABB-15-010A и прокладок",
               "Снимите ролики и отведите насос ГУР/компрессор. Выверните 4 болта помпы (12 мм), очистите фланец и поставьте новую помпу с прокладкой B6BF-15-116 и новым кольцом патрубка.",
               "engine_water_pump", "Водяной насос 8ABB-15-010A", [0.81, 0.42, 0.46], [1.6, 0.5, 1.4],
               ["Головка 12 мм", "Скребок", "Клещи для хомутов"], "19–25 Н·м (4 болта помпы и 2 болта патрубка)", None, True),
            _s(6, "Установка ремня B6S7-12-205D9U и регулировка натяжения",
               "Наденьте ремень (коленвал → обводной → выпуск → впуск → натяжитель). Проверните КВ на 1 5/6 оборота до метки натяжения (60° влево), затяните болты роликов и проверьте прогиб.",
               "engine_timing", "Ремень ГРМ и натяжитель B660-12-700F", [0.82, 0.45, 0.50], [1.7, 0.6, 1.2],
               ["Динамометрический ключ", "Головка 21 мм"], "38–51 Н·м (болты роликов)",
               "При пролёте метки сделайте 2 полных оборота по часовой стрелке. Прогиб ремня: 8.5–11.5 мм.", True),
            _s(7, "Обратная сборка и заправка ОЖ",
               "Установите крышки ГРМ, шкивы, новую прокладку клапанной крышки BP8J-10-235 с герметиком в углах крышек распредвалов, ремни и заправьте систему охлаждения.",
               "engine_top", "Шкивы и клапанная крышка", [0.78, 0.56, 0.50], [1.8, 1.1, 1.6],
               ["Динамометрический ключ", "Воронка"], "7.9–10.7 Н·м (шкив помпы), 12.3–17.1 Н·м (болты шкива КВ)", None, True),
        ],
    },
    {
        "slug": "brake-fluid",
        "title": "Замена тормозной жидкости и прокачка тормозов",
        "category": "brakes",
        "difficulty": "medium",
        "estimated_minutes": 90,
        "summary": "Замена жидкости в бачке ГТЦ и прокачка 4 контуров (DOT 3 SAE J1703 / FMVSS 116) с моментом штуцеров 5.9–8.8 Н·м.",
        "source_label": MAZDA_SOURCE_LABEL,
        "tools": [
            "Подкатной домкрат и 4 стойки",
            "Шприц для откачки жидкости",
            "Накидной ключ 8 или 10 мм",
            "Прозрачный шланг Ø 5 мм (3/16 in) и бутылка",
            "Баллонный и динамометрический ключи, помощник",
        ],
        "parts": [
            _p("Тормозная жидкость DOT 3", "SAE J1703 / FMVSS 116", 1.0, "л", "Категорически запрещено заливать силиконовую DOT 5"),
        ],
        "steps": [
            _s(1, "Ослабление гаек и подъём автомобиля",
               "Слегка ослабьте колёсные гайки, поднимите автомобиль на 4 страховочные стойки и снимите все 4 колеса для доступа к суппортам.",
               "wheel_rear_left", "Колёса и точки домкрата", [0.22, 0.25, 0.12], [0.3, 0.4, -2.2], ["Баллонный ключ", "Домкрат и 4 стойки"]),
            _s(2, "Откачка старой жидкости и заливка DOT 3",
               "Открутите крышку бачка ГТЦ (против часовой стрелки), откачайте шприцем старую жидкость и залейте свежую DOT 3 до отметки MAX.",
               "engine_brake_master", "Бачок главного тормозного цилиндра", [0.74, 0.62, 0.28], [1.2, 1.0, -1.6],
               ["Шприц для жидкости", "Ветошь"], None, "Тормозная жидкость разъедает краску. Никогда не используйте DOT 5.", True),
            _s(3, "Прокачка заднего правого (пассажирского) суппорта",
               "Наденьте ключ 8/10 мм и шланг Ø 5 мм в бутылку с жидкостью. Помощник жмёт педаль, вы открываете штуцер на 1/4 оборота и закрываете до отпускания педали.",
               "brake_rear_right", "Штуцер заднего правого суппорта", [0.20, 0.26, 0.88], [-0.4, 0.35, 2.0],
               ["Ключ 8/10 мм", "Шланг Ø 5 мм", "Бутылка"], "5.9–8.8 Н·м (штуцер прокачки)",
               "Доливайте DOT 3 в бачок каждые 5 нажатий педали — не допускайте осушения бачка."),
            _s(4, "Прокачка заднего левого и переднего правого контуров",
               "Повторите прокачку с помощником на заднем левом (водительском), затем на переднем правом (пассажирском) суппорте. Закрутите штуцеры и наденьте колпачки.",
               "brake_rear_left", "Штуцеры зад. левый / перед. правый", [0.20, 0.26, 0.12], [-0.4, 0.35, -2.0],
               ["Ключ 8/10 мм", "Шланг Ø 5 мм"], "5.9–8.8 Н·м (штуцеры прокачки)"),
            _s(5, "Прокачка переднего левого (водительского) суппорта",
               "Прокачайте передний левый суппорт до выхода чистой жидкости без пузырьков, затяните штуцер моментом 5.9–8.8 Н·м и верните защитный колпачок.",
               "brake_front_left", "Штуцер переднего левого суппорта", [0.78, 0.26, 0.12], [0.5, 0.35, -2.0],
               ["Ключ 8/10 мм", "Динамометрический ключ"], "5.9–8.8 Н·м"),
            _s(6, "Долив до MAX, установка колёс и проверка педали",
               "Доведите уровень DOT 3 до MAX, закрутите крышку бачка, установите колёса, опустите авто и проверьте упругость педали тормоза перед выездом.",
               "engine_brake_master", "Бачок ГТЦ и педаль тормоза", [0.74, 0.62, 0.28], [1.2, 1.0, -1.6],
               ["Динамометрический ключ"], None, "Перед выездом нажмите педаль несколько раз — она не должна проваливаться."),
        ],
    },
    {
        "slug": "power-window",
        "title": "Ремонт и смазка стеклоподъёмника двери",
        "category": "electrical",
        "difficulty": "medium",
        "estimated_minutes": 90,
        "summary": "Очистка и силиконовая смазка направляющих, разборка карты двери, ревизия тросов и регулировка рейки NC11-59-590G / NC11-58-590G.",
        "source_label": MAZDA_SOURCE_LABEL,
        "tools": [
            "Крестовая отвёртка PH2 и съёмник клипс",
            "Головки 10 и 14 мм с трещоткой",
            "Насадка Torx T30",
            "Динамометрический ключ, линейка и ветошь",
        ],
        "parts": [
            _p("Стеклоподъёмник левый (водителя)", "NC11-59-590G", 1, "шт", "Правый: NC11-58-590G; мотор: NC11-59-58XA"),
            _p("Передняя направляющая стекла", "NC10-59-604A", 1, "шт", "Правая: NC10-58-604A"),
            _p("Силиконовый спрей для резины", "SILICONE-SPRAY", 1, "шт", "Запрещены литол и WD-40 на резину"),
        ],
        "steps": [
            _s(1, "Очистка и силиконовая смазка направляющих стекла",
               "Опустите стекло до упора. Протрите влажной ветошью резиновую канавку передней направляющей и кромку бархотки, затем обработайте канавку силиконовым спреем.",
               "door_left_glass", "Передняя направляющая и бархотка", [0.46, 0.56, 0.08], [0.1, 0.5, -2.1],
               ["Ветошь", "Пластиковый съёмник"], None, "Используйте только безопасный для резины силиконовый спрей — WD-40 и литол портят резину."),
            _s(2, "Снятие обшивки двери и влагозащитной плёнки",
               "Выверните 3 винта обивки (ручка, подлокотник, карман), отщёлкните 8 клипс по периметру, снимите карту вверх с 3 зацепов и отклейте защитный экран.",
               "door_left_panel", "Дверная карта (3 винта, 8 клипс)", [0.46, 0.44, 0.10], [0.0, 0.3, -2.0],
               ["Отвёртка PH2", "Пластиковый съёмник клипс"], None, None, True),
            _s(3, "Отсоединение дверного стекла",
               "Выверните 3 болта крепления стекла (10 мм) и винт направляющей втулки (Torx T30), аккуратно извлеките стекло вверх.",
               "door_left_glass", "Болты стекла (3× 10 мм) и втулка T30", [0.48, 0.50, 0.10], [0.1, 0.4, -1.9],
               ["Головка 10 мм", "Torx T30"], "2.0–2.9 Н·м (3 болта крепления стекла при сборке)", None, True),
            _s(4, "Демонтаж механизма стеклоподъёмника и мотора",
               "Отсоедините 2-пиновый разъём мотора, разметьте положение гаек, открутите 4 гайки рейки (14 мм) и 3 гайки мотора (10 мм), снимите механизм NC11-59-590G.",
               "door_left_regulator", "Рейка и мотор NC11-59-58XA", [0.46, 0.42, 0.12], [0.0, 0.25, -1.9],
               ["Головка 14 мм", "Головка 10 мм", "Маркер"], "19–25 Н·м (4 гайки рейки), 8.9–12.7 Н·м (3 гайки мотора)",
               "Разметьте положение 4 гаек рейки перед снятием, чтобы не сбить регулировку наклона стекла.", True),
            _s(5, "Ревизия тросов барабана и обратный монтаж",
               "Проверьте укладку тросов (3 и 2 витка, зазор натяжителей 0.5–7.5 мм), очистите и смажьте направляющие рейки, установите механизм и заднюю направляющую.",
               "door_left_regulator", "Барабан и тросы стеклоподъёмника", [0.46, 0.42, 0.12], [0.0, 0.25, -1.9],
               ["Динамометрический ключ", "Головка 14 мм"], "19–25 Н·м (гайки рейки и задней направляющей)", None, True),
            _s(6, "Регулировка ограничителей и проверка хода",
               "Отрегулируйте 2 ограничителя (болты 10 мм): зазор стекла до уплотнителя крыши 6.6–12.6 мм сверху и 9.5–15.1 мм сзади. Соберите карту двери и проверьте ход.",
               "door_left_glass", "Ограничители хода стекла", [0.46, 0.58, 0.10], [0.2, 0.5, -2.1],
               ["Линейка", "Головка 10 мм", "Динамометрический ключ"], "8.9–12.7 Н·м (болты ограничителей)",
               "Проверьте плавность хода при закрытой двери — стекло не должно закусывать уплотнитель."),
        ],
    },
]

UAZ_PATRIOT_GUIDES: List[Dict[str, Any]] = [
    {
        "slug": "to-15000",
        "title": "Плановое ТО: замена масла ЗМЗ Про, фильтров и шприцевание карданов",
        "category": "fluids",
        "difficulty": "easy",
        "estimated_minutes": 75,
        "summary": "Базовое ТО УАЗ Патриот (ЗМЗ-409051 Про): замена масла 5W-40 (6.5 л), фильтров и шприцевание крестовин карданов.",
        "source_label": UAZ_SOURCE_LABEL,
        "tools": ["Головки 13 и 17 мм", "Съёмник фильтра", "Шприц-маслёнка", "Динамометрический ключ"],
        "parts": [
            _p("Моторное масло 5W-40", "5W-40", 6.5, "л", "ЗМЗ Про — объём ~6.5 л"),
            _p("Масляный фильтр ЗМЗ-409", "406-1012005", 1, "шт", "Смазать кольцо перед установкой"),
            _p("Шайба сливной пробки", "2101-1009148", 1, "шт", "Заменять при каждом сливе"),
            _p("Смазка литиевая EP-2", "NLGI-2-EP", 1, "туба", "Крестовины и шлицы карданов"),
        ],
        "steps": [
            _s(1, "Снятие защиты и слив масла ДВС",
               "Снимите передний лист защиты (13 мм), открутите заливную крышку и сливную пробку поддона (17 мм). Слейте масло и замените уплотнительную шайбу.",
               "underbody_oil_pan", "Защита и сливная пробка ДВС", [0.74, 0.18, 0.50], [1.6, -0.1, 2.0],
               ["Головка 13 мм", "Головка 17 мм"], "35–45 Н·м (сливная пробка)", None, True),
            _s(2, "Замена фильтра и заливка масла 5W-40",
               "Снимите старый фильтр, очистите привалочную плоскость, закрутите новый 406-1012005 от руки + 3/4 оборота и залейте 6.5 л масла 5W-40.",
               "engine_bay", "Масляный фильтр и горловина", [0.76, 0.52, 0.58], [1.6, 0.9, 1.8],
               ["Съёмник фильтра", "Воронка"], None, None, True),
            _s(3, "Шприцевание карданных валов",
               "Очистите пресс-маслёнки переднего и заднего карданов и прошприцуйте смазкой EP-2 до появления свежей смазки из-под сальников.",
               "underbody_driveline", "Карданные валы и крестовины", [0.48, 0.18, 0.50], [0.2, -0.1, 2.3],
               ["Шприц-маслёнка", "Ветошь"], None, None, True),
        ],
    }
]


def guide_to_out(g: VehicleRepairGuide) -> RepairGuideOut:
    """Преобразовать ORM-модель VehicleRepairGuide в Pydantic-схему RepairGuideOut."""
    return RepairGuideOut(
        id=g.id, library_model_id=g.library_model_id, slug=g.slug, title=g.title,
        category=g.category, difficulty=g.difficulty, estimated_minutes=g.estimated_minutes,
        summary=g.summary, source_label=g.source_label,
        tools=list(g.tools_json or []),
        parts=[RepairGuidePart(**p) for p in (g.parts_json or [])],
        steps=[RepairGuideStep(**s) for s in (g.steps_json or [])],
        created_by_user_id=g.created_by_user_id, created_by_org_id=g.created_by_org_id,
        created_by_org_name=g.created_by_org_name, created_at=g.created_at,
    )


def _slugify_title(title: str) -> str:
    tr = {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
        "ы": "y", "э": "e", "ю": "yu", "я": "ya",
    }
    raw = "".join(tr.get(ch, ch) for ch in (title or "").casefold())
    return re.sub(r"[^a-z0-9]+", "-", raw).strip("-")[:100] or "repair-guide"


async def seed_guides_for_model(db: AsyncSession, library_model_id: int, specs: List[Dict[str, Any]]) -> bool:
    """Идемпотентно добавить отсутствующие пошаговые ремонты (по slug) к модели библиотеки."""
    existing: Set[str] = set(
        (await db.execute(select(VehicleRepairGuide.slug).where(VehicleRepairGuide.library_model_id == library_model_id))).scalars().all()
    )
    added = False
    for spec in specs:
        if spec["slug"] in existing:
            continue
        db.add(VehicleRepairGuide(
            library_model_id=library_model_id, slug=spec["slug"], title=spec["title"],
            category=spec.get("category", "other"), difficulty=spec.get("difficulty", "medium"),
            estimated_minutes=spec.get("estimated_minutes"), summary=spec.get("summary"),
            source_label=spec.get("source_label"), tools_json=spec.get("tools", []),
            parts_json=spec.get("parts", []), steps_json=spec.get("steps", []),
            created_by_org_name=spec.get("source_label"),
        ))
        added = True
    return added


async def list_repair_guides(db: AsyncSession, library_model_id: int) -> List[RepairGuideOut]:
    """Вернуть список пошаговых 3D-ремонтов модели библиотеки."""
    if await db.get(VehicleLibraryModel, library_model_id) is None:
        raise HTTPException(status_code=404, detail="Модель в библиотеке не найдена")
    rows = (
        await db.execute(
            select(VehicleRepairGuide)
            .where(VehicleRepairGuide.library_model_id == library_model_id)
            .order_by(VehicleRepairGuide.created_at.asc(), VehicleRepairGuide.id.asc())
        )
    ).scalars().all()
    return [guide_to_out(g) for g in rows]


async def create_repair_guide(
    db: AsyncSession, *, library_model_id: int, payload: RepairGuideCreate, user: User,
) -> RepairGuideOut:
    """Создать новое пошаговое 3D-руководство для модели."""
    if await db.get(VehicleLibraryModel, library_model_id) is None:
        raise HTTPException(status_code=404, detail="Модель в библиотеке не найдена")
    base_slug = _slugify_title(payload.slug or payload.title)
    existing = set(
        (await db.execute(select(VehicleRepairGuide.slug).where(VehicleRepairGuide.library_model_id == library_model_id))).scalars().all()
    )
    slug = base_slug
    if slug in existing:
        if payload.slug:
            raise HTTPException(status_code=409, detail="Руководство с таким slug уже существует")
        idx = 2
        while f"{base_slug[:110]}-{idx}" in existing:
            idx += 1
        slug = f"{base_slug[:110]}-{idx}"

    org_id, org_name = await resolve_user_org_context(db, user)
    guide = VehicleRepairGuide(
        library_model_id=library_model_id, slug=slug[:120], title=payload.title.strip()[:255],
        category=payload.category if payload.category in VALID_GUIDE_CATEGORIES else "other",
        difficulty=payload.difficulty if payload.difficulty in VALID_GUIDE_DIFFICULTIES else "medium",
        estimated_minutes=payload.estimated_minutes,
        summary=payload.summary.strip() if payload.summary else None,
        source_label=payload.source_label.strip()[:200] if payload.source_label else org_name,
        tools_json=[t.strip() for t in payload.tools if t and t.strip()],
        parts_json=[p.model_dump() for p in payload.parts],
        steps_json=[s.model_dump() for s in payload.steps],
        created_by_user_id=user.id, created_by_org_id=org_id, created_by_org_name=org_name,
    )
    db.add(guide)
    await db.commit()
    await db.refresh(guide)
    return guide_to_out(guide)


async def seed_demo_mazda_model(
    db: AsyncSession, *, norm_key: str, model_detail_loader,
) -> DemoMazdaOut:
    """Идемпотентно создать/дополнить демо-модель 2005 Mazda MX-5 Miata (NB) и 4 её ремонта."""
    row = (
        await db.execute(select(VehicleLibraryModel).where(VehicleLibraryModel.normalized_key == norm_key))
    ).scalar_one_or_none()
    changed = False
    if row is None:
        row = VehicleLibraryModel(
            brand="Mazda", model="MX-5 Miata", generation="NB (2005)",
            normalized_key=norm_key, body_type="Родстер / Спортивное купе",
            created_by_org_name="Библиотека GALA (iprotsiuk/garage)",
        )
        db.add(row)
        await db.flush()
        changed = True
    if await seed_guides_for_model(db, row.id, MAZDA_NB_GUIDES):
        changed = True
    if changed:
        await db.commit()
    detail = await model_detail_loader(db, row.id)
    return DemoMazdaOut(
        model=detail, guides=detail.guides,
        preview_3d_url=build_vehicle_3d_url("sport_coupe"),
        preview_3d_label="2005 Mazda MX-5 Miata (NB)",
    )
