"""Dashboard estático (sección 13). Jinja2 con autoescape, sin HTML crudo, sin recursos remotos.

Estructura generada en `out_dir`:
    feed.xml                                     feed Atom con las novedades semanales
    index.html                                   índice de investigaciones (fecha de la última medición)
    <slug>/index.html                            página de la investigación
    repos/<owner>__<repo>/index.html             página por repo (historial semanal, procedencia, ficha)
    como-se-calcula/<metrica>.html               stars_30d, accel_rel, dependents, caf, last_commit
    static/sort.js, static/style.css             servidos desde el repo (script-src 'self')
    .nojekyll
"""

from __future__ import annotations

import shutil
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup

from radar import fmt
from radar.metrics.stars import daily_series
from radar.models import SLUG_RE, CAFResult, Change, MetricsRecord, RepoRow, ResearchResult, iso_week, repo_dir_name
from radar.report import DROP_LABELS
from radar.site.feed import build_feed
from radar.site.help import HELP
from radar.sorting import SORT_LABELS, metric_value
from radar.storage import Store

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
METRIC_PAGES = ("stars_30d", "accel_rel", "dependents", "caf", "last_commit")

_HERE = Path(__file__).parent
_DESC_MAX = 200
_RECENT_WEEKS = 4


def sparkline_svg(daily: list[int], width: int = 120, height: int = 24) -> str:
    """Minigráfica SVG (polyline) de estrellas diarias, más antiguo a la izquierda. Sin JS.
    Escala vertical al máximo de la serie (todo ceros -> línea plana abajo). Devuelve un fragmento `<svg ...>`
    con role="img" y aria-label "Estrellas diarias, últimos 365 días: total N". Solo números en los atributos."""
    n = len(daily)
    top = max(daily, default=0)
    pad = 1.0
    pts: list[str] = []
    for i, v in enumerate(daily):
        x = pad + (width - 2 * pad) * (i / (n - 1) if n > 1 else 0.0)
        frac = (v / top) if top > 0 else 0.0
        y = (height - pad) - (height - 2 * pad) * frac
        pts.append(f"{x:.1f},{y:.1f}")
    total = int(sum(daily))
    return str(
        Markup(
            '<svg class="spark" role="img" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            'aria-label="Estrellas diarias, últimos 365 días: total {t}">'
            '<polyline points="{p}"/></svg>'
        ).format(w=int(width), h=int(height), t=total, p=" ".join(pts))
    )


def _env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(_HERE / "templates"),
        autoescape=select_autoescape(["html"], default=True),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals["CSP"] = CSP
    return env


def _trunc(text: str, n: int = _DESC_MAX) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _val(v: float | None) -> str:
    return "" if v is None else repr(float(v))


def _daily(store: Store, row: RepoRow) -> list[int] | None:
    hist = store.load_stars(row.repo)
    if hist is not None:
        vals = [n for _, n in daily_series(hist.weeks)][-365:]
    elif row.stars is not None and row.stars.daily_365:
        vals = list(row.stars.daily_365)[-365:]
    else:
        return None
    return [0] * (365 - len(vals)) + vals


def _spark(daily: list[int] | None) -> Markup | str:
    # Única excepción a «nada de HTML crudo»: el SVG solo contiene números generados por código.
    return Markup(sparkline_svg(daily)) if daily is not None else "—"


def _selections(res: ResearchResult) -> str:
    f = res.funnel
    dropped = ", ".join(f"{n} {DROP_LABELS.get(k, k)}" for k, n in sorted(res.dropped.items()) if n)
    cfg = res.config
    return (
        f"Selecciones aplicadas: {f.get('search', 0)} repos de búsqueda + {f.get('awesome', 0)} de listas awesome "
        f"→ {f.get('dedup', 0)} tras deduplicar → {f.get('filtered', 0)} tras filtros"
        + (f" (descartados: {dropped})" if dropped else "")
        + f". Solo los {f.get('finalists', 0)} primeros según «{SORT_LABELS[res.sort]}» tienen CAF y ficha."
        f" Filtros: ≥ {cfg.filters.min_stars} estrellas, push en los últimos {cfg.filters.pushed_within_days} días."
    )


def _recent_weeks(now: datetime) -> set[str]:
    return {iso_week(now - timedelta(days=7 * i)) for i in range(_RECENT_WEEKS)}


def _change_detail(c: Change) -> str:
    parts: list[str] = []
    if c.before is not None or c.after is not None:
        parts.append(f"{'—' if c.before is None else c.before} → {'—' if c.after is None else c.after}")
    if c.reason:
        parts.append(c.reason)
    return " · ".join(parts)


