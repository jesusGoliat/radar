"""Contributor Absence Factor de CHAOSS (sección 6.4, 7.4)."""

from __future__ import annotations

from typing import Any

from radar.http import GitHubClient
from radar.models import CAFResult

MAX_PAGES = 5


def is_bot(contributor: dict[str, Any]) -> bool:
    """`type == "Bot"` o login con sufijo `[bot]` (ej.: `Copilot` tiene type Bot sin sufijo)."""
    return contributor.get("type") == "Bot" or str(contributor.get("login", "")).endswith("[bot]")


def compute_caf(contributors: list[dict[str, Any]], *, truncated: bool = False) -> CAFResult:
    """CAF = min k tal que la suma de los k mayores >= 0.5 * total, sobre contribuidores humanos.

    `contributors`: elementos con `login`, `type`, `contributions`. Se excluyen bots. Se ordena de mayor a menor
    (no confiar en el orden de entrada). Sin humanos o total 0 -> value=None.
    """
    counts = sorted((int(c.get("contributions", 0) or 0) for c in contributors if not is_bot(c)), reverse=True)
    total = sum(counts)
    n_humans = len(counts)
    if n_humans == 0 or total <= 0:
        return CAFResult(value=None, truncated=truncated, n_humans=n_humans, total_commits=total)
    acc = 0
    value = n_humans
    for k, n in enumerate(counts, start=1):
        acc += n
        if 2 * acc >= total:
            value = k
            break
    return CAFResult(value=value, truncated=truncated, n_humans=n_humans, total_commits=total)


def fetch_caf(client: GitHubClient, repo: str) -> CAFResult:
    """GET /repos/{repo}/contributors?per_page=100, todas las páginas hasta MAX_PAGES.

    truncated=True si quedaba página siguiente tras MAX_PAGES (GitHub corta también en 500 con detalle).
    """
    items, truncated = client.get_pages(f"/repos/{repo}/contributors", {"per_page": 100}, max_pages=MAX_PAGES)
    return compute_caf(items, truncated=truncated)
