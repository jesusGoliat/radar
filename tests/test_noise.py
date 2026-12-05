from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from radar.models import Candidate, Filters, RepoMeta
from radar.noise import apply_filters, looks_like_awesome, looks_like_tutorial

NOW = datetime(2026, 12, 5, tzinfo=UTC)


def meta(
    repo: str = "o/proj",
    *,
    archived: bool = False,
    fork: bool = False,
    license_spdx: str | None = "MIT",
    pushed_days: int = 1,
    stars: int = 500,
    description: str = "",
    topics: list[str] | None = None,
) -> RepoMeta:
    return RepoMeta(
        name_with_owner=repo,
        is_archived=archived,
        is_fork=fork,
        created_at=NOW - timedelta(days=1000),
        pushed_at=NOW - timedelta(days=pushed_days),
        stars_total=stars,
        license_spdx=license_spdx,
        language="Python",
        last_commit=None,
        description=description,
        topics=topics or [],
    )


def cand(m: RepoMeta | None, repo: str | None = None) -> Candidate:
    return Candidate(repo=repo or (m.name_with_owner if m else "o/missing"), sources=["search:q"], meta=m)


def run(m: RepoMeta | None, filters: Filters | None = None) -> tuple[list[str], dict[str, list[str]], list[str]]:
    res = apply_filters([cand(m)], filters or Filters(), now=NOW)
    return [c.repo for c in res.kept], res.dropped, res.ambiguous


@pytest.mark.parametrize(
    ("name", "topics", "desc", "expected"),
    [
        ("confident-ai/deepeval", [], "", False),
        ("promptfoo/promptfoo", [], "", False),
        ("o/learnable-x", [], "", False),
        ("o/evalkit", [], "Python framework for evaluating LLMs", False),
        ("o/llm-course", [], "", True),
        ("o/rag-tutorial", [], "", True),
        ("o/langchain-examples", [], "", True),
        ("o/proj", ["tutorial"], "", True),
        ("o/ml-notes", [], "", True),
        ("o/learn-llm", [], "", True),
        ("o/proj", [], "A demo of agents", None),
        ("o/proj", [], "", False),
    ],
)
def test_looks_like_tutorial(name: str, topics: list[str], desc: str, expected: bool | None) -> None:
    assert looks_like_tutorial(meta(name, topics=topics, description=desc)) is expected


@pytest.mark.parametrize(
    ("name", "topics", "desc", "expected"),
    [
        ("o/awesome-llm", [], "", True),
        ("o/stuff", ["awesome-list"], "", True),
        ("o/stuff", ["awesome"], "", True),
        ("o/stuff", [], "A curated list of tools", None),
        ("o/stuff", [], "Fast thing", False),
    ],
)
def test_looks_like_awesome(name: str, topics: list[str], desc: str, expected: bool | None) -> None:
    assert looks_like_awesome(meta(name, topics=topics, description=desc)) is expected


def test_clean_repo_kept() -> None:
    assert run(meta()) == (["o/proj"], {}, [])


def test_not_found() -> None:
    assert run(None) == ([], {"not_found": ["o/missing"]}, [])


@pytest.mark.parametrize(
    ("m", "reason"),
    [
        (meta(archived=True), "archived"),
        (meta(fork=True), "fork"),
        (meta(license_spdx=None), "no_license"),
        (meta(pushed_days=181), "inactive"),
        (meta(stars=49), "min_stars"),
        (meta("o/awesome-llm"), "awesome_list"),
        (meta("o/rag-tutorial"), "tutorial"),
    ],
)
def test_each_drop_reason(m: RepoMeta, reason: str) -> None:
    kept, dropped, _ = run(m)
    assert kept == []
    assert dropped == {reason: [m.name_with_owner]}


def test_boundaries_kept() -> None:
    assert run(meta(stars=50, pushed_days=180))[0] == ["o/proj"]


def test_noassertion_kept() -> None:
    assert run(meta(license_spdx="NOASSERTION"))[0] == ["o/proj"]


def test_first_reason_wins() -> None:
    _, dropped, _ = run(meta("o/rag-tutorial", archived=True, fork=True, stars=1))
    assert dropped == {"archived": ["o/rag-tutorial"]}


def test_empty_exclude() -> None:
    f = Filters(exclude=[])
    for m in (meta(archived=True), meta(fork=True), meta(license_spdx=None), meta("o/rag-tutorial")):
        assert run(m, f)[0] == [m.name_with_owner]
    assert run(meta(pushed_days=400), f)[1] == {"inactive": ["o/proj"]}
    assert run(meta(stars=1), f)[1] == {"min_stars": ["o/proj"]}


def test_custom_thresholds() -> None:
    f = Filters(min_stars=1000, pushed_within_days=10)
    assert run(meta(stars=999), f)[1] == {"min_stars": ["o/proj"]}
    assert run(meta(pushed_days=11), f)[1] == {"inactive": ["o/proj"]}


def test_ambiguous_kept_and_listed() -> None:
    kept, dropped, amb = run(meta("o/proj", description="Workshop material for agents"))
    assert kept == ["o/proj"]
    assert dropped == {}
    assert amb == ["o/proj"]
    assert run(meta("o/stuff", description="A curated list of tools"))[2] == ["o/stuff"]


def test_mixed_batch_dropped_has_no_empty_keys() -> None:
    cands = [cand(meta("o/good")), cand(meta("o/old", archived=True)), cand(None, "o/gone")]
    res = apply_filters(cands, Filters(), now=NOW)
    assert [c.repo for c in res.kept] == ["o/good"]
    assert res.dropped == {"archived": ["o/old"], "not_found": ["o/gone"]}
