"""Dependientes vía ecosyste.ms (sección 6.3, 7.3, ajustes A1/A2)."""

from __future__ import annotations

from datetime import date
from typing import Any

from radar.http import EcosystemsClient
from radar.models import Dependents

# Registros de lenguaje que cuentan (A1). "go" solo si el lenguaje principal del repo es Go.
LANGUAGE_ECOSYSTEMS = frozenset(
    {
        "pypi",
        "npm",
        "cargo",
        "rubygems",
        "maven",
        "nuget",
        "packagist",
        "hex",
        "pub",
        "go",
        "cocoapods",
        "swiftpm",
        "hackage",
        "cran",
        "julia",
        "clojars",
        "elm",
        "deno",
        "jsr",
    }
)


def pick_package(packages: list[dict[str, Any]], *, primary_language: str | None) -> dict[str, Any] | None:
    """Elige el paquete con más `dependent_packages_count` entre los de LANGUAGE_ECOSYSTEMS.

    - Excluye distros y otros (alpine, debian, ubuntu, conda, homebrew, nixpkgs, docker, actions, ...).
    - Excluye `go` salvo que primary_language == "Go".
    - Empate: mayor `dependent_repos_count`, luego nombre.
    - Ninguno -> None («sin paquete»).
    """
    raise NotImplementedError


def lookup(client: EcosystemsClient, repo: str, *, primary_language: str | None, today: date) -> Dependents:
    """GET /packages/lookup?repository_url=https://github.com/{repo}&sort=dependent_packages_count&order=desc.

    Sin paquete elegible -> Dependents(packages=None, repos=None, ecosystem=None, fetched=today).
    Errores HTTP se propagan (RadarHTTPError); el llamador usa la caché (`with_fallback`).
    """
    raise NotImplementedError


def with_fallback(
    client: EcosystemsClient, repo: str, *, primary_language: str | None, today: date, cached: Dependents | None
) -> Dependents | None:
    """Como `lookup`, pero si falla devuelve `cached` con stale=True (conserva su `fetched`), o None si no hay."""
    raise NotImplementedError
