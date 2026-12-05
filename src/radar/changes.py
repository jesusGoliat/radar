"""Novedades semanales (sección 12.1): hechos con sus valores, sin LLM."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from radar.models import Change, RepoRow, ResearchResult

FLOOR = 10  # piso p del cambio relativo

EXIT_REASONS = {
    "archived": "archivado",
    "fork": "ahora es fork",
    "no_license": "sin licencia",
    "inactive": "sin push en el plazo del filtro",
    "min_stars": "bajo el mínimo de estrellas",
    "tutorial": "marcado como tutorial",
    "awesome_list": "marcado como lista awesome",
    "not_found": "borrado o sin acceso",
}


def relative_change(before: float, after: float, floor: float = FLOOR) -> float:
    """Δrel = (after - before) / max(before, floor)."""
    return (after - before) / max(before, floor)


def _by_key(rows: list[RepoRow]) -> dict[str, RepoRow]:
    return {r.repo.lower(): r for r in rows}


def _stars(r: RepoRow) -> int | None:
    return None if r.stars is None else r.stars.stars_30d


def _deps(r: RepoRow) -> int | None:
    return None if r.dependents is None else r.dependents.packages


def _caf(r: RepoRow) -> int | None:
    return None if r.caf is None else r.caf.value


def _top_moves(
    kind: Literal["stars_30d", "dependents"],
    prev: dict[str, RepoRow],
    curr: dict[str, RepoRow],
    getter: Callable[[RepoRow], int | None],
    slug: str,
    week: str,
    top: int,
) -> list[Change]:
    found: list[Change] = []
    for key, crow in curr.items():
        prow = prev.get(key)
        if prow is None:
            continue
        before, after = getter(prow), getter(crow)
        if before is None or after is None or before == after:
            continue
        found.append(
            Change(
                research=slug,
                week=week,
                kind=kind,
                repo=crow.repo,
                before=before,
                after=after,
                rel=relative_change(before, after),
            )
        )
    found.sort(key=lambda c: (-abs(c.rel or 0.0), -abs((c.after or 0) - (c.before or 0)), c.repo.lower()))
    return found[:top]


def compute_changes(prev: ResearchResult | None, curr: ResearchResult, *, top: int = 5) -> list[Change]:
    """Compara la investigación de la semana anterior con la actual (mismo slug).

    - prev None (primera medición) -> [] (no hay novedades la primera semana).
    - Si prev.week == curr.week -> también se compara (permite ejecuciones manuales repetidas en la misma semana).
    - Entradas: repos de curr.rows que no estaban en prev.rows (comparación sin mayúsculas). before/after None,
      after = stars_30d actual si existe.
    - Salidas: repos de prev.rows ausentes en curr.rows. reason = EXIT_REASONS[motivo] si el repo aparece en
      curr.dropped_repos[motivo]; si no, "ya no aparece en la búsqueda".
    - stars_30d y dependents (packages): para repos presentes en ambas con valor no None en ambas y cambio != 0:
      rel = relative_change(before, after); se toman los `top` con mayor |rel| (desempate: mayor |after-before|,
      luego nombre). kind "stars_30d" / "dependents".
    - caf: finalistas en ambas con CAF no None en ambas y distinto -> todos.
    - Cada Change lleva research=curr.config.slug, week=curr.week.
    Orden de la salida: entradas (por nombre), salidas (por nombre), stars_30d, dependents (por |rel| desc), caf (nombre).
    """
    if prev is None:
        return []
    slug, week = curr.config.slug, curr.week
    p, c = _by_key(prev.rows), _by_key(curr.rows)

    dropped: dict[str, str] = {}
    for motivo, repos in curr.dropped_repos.items():
        for r in repos:
            dropped.setdefault(r.lower(), EXIT_REASONS.get(motivo, motivo))

    out: list[Change] = []
    for key in sorted(c, key=lambda k: c[k].repo.lower()):
        if key not in p:
            out.append(Change(research=slug, week=week, kind="entrada", repo=c[key].repo, after=_stars(c[key])))
    for key in sorted(p, key=lambda k: p[k].repo.lower()):
        if key not in c:
            reason = dropped.get(key, "ya no aparece en la búsqueda")
            out.append(Change(research=slug, week=week, kind="salida", repo=p[key].repo, reason=reason))
    out += _top_moves("stars_30d", p, c, _stars, slug, week, top)
    out += _top_moves("dependents", p, c, _deps, slug, week, top)
    for key in sorted(c, key=lambda k: c[k].repo.lower()):
        prow = p.get(key)
        if prow is None:
            continue
        before, after = _caf(prow), _caf(c[key])
        if before is not None and after is not None and before != after:
            out.append(Change(research=slug, week=week, kind="caf", repo=c[key].repo, before=before, after=after))
    return out
