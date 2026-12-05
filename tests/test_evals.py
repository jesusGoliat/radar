from __future__ import annotations

from pathlib import Path

import pytest

from radar import evals
from radar.evals import EvalTopic
from radar.models import ResearchConfig, ResearchResult
from tests.helpers import NOW, row

ROOT = Path(__file__).parent.parent
EXPECTED = ["a/one", "b/two", "c/three", "d/four", "e/five"]


def topic(**kw: object) -> EvalTopic:
    base: dict[str, object] = {"id": "t1", "request": "algo", "expected": EXPECTED}
    base.update(kw)
    return EvalTopic.model_validate(base)


def result(rows: list, queries: list[str] | None = None) -> ResearchResult:  # type: ignore[type-arg]
    return ResearchResult(
        config=ResearchConfig(slug="t1", request="algo", queries=queries or ["q1"]),
        week="2026-W49",
        generated_at=NOW,
        funnel={},
        dropped={},
        rows=rows,
        sort="stars_30d",
    )


def test_recall_desc_case_insensitive() -> None:
    assert evals.recall_desc(EXPECTED, ["A/ONE", "B/Two", "x/y"]) == pytest.approx(0.4)
    assert evals.recall_desc(EXPECTED, []) == 0.0


def test_recall_at_30() -> None:
    rows = [row(f"x/r{i}", s30=1000 - i, deps=i) for i in range(35)]
    rows += [row("A/One", s30=1, deps=500), row("b/two", s30=2000, deps=None)]
    rows += [row("c/three", s30=5, deps=600)]
    assert evals.recall_at(EXPECTED, rows, "stars_30d") == pytest.approx(0.2)  # solo b/two entra en el top 30
    assert evals.recall_at(EXPECTED, rows, "dependents") == pytest.approx(0.4)  # A/One y c/three
    assert evals.recall_at(EXPECTED, rows, "stars_30d", k=100) == pytest.approx(0.6)


def test_score_and_missing() -> None:
    rows = [row(f"x/r{i}", s30=100 + i, deps=i) for i in range(40)] + [row("a/one", s30=1)]
    s = evals.score(topic(), result(rows, ["q1", "q2"]), run=2)
    assert s.n_candidates == 41
    assert s.recall_desc == 0.2
    assert s.missing_desc == ["b/two", "c/three", "d/four", "e/five"]
    assert s.queries == ["q1", "q2"]
    assert s.run == 2


def test_snapshot_roundtrip(tmp_path: Path) -> None:
    r = row("a/one", s30=5)
    assert r.stars is not None
    r.stars.daily_365 = [1, 2, 3]
    res = result([r])
    assert evals.load_snapshot(tmp_path, "t1") is None
    evals.save_snapshot(tmp_path / "sub", "t1", res)
    back = evals.load_snapshot(tmp_path / "sub", "t1")
    assert back is not None
    assert back.rows[0].repo == "a/one"
    assert back.rows[0].stars is not None
    assert back.rows[0].stars.daily_365 == []
    assert res.rows[0].stars is not None
    assert res.rows[0].stars.daily_365 == [1, 2, 3]  # no muta el original


def test_run_offline_skips_missing(tmp_path: Path) -> None:
    evals.save_snapshot(tmp_path, "t1", result([row("a/one")]))
    scores = evals.run_offline([topic(), topic(id="t2")], tmp_path)
    assert [s.id for s in scores] == ["t1"]
    assert scores[0].recall_desc == 0.2


def test_run_live_with_fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[ResearchConfig] = []

    def fake_run(cfg: ResearchConfig, deps: object) -> ResearchResult:
        calls.append(cfg)
        names = ["a/one", "b/two"][: len(calls)]
        return result([row(n) for n in names], cfg.queries)

    monkeypatch.setattr("radar.evals.run_research", fake_run)
    planned: list[str] = []

    def plan(req: str) -> list[str]:
        planned.append(req)
        return [f"q{i}" for i in range(7)]

    scores = evals.run_live(
        [topic(), topic(id="t2", queries=["fixed"])],
        lambda: object(),  # type: ignore[arg-type,return-value]
        plan,
        tmp_path,
        repetitions=2,
    )
    assert planned == ["algo", "algo"]
    assert len(calls[0].queries) == 5
    assert calls[2].queries == ["fixed"]
    assert [(s.id, s.run) for s in scores] == [("t1", 0), ("t1", 1), ("t2", 0), ("t2", 1)]
    assert [s.recall_desc for s in scores[:2]] == [0.2, 0.4]
    snap = evals.load_snapshot(tmp_path, "t1")
    assert snap is not None
    assert len(snap.rows) == 2  # de la última repetición


def test_load_real_topics() -> None:
    topics = evals.load_topics(ROOT / "evals" / "discovery.yml")
    assert len(topics) == 10
    assert len({t.id for t in topics}) == 10
    assert all(5 <= len(t.expected) <= 8 for t in topics)


def test_topic_validation() -> None:
    with pytest.raises(ValueError):
        topic(id="Bad Id")
    with pytest.raises(ValueError):
        topic(expected=EXPECTED[:4])
    with pytest.raises(ValueError):
        topic(expected=[*EXPECTED[:4], "no-es-repo"])


def test_summary_table() -> None:
    s = [
        evals.TopicScore(id="a", n_candidates=10, recall_desc=1.0, recall30_stars=0.5, recall30_dependents=0.0, run=0),
        evals.TopicScore(id="a", n_candidates=20, recall_desc=0.5, recall30_stars=0.5, recall30_dependents=0.0, run=1),
        evals.TopicScore(
            id="b", n_candidates=5, recall_desc=0.0, recall30_stars=0.0, recall30_dependents=1.0, missing_desc=["x/y"]
        ),
    ]
    t = evals.summary_table(s)
    lines = t.splitlines()
    assert len(lines) == 5
    assert "0.75 (0.50–1.00)" in lines[2]
    assert "x/y" in lines[3]
    assert lines[4].startswith("| **Media**")
    assert "0.38" in lines[4]  # (0.75 + 0.0) / 2
    assert evals.summary_table([]).splitlines()[-1].startswith("| **Media**")
