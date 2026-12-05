from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from radar import evals_agent
from radar.agent.loop import SYSTEM_PROMPT
from radar.agent.tools import TOOLS
from radar.evals_agent import AgentCase, AgentScore

ROOT = Path(__file__).parent.parent


def case(tool: str = "search_repos", args: dict[str, Any] | None = None, none_or: list[str] | None = None) -> AgentCase:
    return AgentCase.model_validate(
        {"id": "c", "messages": ["hola"], "expect": {"tool": tool, "none_or": none_or or [], "args": args or {}}}
    )


def search_args(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"request": "x", "queries": ["a b", "a c", "a d"]}
    base.update(kw)
    return base


def fake_msg(name: str | None, args: dict[str, Any] | str | None = None) -> Any:
    if name is None:
        return SimpleNamespace(content="hola", tool_calls=None)
    raw = args if isinstance(args, str) else json.dumps(args or {})
    call = SimpleNamespace(id="1", function=SimpleNamespace(name=name, arguments=raw))
    return SimpleNamespace(content="", tool_calls=[call])


class FakeLLM:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = replies
        self.calls: list[dict[str, Any]] = []

    def chat(self, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None, **kw: Any) -> Any:
        self.calls.append({"messages": messages, "tools": tools})
        return self.replies[(len(self.calls) - 1) % len(self.replies)]


def test_load_real_cases() -> None:
    cases = evals_agent.load_cases(ROOT / "evals" / "agent_cases.yml")
    assert len(cases) >= 20
    for c in cases:
        assert c.expect.tool == "none" or c.expect.tool in TOOLS
        assert all(t in TOOLS for t in c.expect.none_or)
    sorts = {c.expect.args.sort for c in cases}
    assert {"stars_30d", "accel_rel", "dependents"} <= sorts


