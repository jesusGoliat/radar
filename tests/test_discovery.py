from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from radar.discovery import (
    NON_REPO_OWNERS,
    build_search_query,
    discover,
    extract_awesome_links,
    fetch_meta,
    fetch_readme_text,
    search,
)
from radar.http import GitHubClient
from radar.models import Filters

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 5, tzinfo=UTC)
BASE = "https://api.github.com"
ALIAS_RE = re.compile(r'(r\d+): repository\(owner: ("(?:[^"\\]|\\.)*"), name: ("(?:[^"\\]|\\.)*")')


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("radar.http.time.sleep", lambda s: None)


@pytest.fixture
def client() -> GitHubClient:
    return GitHubClient(token=None)


def _gql_fixture() -> tuple[dict[str, Any], dict[str, Any]]:
    d = json.loads((FIX / "graphql_meta.json").read_text())
    nodes = {name.lower(): d["response"]["data"][f"r{i}"] for i, name in enumerate(d["names"])}
    return d, nodes


def _gql_side_effect(nodes: dict[str, Any], calls: list[list[str]] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        data: dict[str, Any] = {}
        asked = []
        for alias, owner, name in ALIAS_RE.findall(query):
            full = f"{json.loads(owner)}/{json.loads(name)}"
            asked.append(full)
            data[alias] = nodes.get(full.lower())
        if calls is not None:
            calls.append(asked)
        return httpx.Response(200, json={"data": data})

    return handler


# ------------------------------------------------------------------ build_search_query
def test_build_query_adds_defaults() -> None:
    q = build_search_query("llm evaluation framework language:python", Filters(), now=NOW)
    assert q == "llm evaluation framework language:python pushed:>=2026-06-08 stars:>=50 archived:false fork:false"


def test_build_query_respects_user_qualifiers() -> None:
    q = build_search_query("rag stars:>=1000 fork:true", Filters(min_stars=10), now=NOW)
    assert q.count("stars:") == 1
    assert "stars:>=1000" in q
    assert "fork:true" in q
    assert "fork:false" not in q
    assert "archived:false" in q
    assert "pushed:>=2026-06-08" in q


# ------------------------------------------------------------------ search
@respx.mock
def test_search_merges_and_skips_failures(client: GitHubClient) -> None:
    fixture = json.loads((FIX / "search_llm_eval.json").read_text())
    names = [i["full_name"] for i in fixture["items"]]

    def handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params["q"]
        assert request.url.params["per_page"] == "100"
        if q.startswith("boom"):
            return httpx.Response(500, json={"message": "x"})
        return httpx.Response(200, json=fixture)

    respx.get(f"{BASE}/search/repositories").mock(side_effect=handler)
    out = search(client, ["llm eval", "boom", "other"], Filters(), now=NOW)
    assert set(out) == set(names)
    assert out[names[0]] == ["search:llm eval", "search:other"]


@respx.mock
def test_search_max_five_queries(client: GitHubClient) -> None:
    route = respx.get(f"{BASE}/search/repositories").mock(return_value=httpx.Response(200, json={"items": []}))
    search(client, [f"q{i}" for i in range(8)], Filters(), now=NOW)
    assert route.call_count == 5


# ------------------------------------------------------------------ extract_awesome_links
def test_extract_synthetic() -> None:
    md = """
    [a](https://github.com/foo/bar.git) [b](https://github.com/foo/baz) and (https://github.com/x/y).
    [c](https://github.com/Foo/BAR) [d](https://github.com/o/r/blob/main/x.md) [e](https://github.com/o/t/tree/main)
    [f](https://github.com/topics/llm) [g](https://github.com/o/i/issues/3) [h](https://github.com/me/self)
    [i](https://github.com/o/ok/) see https://github.com/p/q, then https://github.com/s/t/wiki
    """
    assert extract_awesome_links(md, exclude="Me/Self") == ["foo/bar", "foo/baz", "x/y", "o/ok", "p/q"]


def test_extract_limit() -> None:
    md = "\n".join(f"https://github.com/o/r{i}" for i in range(20))
    assert extract_awesome_links(md, limit=5) == [f"o/r{i}" for i in range(5)]


def test_extract_real_readme() -> None:
    links = extract_awesome_links((FIX / "awesome_readme.md").read_text())
    assert 0 < len(links) <= 150
    lower = [x.lower() for x in links]
    assert len(set(lower)) == len(lower)
    assert all(x.split("/")[0].lower() not in NON_REPO_OWNERS for x in links)
    assert all(x.count("/") == 1 for x in links)
    assert not any("issues" in x or "blob" in x for x in links)
    assert len(extract_awesome_links((FIX / "awesome_readme.md").read_text(), limit=10)) == 10


# ------------------------------------------------------------------ fetch_readme_text
@respx.mock
def test_fetch_readme(client: GitHubClient) -> None:
    route = respx.get(f"{BASE}/repos/a/awesome-x/readme").mock(return_value=httpx.Response(200, text="# hola"))
    assert fetch_readme_text(client, "a/awesome-x") == "# hola"
    assert route.calls[0].request.headers["accept"] == "application/vnd.github.raw+json"


@respx.mock
def test_fetch_readme_404_and_invalid(client: GitHubClient) -> None:
    respx.get(f"{BASE}/repos/a/b/readme").mock(return_value=httpx.Response(404, json={"message": "Not Found"}))
    assert fetch_readme_text(client, "a/b") is None
    assert fetch_readme_text(client, "bad name/x") is None


@respx.mock
def test_fetch_readme_truncates(client: GitHubClient) -> None:
    respx.get(f"{BASE}/repos/a/big/readme").mock(return_value=httpx.Response(200, content=b"x" * (600 * 1024)))
    text = fetch_readme_text(client, "a/big")
    assert text is not None
    assert len(text) == 512 * 1024


# ------------------------------------------------------------------ fetch_meta
@respx.mock
def test_fetch_meta_fixture(client: GitHubClient) -> None:
    d, nodes = _gql_fixture()
    calls: list[list[str]] = []
    respx.post(f"{BASE}/graphql").mock(side_effect=_gql_side_effect(nodes, calls))
    out = fetch_meta(client, d["names"])
    assert list(out) == d["names"]
    assert len(calls) == 1
    assert out["nonexistent-xyz-123/nope"] is None
    deep = out["confident-ai/deepeval"]
    assert deep is not None
    assert deep.license_spdx == "Apache-2.0"
    assert deep.language == "Python"
    assert deep.last_commit is not None
    assert "python" in deep.topics
    renamed = out["explodinggradients/ragas"]
    assert renamed is not None
    assert renamed.key == "vibrantlabsai/ragas"
    assert all(m is None or len(m.description) <= 200 for m in out.values())


@respx.mock
def test_fetch_meta_batches_of_50_and_invalid(client: GitHubClient) -> None:
    calls: list[list[str]] = []
    respx.post(f"{BASE}/graphql").mock(side_effect=_gql_side_effect({}, calls))
    names = [f"o/r{i}" for i in range(120)] + ['o/"; drop', "bad"]
    out = fetch_meta(client, names)
    assert [len(c) for c in calls] == [50, 50, 20]
    assert out['o/"; drop'] is None
    assert out["bad"] is None
    assert len(out) == 122


@respx.mock
def test_fetch_meta_license_and_truncation(client: GitHubClient) -> None:
    _, nodes = _gql_fixture()
    base = dict(nodes["confident-ai/deepeval"])
    n1 = {**base, "nameWithOwner": "a/one", "licenseInfo": {"spdxId": None}, "description": "d" * 500, "primaryLanguage": None}
    n2 = {**base, "nameWithOwner": "a/two", "licenseInfo": None, "defaultBranchRef": None, "description": None}
    respx.post(f"{BASE}/graphql").mock(side_effect=_gql_side_effect({"a/one": n1, "a/two": n2}))
    out = fetch_meta(client, ["a/one", "a/two"])
    one, two = out["a/one"], out["a/two"]
    assert one is not None
    assert two is not None
    assert one.license_spdx == "NOASSERTION"
    assert len(one.description) == 200
    assert one.language is None
    assert two.license_spdx is None
    assert two.last_commit is None
    assert two.description == ""


@respx.mock
def test_fetch_meta_splits_failed_batch(client: GitHubClient) -> None:
    _, nodes = _gql_fixture()
    ok = _gql_side_effect(nodes)

    def handler(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if '"poison"' in query:
            return httpx.Response(200, json={"data": None, "errors": [{"message": "boom"}]})
        return ok(request)

    respx.post(f"{BASE}/graphql").mock(side_effect=handler)
    names = ["confident-ai/deepeval", "modelscope/evalscope", "poison/bad", "strands-agents/evals"]
    out = fetch_meta(client, names)
    assert out["confident-ai/deepeval"] is not None
    assert out["modelscope/evalscope"] is not None
    assert out["poison/bad"] is None
    assert out["strands-agents/evals"] is None  # su mitad falla de nuevo


# ------------------------------------------------------------------ discover
def _repo_node(base: dict[str, Any], name: str, stars: int = 100) -> dict[str, Any]:
    return {**base, "nameWithOwner": name, "stargazerCount": stars}


@respx.mock
def test_discover_end_to_end(client: GitHubClient) -> None:
    _, nodes = _gql_fixture()
    base = nodes["confident-ai/deepeval"]
    search_a = {
        "items": [
            {"full_name": "confident-ai/deepeval", "stargazers_count": 19908, "topics": []},
            {"full_name": "acme/awesome-xyz", "stargazers_count": 900, "topics": []},
            {"full_name": "explodinggradients/ragas", "stargazers_count": 5, "topics": []},
        ]
    }
    search_b = {"items": [{"full_name": "Confident-AI/DeepEval", "stargazers_count": 19908, "topics": []}]}

    def search_handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params["q"]
        if q.startswith("bad"):
            return httpx.Response(500, json={"message": "boom"})
        return httpx.Response(200, json=search_a if q.startswith("qa") else search_b)

    respx.get(f"{BASE}/search/repositories").mock(side_effect=search_handler)
    respx.get(f"{BASE}/repos/acme/awesome-xyz/readme").mock(
        return_value=httpx.Response(
            200,
            text=(
                "https://github.com/confident-ai/deepeval https://github.com/vibrantlabsai/ragas "
                "https://github.com/acme/awesome-xyz https://github.com/nonexistent-xyz-123/nope "
                "https://github.com/topics/llm https://github.com/new/thing"
            ),
        )
    )
    gql_nodes = {
        "confident-ai/deepeval": base,
        "explodinggradients/ragas": nodes["explodinggradients/ragas"],
        "vibrantlabsai/ragas": nodes["vibrantlabsai/ragas"],
        "acme/awesome-xyz": _repo_node(base, "acme/awesome-xyz", 900),
        "new/thing": _repo_node(base, "new/thing"),
    }
    respx.post(f"{BASE}/graphql").mock(side_effect=_gql_side_effect(gql_nodes))

    res = discover(client, ["qa one", "bad query", "qb two"], Filters(), now=NOW)
    by = {c.repo.lower(): c for c in res.candidates}
    assert res.awesome_lists == ["acme/awesome-xyz"]
    assert set(by) == {"confident-ai/deepeval", "vibrantlabsai/ragas", "acme/awesome-xyz", "new/thing"}
    assert by["confident-ai/deepeval"].sources == ["search:qa one", "search:qb two", "awesome:acme/awesome-xyz"]
    assert by["vibrantlabsai/ragas"].sources == ["search:qa one", "awesome:acme/awesome-xyz"]
    assert by["acme/awesome-xyz"].sources == ["search:qa one"]
    assert by["new/thing"].sources == ["awesome:acme/awesome-xyz"]
    assert all(c.meta is not None for c in res.candidates)
    assert res.raw_counts == {"search": 3, "awesome": 4, "dedup": 4, "not_found": 1}


@respx.mock
def test_discover_max_lists_zero_and_missing_readme(client: GitHubClient) -> None:
    _, nodes = _gql_fixture()
    items = {"items": [{"full_name": "a/awesome-one", "stargazers_count": 10, "topics": ["awesome-list"]}]}
    respx.get(f"{BASE}/search/repositories").mock(return_value=httpx.Response(200, json=items))
    readme = respx.get(f"{BASE}/repos/a/awesome-one/readme").mock(return_value=httpx.Response(404, json={}))
    respx.post(f"{BASE}/graphql").mock(
        side_effect=_gql_side_effect({"a/awesome-one": _repo_node(nodes["confident-ai/deepeval"], "a/awesome-one")})
    )
    res = discover(client, ["q"], Filters(), now=NOW)
    assert res.awesome_lists == []
    assert readme.call_count == 1
    assert [c.repo for c in res.candidates] == ["a/awesome-one"]
    res0 = discover(client, ["q"], Filters(), now=NOW, max_lists=0)
    assert readme.call_count == 1
    assert res0.raw_counts["awesome"] == 0
