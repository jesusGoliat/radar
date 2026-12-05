from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from radar.http import EcosystemsClient
from radar.metrics.dependents import lookup, pick_package, with_fallback
from radar.models import Dependents

FIX = Path(__file__).parent / "fixtures"
BASE = "https://packages.ecosyste.ms/api/v1"
TODAY = date(2026, 12, 5)


def load(name: str) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads((FIX / name).read_text())
    return data


def pkg(eco: str | None, name: str | None, deps: int | None, repos: int | None = 0) -> dict[str, Any]:
    return {"ecosystem": eco, "name": name, "dependent_packages_count": deps, "dependent_repos_count": repos}


def test_pick_deepeval() -> None:
    p = pick_package(load("eco_confident-ai__deepeval.json"), primary_language="Python")
    assert p is not None
    assert (p["ecosystem"], p["dependent_packages_count"]) == ("pypi", 7)


def test_pick_flask_ignores_typosquats_and_distros() -> None:
    p = pick_package(load("eco_pallets__flask.json"), primary_language="Python")
    assert p is not None
    assert (p["ecosystem"], p["name"], p["dependent_packages_count"]) == ("pypi", "flask", 2451)


def test_pick_hyperfine_rust() -> None:
    p = pick_package(load("eco_sharkdp__hyperfine.json"), primary_language="Rust")
    assert p is not None
    assert p["ecosystem"] == "cargo"


def test_pick_promptfoo_typescript_excludes_go() -> None:
    p = pick_package(load("eco_promptfoo__promptfoo.json"), primary_language="TypeScript")
    assert p is not None
    assert (p["ecosystem"], p["name"]) == ("npm", "promptfoo")


def test_pick_promptfoo_go_language_can_choose_go() -> None:
    packages = load("eco_promptfoo__promptfoo.json")
    packages[0]["dependent_packages_count"] = 5
    p = pick_package(packages, primary_language="Go")
    assert p is not None
    assert p["ecosystem"] == "go"


def test_pick_agenda_none() -> None:
    assert pick_package(load("eco_jesusGoliat__Agenda_AI.json"), primary_language="Python") is None


def test_pick_ties_and_nulls() -> None:
    packages = [
        pkg("npm", "b", 3, 1),
        pkg("pypi", "a", 3, 5),
        pkg("pypi", "c", 3, 5),
        pkg(None, "x", 100),
        pkg("pypi", None, None, None),
    ]
    p = pick_package(packages, primary_language=None)
    assert p is not None
    assert p["name"] == "a"  # empate en paquetes -> más repos -> nombre
    only_null = pick_package([pkg("pypi", None, None, None)], primary_language=None)
    assert only_null is not None
    assert only_null["dependent_packages_count"] is None


@respx.mock
def test_lookup_sends_params_and_builds_result() -> None:
    route = respx.get(f"{BASE}/packages/lookup").mock(return_value=httpx.Response(200, json=load("eco_pallets__flask.json")))
    d = lookup(EcosystemsClient(), "pallets/flask", primary_language="Python", today=TODAY)
    req = route.calls.last.request
    assert dict(req.url.params) == {
        "repository_url": "https://github.com/pallets/flask",
        "sort": "dependent_packages_count",
        "order": "desc",
    }
    assert d == Dependents(packages=2451, repos=119058, ecosystem="pypi", package_name="flask", fetched=TODAY, stale=False)


@respx.mock
def test_lookup_no_package() -> None:
    respx.get(f"{BASE}/packages/lookup").mock(return_value=httpx.Response(200, json=[]))
    d = lookup(EcosystemsClient(), "jesusGoliat/Agenda_AI", primary_language="Python", today=TODAY)
    assert d == Dependents(packages=None, repos=None, ecosystem=None, fetched=TODAY)


@respx.mock
def test_lookup_404_is_no_package() -> None:
    respx.get(f"{BASE}/packages/lookup").mock(return_value=httpx.Response(404))
    d = lookup(EcosystemsClient(), "a/b", primary_language=None, today=TODAY)
    assert d.packages is None


@respx.mock
def test_lookup_null_counts_become_zero() -> None:
    respx.get(f"{BASE}/packages/lookup").mock(return_value=httpx.Response(200, json=[pkg("npm", "x", None, None)]))
    d = lookup(EcosystemsClient(), "a/b", primary_language=None, today=TODAY)
    assert (d.packages, d.repos) == (0, 0)


@respx.mock
def test_with_fallback_uses_cache_on_500(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("radar.http.time.sleep", lambda _s: None)
    respx.get(f"{BASE}/packages/lookup").mock(return_value=httpx.Response(500))
    cached = Dependents(packages=10, repos=20, ecosystem="pypi", package_name="x", fetched=date(2026, 11, 1))
    d = with_fallback(EcosystemsClient(), "a/b", primary_language="Python", today=TODAY, cached=cached)
    assert d is not None
    assert d.stale is True
    assert d.fetched == date(2026, 11, 1)
    assert d.packages == 10


@respx.mock
def test_with_fallback_no_cache_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("radar.http.time.sleep", lambda _s: None)
    respx.get(f"{BASE}/packages/lookup").mock(return_value=httpx.Response(500))
    assert with_fallback(EcosystemsClient(), "a/b", primary_language=None, today=TODAY, cached=None) is None


@respx.mock
def test_with_fallback_success_ignores_cache() -> None:
    respx.get(f"{BASE}/packages/lookup").mock(return_value=httpx.Response(200, json=[pkg("npm", "x", 4, 2)]))
    cached = Dependents(packages=10, repos=20, ecosystem="pypi", fetched=date(2026, 11, 1))
    d = with_fallback(EcosystemsClient(), "a/b", primary_language=None, today=TODAY, cached=cached)
    assert d is not None
    assert (d.packages, d.stale, d.fetched) == (4, False, TODAY)
