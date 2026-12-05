"""Dependientes vía ecosyste.ms (sección 6.3, 7.3, ajustes A1/A2)."""

from __future__ import annotations

from datetime import date
from typing import Any

from radar.http import EcosystemsClient, RadarHTTPError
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


def _count(pkg: dict[str, Any], key: str) -> int:
    value = pkg.get(key)
    return value if isinstance(value, int) else 0


def pick_package(packages: list[dict[str, Any]], *, primary_language: str | None) -> dict[str, Any] | None:
    """Elige el paquete con más `dependent_packages_count` entre los de LANGUAGE_ECOSYSTEMS.

    - Excluye distros y otros (alpine, debian, ubuntu, conda, homebrew, nixpkgs, docker, actions, ...).
    - Excluye `go` salvo que primary_language == "Go".
    - Empate: mayor `dependent_repos_count`, luego nombre.
    - Ninguno -> None («sin paquete»).
    """
    best: dict[str, Any] | None = None
    best_key: tuple[int, int, str] | None = None
    for pkg in packages:
        eco = pkg.get("ecosystem")
        if eco not in LANGUAGE_ECOSYSTEMS:
            continue
        if eco == "go" and primary_language != "Go":
            continue
        name = str(pkg.get("name") or "")
        key = (_count(pkg, "dependent_packages_count"), _count(pkg, "dependent_repos_count"), name)
        if (
            best_key is None
            or (key[0], key[1]) > (best_key[0], best_key[1])
            or ((key[0], key[1]) == (best_key[0], best_key[1]) and key[2] < best_key[2])
        ):
            best, best_key = pkg, key
    return best


def lookup(client: EcosystemsClient, repo: str, *, primary_language: str | None, today: date) -> Dependents:
    """GET /packages/lookup?repository_url=https://github.com/{repo}&sort=dependent_packages_count&order=desc.

    Sin paquete elegible -> Dependents(packages=None, repos=None, ecosystem=None, fetched=today).
    Errores HTTP se propagan (RadarHTTPError); el llamador usa la caché (`with_fallback`).
    """
    data = client.get_json(
        "/packages/lookup",
        params={
            "repository_url": f"https://github.com/{repo}",
            "sort": "dependent_packages_count",
            "order": "desc",
        },
    )
    packages = [p for p in data if isinstance(p, dict)] if isinstance(data, list) else []
    best = pick_package(packages, primary_language=primary_language)
    if best is None:
        return Dependents(packages=None, repos=None, ecosystem=None, fetched=today)
    return Dependents(
        packages=_count(best, "dependent_packages_count"),
        repos=_count(best, "dependent_repos_count"),
        ecosystem=best.get("ecosystem"),
        package_name=best.get("name"),
        fetched=today,
    )


def with_fallback(
    client: EcosystemsClient, repo: str, *, primary_language: str | None, today: date, cached: Dependents | None
) -> Dependents | None:
    """Como `lookup`, pero si falla devuelve `cached` con stale=True (conserva su `fetched`), o None si no hay."""
    try:
        return lookup(client, repo, primary_language=primary_language, today=today)
    except RadarHTTPError:
        if cached is None:
            return None
        return cached.model_copy(update={"stale": True})
