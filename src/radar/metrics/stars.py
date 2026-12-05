"""Estrellas ganadas (E_30) y aceleración relativa (sección 6.1, 6.2, 7.2)."""

from __future__ import annotations

from datetime import date, datetime

from radar.http import GitHubClient
from radar.models import StarHistory, StarMetrics, WeekStars

M_MIN = 0.1  # estrellas/día, piso del denominador
WINDOWS = (30, 90, 180, 365)


def daily_series(weeks: list[WeekStars]) -> list[tuple[date, int]]:
    """Expande semanas (más reciente primero) a una serie diaria (fecha, estrellas), más antigua primero.

    week = epoch (s) del domingo; days[0]=domingo ... days[6]=sábado. Fecha en UTC.
    Semanas duplicadas (mismo `week`) se toman una sola vez (gana la primera aparición).
    """
    raise NotImplementedError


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
    raise NotImplementedError


def fetch_history(client: GitHubClient, repo: str, cached: StarHistory | None, *, now: datetime) -> StarHistory:
    """Obtiene la historia de estrellas.

    - Sin caché (o caché incompleta): pide páginas de `/repos/{repo}/stargazers/history` siguiendo `Link rel=next`
      hasta cubrir >= 53 semanas (2 páginas) o hasta el final (complete=True si no hay `next`).
    - Con caché: pide solo la primera página con `If-None-Match: <etag>`. 304 -> devuelve la caché con
      fetched_at=now. 200 -> une: semanas nuevas de la página reemplazan a las guardadas con el mismo `week`;
      las demás de la caché se conservan. Orden final: más reciente primero.
    - Guarda el ETag de la primera página.
    """
    raise NotImplementedError
