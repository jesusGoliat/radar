from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from radar import pipeline
from radar.agent import loop
from radar.agent.loop import MAX_STEPS, Agent
from radar.agent.tools import TOOLS, Session
from tests.test_agent_tools import make_result, make_session, many_rows

TOKEN = "ghp_SECRET_TOKEN_123"


def call(name: str, args: dict[str, Any] | str, cid: str = "c1") -> Any:
    raw = args if isinstance(args, str) else json.dumps(args)
    return SimpleNamespace(id=cid, function=SimpleNamespace(name=name, arguments=raw))


def msg(content: str | None = None, calls: list[Any] | None = None) -> Any:
    return SimpleNamespace(content=content, tool_calls=calls)


class FakeLLM:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.seen: list[list[dict[str, Any]]] = []
        self.tools_seen: list[Any] = []

    def chat(self, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None, **kw: Any) -> Any:
        self.seen.append([dict(m) for m in messages])
        self.tools_seen.append(tools)
        return self.replies.pop(0) if self.replies else msg("fin")


def agent(tmp_path: Path, llm: FakeLLM, log: bool = False) -> Agent:
    s: Session = make_session(tmp_path)
    s.github_token = TOKEN
    return Agent(llm=llm, session=s, log_dir=(tmp_path / "logs") if log else None)  # type: ignore[arg-type]


def tool_messages(a: Agent) -> list[dict[str, Any]]:
    return [m for m in a.messages if m["role"] == "tool"]


def test_invalid_args_then_valid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "run_research", lambda cfg, deps, **kw: make_result(many_rows(3)))
    bad = {"request": "x", "queries": ["a"], "sort": "mejor"}
    good = {"request": "x", "queries": ["a"], "sort": "accel_rel"}
    llm = FakeLLM([msg(calls=[call("search_repos", bad)]), msg(calls=[call("search_repos", good, "c2")]), msg("listo")])
    a = agent(tmp_path, llm)
    events = a.turn("busca")
    tm = tool_messages(a)
    first = json.loads(tm[0]["content"])
    assert first["ok"] is False and "Argumentos inválidos" in first["summary"] and "sort" in first["summary"]
    assert json.loads(tm[1]["content"])["ok"] is True
    assert a.session.result is not None
    assert events[-1].text == "listo"
    assert sum(e.kind == "tool_call" for e in events) == 1  # el inválido no llega a ejecutarse


def test_unknown_tool(tmp_path: Path) -> None:
    a = agent(tmp_path, FakeLLM([msg(calls=[call("rm_rf", {})]), msg("ok")]))
    a.turn("hola")
    res = json.loads(tool_messages(a)[0]["content"])
    assert res["ok"] is False and "desconocida" in res["summary"]


def test_deep_dive_hidden_when_disabled(tmp_path: Path) -> None:
    llm = FakeLLM([msg("hola")])
    a = agent(tmp_path, llm)
    a.turn("hola")
    names = [t["function"]["name"] for t in llm.tools_seen[0]]
    assert "deep_dive" not in names and "search_repos" in names
    a2 = agent(tmp_path, FakeLLM([msg(calls=[call("deep_dive", {"repo": "o/r", "question": "qué hace"})]), msg("x")]))
    a2.turn("hola")
    assert "desconocida" in json.loads(tool_messages(a2)[0]["content"])["summary"]


def test_final_answer_without_tools(tmp_path: Path) -> None:
    llm = FakeLLM([msg("Hola, ¿qué buscas?")])
    a = agent(tmp_path, llm)
    events = a.turn("hola")
    assert [e.kind for e in events] == ["assistant"]
    assert events[0].text == "Hola, ¿qué buscas?"
    assert a.messages[-1]["role"] == "assistant"
    assert a.messages[0]["role"] == "system"


def test_tool_exception_is_generic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(session: Session, args: Any) -> Any:
        raise RuntimeError("detalle-privado-SECRETO")

    monkeypatch.setattr(TOOLS["update_now"], "run", boom)
    a = agent(tmp_path, FakeLLM([msg(calls=[call("update_now", {})]), msg("fin")]))
    events = a.turn("actualiza")
    content = tool_messages(a)[0]["content"]
    assert "SECRETO" not in content and "RuntimeError" in content
    assert json.loads(content)["ok"] is False
    assert all("SECRETO" not in e.text for e in events)


def test_max_steps(tmp_path: Path) -> None:
    llm = FakeLLM([msg(calls=[call("update_now", {}, f"c{i}")]) for i in range(MAX_STEPS + 5)])
    a = agent(tmp_path, llm)
    events = a.turn("bucle")
    assert len(llm.seen) == MAX_STEPS + 1
    assert len(tool_messages(a)) == MAX_STEPS + 1  # la última llamada recibe "límite de herramientas"
    assert events[-1].kind == "error" and "límite" in events[-1].text


def test_llm_failure(tmp_path: Path) -> None:
    class Broken:
        def chat(self, messages: list[dict[str, Any]], *, tools: Any = None) -> Any:
            raise ConnectionError("token=" + TOKEN)

    a = Agent(llm=Broken(), session=make_session(tmp_path))  # type: ignore[arg-type]
    events = a.turn("hola")
    assert events[-1].kind == "error" and TOKEN not in events[-1].text


def test_log_written_without_token(tmp_path: Path) -> None:
    llm = FakeLLM([msg(calls=[call("update_now", {})]), msg("hecho")])
    a = agent(tmp_path, llm, log=True)
    a.turn("actualiza ya")
    files = list((tmp_path / "logs").glob("agent-*.jsonl"))
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert TOKEN not in text
    entry = json.loads(text.splitlines()[0])
    assert entry["user"] == "actualiza ya"
    assert entry["tools"] == [{"tool": "update_now", "args": {}, "ok": False}]
    assert entry["reply"] == "hecho"
    assert loop.MAX_STEPS == MAX_STEPS
