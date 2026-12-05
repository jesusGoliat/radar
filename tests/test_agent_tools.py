from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from radar import discovery, pipeline
from radar.agent import handlers
from radar.agent.tools import (
    TOOLS,
    CompareArgs,
    DeepDiveArgs,
    NoArgs,
    RepoArgs,
    SaveArgs,
    SearchReposArgs,
    Session,
    SortArgs,
)
from radar.config import Settings
from radar.http import EcosystemsClient, GitHubClient
from radar.llm import LLM
from radar.metrics import caf as caf_mod
from radar.models import CAFResult, Card, CardRecord, Dependents, RepoRow, ResearchConfig, ResearchResult, StarMetrics
from radar.storage import Store
from tests.helpers import NOW, meta, row

README_SENTENCE = "Frase secreta del README que jamás debe salir"


def make_deps(tmp_path: Path, llm: LLM | None = None) -> pipeline.Deps:
    return pipeline.Deps(gh=GitHubClient(None), eco=EcosystemsClient(), store=Store(tmp_path), now=NOW, llm_cards=llm)


def make_session(tmp_path: Path, **kw: Any) -> Session:
    return Session(
        settings=Settings(github_token=None, data_dir=tmp_path),
        store=Store(tmp_path),
        deps_factory=lambda: make_deps(tmp_path),
        **kw,
    )


def make_result(rows: list[RepoRow], sort: str = "stars_30d") -> ResearchResult:
    cfg = ResearchConfig(slug="demo", request="demo", queries=["x"])
    return ResearchResult(
        config=cfg,
        week="2026-W49",
        generated_at=NOW,
        funnel={"search": 20, "awesome": 0, "dedup": 20, "filtered": len(rows), "finalists": 0},
        dropped={"fork": 2},
        rows=rows,  # type: ignore[arg-type]
        sort=sort,  # type: ignore[arg-type]
    )


def many_rows(n: int) -> list[RepoRow]:
    return [row(f"o/r{i:02d}", s30=100 - i, deps=i, caf=i + 1) for i in range(n)]


def test_explanations_complete() -> None:
    assert set(handlers.EXPLANATIONS) == {"stars_30d", "accel_rel", "dependents", "caf", "last_commit"}
    assert handlers.EXPLANATIONS["last_commit"].startswith("Último commit en la rama principal")


def test_row_dict_format() -> None:
    d = handlers.row_dict(row("o/r", s30=12, accel=0.5, deps=None, caf=3), NOW.date())
    assert d["repo"] == "o/r"
    assert d["stars_30d"] == "+12"
    assert d["accel_rel"] == "+0.50"
    assert d["dependents"] == "sin paquete"
    assert d["caf"] == "3"
    assert d["last_commit"] == "hoy"
    assert d["license"] == "MIT"
    assert d["finalist"] is False


def test_search_repos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = make_result(many_rows(20))
    seen: dict[str, Any] = {}

    def fake(cfg: ResearchConfig, deps: Any, **kw: Any) -> ResearchResult:
        seen["cfg"], seen["kw"] = cfg, kw
        return result

    monkeypatch.setattr(pipeline, "run_research", fake)
    s = make_session(tmp_path)
    args = SearchReposArgs(request="Evals de LLM", queries=["llm evals"], sort="accel_rel", min_stars=10, requirements=["no_gpu"])
    res = TOOLS["search_repos"].run(s, args)
    assert res.ok
    assert len(res.payload["top"]) == handlers.TOP_FOR_MODEL
    assert res.payload["total"] == 20
    assert len(res.data) == 20
    assert res.payload["funnel"]["search"] == 20
    assert "30 primeros" in res.payload["note"]
    assert s.result is result
    assert seen["kw"] == {"persist": False}
    cfg = seen["cfg"]
    assert cfg.slug == "evals-de-llm"
    assert cfg.default_sort == "accel_rel"
    assert cfg.filters.min_stars == 10
    assert cfg.filters.pushed_within_days == 180
    assert cfg.requirements == ["no_gpu"]
    assert cfg.finalists == 30


