from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from radar.http import GitHubClient
from radar.metrics import stars
from radar.metrics.stars import _accel, compute, daily_series, fetch_history
from radar.models import StarHistory, WeekStars

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 5)
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def _sunday(d: date) -> date:
    return d - timedelta(days=(d.weekday() + 1) % 7)


def make_history(fn: Any, days: int = 400, today: date = TODAY) -> StarHistory:
    """Historia sintética con `fn(dias_atras)` estrellas por día, semanas completas, más reciente primero."""
    first = _sunday(today - timedelta(days=days))
    last = _sunday(today)
    weeks: list[WeekStars] = []
    d = last
    while d >= first:
        vals = [fn((today - (d + timedelta(days=i))).days) if d + timedelta(days=i) <= today else 0 for i in range(7)]
        epoch = int(datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp())
        weeks.append(WeekStars(week=epoch, total=sum(vals), days=vals))
        d -= timedelta(days=7)
    return StarHistory(repo="o/r", fetched_at=NOW, weeks=weeks, complete=True)


def created_days_ago(age: int) -> datetime:
    """Fecha de creación tal que A = age."""
    return datetime.combine(TODAY - timedelta(days=age - 1), datetime.min.time(), tzinfo=UTC)


def test_constant_rate_zero_accel() -> None:
    m = compute(make_history(lambda _: 3), created_days_ago(800), TODAY)
    assert m.accel_abs == 0
    assert m.accel_rel == 0
    assert m.flags == []
    assert m.stars_30d == 90
    assert m.e365 == 3 * 365


def test_partial_history_constant() -> None:
    m = compute(make_history(lambda d: 3 if d < 200 else 0), created_days_ago(200), TODAY)
    assert m.accel_abs == 0
    assert m.accel_rel == 0
    assert m.flags == ["historia_parcial"]


def test_growing_positive() -> None:
    m = compute(make_history(lambda d: 10 if d < 30 else 2), created_days_ago(800), TODAY)
    assert m.accel_abs is not None and m.accel_abs > 0
    assert m.accel_rel is not None and m.accel_rel > 0


def test_decreasing_negative() -> None:
    m = compute(make_history(lambda d: 1 if d < 30 else 10), created_days_ago(800), TODAY)
    assert m.accel_abs is not None and m.accel_abs < 0
    assert m.accel_rel is not None and m.accel_rel < 0


def test_new_repo_not_computed() -> None:
    m = compute(make_history(lambda d: 5 if d < 50 else 0), created_days_ago(50), TODAY)
    assert m.accel_abs is None
    assert m.accel_rel is None
    assert m.flags == ["repo_nuevo"]
    assert m.stars_30d == 150


def test_age_boundaries() -> None:
    h = make_history(lambda _: 1)
    assert compute(h, created_days_ago(89), TODAY).flags == ["repo_nuevo"]
    assert compute(h, created_days_ago(90), TODAY).flags == ["historia_parcial"]
    assert compute(h, created_days_ago(364), TODAY).flags == ["historia_parcial"]
    assert compute(h, created_days_ago(365), TODAY).flags == []


def test_formula_example_1() -> None:
    a, a_rel = _accel(20, 15, 10, 6)
    assert a == pytest.approx(4.5)
    assert a_rel == pytest.approx(0.75)


def test_formula_example_2() -> None:
    a, a_rel = _accel(0.5, 0.3, 0.2, 0.1)
    assert a == pytest.approx(0.125)
    assert a_rel == pytest.approx(1.25)


def test_base_baja() -> None:
    m = compute(make_history(lambda d: 1 if d in (0, 100, 200) else 0), created_days_ago(800), TODAY)
    assert "base_baja" in m.flags
    assert m.accel_rel is not None


def test_daily_365_length_and_order() -> None:
    m = compute(make_history(lambda d: d % 5), created_days_ago(800), TODAY)
    assert len(m.daily_365) == 365
    assert m.daily_365[-1] == 0  # d=0
    assert m.daily_365[-2] == 1  # d=1
    assert sum(m.daily_365[-30:]) == m.stars_30d


def test_daily_365_pads_missing_with_zero() -> None:
    m = compute(make_history(lambda _: 1, days=60), created_days_ago(800), TODAY)
    assert len(m.daily_365) == 365
    assert m.daily_365[0] == 0


def test_e30_correct_and_future_ignored() -> None:
    # La semana actual incluye días futuros con valores: deben ignorarse.
    h = make_history(lambda _: 2)
    sunday = int(datetime.combine(_sunday(TODAY), datetime.min.time(), tzinfo=UTC).timestamp())
    h.weeks[0] = WeekStars(week=sunday, total=70, days=[10] * 7)
    m = compute(h, created_days_ago(800), TODAY)
    n_this_week = (TODAY - _sunday(TODAY)).days + 1
    assert m.stars_30d == 10 * n_this_week + 2 * (30 - n_this_week)


def test_duplicate_weeks_counted_once() -> None:
    w = WeekStars(week=1795910400, total=7, days=[1] * 7)
    other = WeekStars(week=1795910400, total=70, days=[10] * 7)
    series = daily_series([w, other])
    assert len(series) == 7
    assert all(n == 1 for _, n in series)


