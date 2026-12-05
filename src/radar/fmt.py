"""Formato de valores para mostrar (informe, dashboard, issue, chat). Sin adjetivos: solo valores y marcas."""

from __future__ import annotations

from datetime import date, datetime

from radar.models import CAFResult, Dependents, RepoRow, StarMetrics

FLAG_LABELS = {"historia_parcial": "historia parcial", "base_baja": "base baja", "repo_nuevo": "repo nuevo"}


def stars30(s: StarMetrics | None) -> str:
    return "—" if s is None else f"+{s.stars_30d:,}"


def accel(s: StarMetrics | None) -> str:
    if s is None:
        return "—"
    if s.accel_rel is None:
        return "— (repo nuevo)"
    txt = f"{s.accel_rel:+.2f}"
    marks = [FLAG_LABELS[f] for f in s.flags if f != "repo_nuevo"]
    return txt + (f" ({', '.join(marks)})" if marks else "")


def dependents(d: Dependents | None) -> str:
    if d is None:
        return "—"
    if d.packages is None:
        return "sin paquete"
    txt = f"{d.packages:,}"
    return txt + (f" (dato del {d.fetched.isoformat()})" if d.stale else "")


def caf(c: CAFResult | None) -> str:
    if c is None or c.value is None:
        return "—"
    return f"{c.value}" + (" (lista truncada)" if c.truncated else "")


def ago(d: datetime | date | None, today: date) -> str:
    if d is None:
        return "—"
    dd = d.date() if isinstance(d, datetime) else d
    n = (today - dd).days
    if n <= 0:
        return "hoy"
    if n == 1:
        return "hace 1 día"
    if n < 60:
        return f"hace {n} días"
    if n < 730:
        return f"hace {n // 30} meses"
    return f"hace {n // 365} años"


def age(created: datetime, today: date) -> str:
    n = (today - created.date()).days
    return f"{n} días" if n < 365 else f"{n / 365:.1f} años"


def license_label(spdx: str | None) -> str:
    if spdx is None:
        return "sin licencia"
    return "otra licencia" if spdx == "NOASSERTION" else spdx


def requirements(row: RepoRow) -> str:
    r = row.requirements
    if r is None:
        return "—"
    if r.checks:
        return ", ".join(f"{k}: {v}" for k, v in r.checks.items())
    parts = [f"GPU {r.gpu}"]
    if r.llm_providers:
        parts.append("proveedor LLM: " + ", ".join(r.llm_providers))
    if r.requires_python:
        parts.append("python " + r.requires_python)
    return "; ".join(parts)
