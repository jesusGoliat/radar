from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import respx
import yaml

from radar.agent import actions
from radar.agent.tools import PendingAction, Session
from radar.config import Settings
from radar.http import GitHubClient
from radar.models import Change, ResearchConfig
from radar.storage import Store
from tests.helpers import NOW
from tests.test_agent_tools import make_deps, make_result, many_rows

API = "https://api.github.com"


def cfg(slug: str = "mi-inv") -> ResearchConfig:
    return ResearchConfig(slug=slug, request="pedido con ñ", queries=["x"])


def session(tmp_path: Path, **kw: Any) -> Session:
    return Session(
        settings=Settings(github_token=None, data_dir=tmp_path),
        store=Store(tmp_path),
        deps_factory=lambda: make_deps(tmp_path),
        **kw,
    )


def test_execute_without_pending(tmp_path: Path) -> None:
    assert actions.execute_pending(session(tmp_path)) == "No hay ninguna acción pendiente"


def test_execute_save_local(tmp_path: Path) -> None:
    s = session(tmp_path)
    s.pending = PendingAction("save_research", "d", config=cfg())
    msg = actions.execute_pending(s)
    assert "mi-inv" in msg and s.pending is None
    saved = yaml.safe_load((tmp_path / "researches" / "mi-inv" / "config.yml").read_text(encoding="utf-8"))
    assert saved["slug"] == "mi-inv"


@respx.mock
def test_execute_save_remote(tmp_path: Path) -> None:
    s = session(tmp_path, tracking_repo="me/mi-radar", github_token="tok")
    c = cfg()
    s.pending = PendingAction("save_research", "d", config=c)
    url = f"{API}/repos/me/mi-radar/contents/researches/mi-inv/config.yml"
    respx.get(url).mock(return_value=httpx.Response(200, json={"sha": "oldsha"}))
    put = respx.put(url).mock(return_value=httpx.Response(201, json={}))
    msg = actions.execute_pending(s)
    assert put.call_count == 1
    sent = json.loads(put.calls[0].request.content)
    assert sent["branch"] == "main"
    assert sent["sha"] == "oldsha"
    assert sent["message"] == "radar: guarda la investigación mi-inv"
    assert yaml.safe_load(base64.b64decode(sent["content"]))["request"] == "pedido con ñ"
    assert put.calls[0].request.headers["authorization"] == "Bearer tok"
    assert "Subida" in msg and s.pending is None
    assert (tmp_path / "researches" / "mi-inv" / "config.yml").is_file()


@respx.mock
def test_execute_save_remote_new_file_and_error(tmp_path: Path) -> None:
    s = session(tmp_path, tracking_repo="me/mi-radar", github_token="tok")
    url = f"{API}/repos/me/mi-radar/contents/researches/mi-inv/config.yml"
    respx.get(url).mock(return_value=httpx.Response(404, json={}))
    put = respx.put(url).mock(return_value=httpx.Response(201, json={}))
    s.pending = PendingAction("save_research", "d", config=cfg())
    actions.execute_pending(s)
    assert "sha" not in json.loads(put.calls[0].request.content)
    put.mock(return_value=httpx.Response(403, json={"message": "no"}))
    s.pending = PendingAction("save_research", "d", config=cfg())
    msg = actions.execute_pending(s)
    assert "No se pudo subir" in msg and "403" in msg


@respx.mock
def test_execute_update_now_and_cancel(tmp_path: Path) -> None:
    s = session(tmp_path, tracking_repo="me/mi-radar", github_token="tok")
    route = respx.post(f"{API}/repos/me/mi-radar/actions/workflows/update.yml/dispatches").mock(return_value=httpx.Response(204))
    s.pending = PendingAction("update_now", "d")
    assert "disparado" in actions.execute_pending(s)
    assert json.loads(route.calls[0].request.content) == {"ref": "main"}
    s.pending = PendingAction("update_now", "d")
    actions.cancel_pending(s)
    assert s.pending is None and route.call_count == 1


@respx.mock
def test_dispatch_workflow() -> None:
    route = respx.post(f"{API}/repos/a/b/actions/workflows/update.yml/dispatches").mock(return_value=httpx.Response(204))
    actions.dispatch_workflow(GitHubClient("t"), "a/b", "dev")
    assert json.loads(route.calls[0].request.content) == {"ref": "dev"}


@respx.mock
def test_ensure_workflow_enabled() -> None:
    url = f"{API}/repos/a/b/actions/workflows/update.yml"
    get = respx.get(url).mock(return_value=httpx.Response(200, json={"state": "active"}))
    put = respx.put(url + "/enable").mock(return_value=httpx.Response(204))
    gh = GitHubClient("t", max_retries=0)
    assert actions.ensure_workflow_enabled(gh, "a/b") is False
    assert put.call_count == 0
    get.mock(return_value=httpx.Response(200, json={"state": "disabled_inactivity"}))
    assert actions.ensure_workflow_enabled(gh, "a/b") is True
    assert put.call_count == 1
    get.mock(return_value=httpx.Response(500, json={}))
    assert actions.ensure_workflow_enabled(gh, "a/b") is False
    get.mock(return_value=httpx.Response(200, json={"state": "disabled_manually"}))
    put.mock(return_value=httpx.Response(403, json={}))
    assert actions.ensure_workflow_enabled(gh, "a/b") is False


