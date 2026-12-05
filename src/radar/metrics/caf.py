"""Contributor Absence Factor de CHAOSS (sección 6.4, 7.4)."""

from __future__ import annotations

from typing import Any

from radar.http import GitHubClient
from radar.models import CAFResult

MAX_PAGES = 5


def is_bot(contributor: dict[str, Any]) -> bool:
    """`type == "Bot"` o login con sufijo `[bot]` (ej.: `Copilot` tiene type Bot sin sufijo)."""
    raise NotImplementedError


def compute_caf(contributors: list[dict[str, Any]], *, truncated: bool = False) -> CAFResult:
    """CAF = min k tal que la suma de los k mayores >= 0.5 * total, sobre contribuidores humanos.

    `contributors`: elementos con `login`, `type`, `contributions`. Se excluyen bots. Se ordena de mayor a menor
    (no confiar en el orden de entrada). Sin humanos o total 0 -> value=None.
    """
    raise NotImplementedError


def fetch_caf(client: GitHubClient, repo: str) -> CAFResult:
    """GET /repos/{repo}/contributors?per_page=100, todas las páginas hasta MAX_PAGES.

    truncated=True si quedaba página siguiente tras MAX_PAGES (GitHub corta también en 500 con detalle).
    """
    raise NotImplementedError
