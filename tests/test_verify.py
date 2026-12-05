from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from radar import verify
from radar.http import EcosystemsClient, GitHubClient
from radar.verify import StarCheckpoint

GH = "https://api.github.com"
ECO = "https://packages.ecosyste.ms/api/v1"
FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def cp(count: int, at: datetime, days: dict[str, int], total: int | None = None) -> StarCheckpoint:
    return StarCheckpoint(repo="o/r", at=at, stargazer_count=count, history_sum=total, last_day_sum=days)


def week(sunday: date, days: list[int]) -> dict[str, object]:
    ts = int(datetime(sunday.year, sunday.month, sunday.day, tzinfo=UTC).timestamp())
    return {"week": ts, "total": sum(days), "days": days}


def test_take_checkpoint_complete() -> None:
    sunday = date(2026, 11, 29)  # domingo
    with respx.mock() as router:
        router.get(f"{GH}/repos/o/r").mock(return_value=httpx.Response(200, json={"stargazers_count": 40}))
        router.get(f"{GH}/repos/o/r/stargazers/history").mock(
            return_value=httpx.Response(200, json=[week(sunday, [1, 2, 3, 4, 5, 6, 7]), week(date(2026, 11, 22), [1] * 7)])
        )
        with GitHubClient(token=None) as gh:
            c = verify.take_checkpoint(gh, "o/r", NOW)
    assert c.stargazer_count == 40
    assert c.history_sum == 35
    assert c.last_day_sum["2026-12-05"] == 7  # sábado
    assert "2026-11-29" in c.last_day_sum
    assert "2026-11-20" not in c.last_day_sum


def test_take_checkpoint_truncated() -> None:
    link = f'<{GH}/repositories/1/stargazers/history?page=2>; rel="next"'
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{GH}/repos/o/r").mock(return_value=httpx.Response(200, json={"stargazers_count": 40}))
        router.get(f"{GH}/repos/o/r/stargazers/history").mock(
            return_value=httpx.Response(200, json=[week(date(2026, 11, 29), [1] * 7)], headers={"link": link})
        )
        router.get(f"{GH}/repositories/1/stargazers/history").mock(
            return_value=httpx.Response(200, json=[], headers={"link": link})
        )
        with GitHubClient(token=None) as gh:
            c = verify.take_checkpoint(gh, "o/r", NOW)
    assert c.history_sum is None


def test_compare_ok_and_not_ok() -> None:
    a = cp(100, NOW - timedelta(days=7), {"2026-11-28": 3, "2026-11-29": 2})
    b = cp(110, NOW, {"2026-11-28": 3, "2026-11-29": 4, "2026-12-04": 3, "2026-12-05": 5}, total=110)
    r = verify.compare_checkpoints(a, b)
    assert r["delta_count"] == 10
    assert r["delta_series"] == 10  # desde 2026-11-28: (3-3)+(4-2)+3+5
    assert r["ok"] is True
    assert r["total_match"] is True
    bad = cp(150, NOW, b.last_day_sum)
    r2 = verify.compare_checkpoints(a, bad)
    assert r2["ok"] is False
    assert r2["total_match"] is None


def test_compare_tolerance() -> None:
    a = cp(100, NOW, {})
    assert verify.compare_checkpoints(a, cp(102, NOW, {"2026-12-05": 0}))["ok"] is True  # +-2
    assert verify.compare_checkpoints(a, cp(103, NOW, {"2026-12-05": 0}))["ok"] is False
    big = cp(2000, NOW, {})
    assert verify.compare_checkpoints(big, cp(3000, NOW, {"2026-12-05": 985}))["ok"] is True  # 2 %
    assert verify.compare_checkpoints(big, cp(3000, NOW, {"2026-12-05": 900}))["ok"] is False
    assert verify.compare_checkpoints(big, cp(3000, NOW, {"2026-12-05": 900}, total=2999))["total_match"] is False


def test_checkpoints_roundtrip(tmp_path: Path) -> None:
    items = [cp(5, NOW, {"2026-12-05": 1}, total=5)]
    verify.save_checkpoints(tmp_path / "d" / "c.json", items)
    assert verify.load_checkpoints(tmp_path / "d" / "c.json") == items


def eco_mock(router: respx.MockRouter, fixture: str) -> None:
    router.get(f"{ECO}/packages/lookup").mock(return_value=httpx.Response(200, json=json.loads((FIX / fixture).read_text())))