def test_search_repos_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "run_research", lambda cfg, deps, **kw: make_result([]))
    res = handlers.search_repos(make_session(tmp_path), SearchReposArgs(request="nada", queries=["zzz"]))
    assert res.ok
    assert res.payload["top"] == []
    assert res.payload["note"]


def fake_measure(monkeypatch: pytest.MonkeyPatch, found: bool = True) -> list[str]:
    calls: list[str] = []

    def fetch_meta(gh: Any, repos: list[str]) -> dict[str, Any]:
        calls.extend(repos)
        return {r: (meta(r, stars=500) if found else None) for r in repos}

    sm = StarMetrics(stars_30d=7, e90=20, e180=40, e365=80, accel_abs=0.1, accel_rel=0.2, flags=["historia_parcial"])
    monkeypatch.setattr(discovery, "fetch_meta", fetch_meta)
    monkeypatch.setattr(pipeline, "measure_stars", lambda deps, m, week: sm)
    monkeypatch.setattr(
        pipeline,
        "measure_dependents",
        lambda deps, m, tw, prev: Dependents(packages=9, repos=3, ecosystem="pypi", package_name="p", fetched=NOW.date()),
    )
    monkeypatch.setattr(caf_mod, "fetch_caf", lambda gh, repo: CAFResult(value=2, truncated=False, n_humans=4, total_commits=40))
    return calls


def test_repo_details_in_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake_measure(monkeypatch)
    s = make_session(tmp_path)
    s.result = make_result(many_rows(3))
    res = handlers.repo_details(s, RepoArgs(repo="O/R01"))
    assert res.ok and calls == []
    det = res.payload["details"]
    assert det["repo"] == "o/r01"
    assert det["stars_breakdown"]["E_30"] == 99
    assert res.payload["explanations"] == handlers.EXPLANATIONS
    assert res.payload["provenance"]["dependents"] == "ecosyste.ms"
    assert res.payload["in_research"] is True


def test_repo_details_outside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake_measure(monkeypatch)
    s = make_session(tmp_path)
    res = handlers.repo_details(s, RepoArgs(repo="x/y"))
    assert calls == ["x/y"]
    assert res.ok
    det = res.payload["details"]
    assert det["stars_30d"] == "+7"
    assert det["dependents_breakdown"]["paquetes"] == 9
    assert det["caf"] == "2"
    assert res.payload["in_research"] is False
    assert s.result is None


def test_repo_details_not_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_measure(monkeypatch, found=False)
    assert not handlers.repo_details(make_session(tmp_path), RepoArgs(repo="x/y")).ok


class FakeCardLLM:
    model = "fake"

    def json(self, system: str, user: str, schema: Any, *, retries: int = 2) -> Card:
        assert README_SENTENCE in user  # el README llega solo al LLM en cuarentena
        return Card(
            que_es="Una herramienta", para_que_sirve=["a", "b"], categoria="librería", es_tutorial=False, es_lista_awesome=False
        )


def test_read_readme_does_not_expose_readme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import base64

    from radar import cards as cards_mod

    monkeypatch.setattr(
        GitHubClient,
        "get_json",
        lambda self, url, params=None, allow_404=False: {
            "sha": "abc",
            "content": base64.b64encode(README_SENTENCE.encode()).decode(),
        },
    )
    s = make_session(tmp_path)
    s.deps_factory = lambda: make_deps(tmp_path, FakeCardLLM())  # type: ignore[arg-type]
    res = handlers.read_readme(s, RepoArgs(repo="o/r"))
    assert res.ok
    assert README_SENTENCE not in res.for_model()
    assert res.payload["que_es"] == "Una herramienta"
    assert s.store.load_card("o/r") is not None
    assert cards_mod.PROMPT_VERSION