def test_daily_series_order_and_dates() -> None:
    new = WeekStars(week=1795910400, total=1, days=[1, 0, 0, 0, 0, 0, 0])
    old = WeekStars(week=1795910400 - 7 * 86400, total=1, days=[0, 0, 0, 0, 0, 0, 2])
    series = daily_series([new, old])
    assert [d for d, _ in series] == sorted(d for d, _ in series)
    assert len(series) == 14
    assert series[0][0].weekday() == 6  # domingo
    assert series[-7][1] == 1
    assert series[6][1] == 2


# ----------------------------------------------------------------------------- fetch_history


def _load(name: str) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads((FIX / name).read_text())
    return data


def _mock_history(
    router: respx.MockRouter, pages: list[dict[str, Any]], repo: str = "confident-ai/deepeval"
) -> dict[str, respx.Route]:
    routes: dict[str, respx.Route] = {}
    first = pages[0]

    def resp(p: dict[str, Any]) -> httpx.Response:
        h = {"etag": p["etag"]}
        if p.get("link"):
            h["link"] = p["link"]
        return httpx.Response(200, json=p["body"], headers=h)

    routes["first"] = router.get(f"https://api.github.com/repos/{repo}/stargazers/history").mock(return_value=resp(first))
    base = first["link"].split(">")[0].lstrip("<").split("?")[0]
    routes["second"] = router.get(base, params={"page": "2"}).mock(return_value=resp(pages[1]))
    return routes


def test_fetch_without_cache_two_pages() -> None:
    pages = _load("history_confident-ai__deepeval.json")
    with respx.mock(assert_all_called=True) as router:
        routes = _mock_history(router, pages)
        with GitHubClient(token=None) as c:
            h = fetch_history(c, "confident-ai/deepeval", None, now=NOW)
    assert routes["first"].call_count == 1
    assert routes["second"].call_count == 1
    assert len(h.weeks) == 60
    assert h.complete is False
    assert h.etag == pages[0]["etag"]
    assert h.weeks[0].week > h.weeks[-1].week
    assert h.fetched_at == NOW


def test_fetch_cache_304_unchanged() -> None:
    pages = _load("history_confident-ai__deepeval.json")
    weeks = [WeekStars.model_validate(w) for p in pages for w in p["body"]]
    cached = StarHistory(
        repo="confident-ai/deepeval", fetched_at=NOW - timedelta(days=7), weeks=weeks, complete=False, etag='W/"x"'
    )
    with respx.mock() as router:
        route = router.get("https://api.github.com/repos/confident-ai/deepeval/stargazers/history").mock(
            return_value=httpx.Response(304)
        )
        with GitHubClient(token=None) as c:
            h = fetch_history(c, "confident-ai/deepeval", cached, now=NOW)
    assert route.call_count == 1
    assert route.calls[0].request.headers["if-none-match"] == 'W/"x"'
    assert h.weeks == cached.weeks
    assert h.etag == cached.etag
    assert h.fetched_at == NOW


def test_fetch_cache_200_merges() -> None:
    pages = _load("history_confident-ai__deepeval.json")
    old_weeks = [WeekStars.model_validate(w) for w in pages[1]["body"]]  # semanas antiguas
    # Añadimos una semana duplicada obsoleta que debe ser reemplazada por la de la página nueva.
    stale = pages[0]["body"][5]
    old_weeks.append(WeekStars.model_validate({**stale, "total": 999}))
    old_weeks += [WeekStars.model_validate(w) for w in pages[0]["body"][10:]]
    cached = StarHistory(
        repo="confident-ai/deepeval", fetched_at=NOW - timedelta(days=7), weeks=old_weeks, complete=True, etag='W/"old"'
    )
    with respx.mock() as router:
        router.get("https://api.github.com/repos/confident-ai/deepeval/stargazers/history").mock(
            return_value=httpx.Response(200, json=pages[0]["body"], headers={"etag": pages[0]["etag"], "link": pages[0]["link"]})
        )
        with GitHubClient(token=None) as c:
            h = fetch_history(c, "confident-ai/deepeval", cached, now=NOW)
    nums = [w.week for w in h.weeks]
    assert nums == sorted(set(nums), reverse=True)
    assert len(h.weeks) == 60
    by = {w.week: w for w in h.weeks}
    assert by[stale["week"]].total == stale["total"]
    assert h.etag == pages[0]["etag"]
    assert h.complete is True


def test_fetch_short_repo_complete() -> None:
    body = [{"week": 1795910400, "total": 1, "days": [1, 0, 0, 0, 0, 0, 0]}]
    with respx.mock() as router:
        router.get("https://api.github.com/repos/o/r/stargazers/history").mock(
            return_value=httpx.Response(200, json=body, headers={"etag": 'W/"e"'})
        )
        with GitHubClient(token=None) as c:
            h = fetch_history(c, "o/r", None, now=NOW)
    assert h.complete is True
    assert len(h.weeks) == 1


def test_module_constants() -> None:
    assert stars.WINDOWS == (30, 90, 180, 365)
