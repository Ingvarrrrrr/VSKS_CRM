"""Поиск по справочнику ОКПД2 с группировкой по разделам и релевантным ранжированием."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import get_current_user
from app.database import get_db
from app.models.okpd2_code import Okpd2Code
from app.services.advance_accounting_rules import norm_ru, stem_ru, tokenize_ru

router = APIRouter(prefix="/api/okpd2", tags=["okpd2"])

OKPD2_SECTION_NAMES: dict[str, str] = {
    "A": "Раздел A — Продукция сельского, лесного и рыбного хозяйства",
    "B": "Раздел B — Продукция горнодобывающих производств",
    "C": "Раздел C — Продукция обрабатывающих производств",
    "D": "Раздел D — Электроэнергия, газ, пар и кондиционирование воздуха",
    "E": "Раздел E — Водоснабжение и водоотведение",
    "F": "Раздел F — Сооружения и строительные работы",
    "G": "Раздел G — Оптовая и розничная торговля; ремонт автотранспорта",
    "H": "Раздел H — Услуги транспорта и складского хозяйства",
    "I": "Раздел I — Услуги гостиниц и ресторанов",
    "J": "Раздел J — Услуги в области информации и связи",
    "K": "Раздел K — Услуги финансовые и страховые",
    "L": "Раздел L — Услуги, связанные с недвижимым имуществом",
    "M": "Раздел M — Услуги профессиональные, научные и технические",
    "N": "Раздел N — Услуги административные и вспомогательные",
    "O": "Раздел O — Государственное управление и социальное обеспечение",
    "P": "Раздел P — Услуги в области образования",
    "Q": "Раздел Q — Услуги в области здравоохранения и социальные услуги",
    "R": "Раздел R — Искусство, развлечения, отдых и спорт",
    "S": "Раздел S — Прочие услуги",
    "T": "Раздел T — Услуги домашних хозяйств",
    "U": "Раздел U — Услуги экстерриториальных организаций",
}

_SECTION_BY_CLASS_RANGE: list[tuple[int, int, str]] = [
    (1, 3, "A"), (5, 9, "B"), (10, 33, "C"), (35, 35, "D"), (36, 39, "E"),
    (41, 43, "F"), (45, 47, "G"), (49, 53, "H"), (55, 56, "I"), (58, 63, "J"),
    (64, 66, "K"), (68, 68, "L"), (69, 75, "M"), (77, 82, "N"), (84, 84, "O"),
    (85, 85, "P"), (86, 88, "Q"), (90, 93, "R"), (94, 96, "S"), (97, 98, "T"),
    (99, 99, "U"),
]


def _resolve_section(code: str, section: Optional[str]) -> str:
    if section and section.strip().upper() in OKPD2_SECTION_NAMES:
        return section.strip().upper()
    prefix = (code or "").split(".", 1)[0][:2]
    if prefix.isdigit():
        num = int(prefix)
        for lo, hi, sec in _SECTION_BY_CLASS_RANGE:
            if lo <= num <= hi:
                return sec
    return ""


def _resolve_group(code: str, section: Optional[str]) -> tuple[str, str]:
    sec = _resolve_section(code, section)
    group = OKPD2_SECTION_NAMES.get(sec, "Раздел ОКПД2")
    return sec, group


def _row_to_out(row: Okpd2Code) -> dict:
    sec, group = _resolve_group(row.code, row.section)
    return {
        "code": row.code,
        "name": row.name,
        "section": sec or row.section,
        "group": group,
    }


@router.get("")
async def search_okpd2(
    q: str = Query("", description="Строка поиска (код или название; пусто — классы/разделы ОКПД2)"),
    limit: int = Query(default=100, le=200, ge=1),
    _user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[dict]:
    """Поиск по справочнику ОКПД2.

    - При пустом `q` возвращает 2-значные классы ОКПД2 с полем `group` (название раздела).
    - При `q` из цифр — поиск по префиксу кода.
    - При текстовом `q` — динамический многословный поиск с ранжированием по релевантности.
    """
    q = (q or "").strip()

    if not q:
        stmt = (
            select(Okpd2Code)
            .where(func.length(Okpd2Code.code) == 2)
            .order_by(Okpd2Code.code)
            .limit(limit)
        )
        rows = [r for r in (await db.execute(stmt)).scalars().all() if len(r.code) == 2 and r.code.isdigit()]
        return [_row_to_out(r) for r in rows[:limit]]

    if q[0].isdigit():
        stmt = (
            select(Okpd2Code)
            .where(Okpd2Code.code.like(q + "%"))
            .order_by(Okpd2Code.code)
            .limit(limit)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return [_row_to_out(r) for r in rows]

    if len(q) < 2:
        return []

    q_low = norm_ru(q)
    words = tokenize_ru(q_low, min_len=2, keep_stopwords=False)
    if not words:
        words = tokenize_ru(q_low, min_len=2, keep_stopwords=True)
    if not words:
        return []

    stems = [stem_ru(w) for w in words[:5]]
    has_agro = any(
        w.startswith(("зерн", "пшен", "боб", "соев", "семен", "лес", "брев", "древ", "сельск", "рыб"))
        for w in words
    )

    pool_limit = max(limit * 3, 150)
    candidates_map: dict[str, Okpd2Code] = {}

    if len(stems) >= 2:
        and_clauses = [func.lower(Okpd2Code.name).like(f"%{st}%") for st in stems]
        stmt_and = select(Okpd2Code).where(and_(*and_clauses)).limit(pool_limit)
        for r in (await db.execute(stmt_and)).scalars().all():
            candidates_map[r.code] = r

    if len(candidates_map) < limit:
        or_clauses = [func.lower(Okpd2Code.name).like(f"%{st}%") for st in stems]
        stmt_or = select(Okpd2Code).where(or_(*or_clauses))
        if not has_agro:
            stmt_or = stmt_or.where(
                ~Okpd2Code.code.like("01.%"),
                ~Okpd2Code.code.like("02.%"),
                ~Okpd2Code.code.like("03.%"),
            )
        for r in (await db.execute(stmt_or.limit(pool_limit))).scalars().all():
            candidates_map[r.code] = r

    scored: list[tuple[Okpd2Code, float]] = []
    for row in candidates_map.values():
        name_low = norm_ru(row.name)
        matched = sum(1 for st in stems if st in name_low)
        if matched == 0:
            continue
        score = matched * 15.0
        if q_low in name_low:
            score += 50.0
        if matched == len(stems):
            score += 25.0
        if any(name_low.startswith(st) for st in stems):
            score += 6.0
        if not has_agro and row.code.startswith(("01.", "02.", "03.")):
            score -= 5.0
        score -= min(len(row.code), 16) * 0.01
        scored.append((row, score))

    scored.sort(key=lambda pair: (-pair[1], pair[0].code))
    return [_row_to_out(r) for r, _ in scored[:limit]]