def test_read_readme_no_llm(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    assert not handlers.read_readme(s, RepoArgs(repo="o/r")).ok
    rec = CardRecord(
        repo="o/r",
        status="ok",
        card=Card(que_es="Guardada", para_que_sirve=[], categoria="CLI", es_tutorial=False, es_lista_awesome=False),
        prompt_version="x",
        model="m",
        created=NOW,
    )
    s.store.save_card(rec)
    res = handlers.read_readme(s, RepoArgs(repo="o/r"))
    assert res.ok and res.payload["que_es"] == "Guardada"


def test_compare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_measure(monkeypatch)
    s = make_session(tmp_path)
    s.result = make_result(many_rows(3))
    res = handlers.compare(s, CompareArgs(repos=["o/r00", "x/y"]))
    assert res.ok
    assert [r["repo"] for r in res.payload["rows"]] == ["o/r00", "x/y"]
    assert res.payload["not_found"] == []
    fake_measure(monkeypatch, found=False)
    res = handlers.compare(s, CompareArgs(repos=["o/r00", "x/y"]))
    assert [r["repo"] for r in res.payload["rows"]] == ["o/r00"]
    assert res.payload["not_found"] == ["x/y"]
    assert not handlers.compare(s, CompareArgs(repos=["a/b", "c/d"])).ok


def test_sort_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = make_session(tmp_path)
    assert not handlers.sort_results(s, SortArgs(sort="caf")).ok
    s.result = make_result(many_rows(5))
    completed: dict[str, Any] = {}

    def fake_complete(
        deps: Any, rows: list[RepoRow], cfg: Any, sort: str, week: str, ambiguous: set[str], dropped: dict[str, int]
    ) -> Any:
        completed["sort"] = sort
        for r in rows[:2]:
            r.finalist = True
        return rows

    monkeypatch.setattr(pipeline, "complete_finalists", fake_complete)
    res = handlers.sort_results(s, SortArgs(sort="dependents"))
    assert res.ok
    assert completed["sort"] == "dependents"
    assert s.result.sort == "dependents"
    assert s.result.rows[0].repo == "o/r04"
    assert res.payload["top"][0]["repo"] == "o/r04"
    assert s.result.funnel["finalists"] == 2


def test_deep_dive(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    res = handlers.deep_dive(s, DeepDiveArgs(repo="o/r", question="cómo funciona"))
    assert not res.ok and "desactivado" in res.summary
    s.deep_dive = lambda repo, q: {"answer": f"{repo}:{q}"}
    res = handlers.deep_dive(s, DeepDiveArgs(repo="o/r", question="cómo funciona"))
    assert res.ok and res.payload == {"answer": "o/r:cómo funciona"}
    assert TOOLS["deep_dive"].enabled(s)


def test_save_research_only_pending(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    assert not handlers.save_research(s, SaveArgs(slug="mi-inv")).ok
    s.result = make_result(many_rows(2), sort="caf")
    res = handlers.save_research(s, SaveArgs(slug="mi-inv"))
    assert res.ok and res.payload["pending"] is True
    assert s.pending is not None and s.pending.kind == "save_research"
    assert s.pending.config is not None
    assert s.pending.config.slug == "mi-inv"
    assert s.pending.config.default_sort == "caf"
    assert "mi-inv" in s.pending.description and "local" in s.pending.description
    assert list(tmp_path.iterdir()) == []
    s.tracking_repo = "me/mi-radar"
    handlers.save_research(s, SaveArgs(slug="mi-inv"))
    assert "me/mi-radar" in s.pending.description


def test_update_now(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    assert not handlers.update_now(s, NoArgs()).ok
    assert s.pending is None
    s.tracking_repo = "me/mi-radar"
    assert handlers.update_now(s, NoArgs()).ok
    assert s.pending is not None and s.pending.kind == "update_now"
