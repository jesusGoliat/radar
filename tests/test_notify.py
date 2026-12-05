from __future__ import annotations

import json

import httpx
import pytest
import respx

from radar.http import GitHubClient, RadarHTTPError
from radar.models import Change, ResearchConfig, ResearchResult
from radar.notify import LABEL, code, publish, render_issue, sanitize
from tests.helpers import NOW, row

ZW = "​"
GH = "https://api.github.com"


def test_sanitize_mentions_and_refs() -> None:
    out = sanitize("hi @user see #123 and GH-5")
    assert out == f"hi @{ZW}user see #{ZW}123 and GH{ZW}-5"


def test_sanitize_html_and_markdown() -> None:
    assert sanitize("a <img src=x> b") == "a b"
    assert "<" not in sanitize("x <script>alert(1)</script> y")
    out = sanitize("![x](http://e.com/a.png)")
    assert "![" not in out and "http" not in out and "e.com" in out
    out = sanitize("[link](https://evil.com/path?q=1)")
    assert "[" not in out and "](" not in out and "https" not in out and "evil.com" in out
    assert "http" not in sanitize("https://a.io/x y")


def test_sanitize_whitespace_and_chars() -> None:
    assert sanitize("a\nb\r\nc\x00d\t`e` | f") == "a b c d e f"
    assert sanitize("a#b") == "a#b"


def test_sanitize_truncates() -> None:
    out = sanitize("x" * 500)
    assert len(out) == 120 and out.endswith("…")
    assert sanitize("short") == "short"
    assert len(sanitize("y" * 50, 10)) == 10


def test_code() -> None:
    assert code("foo/bar") == "`foo/bar`"
    assert code("foo/`bar`") == "`(nombre inválido)`"
    assert code("nope") == "`(nombre inválido)`"


def make_result() -> ResearchResult:
    return ResearchResult(
        config=ResearchConfig(slug="llm-eval", request="x", queries=["q"]),
        week="2026-W50",
        generated_at=NOW,
        funnel={},
        dropped={},
        rows=[row("foo/evalkit", s30=540, deps=None), row("bar/judge", s30=95, deps=12)],
        sort="stars_30d",
    )


def ch(
    kind: str, repo: str, before: float | None, after: float | None, rel: float | None = None, reason: str | None = None
) -> Change:
    return Change.model_validate(
        dict(research="llm-eval", week="2026-W50", kind=kind, repo=repo, before=before, after=after, rel=rel, reason=reason)
    )


def test_render_issue_matches_example() -> None:
    result = ResearchResult(
        config=ResearchConfig(slug="llm-eval", request="x", queries=["q"]),
        week="2026-W50",
        generated_at=NOW,
        funnel={},
        dropped={},
        rows=[row("foo/evalkit", s30=310, deps=None), row("bar/judge", s30=95, deps=12)],
        sort="stars_30d",
    )
    changes = [
        ch("entrada", "foo/evalkit", None, 310),
        ch("entrada", "bar/judge", None, 95),
        ch("salida", "baz/old-eval", None, None, reason="archivado"),
        ch("stars_30d", "foo/evalkit", 210, 540, 330 / 210),
        ch("stars_30d", "x/y", 12, 41, 29 / 12),
        ch("dependents", "bar/judge", 4, 12, 0.8),
        ch("caf", "qux/tool", 3, 1),
    ]
    out = render_issue(result, changes, dashboard_url="https://u.github.io/mi-radar/llm-eval/")
    assert out is not None
    title, body = out
    assert title == "Radar · semana 2026-W50 · llm-eval"
    assert body == (
        "## Entradas (2)\n"
        "- `foo/evalkit` — estrellas 30 d: 310 · dependientes: sin paquete\n"
        "- `bar/judge` — estrellas 30 d: 95 · dependientes: 12\n"
        "\n"
        "## Salidas (1)\n"
        "- `baz/old-eval` — archivado\n"
        "\n"
        "## Mayores cambios\n"
        "**Estrellas ganadas (30 d):** `foo/evalkit` 210 → 540 (+157 %) · `x/y` 12 → 41 (+242 %)\n"
        "**Dependientes:** `bar/judge` 4 → 12 (+80 %, piso 10)\n"
        "**CAF:** `qux/tool` 3 → 1\n"
        "\n"
        "Dashboard: https://u.github.io/mi-radar/llm-eval/"
    )


def test_render_issue_none_without_changes() -> None:
    assert render_issue(make_result(), [], dashboard_url="https://x/") is None


def test_render_issue_omits_empty_sections_and_sanitizes() -> None:
    out = render_issue(
        make_result(),
        [ch("salida", "baz/old", None, None, reason="<b>@bob</b> #12"), ch("caf", "bad name", 2, 1)],
        dashboard_url="https://x/",
    )
    assert out is not None
    body = out[1]
    assert "## Entradas" not in body and "Estrellas" not in body
    assert "<b>" not in body and "@bob" not in body and "#12" not in body
    assert "`(nombre inválido)` 2 → 1" in body


def _client() -> GitHubClient:
    return GitHubClient(token="t", max_retries=0)


def test_publish_creates_label_and_closes_same_slug_only() -> None:
    with respx.mock(assert_all_called=False) as router:
        label = router.post(f"{GH}/repos/o/radar/labels").mock(return_value=httpx.Response(201, json={}))
        lst = router.get(f"{GH}/repos/o/radar/issues").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {"number": 3, "title": "Radar · semana 2026-W49 · llm-eval"},
                    {"number": 4, "title": "Radar · semana 2026-W49 · other"},
                    {"number": 5, "title": "Radar · semana 2026-W49 · llm-eval", "pull_request": {}},
                ],
            )
        )
        new = router.post(f"{GH}/repos/o/radar/issues").mock(return_value=httpx.Response(201, json={"number": 9}))
        p3 = router.patch(f"{GH}/repos/o/radar/issues/3").mock(return_value=httpx.Response(200, json={}))
        p4 = router.patch(f"{GH}/repos/o/radar/issues/4").mock(return_value=httpx.Response(200, json={}))
        with _client() as c:
            n = publish(c, "o/radar", "Radar · semana 2026-W50 · llm-eval", "body", slug="llm-eval")
    assert n == 9
    assert json.loads(label.calls[0].request.content)["name"] == LABEL
    assert lst.calls[0].request.url.params["labels"] == LABEL
    assert lst.calls[0].request.url.params["state"] == "open"
    assert json.loads(new.calls[0].request.content)["labels"] == [LABEL]
    assert json.loads(p3.calls[0].request.content)["state"] == "closed"
    assert not p4.called


def test_publish_label_exists_422() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.post(f"{GH}/repos/o/radar/labels").mock(return_value=httpx.Response(422, json={"message": "already_exists"}))
        router.get(f"{GH}/repos/o/radar/issues").mock(return_value=httpx.Response(200, json=[]))
        router.post(f"{GH}/repos/o/radar/issues").mock(return_value=httpx.Response(201, json={"number": 1}))
        with _client() as c:
            assert publish(c, "o/radar", "t", "b", slug="s") == 1


def test_publish_other_label_error_raises() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.post(f"{GH}/repos/o/radar/labels").mock(return_value=httpx.Response(403, json={"message": "no"}))
        with _client() as c, pytest.raises(RadarHTTPError):
            publish(c, "o/radar", "t", "b", slug="s")