def _safe_dir(repo: str) -> str | None:
    try:
        return repo_dir_name(repo)
    except ValueError:
        return None


_COLUMNS: list[dict[str, Any]] = [
    {"key": "stars_30d", "label": SORT_LABELS["stars_30d"], "help": "stars_30d"},
    {"key": "accel_rel", "label": SORT_LABELS["accel_rel"], "help": "accel_rel"},
    {"key": "dependents", "label": SORT_LABELS["dependents"], "help": "dependents"},
    {"key": "caf", "label": SORT_LABELS["caf"], "help": "caf"},
    {"key": "last_commit", "label": SORT_LABELS["last_commit"], "help": "last_commit"},
    {"key": "stars_total", "label": SORT_LABELS["stars_total"], "help": ""},
]


def _cell_text(row: RepoRow, key: str, today: date) -> str:
    if key == "stars_30d":
        return fmt.stars30(row.stars)
    if key == "accel_rel":
        return fmt.accel(row.stars)
    if key == "dependents":
        return fmt.dependents(row.dependents)
    if key == "caf":
        return fmt.caf(row.caf)
    if key == "last_commit":
        return fmt.ago(row.meta.last_commit or row.meta.pushed_at, today)
    return f"{row.meta.stars_total:,}"


def _research_ctx(store: Store, res: ResearchResult, changes: list[Change], now: datetime) -> dict[str, Any]:
    today = res.generated_at.date()
    rows = sorted(res.rows, key=lambda r: r.inactive_90d)  # estable: inactivos al final
    known = {r.repo.lower() for r in res.rows}
    recent = _recent_weeks(now)
    out_rows = []
    for r in rows:
        out_rows.append(
            {
                "repo": r.repo,
                "dir": repo_dir_name(r.repo),
                "url": f"https://github.com/{r.repo}",
                "inactive": r.inactive_90d,
                "description": _trunc(r.meta.description),
                "cells": [{"value": _val(metric_value(r, c["key"])), "text": _cell_text(r, c["key"], today)} for c in _COLUMNS],
                "license": fmt.license_label(r.meta.license_spdx),
                "requirements": fmt.requirements(r),
                "spark": _spark(_daily(store, r)),
            }
        )
    ch = [
        {
            "week": c.week,
            "kind": c.kind,
            "repo": c.repo,
            "dir": _safe_dir(c.repo) if c.repo.lower() in known else None,
            "detail": _change_detail(c),
        }
        for c in changes
        if c.research == res.config.slug and c.week in recent
    ]
    return {
        "slug": res.config.slug,
        "week": res.week,
        "request": res.config.request,
        "selections": _selections(res),
        "sort_label": SORT_LABELS[res.sort],
        "columns": [{**c, "num": True} for c in _COLUMNS],
        "rows": out_rows,
        "changes": ch,
    }


def _history(records: list[MetricsRecord]) -> list[dict[str, str]]:
    out = []
    for rec in records:
        if rec.accel_rel is None:
            accel = "— (repo nuevo)"
        else:
            marks = [fmt.FLAG_LABELS[f] for f in rec.accel_flags if f != "repo_nuevo"]
            accel = f"{rec.accel_rel:+.2f}" + (f" ({', '.join(marks)})" if marks else "")
        out.append(
            {
                "week": rec.week,
                "stars30": "—" if rec.stars_30d is None else f"+{rec.stars_30d:,}",
                "accel": accel,
                "dependents": fmt.dependents(rec.dependents),
                "caf": fmt.caf(CAFResult(value=rec.caf.value, truncated=rec.caf.truncated) if rec.caf else None),
                "last_commit": rec.last_commit.isoformat() if rec.last_commit else "—",
                "stars_total": f"{rec.stars_total:,}",
                "measured": rec.measured_at.date().isoformat(),
            }
        )
    return out


def _provenance(row: RepoRow, last: MetricsRecord | None, generated: datetime) -> dict[str, str]:
    measured = (last.measured_at if last else generated).date().isoformat()
    d = row.dependents
    if d is None:
        dep = "ecosyste.ms: sin dato."
    else:
        eco = f"{d.ecosystem}/{d.package_name or '—'}" if d.ecosystem else "sin paquete"
        dep = f"ecosyste.ms ({eco}), consultado el {d.fetched.isoformat()}" + (
            f"; dato del {d.fetched.isoformat()} (servicio no disponible)" if d.stale else ""
        )
    return {
        "stars_30d": f"GitHub stargazers/history, medido el {measured}.",
        "accel_rel": f"GitHub stargazers/history, medido el {measured}.",
        "dependents": dep + ".",
        "caf": f"GitHub contributors, medido el {measured}." if row.finalist or row.caf else "Solo para los finalistas.",
        "last_commit": f"GitHub GraphQL, medido el {measured}.",
    }


