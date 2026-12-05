"""Estrellas ganadas (E_30) y aceleración relativa (sección 6.1, 6.2, 7.2)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from radar.http import GitHubClient
from radar.models import AccelFlag, StarHistory, StarMetrics, WeekStars

M_MIN = 0.1  # estrellas/día, piso del denominador
WINDOWS = (30, 90, 180, 365)


def daily_series(weeks: list[WeekStars]) -> list[tuple[date, int]]:
    """Expande semanas (más reciente primero) a una serie diaria (fecha, estrellas), más antigua primero.

    week = epoch (s) del domingo; days[0]=domingo ... days[6]=sábado. Fecha en UTC.
    Semanas duplicadas (mismo `week`) se toman una sola vez (gana la primera aparición).
    """
    seen: set[int] = set()
    out: list[tuple[date, int]] = []
    for w in weeks:
        if w.week in seen:
            continue
        seen.add(w.week)
        sunday = datetime.fromtimestamp(w.week, UTC).date()
        for i, n in enumerate(w.days):
            out.append((sunday + timedelta(days=i), n))
    out.sort(key=lambda x: x[0])
    return out


def _accel(m30: float, m90: float, m180: float, m365: float) -> tuple[float, float]:
    """Devuelve (a, a_rel) a partir de las medias diarias."""
    a = 0.25 * (m30 - m90) + 0.25 * (m90 - m180) + 0.5 * (m180 - m365)
    return a, a / max(m365, M_MIN)


def compute(history: StarHistory, created: datetime, today: date) -> StarMetrics:
    """Calcula E_30, E_90, E_180, E_365, a, a_rel y marcas.

    - t = `today`; E_w = suma de s_d para d en [t-w+1, t] (días futuros se ignoran).
    - A = (today - created.date()).days + 1 (días que existe el repo, mínimo 1).
    - m_w = E_w / min(w, A).
    - a = 0.25(m30-m90) + 0.25(m90-m180) + 0.5(m180-m365); a_rel = a / max(m365, M_MIN).
    - A < 90: accel_abs = accel_rel = None, flags ["repo_nuevo"].
    - 90 <= A < 365: flag "historia_parcial".
    - m365 < M_MIN (y A >= 90): flag "base_baja".
    - daily_365: 365 valores, de t-364 a t, más antiguo primero (0 si no hay dato).
    - accel_rel redondeado a 4 decimales; accel_abs a 4.
    """
    by_day = dict(daily_series(history.weeks))
    daily = [by_day.get(today - timedelta(days=364 - i), 0) for i in range(365)]
    e = {w: sum(daily[365 - w :]) for w in WINDOWS}
    age = max((today - created.date()).days + 1, 1)
    flags: list[AccelFlag] = []
    accel_abs: float | None = None
    accel_rel: float | None = None
    if age < 90:
        flags.append("repo_nuevo")
    else:
        m = {w: e[w] / min(w, age) for w in WINDOWS}
        a, a_rel = _accel(m[30], m[90], m[180], m[365])
        accel_abs, accel_rel = round(a, 4), round(a_rel, 4)
        if age < 365:
            flags.append("historia_parcial")
        if m[365] < M_MIN:
            flags.append("base_baja")
    return StarMetrics(
        stars_30d=e[30],
        e90=e[90],
        e180=e[180],
        e365=e[365],
        accel_abs=accel_abs,
        accel_rel=accel_rel,
        flags=flags,
        daily_365=daily,
    )


MIN_WEEKS = 53


def _parse_page(body: Any) -> list[WeekStars]:
    return [WeekStars.model_validate(w) for w in body] if isinstance(body, list) else []


def fetch_history(client: GitHubClient, repo: str, cached: StarHistory | None, *, now: datetime) -> StarHistory:
    """Obtiene la historia de estrellas.

    - Sin caché (o caché incompleta): pide páginas de `/repos/{repo}/stargazers/history` siguiendo `Link rel=next`
      hasta cubrir >= 53 semanas (2 páginas) o hasta el final (complete=True si no hay `next`).
    - Con caché: pide solo la primera página con `If-None-Match: <etag>`. 304 -> devuelve la caché con
      fetched_at=now. 200 -> une: semanas nuevas de la página reemplazan a las guardadas con el mismo `week`;
      las demás de la caché se conservan. Orden final: más reciente primero.
    - Guarda el ETag de la primera página.
    """
    url = f"/repos/{repo}/stargazers/history"
    # Caché usable: tiene semanas suficientes o llega hasta la creación del repo.
    use_cache = cached is not None and (cached.complete or len(cached.weeks) >= MIN_WEEKS)
    if cached is not None and use_cache:
        headers = {"If-None-Match": cached.etag} if cached.etag else None
        resp = client.request("GET", url, headers=headers)
        if resp.status_code == 304:
            return cached.model_copy(update={"fetched_at": now})
        merged = {w.week: w for w in cached.weeks}
        for w in _parse_page(resp.json()):
            merged[w.week] = w
        weeks = sorted(merged.values(), key=lambda w: w.week, reverse=True)
        return StarHistory(
            repo=repo,
            fetched_at=now,
            weeks=weeks,
            complete=cached.complete or "next" not in resp.links,
            etag=resp.headers.get("etag") or cached.etag,
        )

    resp = client.request("GET", url)
    etag = resp.headers.get("etag")
    collected: dict[int, WeekStars] = {}
    for w in _parse_page(resp.json()):
        collected.setdefault(w.week, w)
    next_url: str | None = resp.links.get("next", {}).get("url")
    while next_url and len(collected) < MIN_WEEKS:
        resp = client.request("GET", next_url)
        for w in _parse_page(resp.json()):
            collected.setdefault(w.week, w)
        next_url = resp.links.get("next", {}).get("url")
    weeks = sorted(collected.values(), key=lambda w: w.week, reverse=True)
    return StarHistory(repo=repo, fetched_at=now, weeks=weeks, complete=next_url is None, etag=etag)
