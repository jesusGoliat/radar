from radar.sorting import sort_rows
from tests.helpers import row


def names(rows):
    return [r.repo for r in rows]


def test_stars_desc_with_dependents_tiebreak():
    rows = [row("a/a", s30=5, deps=1), row("b/b", s30=9), row("c/c", s30=5, deps=7)]
    assert names(sort_rows(rows, "stars_30d")) == ["b/b", "c/c", "a/a"]


def test_accel_new_repos_last():
    rows = [row("a/a", accel=None, s30=100), row("b/b", accel=-0.5), row("c/c", accel=1.2)]
    assert names(sort_rows(rows, "accel_rel")) == ["c/c", "b/b", "a/a"]


def test_dependents_sin_paquete_last():
    rows = [row("a/a", deps=None, s30=999), row("b/b", deps=0), row("c/c", deps=30)]
    assert names(sort_rows(rows, "dependents")) == ["c/c", "b/b", "a/a"]


def test_inactive_always_last():
    rows = [row("a/a", s30=1000, inactive=True), row("b/b", s30=1)]
    assert names(sort_rows(rows, "stars_30d")) == ["b/b", "a/a"]


def test_deterministic_name_order():
    rows = [row("z/z", s30=1, deps=1), row("a/a", s30=1, deps=1)]
    assert names(sort_rows(rows, "stars_30d")) == ["a/a", "z/z"]
