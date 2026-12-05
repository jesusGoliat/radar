from __future__ import annotations

from radar.changes import EXIT_REASONS, compute_changes, relative_change
from radar.models import Change, ResearchConfig, ResearchResult
from tests.helpers import NOW, row


def res(rows: list, week: str = "2026-W50", dropped: dict[str, list[str]] | None = None) -> ResearchResult:
    return ResearchResult(
        config=ResearchConfig(slug="llm-eval", request="x", queries=["q"]),
        week=week,
        generated_at=NOW,
        funnel={},
        dropped={},
        dropped_repos=dropped or {},
        rows=rows,
        sort="stars_30d",
    )


def by_kind(cs: list[Change], kind: str) -> list[Change]:
    return [c for c in cs if c.kind == kind]


def test_relative_change_floor() -> None:
    assert relative_change(1, 3) == 0.2  # no +200 %
    assert round(relative_change(210, 540) * 100) == 157
    assert round(relative_change(4, 12) * 100) == 80
    assert relative_change(0, 5) == 0.5


def test_first_week_is_empty() -> None:
    assert compute_changes(None, res([row("a/b")])) == []


def test_entries_and_exits() -> None:
    prev = res([row("a/keep"), row("b/Gone"), row("c/arch"), row("d/other")], week="2026-W49")
    curr = res([row("A/Keep"), row("n/new", s30=310), row("m/nostars", s30=None)], dropped={"archived": ["C/arch"]})
    cs = compute_changes(prev, curr)
    assert [(c.kind, c.repo) for c in cs if c.kind in ("entrada", "salida")] == [
        ("entrada", "m/nostars"),
        ("entrada", "n/new"),
        ("salida", "b/Gone"),
        ("salida", "c/arch"),
        ("salida", "d/other"),
    ]
    ent = {c.repo: c for c in by_kind(cs, "entrada")}
    assert ent["n/new"].after == 310 and ent["n/new"].before is None
    assert ent["m/nostars"].after is None
    sal = {c.repo: c.reason for c in by_kind(cs, "salida")}
    assert sal["c/arch"] == EXIT_REASONS["archived"]
    assert sal["b/Gone"] == "ya no aparece en la búsqueda"
    assert all(c.research == "llm-eval" and c.week == "2026-W50" for c in cs)


def test_same_week_is_compared() -> None:
    cs = compute_changes(res([row("a/b", s30=100)]), res([row("a/b", s30=200)]))
    assert [c.kind for c in cs] == ["stars_30d"]


def test_top5_by_relative_with_floor() -> None:
    prev_rows = [row(f"o/r{i}", s30=v) for i, v in enumerate([100, 100, 100, 100, 100, 100, 1, 50])]
    curr_rows = [row(f"o/r{i}", s30=v) for i, v in enumerate([110, 150, 200, 300, 130, 100, 3, 50])]
    cs = by_kind(compute_changes(res(prev_rows), res(curr_rows)), "stars_30d")
    assert [c.repo for c in cs] == ["o/r3", "o/r2", "o/r1", "o/r4", "o/r6"]  # r6 (1 -> 3) = +20 % con piso; r0 = +10 % queda fuera
    assert len(cs) == 5
    assert cs[0].rel == 2.0
    only = by_kind(compute_changes(res([row("o/x", s30=1)]), res([row("o/x", s30=3)])), "stars_30d")
    assert only[0].rel == 0.2


def test_tiebreak_abs_then_name() -> None:
    prev = res([row("o/a", s30=100), row("o/b", s30=200), row("o/c", s30=200)])
    curr = res([row("o/a", s30=150), row("o/b", s30=300), row("o/c", s30=300)])
    cs = by_kind(compute_changes(prev, curr), "stars_30d")
    assert [c.repo for c in cs] == ["o/b", "o/c", "o/a"]  # rel 0.5 los tres; |Δ| 100 > 50; luego nombre


def test_none_values_ignored() -> None:
    prev = res([row("o/a", s30=None, deps=None), row("o/b", s30=10, deps=5)])
    curr = res([row("o/a", s30=50, deps=9), row("o/b", s30=None, deps=None)])
    cs = compute_changes(prev, curr)
    assert by_kind(cs, "stars_30d") == [] and by_kind(cs, "dependents") == []


def test_zero_change_ignored_and_dependents() -> None:
    prev = res([row("o/a", s30=10, deps=4), row("o/b", s30=10, deps=7)])
    curr = res([row("o/a", s30=10, deps=12), row("o/b", s30=10, deps=7)])
    cs = compute_changes(prev, curr)
    assert by_kind(cs, "stars_30d") == []
    (d,) = by_kind(cs, "dependents")
    assert (d.repo, d.before, d.after, round((d.rel or 0) * 100)) == ("o/a", 4, 12, 80)


def test_caf_all_listed_and_order() -> None:
    prev = res([row("o/z", caf=3), row("o/a", caf=5), row("o/same", caf=2), row("o/n", caf=None)])
    curr = res([row("o/z", caf=1), row("o/a", caf=7), row("o/same", caf=2), row("o/n", caf=4), row("o/s", s30=5, deps=1)])
    cs = compute_changes(prev, curr)
    cafs = by_kind(cs, "caf")
    assert [(c.repo, c.before, c.after) for c in cafs] == [("o/a", 5, 7), ("o/z", 3, 1)]
    kinds = [c.kind for c in cs]
    assert kinds == sorted(kinds, key=["entrada", "salida", "stars_30d", "dependents", "caf"].index)


def test_case_insensitive_matching() -> None:
    cs = compute_changes(res([row("Foo/Bar", s30=100)]), res([row("foo/bar", s30=200)]))
    assert [c.kind for c in cs] == ["stars_30d"]
