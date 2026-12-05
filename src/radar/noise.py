"""Filtros de ruido (sección 5.4)."""

from __future__ import annotations

from datetime import datetime

from radar.models import Candidate, Filters, NoiseResult, RepoMeta

TUTORIAL_WORDS: tuple[str, ...] = (
    "tutorial",
    "tutorials",
    "course",
    "courses",
    "curso",
    "lecture",
    "lectures",
    "workshop",
    "bootcamp",
    "examples",
    "cookbook",
    "demo",
    "demos",
    "learn-",
    "learning-path",
    "homework",
    "exercises",
    "notes",
)
AWESOME_WORDS: tuple[str, ...] = ("awesome", "curated list", "awesome-list")


def looks_like_tutorial(meta: RepoMeta) -> bool | None:
    """True = claramente tutorial/curso/demo; False = claramente no; None = ambiguo.

    Usa nombre (tokens separados por -,_,.), topics y descripción. Claramente: nombre o topic contiene una de
    TUTORIAL_WORDS como token. Ambiguo: solo la descripción la menciona.
    """
    raise NotImplementedError


def looks_like_awesome(meta: RepoMeta) -> bool | None:
    """True si el nombre empieza por `awesome` o tiene topic `awesome`/`awesome-list`; None si solo la descripción
    dice "curated list"/"awesome"; False en otro caso."""
    raise NotImplementedError


def apply_filters(candidates: list[Candidate], filters: Filters, *, now: datetime) -> NoiseResult:
    """Aplica en este orden y registra el primer motivo de descarte por repo:

    not_found (meta None) -> archived -> fork -> no_license (license_spdx None; NOASSERTION se conserva)
    -> inactive (pushed_at < now - pushed_within_days) -> min_stars (stars_total < min_stars)
    -> awesome_list (looks_like_awesome True; se descarta de la medición: se usan como fuente)
    -> tutorial (looks_like_tutorial True).
    Las exclusiones solo aplican si su clave está en `filters.exclude` (archived, fork, no_license, tutorial);
    not_found, inactive y min_stars siempre aplican. Los casos None (ambiguos) se conservan y se listan en
    `ambiguous`. `dropped` solo tiene claves con al menos un repo.
    """
    raise NotImplementedError
