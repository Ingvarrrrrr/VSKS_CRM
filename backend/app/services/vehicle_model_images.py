"""
Единый источник правды (Правило №6) для привязки моделей ТС ВСКС к их 3D-превью
картинкам из D:\\llm\\sculta\\fruits_cars\\preview_gallery.html (скопированным в
frontend/public/vehicle-models/<id>.png).

Используется одновременно:
  - при программном импорте Excel (fleet_import_parser.py / vehicles_import.py) —
    сохраняет model_image_id и model_image_url в props, а также служит fallback
    для body_type / type, если эти поля в файле пустые или нераспознаны;
  - при выдаче карточек/списков/дашборда/документов ТС (vehicles.py,
    vehicles_dashboard_summary.py, vehicles_dashboard_drill.py, fleet_documents.py) —
    гарантирует единую картинку модели даже для записей, созданных вручную.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Dict, Iterable, Optional, Tuple


VEHICLE_MODEL_IMAGE_VERSION = "2"


def build_vehicle_model_image_url(model_id: str) -> str:
    return f"/vehicle-models/{model_id}.png?v={VEHICLE_MODEL_IMAGE_VERSION}"


def ensure_vehicle_model_image_version(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    clean = str(url).strip()
    if not clean:
        return None
    if not clean.startswith("/vehicle-models/"):
        return clean
    if "?v=" in clean or "&v=" in clean:
        return re.sub(r"([?&]v=)[^&]*", rf"\g<1>{VEHICLE_MODEL_IMAGE_VERSION}", clean)
    sep = "&" if "?" in clean else "?"
    return f"{clean}{sep}v={VEHICLE_MODEL_IMAGE_VERSION}"


@dataclass(frozen=True)
class VehicleModelSpec:
    id: str
    title: str
    aliases: Tuple[str, ...]
    default_body_type: Optional[str] = None
    default_type: Optional[str] = None

    @property
    def image_url(self) -> str:
        return build_vehicle_model_image_url(self.id)


# 24 модели из preview_gallery.html / vsks_cars_manifest.json
VEHICLE_MODEL_CATALOG: Tuple[VehicleModelSpec, ...] = (
    VehicleModelSpec(
        id="kamaz_army_tent",
        title="КАМАЗ 43101 / 43105 (Тентованный)",
        aliases=(
            "КАМАЗ 43101 (Тентованный)",
            "КАМАЗ 43105 (Тентованный)",
            "КАМАЗ 43101 / 43105 (Тентованный)",
        ),
        default_body_type="Тентованный",
        default_type="truck_van",
    ),
    VehicleModelSpec(
        id="haval_dargo",
        title="Haval Dargo",
        aliases=("HAVAL DARGO", "Haval Dargo"),
        default_body_type="Универсал",
        default_type="suv",
    ),
    VehicleModelSpec(
        id="mitsubishi_delica_d5",
        title="Mitsubishi Delica D:5",
        aliases=("Митсубиши Делика", "Mitsubishi Delica D:5", "Mitsubishi Delica"),
        default_body_type="Минивэн",
        default_type="minivan",
    ),
    VehicleModelSpec(
        id="uaz_patriot",
        title="УАЗ Патриот",
        aliases=("УАЗ Патриот", "UAZ Patriot"),
        default_body_type="Универсал",
        default_type="suv",
    ),
    VehicleModelSpec(
        id="uaz_390995_buhanka",
        title="УАЗ 390995 (Буханка) / 396295",
        aliases=(
            "УАЗ 390995 (буханка)",
            "УАЗ 396295",
            "УАЗ 390995",
            "УАЗ 390995 (Буханка) / 396295",
        ),
        default_body_type="Минивэн",
        default_type="minivan",
    ),
    VehicleModelSpec(
        id="kamaz_565844",
        title="КАМАЗ 565844 (Автоцистерна)",
        aliases=("КАМАЗ 565844", "КАМАЗ 565844 (Автоцистерна)"),
        default_body_type="Цистерна",
        default_type="truck_tank",
    ),
    VehicleModelSpec(
        id="kamaz_4310_kung",
        title="КАМАЗ 4310 (Кунг)",
        aliases=("КАМАЗ 4310 ( Кунг)", "КАМАЗ 4310 (Кунг)"),
        default_body_type="Фургон",
        default_type="truck_van",
    ),
    VehicleModelSpec(
        id="kamaz_43101_armored_tent",
        title="КАМАЗ 43101 Бронированный (Тентованный)",
        aliases=(
            "КАМАЗ 43101бронированный (Тентованный)",
            "КАМАЗ 43101 бронированный (Тентованный)",
            "КАМАЗ 43101 Бронированный (Тентованный)",
        ),
        default_body_type="Тентованный",
        default_type="truck_van",
    ),
    VehicleModelSpec(
        id="kamaz_57535_invariant",
        title="КАМАЗ (Инвариант) 57535",
        aliases=("КАМАЗ (Инвариант) 57535",),
        default_body_type="Фургон",
        default_type="special",
    ),
    VehicleModelSpec(
        id="gaz_279081",
        title="ГАЗ 279081 (Фургон 4x4)",
        aliases=("ГАЗ 279081", "ГАЗ 279081 (Фургон 4x4)"),
        default_body_type="Фургон",
        default_type="truck_van",
    ),
    VehicleModelSpec(
        id="lexus_lx_armored",
        title="Lexus LX (Бронированный)",
        aliases=("Лексус Эл Икс (Бронированный)", "Lexus LX (Бронированный)"),
        default_body_type="Универсал",
        default_type="suv",
    ),
    VehicleModelSpec(
        id="chevrolet_niva",
        title="Chevrolet Niva 212300-55",
        aliases=(
            "CHEVROLET NIVA, 212300-55",
            "Chevrolet Niva (212300-55)",
            "Chevrolet Niva 212300-55",
            "CHEVROLET NIVA",
        ),
        default_body_type="Универсал",
        default_type="suv",
    ),
    VehicleModelSpec(
        id="lada_2114",
        title="LADA 211440",
        aliases=("LADA, 211440", "Lada 211440", "LADA 211440"),
        default_body_type="Хэтчбек",
        default_type="car_light",
    ),
    VehicleModelSpec(
        id="lada_niva",
        title="LADA Niva (3-дв.)",
        aliases=(
            "LADA,AGM-HAA-BAAAAA?LADA NIVA",
            "Lada Niva",
            "LADA Niva (3-дв.)",
            "LADA NIVA",
        ),
        default_body_type="Универсал",
        default_type="suv",
    ),
    VehicleModelSpec(
        id="iveco",
        title="IVECO (Аварийно-спасательный)",
        aliases=("IVECO", "IVECO (Аварийно-спасательный)"),
        default_body_type="Фургон",
        default_type="special",
    ),
    VehicleModelSpec(
        id="ford_transit_mobikom",
        title="Автоспектор Мобиком (Форд Транзит)",
        aliases=("Автоспектор Мобиком (Форд Транзит)",),
        default_body_type="Микроавтобус",
        default_type="special",
    ),
    VehicleModelSpec(
        id="tigr",
        title="ГАЗ Тигр",
        aliases=("ТИГР", "ГАЗ Тигр"),
        default_body_type="Универсал",
        default_type="special",
    ),
    VehicleModelSpec(
        id="junfeng_stjf",
        title="Junfeng STJF / 1767JY",
        aliases=(
            "JUNFENG STJF 1N",
            "Junfeng STJF18",
            "Junfeng STJFIN",
            "Junfeng 1767JY",
            "Junfeng STJF / 1767JY",
        ),
        default_body_type="Фургон",
        default_type="truck_van",
    ),
    VehicleModelSpec(
        id="junfeng_k33_asm",
        title="JUNFENG K33-5661 (АСМ)",
        aliases=("JUNFENG K33-5661", "JUNFENG K33-5661 (АСМ)"),
        default_body_type="Фургон",
        default_type="special",
    ),
    VehicleModelSpec(
        id="atv_quad_rm500",
        title="Снегоболотоход / Квадроцикл РМ-500",
        aliases=(
            "Квадроцикл РМ-500",
            "Снегоболотоход (квадрик)",
            "Снегоболотоход / Квадроцикл РМ-500",
        ),
        default_body_type="Квадроцикл",
        default_type="quadbike",
    ),
    VehicleModelSpec(
        id="atv_fire",
        title="Квадроцикл пожарный",
        aliases=("Квадроцикл пожарный",),
        default_body_type="Квадроцикл",
        default_type="quadbike",
    ),
    VehicleModelSpec(
        id="trailer_mzsa_817705",
        title="Прицеп МЗСА 817705",
        aliases=("МЗСА 817705", "Прицеп МЗСА 817705"),
        default_body_type="Фургон",
        default_type="trailer",
    ),
    VehicleModelSpec(
        id="trailer_mzsa_817731",
        title="Прицеп МЗСА 817731",
        aliases=("МЗСА 817731", "M3CA817731", "МЗСА817731", "Прицеп МЗСА 817731"),
        default_body_type="Тентованный",
        default_type="trailer",
    ),
    VehicleModelSpec(
        id="trailer_mzsa_8221",
        title="Прицеп МЗСА 8221L0",
        aliases=("МЗСА8221L0", "МЗСА 8221L0", "Прицеп МЗСА 8221L0"),
        default_body_type="Бортовой",
        default_type="trailer",
    ),
)

_BY_ID: Dict[str, VehicleModelSpec] = {spec.id: spec for spec in VEHICLE_MODEL_CATALOG}

_WS_RE = re.compile(r"\s+")
_COMPACT_RE = re.compile(r"[\s,()_\"'«»\-]+")
# Замена частых визуально идентичных латинских/цифровых символов на кириллицу
# для устойчивости к опечаткам вроде "M3CA817731" -> "МЗСА817731"
_HOMOGLYPH_MAP = str.maketrans({
    "m": "м",
    "a": "а",
    "c": "с",
    "e": "е",
    "k": "к",
    "o": "о",
    "p": "р",
    "t": "т",
    "x": "х",
    "3": "з",
})


def _norm_basic(text: str) -> str:
    return _WS_RE.sub(" ", text.replace("\xa0", " ")).strip().casefold()


def _norm_compact(text: str) -> str:
    return _COMPACT_RE.sub("", text.replace("\xa0", " ")).casefold()


def _build_indexes() -> Tuple[Dict[str, VehicleModelSpec], Dict[str, VehicleModelSpec], Dict[str, VehicleModelSpec]]:
    exact_idx: Dict[str, VehicleModelSpec] = {}
    compact_idx: Dict[str, VehicleModelSpec] = {}
    homoglyph_idx: Dict[str, VehicleModelSpec] = {}
    for spec in VEHICLE_MODEL_CATALOG:
        for raw in (spec.title, *spec.aliases):
            k_basic = _norm_basic(raw)
            if k_basic and k_basic not in exact_idx:
                exact_idx[k_basic] = spec
            k_comp = _norm_compact(raw)
            if k_comp and k_comp not in compact_idx:
                compact_idx[k_comp] = spec
                homoglyph_idx[k_comp.translate(_HOMOGLYPH_MAP)] = spec
    return exact_idx, compact_idx, homoglyph_idx


_EXACT_INDEX, _COMPACT_INDEX, _HOMOGLYPH_INDEX = _build_indexes()


def _candidate_strings(
    brand: Optional[str],
    model: Optional[str],
    raw_brand_model: Optional[str],
) -> Iterable[str]:
    if raw_brand_model and str(raw_brand_model).strip():
        yield str(raw_brand_model)
    b = (brand or "").strip()
    m = (model or "").strip()
    if b and m:
        yield f"{b} {m}"
        yield f"{b}, {m}"
    elif b:
        yield b
    elif m:
        yield m


def resolve_vehicle_model_spec(
    brand: Optional[str] = None,
    model: Optional[str] = None,
    raw_brand_model: Optional[str] = None,
) -> Optional[VehicleModelSpec]:
    """Находит каноническую модель ВСКС по (brand, model) или исходной строке Excel."""
    for cand in _candidate_strings(brand, model, raw_brand_model):
        basic = _norm_basic(cand)
        if basic in _EXACT_INDEX:
            return _EXACT_INDEX[basic]
        compact = _norm_compact(cand)
        if compact in _COMPACT_INDEX:
            return _COMPACT_INDEX[compact]
        homo = compact.translate(_HOMOGLYPH_MAP)
        if homo in _HOMOGLYPH_INDEX:
            return _HOMOGLYPH_INDEX[homo]
    return None


def get_model_spec_by_id(model_id: Optional[str]) -> Optional[VehicleModelSpec]:
    if not model_id:
        return None
    return _BY_ID.get(str(model_id).strip())


def resolve_vehicle_model_image_id(
    brand: Optional[str] = None,
    model: Optional[str] = None,
    raw_brand_model: Optional[str] = None,
    props: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Возвращает id картинки модели (<id>.png) по модели ТС или сохранённому props.model_image_id."""
    spec = resolve_vehicle_model_spec(brand=brand, model=model, raw_brand_model=raw_brand_model)
    if spec is not None:
        return spec.id
    if isinstance(props, dict):
        saved_id = props.get("model_image_id")
        if saved_id and saved_id in _BY_ID:
            return str(saved_id)
    return None


def resolve_vehicle_model_image_url(
    brand: Optional[str] = None,
    model: Optional[str] = None,
    raw_brand_model: Optional[str] = None,
    props: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    model_id = resolve_vehicle_model_image_id(
        brand=brand, model=model, raw_brand_model=raw_brand_model, props=props,
    )
    if model_id:
        return _BY_ID[model_id].image_url
    if isinstance(props, dict):
        saved_url = props.get("model_image_url")
        if isinstance(saved_url, str):
            return ensure_vehicle_model_image_version(saved_url)
    return None


def resolve_vehicle_model_image_payload(
    brand: Optional[str] = None,
    model: Optional[str] = None,
    raw_brand_model: Optional[str] = None,
    props: Optional[Dict[str, Any]] = None,
) -> Dict[str, Optional[str]]:
    model_id = resolve_vehicle_model_image_id(
        brand=brand, model=model, raw_brand_model=raw_brand_model, props=props,
    )
    url = (
        _BY_ID[model_id].image_url
        if model_id
        else resolve_vehicle_model_image_url(
            brand=brand, model=model, raw_brand_model=raw_brand_model, props=props,
        )
    )
    return {
        "model_image_id": model_id,
        "model_image_url": url,
    }