def test_check_dependents_ok() -> None:
    with respx.mock() as router:
        eco_mock(router, "eco_pallets__flask.json")
        route = router.get(f"{ECO}/registries/pypi.org/packages/flask").mock(
            return_value=httpx.Response(200, json={"dependent_packages_count": 2451})
        )
        r = verify.check_dependents(EcosystemsClient(), "pallets/flask", "Python", date(2026, 12, 5))
        assert route.called
    assert r == {"repo": "pallets/flask", "ours": 2451, "public": 2451, "ok": True}


def test_check_dependents_mismatch_and_none() -> None:
    with respx.mock() as router:
        eco_mock(router, "eco_pallets__flask.json")
        router.get(f"{ECO}/registries/pypi.org/packages/flask").mock(
            return_value=httpx.Response(200, json={"dependent_packages_count": 10})
        )
        assert verify.check_dependents(EcosystemsClient(), "pallets/flask", "Python", date(2026, 12, 5))["ok"] is False
    with respx.mock() as router:
        router.get(f"{ECO}/packages/lookup").mock(return_value=httpx.Response(200, json=[]))
        r = verify.check_dependents(EcosystemsClient(), "o/none", None, date(2026, 12, 5))
    assert r["ok"] is True
    assert r["public"] is None


def test_check_dependents_unknown_registry() -> None:
    pkgs = [{"ecosystem": "hex", "name": "x", "dependent_packages_count": 3, "dependent_repos_count": 1}]
    with respx.mock() as router:
        router.get(f"{ECO}/packages/lookup").mock(return_value=httpx.Response(200, json=pkgs))
        r = verify.check_dependents(EcosystemsClient(), "o/x", "Elixir", date(2026, 12, 5))
    assert r["public"] == "sin_registro"
    assert r["ok"] is False


def stats(counts: list[int]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = [{"total": n, "author": {"login": f"u{i}", "type": "User"}} for i, n in enumerate(counts)]
    out.append({"total": 9999, "author": {"login": "ci[bot]", "type": "User"}})
    out.append({"total": 9999, "author": {"login": "Copilot", "type": "Bot"}})
    return out


def contributors_route(router: respx.MockRouter, counts: list[int]) -> None:
    body = [{"login": f"u{i}", "type": "User", "contributions": n} for i, n in enumerate(counts)]
    router.get(f"{GH}/repos/o/r/contributors").mock(return_value=httpx.Response(200, json=body))


def test_check_caf_agree() -> None:
    counts = [300, 200, 100, 50, 50]
    with respx.mock() as router:
        contributors_route(router, counts)
        router.get(f"{GH}/repos/o/r/stats/contributors").mock(return_value=httpx.Response(200, json=stats(counts)))
        with GitHubClient(token=None) as gh:
            r = verify.check_caf(gh, "o/r")
    assert (r["ours"], r["independent"], r["ok"]) == (2, 2, True)


def test_check_caf_retries_202(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("radar.verify.time.sleep", sleeps.append)
    counts = [100, 100, 100, 100]
    with respx.mock() as router:
        contributors_route(router, counts)
        router.get(f"{GH}/repos/o/r/stats/contributors").mock(
            side_effect=[httpx.Response(202, json={}), httpx.Response(202, json={}), httpx.Response(200, json=stats(counts))]
        )
        with GitHubClient(token=None) as gh:
            r = verify.check_caf(gh, "o/r")
    assert sleeps == [verify.STATS_WAIT_S, verify.STATS_WAIT_S]
    assert r["independent"] == 2
    assert r["ok"] is True


def test_check_caf_gives_up_and_differs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("radar.verify.time.sleep", lambda _s: None)
    with respx.mock() as router:
        contributors_route(router, [100, 100])
        router.get(f"{GH}/repos/o/r/stats/contributors").mock(return_value=httpx.Response(202, json={}))
        with GitHubClient(token=None) as gh:
            r = verify.check_caf(gh, "o/r")
    assert r["independent"] is None
    assert r["ok"] is False
    with respx.mock() as router:
        contributors_route(router, [10] * 10)
        router.get(f"{GH}/repos/o/r/stats/contributors").mock(return_value=httpx.Response(200, json=stats([100, 1, 1])))
        with GitHubClient(token=None) as gh:
            r = verify.check_caf(gh, "o/r")
    assert (r["ours"], r["independent"], r["ok"]) == (5, 1, False)


def test_render_report() -> None:
    md = verify.render_report(
        [{"repo": "o/r", "delta_count": 5, "delta_series": 5, "ok": True, "total_match": True}],
        [{"repo": "o/r", "ours": 3, "public": None, "ok": True}],
        [{"repo": "o/r", "ours": 2, "independent": 3, "ok": True, "note": "n"}],
    )
    assert md.count("| Repo |") == 3
    assert "## CAF" in md
    assert "| o/r | 5 | 5 | sí | sí |" in md
