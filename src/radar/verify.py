"""Verificación de métricas contra sus fuentes (sección 14.2).

- Estrellas ganadas: la suma de la serie diaria entre dos mediciones = diferencia de stargazerCount.
- Dependientes: comparado con la ficha pública del registro del paquete elegido.
- CAF: comparado con un cálculo independiente desde /stats/contributors.
"""

from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

from pydantic import BaseModel, Field

from radar.http import EcosystemsClient, GitHubClient, RadarHTTPError
from radar.metrics.caf import compute_caf, is_bot
from radar.metrics.dependents import lookup
from radar.metrics.stars import daily_series
from radar.models import WeekStars

HISTORY_MAX_PAGES = 60
LAST_DAYS = 14
STATS_RETRIES = 8
STATS_WAIT_S = 5.0  # GitHub calcula las estadísticas en segundo plano (202)

REGISTRIES = {
    "pypi": "pypi.org",
    "npm": "npmjs.org",
    "cargo": "crates.io",
    "rubygems": "rubygems.org",
    "go": "proxy.golang.org",
    "maven": "repo1.maven.org",
    "nuget": "nuget.org",
    "packagist": "packagist.org",
}


class StarCheckpoint(BaseModel):
    repo: str
    at: datetime
    stargazer_count: int
    history_sum: int | None = None  # None si la historia quedó incompleta
    last_day_sum: dict[str, int] = Field(default_factory=dict)  # fecha ISO -> estrellas de ese día (últimos 14 días)


def take_checkpoint(gh: GitHubClient, repo: str, now: datetime) -> StarCheckpoint:
    info = gh.get_json(f"/repos/{repo}")
    count = int(info["stargazers_count"])
    items, truncated = gh.get_pages(f"/repos/{repo}/stargazers/history", max_pages=HISTORY_MAX_PAGES)
    weeks = [WeekStars.model_validate(w) for w in items]
    series = daily_series(weeks)
    since = now.date() - timedelta(days=LAST_DAYS - 1)
    return StarCheckpoint(
        repo=repo,
        at=now,
        stargazer_count=count,
        history_sum=None if truncated else sum(n for _, n in series),
        last_day_sum={d.isoformat(): n for d, n in series if since <= d <= now.date()},
    )


def compare_checkpoints(a: StarCheckpoint, b: StarCheckpoint, tolerance: float = 0.02) -> dict[str, Any]:
    """Compara dos mediciones del mismo repo.

    delta_count = diferencia de stargazer_count; delta_series = suma de los días de `b` desde `a.at.date()`
    (inclusive) menos lo que `a` ya tenía para esos mismos días. Solo hay 14 días de detalle por medición.
    Tolerancia: max(2, tolerance * |delta_count|). Los límites de semana pueden no estar en UTC y el día de
    hoy está en curso, por eso se tolera ±2; las estrellas retiradas también separan ambas cifras.
    """
    start = a.at.date().isoformat()
    delta_series = sum(n - a.last_day_sum.get(d, 0) for d, n in b.last_day_sum.items() if d >= start)
    delta_count = b.stargazer_count - a.stargazer_count
    out: dict[str, Any] = {
        "repo": b.repo,
        "delta_count": delta_count,
        "delta_series": delta_series,
        "ok": abs(delta_count - delta_series) <= max(2, tolerance * abs(delta_count)),
        "total_match": None if b.history_sum is None else b.history_sum == b.stargazer_count,
    }
    return out


def save_checkpoints(path: Path, items: list[StarCheckpoint]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([c.model_dump(mode="json") for c in items], indent=1), encoding="utf-8")


def load_checkpoints(path: Path) -> list[StarCheckpoint]:
    return [StarCheckpoint.model_validate(x) for x in json.loads(path.read_text(encoding="utf-8"))]


def check_dependents(eco: EcosystemsClient, repo: str, primary_language: str | None, today: date) -> dict[str, Any]:
    dep = lookup(eco, repo, primary_language=primary_language, today=today)
    if dep.ecosystem is None or dep.package_name is None:
        return {"repo": repo, "ours": None, "public": None, "ok": True}
    registry = REGISTRIES.get(dep.ecosystem)
    if registry is None:
        return {"repo": repo, "ours": dep.packages, "public": "sin_registro", "ok": False}
    page = eco.get_json(f"/registries/{registry}/packages/{quote(dep.package_name, safe='')}")
    public = page.get("dependent_packages_count") if isinstance(page, dict) else None
    return {"repo": repo, "ours": dep.packages, "public": public, "ok": public is not None and public == dep.packages}


def check_caf(gh: GitHubClient, repo: str) -> dict[str, Any]:
    from radar.metrics.caf import fetch_caf

    ours = fetch_caf(gh, repo).value
    data: Any = None
    for attempt in range(STATS_RETRIES):
        try:
            resp = gh.request("GET", f"/repos/{repo}/stats/contributors")
            data = resp.json()
            break
        except RadarHTTPError as e:
            if e.status != 202:
                raise
            if attempt < STATS_RETRIES - 1:
                time.sleep(STATS_WAIT_S)
    if not isinstance(data, list):
        return {"repo": repo, "ours": ours, "independent": None, "ok": False, "note": "stats/contributors no disponible (202)"}
    people: list[dict[str, Any]] = []
    for item in data:
        author = item.get("author") or {}
        people.append(
            {"login": author.get("login", ""), "type": author.get("type", "User"), "contributions": int(item.get("total", 0))}
        )
    people = [p for p in people if not is_bot(p)]
    indep = compute_caf(people).value
    ok = ours == indep or (ours is not None and indep is not None and abs(ours - indep) <= 1)
    return {
        "repo": repo,
        "ours": ours,
        "independent": indep,
        "ok": ok,
        "note": "stats/contributors solo devuelve los 100 principales",
    }


def _mark(ok: Any) -> str:
    return "sí" if ok is True else ("no" if ok is False else "—")


def render_report(stars_rows: list[dict[str, Any]], dep_rows: list[dict[str, Any]], caf_rows: list[dict[str, Any]]) -> str:
    out = ["# Verificación de métricas", "", "## Estrellas ganadas", ""]
    out += ["| Repo | Δ stargazers | Δ serie diaria | Total coincide | OK |", "|---|---:|---:|---|---|"]
    for r in stars_rows:
        out.append(f"| {r['repo']} | {r['delta_count']} | {r['delta_series']} | {_mark(r.get('total_match'))} | {_mark(r['ok'])} |")
    out += ["", "## Dependientes", "", "| Repo | Nuestro | Ficha pública | OK |", "|---|---:|---:|---|"]
    for r in dep_rows:
        out.append(
            f"| {r['repo']} | {r['ours'] if r['ours'] is not None else '—'} | "
            f"{r['public'] if r['public'] is not None else '—'} | {_mark(r['ok'])} |"
        )
    out += ["", "## CAF", "", "| Repo | Nuestro | Independiente | OK | Nota |", "|---|---:|---:|---|---|"]
    for r in caf_rows:
        out.append(
            f"| {r['repo']} | {r['ours'] if r['ours'] is not None else '—'} | "
            f"{r['independent'] if r['independent'] is not None else '—'} | {_mark(r['ok'])} | {r.get('note', '')} |"
        )
    return "\n".join(out) + "\n"