def test_load_cases_rejects_unknown_tool(tmp_path: Path) -> None:
    p = tmp_path / "c.yml"
    p.write_text("- id: a\n  messages: [x]\n  expect: {tool: nope}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        evals_agent.load_cases(p)


def test_check_sort_and_tool() -> None:
    c = case(args={"sort": "dependents"})
    assert evals_agent.check(c, "search_repos", search_args(sort="dependents")) == (True, True, [])
    t, a, r = evals_agent.check(c, "search_repos", search_args(sort="accel_rel"))
    assert (t, a) == (True, False) and "sort" in r[0]
    # sort omitido equivale al valor por defecto
    assert evals_agent.check(case(args={"sort": "stars_30d"}), "search_repos", search_args())[1]
    t, a, _ = evals_agent.check(c, "compare", {})
    assert (t, a) == (False, False)


def test_check_requirements_and_min_stars() -> None:
    c = case(args={"requirements_include": ["no_gpu"], "min_stars": 500})
    assert evals_agent.check(c, "search_repos", search_args(requirements=["no_gpu", "no_openai"], min_stars=500))[1]
    assert not evals_agent.check(c, "search_repos", search_args(min_stars=500))[1]
    assert not evals_agent.check(c, "search_repos", search_args(requirements=["no_gpu"], min_stars=100))[1]
    absent = case(args={"min_stars_absent": True})
    assert evals_agent.check(absent, "search_repos", search_args())[1]
    assert not evals_agent.check(absent, "search_repos", search_args(min_stars=10))[1]


def test_check_queries() -> None:
    c = case(args={"queries_any_contains": ["language:python"], "queries_none_contains": ["stars:"]})
    assert evals_agent.check(c, "search_repos", search_args(queries=["x language:Python", "y", "z"]))[1]
    assert not evals_agent.check(c, "search_repos", search_args(queries=["x", "y", "z"]))[1]
    assert not evals_agent.check(c, "search_repos", search_args(queries=["x language:python", "stars:>5", "z"]))[1]
    n = case(args={"queries_count_between": [3, 4]})
    assert evals_agent.check(n, "search_repos", search_args())[1]
    assert not evals_agent.check(n, "search_repos", search_args(queries=["a", "b"]))[1]
    assert not evals_agent.check(n, "search_repos", search_args(queries=["a", "b", "c", "d", "e"]))[1]


def test_check_repo_and_repos() -> None:
    c = case("repo_details", {"repo": "a/b"})
    assert evals_agent.check(c, "repo_details", {"repo": "a/b"}) == (True, True, [])
    assert not evals_agent.check(c, "repo_details", {"repo": "a/c"})[1]
    m = case("compare", {"repos_include": ["a/b", "c/d"]})
    assert evals_agent.check(m, "compare", {"repos": ["c/d", "a/b", "e/f"]})[1]
    assert not evals_agent.check(m, "compare", {"repos": ["a/b", "e/f"]})[1]


def test_check_none_and_none_or() -> None:
    c = case("none", none_or=["repo_details"])
    assert evals_agent.check(c, None, {}) == (True, True, [])
    assert evals_agent.check(c, "repo_details", {"repo": "a/b"})[:2] == (True, True)
    assert evals_agent.check(c, "search_repos", search_args())[:2] == (False, False)
    assert evals_agent.check(case("none"), "repo_details", {"repo": "a/b"})[0] is False
    assert evals_agent.check(case("compare"), None, {})[0] is False


def test_check_pydantic_validation() -> None:
    c = case()
    t, a, r = evals_agent.check(c, "search_repos", {"request": "x", "queries": ["a"], "requirements": ["no_wifi"]})
    assert (t, a) == (True, False) and "no validan" in r[0]
    assert not evals_agent.check(c, "search_repos", search_args(extra_field=1))[1]


def test_first_tool_call_no_execution() -> None:
    llm = FakeLLM([fake_msg("search_repos", search_args(sort="accel_rel"))])
    name, args = evals_agent.first_tool_call(llm, ["¿qué acelera?"])
    assert name == "search_repos" and args["sort"] == "accel_rel"
    assert len(llm.calls) == 1
    sent = llm.calls[0]
    assert sent["messages"][0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert sent["messages"][1] == {"role": "user", "content": "¿qué acelera?"}
    names = [t["function"]["name"] for t in sent["tools"]]
    assert "deep_dive" not in names and set(names) == set(TOOLS) - {"deep_dive"}


def test_first_tool_call_no_tool_and_bad_json() -> None:
    assert evals_agent.first_tool_call(FakeLLM([fake_msg(None)]), ["hola"]) == (None, {})
    name, args = evals_agent.first_tool_call(FakeLLM([fake_msg("compare", "{no json")]), ["x"])
    assert name == "compare" and "__invalid_json__" in args
    assert not evals_agent.check(case("compare"), name, args)[1]


def test_run_record_replay_roundtrip(tmp_path: Path) -> None:
    cases = [
        AgentCase.model_validate(
            {"id": "a", "messages": ["x"], "expect": {"tool": "search_repos", "args": {"sort": "dependents"}}}
        ),
        AgentCase.model_validate({"id": "b", "messages": ["hola"], "expect": {"tool": "none"}}),
    ]
    llm = FakeLLM([fake_msg("search_repos", search_args(sort="dependents")), fake_msg("compare", {"repos": ["a/b", "c/d"]})])
    scores = evals_agent.run(cases, llm, repetitions=2)
    assert len(scores) == 4 and len(llm.calls) == 4
    assert [(s.id, s.run) for s in scores][:2] == [("a", 0), ("a", 1)]
    path = tmp_path / "sub" / "rec.json"
    evals_agent.record(scores, path)
    replayed = evals_agent.replay(cases, path)
    key = [(s.id, s.run, s.tool_ok, s.args_ok, s.got_tool) for s in scores]
    assert [(s.id, s.run, s.tool_ok, s.args_ok, s.got_tool) for s in replayed] == key
    # un verificador más estricto detecta la regresión al re-evaluar lo grabado
    strict = [cases[0].model_copy(update={"expect": cases[0].expect.model_copy(update={"tool": "compare"})}), cases[1]]
    assert not evals_agent.replay(strict, path)[0].tool_ok


def test_run_counts_model_errors(tmp_path: Path) -> None:
    class Boom:
        def chat(self, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None, **kw: Any) -> Any:
            raise RuntimeError("secreto")

    scores = evals_agent.run([case()], Boom())
    assert not scores[0].tool_ok and "secreto" not in scores[0].reasons[0]
    evals_agent.record(scores, tmp_path / "r.json")
    assert json.loads((tmp_path / "r.json").read_text()) == []


def test_summary() -> None:
    scores = [
        AgentScore(id="a", run=0, tool_ok=True, args_ok=True, got_tool="search_repos", seconds=1.0),
        AgentScore(id="b", run=0, tool_ok=True, args_ok=False, got_tool="search_repos", reasons=["sort: x | y"], seconds=3.0),
        AgentScore(id="c", run=0, tool_ok=False, args_ok=False, got_tool=None, reasons=["herramienta"], seconds=2.0),
    ]
    text = evals_agent.summary(scores)
    assert "67% (2/3)" in text and "33% (1/3)" in text and "2.00 s" in text
    assert "| b | 0 | search_repos |" in text and "| c | 0 | none |" in text
    assert "| a |" not in text
    assert evals_agent.summary([]) == "Sin resultados."
