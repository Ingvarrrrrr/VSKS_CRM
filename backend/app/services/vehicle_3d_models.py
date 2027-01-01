"""Каталог 27 3D-моделей (.glb) и автоподбор 3D-модели для ТС в 3D-гараже."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

VEHICLE_3D_VERSION = "2"


def build_vehicle_3d_url(model_id: str) -> str:
    return f"/models/vehicles/{model_id}.glb?v={VEHICLE_3D_VERSION}"


def _entry(model_id: str, label: str, category: str) -> Dict[str, str]:
    return {
        "id": model_id,
        "label": label,
        "category": category,
        "url": build_vehicle_3d_url(model_id),
    }


VEHICLE_3D_CATALOG: Tuple[Dict[str, str], ...] = (
    _entry("uaz_patriot", "УАЗ Патриот", "Внедорожник"),
    _entry("uaz_buhanka", "УАЗ Буханка (3909 / 2206 / 452)", "Фургон / Спецтранспорт"),
    _entry("kamaz_truck", "КАМАЗ 6×6 / Грузовой", "Грузовой"),
    _entry("cargo_truck", "Бортовой грузовик", "Грузовой"),
    _entry("gazelle_van", "ГАЗель / Фургон", "Фургон / Спецтранспорт"),
    _entry("ambulance_van", "Автомобиль скорой помощи / АСМ", "Фургон / Спецтранспорт"),
    _entry("lada_niva", "LADA Niva / Нива", "Внедорожник"),
    _entry("crossover_dargo", "Haval Dargo / Кроссовер", "Внедорожник"),
    _entry("crossover_suv", "Кроссовер / Внедорожник", "Внедорожник"),
    _entry("delica_minivan", "Mitsubishi Delica / Минивэн", "Фургон / Спецтранспорт"),
    _entry("hummer_h3_black", "ГАЗ Тигр / Бронеавтомобиль", "Внедорожник"),
    _entry("car_trailer", "Автомобильный прицеп (МЗСА)", "Прицеп / Мото"),
    _entry("atv_quad", "Квадроцикл / Снегоболотоход", "Прицеп / Мото"),
    _entry("city_bus", "Автобус", "Фургон / Спецтранспорт"),
    _entry("city_tram", "Трамвай / Рельсовый транспорт", "Фургон / Спецтранспорт"),
    _entry("civilian_sedan", "Седан", "Легковой"),
    _entry("business_sedan_black", "Бизнес-седан (чёрный)", "Легковой"),
    _entry("compact_hatchback", "Компактный хэтчбек", "Легковой"),
    _entry("vaz_2104", "ВАЗ 2104 (Универсал)", "Легковой"),
    _entry("vaz_2109", "ВАЗ 2109 / LADA 2114", "Легковой"),
    _entry("police_sedan", "Патрульный седан", "Фургон / Спецтранспорт"),
    _entry("taxi_sedan_clean", "Служебный седан / Такси", "Легковой"),
    _entry("sport_coupe", "Спортивное купе", "Легковой"),
    _entry("supercar_clean", "Суперкар", "Легковой"),
    _entry("rolls_royce_ghost", "Представительский седан", "Легковой"),
    _entry("street_motorcycle", "Дорожный мотоцикл", "Прицеп / Мото"),
    _entry("police_motorcycle", "Патрульный мотоцикл", "Прицеп / Мото"),
)

VEHICLE_3D_BY_ID: Dict[str, Dict[str, str]] = {item["id"]: item for item in VEHICLE_3D_CATALOG}

_IMAGE_ID_TO_3D: Dict[str, str] = {
    "uaz_patriot": "uaz_patriot",
    "uaz_390995_buhanka": "uaz_buhanka",
    "kamaz_army_tent": "kamaz_truck",
    "kamaz_565844": "kamaz_truck",
    "kamaz_4310_kung": "kamaz_truck",
    "kamaz_43101_armored_tent": "kamaz_truck",
    "kamaz_57535_invariant": "kamaz_truck",
    "gaz_279081": "gazelle_van",
    "iveco": "gazelle_van",
    "ford_transit_mobikom": "gazelle_van",
    "junfeng_stjf": "gazelle_van",
    "junfeng_k33_asm": "ambulance_van",
    "lada_niva": "lada_niva",
    "chevrolet_niva": "lada_niva",
    "haval_dargo": "crossover_dargo",
    "mitsubishi_delica_d5": "delica_minivan",
    "tigr": "hummer_h3_black",
    "lexus_lx_armored": "hummer_h3_black",
    "trailer_mzsa_817705": "car_trailer",
    "trailer_mzsa_817731": "car_trailer",
    "trailer_mzsa_8221": "car_trailer",
    "atv_quad_rm500": "atv_quad",
    "atv_fire": "atv_quad",
    "lada_2114": "vaz_2109",
}

_TEXT_RULES: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (("буханк", "buhanka", "3909", "3962", "2206", "452"), "uaz_buhanka"),
    (("патриот", "patriot"), "uaz_patriot"),
    (("скорая", "реанимобиль", "ambulance", "k33-5661", "k33"), "ambulance_van"),
    (("камаз", "kamaz", "урал", "ural", "грузовик", "тент", "бортов", "кунг", "автоцистерн"), "kamaz_truck"),
    (("газель", "gazelle", "газ 279", "газ-279", "газ 3302", "газ 2705", "transit", "транзит", "iveco", "ивеко", "соболь", "junfeng", "фургон"), "gazelle_van"),
    (("нива", "niva", "2121", "2123", "2131"), "lada_niva"),
    (("dargo", "дарго"), "crossover_dargo"),
    (("delica", "делика", "минивэн", "minivan", "микроавтобус"), "delica_minivan"),
    (("тигр", "tigr", "hummer", "хаммер", "броневик", "бронирован"), "hummer_h3_black"),
    (("прицеп", "мзса", "m3ca", "mzsa", "trailer"), "car_trailer"),
    (("квадроцикл", "квадрик", "снегоболотоход", "atv", "quad", "рм-500", "rm-500"), "atv_quad"),
    (("автобус", "паз", "кавз", "city_bus", "bus"), "city_bus"),
    (("трамвай", "tram"), "city_tram"),
    (("мотоцикл", "motorcycle", "moto"), "street_motorcycle"),
    (("2104",), "vaz_2104"),
    (("2109", "2114", "2115", "2108", "2113"), "vaz_2109"),
    (("кроссовер", "внедорожник", "crossover", "suv"), "crossover_suv"),
    (("mazda", "мазда", "mx-5", "miata"), "sport_coupe"),
    (("хэтчбек", "hatchback"), "compact_hatchback"),
    (("седан", "sedan"), "civilian_sedan"),
)

_TYPE_TO_3D: Dict[str, str] = {
    "trailer": "car_trailer",
    "quadbike": "atv_quad",
    "snowmobile": "atv_quad",
    "truck_board": "kamaz_truck",
    "truck_tank": "kamaz_truck",
    "truck_metal": "kamaz_truck",
    "truck_van": "gazelle_van",
    "minivan": "delica_minivan",
    "bus": "city_bus",
    "suv": "crossover_suv",
    "pickup": "uaz_patriot",
    "car_light": "civilian_sedan",
}


def get_vehicle_3d_catalog() -> List[Dict[str, str]]:
    """Вернуть копию каталога из 27 3D-моделей."""
    return [dict(item) for item in VEHICLE_3D_CATALOG]


def _pick_default_3d_id(vehicle: Any, owner_org_name: Optional[str] = None) -> str:
    v_type = (getattr(vehicle, "type", None) or "").strip().lower()
    if v_type == "car_light":
        return "civilian_sedan"
    org_name = owner_org_name or ""
    if not org_name:
        v_dict = getattr(vehicle, "__dict__", {})
        loaded_org = v_dict.get("owner_org")
        if loaded_org is not None:
            org_name = getattr(loaded_org, "name", None) or ""
        else:
            org_name = v_dict.get("owner_org_name") or ""
    context = " ".join(
        str(x) for x in (
            org_name,
            getattr(vehicle, "assigned_text", None) or "",
            getattr(vehicle, "purchase_info", None) or "",
        )
    ).casefold()
    if "вскс" in context or v_type in ("", "special", "suv", "pickup"):
        return "uaz_patriot"
    return "civilian_sedan"


def resolve_vehicle_3d_model(
    vehicle: Any,
    model_image_id: Optional[str] = None,
    owner_org_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Подобрать 3D-модель для ТС: сначала ручной override в props, затем автоподбор."""
    props = getattr(vehicle, "props", None)
    if isinstance(props, dict):
        override_id = props.get("model_3d_id")
        if override_id and str(override_id) in VEHICLE_3D_BY_ID:
            spec = VEHICLE_3D_BY_ID[str(override_id)]
            return {**spec, "is_override": True}

    eff_img_id = model_image_id
    if not eff_img_id and isinstance(props, dict):
        eff_img_id = props.get("model_image_id")
    if eff_img_id and str(eff_img_id) in _IMAGE_ID_TO_3D:
        spec = VEHICLE_3D_BY_ID[_IMAGE_ID_TO_3D[str(eff_img_id)]]
        return {**spec, "is_override": False}

    brand = getattr(vehicle, "brand", None) or ""
    model = getattr(vehicle, "model", None) or ""
    body_type = getattr(vehicle, "body_type", None) or ""
    v_type = getattr(vehicle, "type", None) or ""
    combined = f"{brand} {model} {body_type} {v_type}".casefold()

    for keywords, target_id in _TEXT_RULES:
        if any(kw in combined for kw in keywords):
            return {**VEHICLE_3D_BY_ID[target_id], "is_override": False}

    if "уаз" in combined or "uaz" in combined:
        return {**VEHICLE_3D_BY_ID["uaz_patriot"], "is_override": False}

    type_key = v_type.strip().lower()
    if type_key in _TYPE_TO_3D:
        return {**VEHICLE_3D_BY_ID[_TYPE_TO_3D[type_key]], "is_override": False}

    return {**VEHICLE_3D_BY_ID[_pick_default_3d_id(vehicle, owner_org_name=owner_org_name)], "is_override": False}
