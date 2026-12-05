"""Orden de resultados (sección 7.6). Sin puntaje combinado: el orden es la forma de comparar."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from radar.models import RepoRow, SortKey

# clave -> desempate (tabla 7.6)
TIEBREAK: dict[str, str] = {
    "stars_30d": "dependents",
    "accel_rel": "stars_30d",
    "dependents": "stars_30d",
    "caf": "stars_30d",
    "stars_total": "stars_30d",
    "last_commit": "stars_30d",
}

SORT_LABELS: dict[str, str] = {
    "stars_30d": "Estrellas ganadas (30 d)",
    "accel_rel": "Aceleración relativa",
    "dependents": "Dependientes (paquetes)",
    "caf": "CAF",
    "stars_total": "Estrellas totales",
    "last_commit": "Último commit",
}


def metric_value(row: RepoRow, key: str) -> float | None:
    """Valor numérico de una columna, o None si no aplica (repo nuevo, sin paquete, sin CAF...)."""
    if key == "stars_30d":
        return float(row.stars.stars_30d) if row.stars else None
    if key == "accel_rel":
        return row.stars.accel_rel if row.stars else None
    if key == "dependents":
        return float(row.dependents.packages) if row.dependents and row.dependents.packages is not None else None
    if key == "caf":
        return float(row.caf.value) if row.caf and row.caf.value is not None else None
    if key == "stars_total":
        return float(row.meta.stars_total)
    if key == "last_commit":
        d: datetime | None = row.meta.last_commit or row.meta.pushed_at
        return d.timestamp() if d else None
    raise ValueError(f"orden no soportado: {key}")


def sort_rows(rows: list[RepoRow], key: SortKey) -> list[RepoRow]:
    """Descendente por `key`, desempate según TIEBREAK, valores ausentes al final y
    repos sin commits en 90 días al final de todo (regla 3). Estable y determinista (nombre como último criterio)."""
    tie = TIEBREAK[key]

    def k(row: RepoRow) -> tuple[Any, ...]:
        v = metric_value(row, key)
        t = metric_value(row, tie)
        return (
            row.inactive_90d,
            v is None,
            -(v or 0.0),
            t is None,
            -(t or 0.0),
            row.repo.lower(),
        )

    return sorted(rows, key=k)