def _repo_ctx(
    store: Store,
    row: RepoRow,
    weeks: dict[str, dict[str, MetricsRecord]],
    generated: datetime,
    now: datetime,
) -> dict[str, Any]:
    today = generated.date()
    records = [weeks[w][row.repo.lower()] for w in sorted(weeks) if row.repo.lower() in weeks[w]]
    prov = _provenance(row, records[-1] if records else None, generated)
    metrics = [
        {"help": c["help"], "label": c["label"], "text": _cell_text(row, c["key"], today), "provenance": prov[c["key"]]}
        for c in _COLUMNS
        if c["help"]
    ]
    rec = row.card
    card = rec.card if rec and rec.status == "ok" else None
    return {
        "repo": row.repo,
        "url": f"https://github.com/{row.repo}",
        "description": _trunc(row.meta.description),
        "inactive": row.inactive_90d,
        "spark": _spark(_daily(store, row)),
        "metrics": metrics,
        "stars_total": f"{row.meta.stars_total:,}",
        "license": fmt.license_label(row.meta.license_spdx),
        "language": row.meta.language or "—",
        "requirements": fmt.requirements(row),
        "dependent_repos": f"{row.dependents.repos:,}" if row.dependents and row.dependents.repos is not None else "—",
        "history": _history(records),
        "card": card,
        "card_status": rec.status if rec else "no generada",
    }


def build_site(store: Store, out_dir: Path, *, site_url: str = "", now_iso: str | None = None) -> list[Path]:
    """Genera el sitio completo a partir del almacén y devuelve las rutas escritas. Ver la guía de contenido en
    el encargo. Usa `store.list_researches()`, `store.load_result(slug)`, `store.load_stars(repo)`,
    `store.load_week(w)` para `store.list_weeks()`, `store.load_card(repo)` y `store.all_changes()`."""
    env = _env()
    now = datetime.fromisoformat(now_iso) if now_iso else datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    generated = now.strftime("%Y-%m-%d")
    written: list[Path] = []
    out_dir = Path(out_dir)

    def emit(rel: str, template: str, root: str, **ctx: Any) -> None:
        p = out_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(env.get_template(template).render(root=root, generated=generated, **ctx), encoding="utf-8")
        written.append(p)

    results: list[ResearchResult] = []
    for slug in store.list_researches():
        if not SLUG_RE.match(slug):
            continue
        res = store.load_result(slug)
        if res is not None and res.config.slug == slug:
            results.append(res)
    changes = store.all_changes()
    weeks = {w: store.load_week(w) for w in store.list_weeks()}

    items = [
        {
            "slug": r.config.slug,
            "request": _trunc(r.config.request),
            "week": r.week,
            "measured": r.generated_at.date().isoformat(),
            "n_rows": len(r.rows),
        }
        for r in results
    ]
    emit("index.html", "index.html", "", items=items)

    seen: set[str] = set()
    for res in results:
        emit(f"{res.config.slug}/index.html", "research.html", "../", **_research_ctx(store, res, changes, now))
        for row in res.rows:
            key = row.repo.lower()
            if key in seen:
                continue
            seen.add(key)
            ctx = _repo_ctx(store, row, weeks, res.generated_at, now)
            card = store.load_card(row.repo)
            if card is not None and row.card is None:
                ctx["card"] = card.card if card.status == "ok" else None
                ctx["card_status"] = card.status
            emit(f"repos/{repo_dir_name(row.repo)}/index.html", "repo.html", "../../", **ctx)

    others = [(k, HELP[k].title) for k in METRIC_PAGES]
    for k in METRIC_PAGES:
        emit(f"como-se-calcula/{k}.html", "metric.html", "../", h=HELP[k], others=others)

    static = out_dir / "static"
    static.mkdir(parents=True, exist_ok=True)
    for name in ("sort.js", "style.css"):
        shutil.copyfile(_HERE / "static" / name, static / name)
        written.append(static / name)
    feed = out_dir / "feed.xml"
    feed.write_text(build_feed(store, site_url, now.isoformat()), encoding="utf-8")
    written.append(feed)
    nojekyll = out_dir / ".nojekyll"
    nojekyll.write_text("", encoding="utf-8")
    written.append(nojekyll)
    return written
