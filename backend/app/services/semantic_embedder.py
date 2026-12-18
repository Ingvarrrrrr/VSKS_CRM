"""Локальный семантический эмбеддер (MTSAIR RuModernBERT + лексический fallback).

Автопоиск локальной модели без сетевых обращений (`local_files_only=True`):
  1. Переменная окружения `SEMANTIC_MODEL_PATH`
  2. `D:\\llm\\hf_cache\\hub\\models--MTSAIR--RuModernBertSmallTripleMerge\\snapshots\\*`
     (и fallback на `MTSAIR/RuModernBertSmall`)
  3. Стандартный кэш HuggingFace (`HF_HOME` / `HUGGINGFACE_HUB_CACHE` / `~/.cache/huggingface/hub`).

Если в окружении нет `torch`/`transformers` или локальных весов, автоматически
переключается на детерминированный гибридный эмбеддер (символьные n-граммы +
стемминг + словарь синонимов закупок РФ) — никогда не падает.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.services.feo_payroll import is_payroll_name

_MODEL_NAMES = (
    "MTSAIR/RuModernBertSmallTripleMerge",
    "MTSAIR/RuModernBertSmall",
)
_FALLBACK_DIM = 320
_MAX_CACHE_SIZE = 4096

# Группы синонимов для закупок РФ (расширение запроса и кандидатов).
_SYNONYM_GROUPS: Tuple[Tuple[str, ...], ...] = (
    ("бензин", "гсм", "топливо", "дизель", "дт", "аи-92", "аи-95", "аи92", "аи95", "заправка", "топливная", "нефтепродукт"),
    ("билет", "билеты", "авиа", "авиабилет", "жд", "железнодорож", "перелет", "переезд", "проезд", "транспортиров", "перевозк", "трансфер"),
    ("проживан", "гостиница", "отель", "размещение", "хостел", "жилье", "ночлег", "койко"),
    ("канцеляр", "канцтовар", "бумага", "ручка", "карандаш", "офис", "принадлежност", "скрепк", "папк", "блокнот", "маркер"),
    ("слет", "слёт", "семинар", "форум", "выставка", "конференция", "фестиваль", "соревнован", "мероприятие", "событие", "турслет"),
    ("форма", "форменн", "одежда", "обмундирован", "костюм", "футболка", "куртка", "комбинезон", "экипировка", "спецодежда", "кепи", "кепка", "обувь"),
    ("ремонт", "то", "техобслужив", "обслуживан", "сервис", "запчаст", "диагностика", "починк", "авторемонт"),
    ("аренд", "наем", "наём", "помещени", "офис", "площадк", "зал", "склад"),
    ("компьютер", "ноутбук", "оргтехника", "принтер", "мфу", "монитор", "сервер", "пк", "оборудован", "техника"),
    ("полиграф", "печать", "типограф", "буклет", "баннер", "сертификат", "стенд", "сувенир", "раздаточн"),
    ("питан", "кейтеринг", "кофе-брейк", "обед", "ужин", "завтрак", "продукт", "вода", "столов"),
    ("фот", "зарплат", "заработн", "оклад", "премия", "отчислен", "взнос", "ндфл", "страхов", "персонал", "оплата труда"),
    ("командиров", "суточн", "возмещени", "авансов"),
    ("связь", "интернет", "телефон", "мобильн", "хостинг", "канал", "тариф"),
    ("страхован", "осаго", "каско", "полис"),
    ("доставка", "логистика", "почта", "курьер", "груз", "экспедирован"),
    ("автотранспорт", "автомобил", "машина", "автопарк", "шины", "аккумулятор"),
)

_TOKEN_SYNONYM_CLUSTER: Dict[str, int] = {}
for _idx, _grp in enumerate(_SYNONYM_GROUPS):
    for _stem in _grp:
        _TOKEN_SYNONYM_CLUSTER[_stem] = _idx

_BACKEND_STATE: Dict[str, Any] = {
    "initialized": False,
    "mode": "fallback",  # "transformers" | "sentence_transformers" | "fallback"
    "model_path": None,
    "tokenizer": None,
    "model": None,
    "torch": None,
}
_VECTOR_CACHE: Dict[str, List[float]] = {}


def _find_local_model_path() -> Optional[str]:
    """Ищет локальную модель MTSAIR без сетевых запросов."""
    env_path = (os.environ.get("SEMANTIC_MODEL_PATH") or "").strip()
    if env_path and Path(env_path).exists():
        return env_path

    cache_roots: List[Path] = [Path(r"D:\llm\hf_cache\hub")]
    for var in ("HUGGINGFACE_HUB_CACHE", "HF_HUB_CACHE", "HF_HOME"):
        val = (os.environ.get(var) or "").strip()
        if val:
            p = Path(val)
            cache_roots.append(p / "hub" if var == "HF_HOME" else p)
    cache_roots.append(Path.home() / ".cache" / "huggingface" / "hub")

    for model_name in _MODEL_NAMES:
        repo_dir = f"models--{model_name.replace('/', '--')}"
        for root in cache_roots:
            snaps = root / repo_dir / "snapshots"
            if snaps.is_dir():
                children = sorted(
                    [c for c in snaps.iterdir() if c.is_dir() and (c / "config.json").is_file()],
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if children:
                    return str(children[0])
            direct = root / model_name
            if direct.is_dir() and (direct / "config.json").is_file():
                return str(direct)
    return None


def _ensure_backend_loaded() -> None:
    """Лениво загружает локальный трансформер, либо переключается на fallback."""
    if _BACKEND_STATE["initialized"]:
        return
    _BACKEND_STATE["initialized"] = True

    model_path = _find_local_model_path()
    if not model_path:
        _BACKEND_STATE["mode"] = "fallback"
        return

    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    try:
        import json
        import torch
        from transformers import AutoModel, AutoTokenizer, PreTrainedTokenizerFast

        tok = None
        try:
            tok = AutoTokenizer.from_pretrained(model_path, local_files_only=True)
        except Exception:
            tok_json = Path(model_path) / "tokenizer.json"
            cfg_json = Path(model_path) / "tokenizer_config.json"
            if tok_json.is_file():
                cfg = json.loads(cfg_json.read_text(encoding="utf-8")) if cfg_json.is_file() else {}
                tok = PreTrainedTokenizerFast(
                    tokenizer_file=str(tok_json),
                    unk_token=cfg.get("unk_token", "[UNK]"),
                    sep_token=cfg.get("sep_token", "[SEP]"),
                    pad_token=cfg.get("pad_token", "[PAD]"),
                    cls_token=cfg.get("cls_token", "[CLS]"),
                    mask_token=cfg.get("mask_token", "[MASK]"),
                )
        if tok is None:
            raise RuntimeError("Tokenizer could not be loaded locally")

        mod = AutoModel.from_pretrained(model_path, local_files_only=True)
        mod.eval()
        _BACKEND_STATE.update({
            "mode": "transformers",
            "model_path": model_path,
            "tokenizer": tok,
            "model": mod,
            "torch": torch,
        })
        return
    except Exception:
        pass

    try:
        from sentence_transformers import SentenceTransformer

        st_model = SentenceTransformer(model_path, local_files_only=True)
        _BACKEND_STATE.update({
            "mode": "sentence_transformers",
            "model_path": model_path,
            "model": st_model,
        })
        return
    except Exception:
        _BACKEND_STATE["mode"] = "fallback"


def _normalize_text(text: str) -> str:
    s = (text or "").lower().replace("ё", "е")
    s = re.sub(r"[^\w\s-]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _extract_tokens_and_clusters(text: str) -> Tuple[List[str], set[int]]:
    norm = _normalize_text(text)
    raw_tokens = [t for t in re.split(r"[\s_-]+", norm) if len(t) >= 2]
    clusters: set[int] = set()
    stems: List[str] = []
    for tok in raw_tokens:
        stems.append(tok[:6] if len(tok) > 6 else tok)
        for key, cid in _TOKEN_SYNONYM_CLUSTER.items():
            if " " in key:
                continue
            if len(key) <= 3:
                if tok == key:
                    clusters.add(cid)
            elif tok.startswith(key):
                clusters.add(cid)
    # Multi-word synonym phrases (e.g. "оплата труда")
    for key, cid in _TOKEN_SYNONYM_CLUSTER.items():
        if " " in key and re.search(rf"(?<!\w){re.escape(key)}(?!\w)", norm):
            clusters.add(cid)
    return stems, clusters


def _fallback_embed_one(text: str) -> List[float]:
    vec = [0.0] * _FALLBACK_DIM
    norm = _normalize_text(text)
    if not norm:
        return vec

    stems, clusters = _extract_tokens_and_clusters(norm)
    features: List[Tuple[str, float]] = []
    for st in stems:
        features.append((f"w:{st}", 2.0))
    for cid in clusters:
        features.append((f"syn:{cid}", 3.0))
    padded = f" {norm} "
    for n in (3, 4):
        for i in range(max(0, len(padded) - n + 1)):
            features.append((f"ng:{padded[i:i+n]}", 0.5))

    for feat, weight in features:
        h = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % _FALLBACK_DIM
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    sq = math.sqrt(sum(v * v for v in vec))
    if sq > 1e-12:
        vec = [v / sq for v in vec]
    return vec


def _transformers_embed_batch(texts: List[str]) -> List[List[float]]:
    torch = _BACKEND_STATE["torch"]
    tok = _BACKEND_STATE["tokenizer"]
    mod = _BACKEND_STATE["model"]
    enc = tok(
        texts,
        padding=True,
        truncation=True,
        max_length=128,
        return_tensors="pt",
        return_token_type_ids=False,
    )
    # Remove token_type_ids if tokenizer added them anyway
    enc.pop("token_type_ids", None)
    with torch.no_grad():
        out = mod(**enc)
        mask = enc["attention_mask"].unsqueeze(-1).float()
        emb = (out.last_hidden_state * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
        emb = torch.nn.functional.normalize(emb, p=2, dim=1)
    return [[float(x) for x in row] for row in emb.cpu().tolist()]


def embed_texts(texts: List[str]) -> List[List[float]]:
    """Возвращает L2-нормализованные эмбеддинги для списка строк."""
    if not texts:
        return []
    _ensure_backend_loaded()

    results: List[Optional[List[float]]] = [None] * len(texts)
    missing_indices: List[int] = []
    missing_texts: List[str] = []

    mode = _BACKEND_STATE["mode"]
    for i, txt in enumerate(texts):
        clean = (txt or "").strip()
        cache_key = f"{mode}:{clean}"
        if cache_key in _VECTOR_CACHE:
            results[i] = _VECTOR_CACHE[cache_key]
        else:
            missing_indices.append(i)
            missing_texts.append(clean or " ")

    if missing_texts:
        computed: List[List[float]]
        if mode == "transformers":
            try:
                computed = _transformers_embed_batch(missing_texts)
            except Exception:
                computed = [_fallback_embed_one(t) for t in missing_texts]
        elif mode == "sentence_transformers":
            try:
                arr = _BACKEND_STATE["model"].encode(missing_texts, normalize_embeddings=True)
                computed = [[float(x) for x in row] for row in arr]
            except Exception:
                computed = [_fallback_embed_one(t) for t in missing_texts]
        else:
            computed = [_fallback_embed_one(t) for t in missing_texts]

        if len(_VECTOR_CACHE) > _MAX_CACHE_SIZE:
            _VECTOR_CACHE.clear()
        for idx, vec in zip(missing_indices, computed):
            clean = (texts[idx] or "").strip()
            _VECTOR_CACHE[f"{mode}:{clean}"] = vec
            results[idx] = vec

    return [r if r is not None else _fallback_embed_one("") for r in results]


def _cosine(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def _lexical_and_synonym_score(query: str, cand_text: str) -> Tuple[float, List[str]]:
    q_stems, q_clusters = _extract_tokens_and_clusters(query)
    c_stems, c_clusters = _extract_tokens_and_clusters(cand_text)

    reasons: List[str] = []
    shared_clusters = q_clusters & c_clusters
    syn_score = 0.0
    if shared_clusters:
        syn_score = min(1.0, len(shared_clusters) / max(1, len(q_clusters | c_clusters)) + 0.45)
        matched_words = [
            _SYNONYM_GROUPS[cid][0] for cid in sorted(shared_clusters)
        ]
        reasons.append(f"синонимы закупок: {', '.join(matched_words)}")

    q_set = {s for s in q_stems if len(s) >= 3}
    c_set = {s for s in c_stems if len(s) >= 3}
    lex_score = 0.0
    if q_set and c_set:
        overlap = q_set & c_set
        if overlap:
            lex_score = len(overlap) / math.sqrt(len(q_set) * len(c_set))
            reasons.append(f"совпадение слов: {', '.join(sorted(overlap)[:3])}")

    # Direct substring boost
    qn = _normalize_text(query)
    cn = _normalize_text(cand_text)
    if qn and cn and (qn in cn or cn in qn):
        lex_score = max(lex_score, 0.9)

    combined = max(syn_score, lex_score)
    if syn_score > 0 and lex_score > 0:
        combined = min(1.0, 0.65 * syn_score + 0.35 * lex_score + 0.15)
    return min(1.0, combined), reasons


def _candidate_text(cand: Dict[str, Any]) -> str:
    if cand.get("text"):
        return str(cand["text"])
    parts = [
        str(cand[k]).strip()
        for k in ("name", "title", "description", "code")
        if cand.get(k)
    ]
    return " ".join(parts)


def _center_and_normalize(vec: List[float], mean_vec: List[float]) -> List[float]:
    diff = [v - m for v, m in zip(vec, mean_vec)]
    sq = sum(x * x for x in diff)
    if sq <= 1e-12:
        return diff
    inv = 1.0 / math.sqrt(sq)
    return [x * inv for x in diff]


def match_best(query: str, candidates: List[Dict[str, Any]], top_k: int = 3) -> List[Dict[str, Any]]:
    """Подбирает top_k наиболее подходящих кандидатов к строке `query`."""
    if not query or not candidates or top_k <= 0:
        return []

    cand_texts = [_candidate_text(c) for c in candidates]
    vectors = embed_texts([query] + cand_texts)
    q_vec = vectors[0]
    c_vecs = vectors[1:]

    mode = _BACKEND_STATE["mode"]
    # Центрирование по корпусу кандидатов (mean centering) снимает анизотропию
    # сырого RuModernBERT и раздвигает шкалу в реальный смысловой диапазон.
    if mode in ("transformers", "sentence_transformers") and len(c_vecs) >= 2 and q_vec:
        dim = len(q_vec)
        mean_vec = [sum(cv[d] for cv in c_vecs) / len(c_vecs) for d in range(dim)]
        q_vec = _center_and_normalize(q_vec, mean_vec)
        c_vecs = [_center_and_normalize(cv, mean_vec) for cv in c_vecs]

    raw_cosines = [_cosine(q_vec, cv) for cv in c_vecs]

    scored: List[Tuple[float, Dict[str, Any]]] = []
    mode_label = "RuModernBERT" if mode != "fallback" else "лексика+синонимы"

    for cand, c_text, cos in zip(candidates, cand_texts, raw_cosines):
        lex_score, lex_reasons = _lexical_and_synonym_score(query, c_text)
        sem_norm = max(0.0, min(1.0, cos))

        if lex_score >= 0.45:
            final_score = min(0.99, 0.65 * lex_score + 0.35 * sem_norm + 0.08)
        elif lex_score > 0:
            final_score = min(0.95, 0.50 * lex_score + 0.50 * sem_norm)
        else:
            final_score = min(0.90, 0.78 * sem_norm)

        reason_parts = []
        if lex_reasons:
            reason_parts.extend(lex_reasons)
        reason_parts.append(f"семантика ({mode_label}): {cos:.2f}")

        item = dict(cand)
        item["score"] = round(float(final_score), 4)
        item["confidence"] = item["score"]
        item["reason"] = "; ".join(reason_parts)
        scored.append((final_score, item))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:top_k]]


_EVENT_RE = re.compile(
    r"сл[её]т|семинар|форум|выставк|конференци|фестивал|соревнован|турсл[её]т|мероприяти",
    re.IGNORECASE,
)
_UNIFORM_RE = re.compile(
    r"аренд|коммунальн|связ|интернет|хостинг|сопровождени|ежемесячн|содержани[ея]\s+штаба",
    re.IGNORECASE,
)
_GOODS_RE = re.compile(
    r"бензин|гсм|топлив|канцеляр|бумаг|компьютер|ноутбук|принтер|оборудован|"
    r"одежд|форменн|обмундирован|комбинезон|футболк|куртк|экипировк|закупк\w+\s+(?:товар|комплект|рабочих|канц)",
    re.IGNORECASE,
)
_SERVICES_RE = re.compile(
    r"услуг|ремонт|обслуживан|транспортировк|проживани|питани|командировоч|"
    r"суточн|возмещени|полиграфи|билет|проезд|обучающ|проведени|участи[ея]\s+в|аренд",
    re.IGNORECASE,
)


def classify_feo_item(name: str, note: str = "", method: str = "") -> Tuple[str, str]:
    """Классифицирует строку ФЭО -> (item_type, default_mode).

    item_type: "goods" | "services" | "payroll" | "other"
    default_mode: "history" | "uniform" | "event"
    """
    full = " ".join(p for p in (name or "", note or "", method or "") if p).strip()
    name_l = (name or "").lower()

    if (
        is_payroll_name(name)
        or "отчисления с заработной платы" in name_l
        or "страховых взносов" in name_l
        or "внебюджетные фонды" in name_l
        or "ндфл" in name_l
    ):
        return "payroll", "uniform"

    # «ремонт техники» — услуга, не товар; «проведение семинара» — услуга-мероприятие
    if _EVENT_RE.search(name_l):
        if "одежд" in name_l or "комплекта" in name_l:
            return "goods", "event"
        return "services", "event"

    if "ремонт" in name_l or "аренд" in name_l or "услуг" in name_l:
        mode = "uniform" if _UNIFORM_RE.search(name_l) else "history"
        return "services", mode

    if _GOODS_RE.search(name_l):
        return "goods", "history"

    if _SERVICES_RE.search(name_l) or _SERVICES_RE.search(full):
        mode = "uniform" if _UNIFORM_RE.search(full) else "history"
        return "services", mode

    if _GOODS_RE.search(full):
        return "goods", "history"

    return "other", "history"