def _result_json(slug: str) -> str:
    r = make_result(many_rows(2))
    r.config.slug = slug
    return r.model_dump_json()


def _cfg_yaml(slug: str) -> str:
    return yaml.safe_dump(cfg(slug).model_dump(mode="json"))


def _change_line() -> str:
    return Change(research="mi-inv", week="2026-W49", kind="entrada", repo="o/r").model_dump_json() + "\n"


def mock_remote(files: dict[str, str], listings: dict[str, list[dict[str, str]]]) -> None:
    for directory, entries in listings.items():
        respx.get(f"{API}/repos/me/radar/contents/{directory}", params={"ref": "data"}).mock(
            return_value=httpx.Response(200, json=entries)
        )
    for path, body in files.items():
        respx.get(f"{API}/repos/me/radar/contents/{path}", params={"ref": "data"}).mock(return_value=httpx.Response(200, text=body))


def listings(extra_change: str | None = None) -> dict[str, list[dict[str, str]]]:
    changes = [{"name": "2026-12.jsonl", "type": "file"}]
    if extra_change:
        changes.append({"name": extra_change, "type": "file"})
    return {
        "researches": [{"name": "mi-inv", "type": "dir"}],
        "researches/mi-inv": [
            {"name": "result.json", "type": "file"},
            {"name": "config.yml", "type": "file"},
            {"name": "report.md", "type": "file"},
        ],
        "changes": changes,
    }


@respx.mock
def test_sync_data_ok(tmp_path: Path) -> None:
    files = {
        "researches/mi-inv/result.json": _result_json("mi-inv"),
        "researches/mi-inv/config.yml": _cfg_yaml("mi-inv"),
        "changes/2026-12.jsonl": _change_line(),
    }
    mock_remote(files, listings())
    dest = tmp_path / "dest"
    assert actions.sync_data(GitHubClient("t", max_retries=0), "me/radar", dest) == 3
    assert (dest / "researches" / "mi-inv" / "result.json").is_file()
    assert (dest / "changes" / "2026-12.jsonl").read_text() == _change_line()
    assert not (dest / "researches" / "mi-inv" / "report.md").exists()
    assert respx.calls[-1].request.headers["accept"] == "application/vnd.github.raw+json"


@respx.mock
def test_sync_data_disallowed_path_copies_nothing(tmp_path: Path) -> None:
    files = {
        "researches/mi-inv/result.json": _result_json("mi-inv"),
        "researches/mi-inv/config.yml": _cfg_yaml("mi-inv"),
        "changes/2026-12.jsonl": _change_line(),
        "changes/evil.jsonl": _change_line(),
    }
    mock_remote(files, listings("evil.jsonl"))
    dest = tmp_path / "dest"
    assert actions.sync_data(GitHubClient("t", max_retries=0), "me/radar", dest) == 0
    assert not dest.exists()


@respx.mock
def test_sync_data_invalid_json_copies_nothing(tmp_path: Path) -> None:
    files = {
        "researches/mi-inv/result.json": "{no es json",
        "researches/mi-inv/config.yml": _cfg_yaml("mi-inv"),
        "changes/2026-12.jsonl": _change_line(),
    }
    mock_remote(files, listings())
    dest = tmp_path / "dest"
    assert actions.sync_data(GitHubClient("t", max_retries=0), "me/radar", dest) == 0
    assert not dest.exists()


@respx.mock
def test_sync_data_404(tmp_path: Path) -> None:
    respx.get(url__startswith=f"{API}/repos/me/radar/contents").mock(return_value=httpx.Response(404, json={}))
    assert actions.sync_data(GitHubClient("t", max_retries=0), "me/radar", tmp_path / "d") == 0


@respx.mock
def test_sync_data_http_error(tmp_path: Path) -> None:
    respx.get(url__startswith=f"{API}/repos/me/radar/contents").mock(return_value=httpx.Response(500, json={}))
    assert actions.sync_data(GitHubClient("t", max_retries=0), "me/radar", tmp_path / "d") == 0


def ch(week: str, repo: str) -> Change:
    return Change(research="r", week=week, kind="entrada", repo=repo)


def test_changes_since() -> None:
    changes = [ch("2026-W47", "a/a"), ch("2026-W48", "b/b"), ch("2026-W49", "c/c")]
    got = actions.changes_since(changes, datetime(2026, 11, 25, tzinfo=UTC))  # W48
    assert [c.repo for c in got] == ["b/b", "c/c"]
    assert [c.repo for c in actions.changes_since(changes, None)] == ["c/c"]
    assert actions.changes_since([], None) == []
    assert actions.changes_since(changes, NOW.replace(year=2027)) == []


def test_last_visit_roundtrip(tmp_path: Path) -> None:
    p = tmp_path / "sub" / "last.txt"
    assert actions.load_last_visit(p) is None
    actions.save_last_visit(p, NOW)
    assert actions.load_last_visit(p) == NOW
    p.write_text("basura")
    assert actions.load_last_visit(p) is None
