from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import respx

from radar.http import GitHubClient
from radar.metrics.caf import MAX_PAGES, compute_caf, fetch_caf, is_bot

FIX = Path(__file__).parent / "fixtures"


def users(counts: list[int]) -> list[dict[str, Any]]:
    return [{"login": f"u{i}", "type": "User", "contributions": n} for i, n in enumerate(counts)]


def test_known_list() -> None:
    r = compute_caf(users([400, 200, 100, 50, 50, 50, 50, 50, 25, 25]))
    assert r.value == 2
    assert r.total_commits == 1000
    assert r.n_humans == 10
    assert r.truncated is False


def test_single_dominant() -> None:
    assert compute_caf(users([100, 1, 1])).value == 1


def test_exact_half_counts() -> None:
    assert compute_caf(users([50, 50])).value == 1


def test_bots_excluded() -> None:
    data = users([400, 200, 100, 50, 50, 200])
    data += [
        {"login": "Copilot", "type": "Bot", "contributions": 5000},
        {"login": "dependabot[bot]", "type": "Bot", "contributions": 900},
        {"login": "weird[bot]", "type": "User", "contributions": 900},
    ]
    r = compute_caf(data)
    assert r.n_humans == 6
    assert r.total_commits == 1000
    assert r.value == 2


def test_is_bot() -> None:
    assert is_bot({"login": "Copilot", "type": "Bot"})
    assert is_bot({"login": "x[bot]", "type": "User"})
    assert not is_bot({"login": "alice", "type": "User"})


def test_no_humans() -> None:
    r = compute_caf([{"login": "a[bot]", "type": "Bot", "contributions": 10}])
    assert r.value is None
    assert r.n_humans == 0
    assert compute_caf([]).value is None


def test_zero_total() -> None:
    assert compute_caf(users([0, 0])).value is None


def test_unordered_input() -> None:
    assert compute_caf(users([50, 400, 100, 200, 250])).value == compute_caf(users([400, 250, 200, 100, 50])).value == 2


def test_truncated_flag_passthrough() -> None:
    assert compute_caf(users([1]), truncated=True).truncated is True


def test_fetch_truncated_six_pages() -> None:
    def page(n: int) -> httpx.Response:
        body = [{"login": f"p{n}u{i}", "type": "User", "contributions": 10} for i in range(100)]
        link = f'<https://api.github.com/repositories/1/contributors?per_page=100&page={n + 1}>; rel="next"'
        return httpx.Response(200, json=body, headers={"link": link})

    with respx.mock(assert_all_called=False) as router:
        router.get("https://api.github.com/repos/o/r/contributors").mock(return_value=page(1))
        for n in range(2, 7):
            router.get("https://api.github.com/repositories/1/contributors", params={"page": str(n)}).mock(return_value=page(n))
        with GitHubClient(token=None) as c:
            r = fetch_caf(c, "o/r")
    assert MAX_PAGES == 5
    assert r.truncated is True
    assert r.n_humans == 500
    assert r.total_commits == 5000


def test_fetch_real_deepeval_fixture() -> None:
    pages = json.loads((FIX / "contributors_confident-ai__deepeval.json").read_text())
    all_items = [c for p in pages for c in p["body"]]
    assert any(c["login"] == "github-actions[bot]" for c in all_items)
    with respx.mock() as router:

        def handler(request: httpx.Request) -> httpx.Response:
            page = request.url.params.get("page")
            p = pages[int(page) - 1] if page else pages[0]
            headers = {"link": p["link"]} if p.get("link") else {}
            return httpx.Response(200, json=p["body"], headers=headers)

        router.get(url__regex=r"https://api\.github\.com/(repos/confident-ai/deepeval|repositories/676829188)/contributors.*").mock(
            side_effect=handler
        )
        with GitHubClient(token=None) as c:
            r = fetch_caf(c, "confident-ai/deepeval")
    assert r.truncated is False
    assert r.value is not None and r.value >= 1
    bots = [x for x in all_items if x["login"].endswith("[bot]") or x["type"] == "Bot"]
    assert r.n_humans == len(all_items) - len(bots)
    assert r.total_commits == sum(x["contributions"] for x in all_items) - sum(x["contributions"] for x in bots)
