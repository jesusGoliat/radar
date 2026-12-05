"""Filtros de ruido (sección 5.4)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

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


_SPLIT_RE = re.compile(r"[-_.\s/]+")
_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return [t for t in _SPLIT_RE.split(text.lower()) if t]


def _has_word(tokens: list[str], word: str) -> bool:
    """`word` como token (o secuencia de tokens). `learn-` equivale al token `learn`."""
    wt = _tokens(word)
    n = len(wt)
    return any(tokens[i : i + n] == wt for i in range(len(tokens) - n + 1))


def _repo_name(meta: RepoMeta) -> str:
    return meta.name_with_owner.rsplit("/", 1)[-1]


def looks_like_tutorial(meta: RepoMeta) -> bool | None:
    """True = claramente tutorial/curso/demo; False = claramente no; None = ambiguo.

    Usa nombre (tokens separados por -,_,.), topics y descripción. Claramente: nombre o topic contiene una de
    TUTORIAL_WORDS como token. Ambiguo: solo la descripción la menciona.
    """
    name_tokens = _tokens(_repo_name(meta))
    topic_tokens: list[str] = []
    for topic in meta.topics:
        topic_tokens.extend(_tokens(topic))
    if any(_has_word(name_tokens, w) or _has_word(topic_tokens, w) for w in TUTORIAL_WORDS):
        return True
    desc_tokens = _WORD_RE.findall(meta.description.lower())
    if any(_has_word(desc_tokens, w) for w in TUTORIAL_WORDS):
        return None
    return False


def looks_like_awesome(meta: RepoMeta) -> bool | None:
    """True si el nombre empieza por `awesome` o tiene topic `awesome`/`awesome-list`; None si solo la descripción
    dice "curated list"/"awesome"; False en otro caso."""
    if _repo_name(meta).lower().startswith("awesome"):
        return True
    if any(t.lower() in ("awesome", "awesome-list") for t in meta.topics):
        return True
    desc = meta.description.lower()
    if "curated list" in desc or "awesome" in desc:
        return None
    return False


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
    exclude = set(filters.exclude)
    cutoff = now - timedelta(days=filters.pushed_within_days)
    kept: list[Candidate] = []
    dropped: dict[str, list[str]] = {}
    ambiguous: list[str] = []

    for cand in candidates:
        meta = cand.meta
        reason: str | None = None
        if meta is None:
            reason = "not_found"
        elif "archived" in exclude and meta.is_archived:
            reason = "archived"
        elif "fork" in exclude and meta.is_fork:
            reason = "fork"
        elif "no_license" in exclude and meta.license_spdx is None:
            reason = "no_license"
        elif meta.pushed_at < cutoff:
            reason = "inactive"
        elif meta.stars_total < filters.min_stars:
            reason = "min_stars"
        elif looks_like_awesome(meta) is True:
            reason = "awesome_list"
        elif "tutorial" in exclude and looks_like_tutorial(meta) is True:
            reason = "tutorial"
        if reason is not None:
            dropped.setdefault(reason, []).append(cand.repo)
            continue
        kept.append(cand)
        if meta is not None and (looks_like_awesome(meta) is None or looks_like_tutorial(meta) is None):
            ambiguous.append(cand.repo)
    return NoiseResult(kept=kept, dropped=dropped, ambiguous=ambiguous)
