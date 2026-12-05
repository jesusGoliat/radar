"""Evaluación del agente (sección 14.3/14.4): ¿primera herramienta y argumentos correctos?

Modo live: una llamada al LLM por caso (sin ejecutar herramientas) y se graban las respuestas.
Modo offline: se re-evalúa `check` sobre lo grabado, sin LLM (detecta regresiones del verificador y del esquema).
"""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from typing import Any, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from radar.agent.loop import SYSTEM_PROMPT
from radar.agent.tools import TOOLS


class ChatLLM(Protocol):
    def chat(self, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None, **kw: Any) -> Any: ...


class ArgChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sort: str | None = None
    requirements_include: list[str] = Field(default_factory=list)
    min_stars: int | None = None
    min_stars_absent: bool = False
    queries_any_contains: list[str] = Field(default_factory=list)
    queries_none_contains: list[str] = Field(default_factory=list)
    queries_count_between: tuple[int, int] | None = None
    repo: str | None = None
    repos_include: list[str] = Field(default_factory=list)


class Expect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    none_or: list[str] = Field(default_factory=list)
    args: ArgChecks = Field(default_factory=ArgChecks)


class AgentCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    messages: list[str] = Field(min_length=1)
    expect: Expect


class AgentScore(BaseModel):
    id: str
    run: int
    tool_ok: bool
    args_ok: bool
    got_tool: str | None
    args: dict[str, Any] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list)
    seconds: float = 0.0


def load_cases(path: Path) -> list[AgentCase]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("el archivo de casos debe ser una lista")
    cases = [AgentCase.model_validate(x) for x in raw]
    ids = [c.id for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError("ids de caso duplicados")
    for c in cases:
        for name in [c.expect.tool, *c.expect.none_or]:
            if name != "none" and name not in TOOLS:
                raise ValueError(f"{c.id}: herramienta desconocida {name!r}")
    return cases


def first_tool_call(llm: ChatLLM, messages_user: list[str]) -> tuple[str | None, dict[str, Any]]:
    """Una sola llamada al modelo; devuelve la primera herramienta pedida y sus argumentos. No ejecuta nada."""
    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += [{"role": "user", "content": m} for m in messages_user]
    specs = [t.spec() for name, t in TOOLS.items() if name != "deep_dive"]
    msg = llm.chat(messages, tools=specs)
    calls = list(getattr(msg, "tool_calls", None) or [])
    if not calls:
        return None, {}
    fn = calls[0].function
    try:
        args = json.loads(fn.arguments or "{}")
    except json.JSONDecodeError:
        return str(fn.name), {"__invalid_json__": str(fn.arguments)[:200]}
    return str(fn.name), args if isinstance(args, dict) else {"__invalid_json__": "no es un objeto"}


def check(case: AgentCase, name: str | None, args: dict[str, Any]) -> tuple[bool, bool, list[str]]:
    """(herramienta correcta, argumentos correctos, motivos de fallo)."""
    exp = case.expect
    got = name or "none"
    accepted = ["none", *exp.none_or] if exp.tool == "none" else [exp.tool]
    tool_ok = got in accepted
    reasons: list[str] = []
    if not tool_ok:
        reasons.append(f"herramienta: esperada {exp.tool}, obtenida {got}")
        return False, False, reasons
    if name is None:
        return True, True, reasons  # sin herramienta: no hay argumentos que comprobar
    tool = TOOLS.get(name)
    if tool is None:
        return True, False, [f"herramienta inexistente {name}"]
    try:
        tool.args_model.model_validate(args)
    except ValidationError as e:
        errs = "; ".join(f"{'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors()[:3])
        reasons.append(f"argumentos no validan: {errs}")
    if name == exp.tool:
        reasons += _check_args(exp.args, args)
    return True, not reasons, reasons


def _check_args(c: ArgChecks, args: dict[str, Any]) -> list[str]:
    out: list[str] = []
    queries = [str(q).lower() for q in args.get("queries") or []]
    if c.sort is not None and args.get("sort", "stars_30d") != c.sort:
        out.append(f"sort: esperado {c.sort}, obtenido {args.get('sort', 'stars_30d')}")
    missing = [r for r in c.requirements_include if r not in (args.get("requirements") or [])]
    if missing:
        out.append("faltan requisitos: " + ", ".join(missing))
    if c.min_stars is not None and args.get("min_stars") != c.min_stars:
        out.append(f"min_stars: esperado {c.min_stars}, obtenido {args.get('min_stars')}")
    if c.min_stars_absent and args.get("min_stars") is not None:
        out.append(f"min_stars no debía darse (obtenido {args.get('min_stars')})")
    for s in c.queries_any_contains:
        if not any(s.lower() in q for q in queries):
            out.append(f"ninguna consulta contiene {s!r}")
    for s in c.queries_none_contains:
        bad = [q for q in queries if s.lower() in q]
        if bad:
            out.append(f"consultas no debían contener {s!r}: {bad[0]}")
    if c.queries_count_between is not None:
        lo, hi = c.queries_count_between
        if not lo <= len(queries) <= hi:
            out.append(f"nº de consultas {len(queries)} fuera de [{lo}, {hi}]")
    if c.repo is not None and args.get("repo") != c.repo:
        out.append(f"repo: esperado {c.repo}, obtenido {args.get('repo')}")
    absent = [r for r in c.repos_include if r not in (args.get("repos") or [])]
    if absent:
        out.append("faltan repos: " + ", ".join(absent))
    return out


def _score(case: AgentCase, run_idx: int, name: str | None, args: dict[str, Any], seconds: float) -> AgentScore:
    tool_ok, args_ok, reasons = check(case, name, args)
    return AgentScore(
        id=case.id, run=run_idx, tool_ok=tool_ok, args_ok=args_ok, got_tool=name, args=args, reasons=reasons, seconds=seconds
    )


def run(cases: list[AgentCase], llm: ChatLLM, repetitions: int = 1) -> list[AgentScore]:
    """Evalúa cada caso `repetitions` veces con una llamada al modelo por ejecución."""
    scores: list[AgentScore] = []
    for case in cases:
        for i in range(repetitions):
            t0 = time.monotonic()
            try:
                name, args = first_tool_call(llm, case.messages)
            except Exception as e:  # error del proveedor: cuenta como fallo, no rompe la evaluación
                scores.append(
                    AgentScore(
                        id=case.id,
                        run=i,
                        tool_ok=False,
                        args_ok=False,
                        got_tool=None,
                        reasons=[f"error del modelo ({type(e).__name__})"],
                        seconds=time.monotonic() - t0,
                    )
                )
                continue
            scores.append(_score(case, i, name, args, time.monotonic() - t0))
    return scores


def record(scores: list[AgentScore], path: Path) -> None:
    """Guarda las respuestas observadas (caso, run, herramienta, argumentos); omite las ejecuciones con error."""
    rows = [
        {"case": s.id, "run": s.run, "got_tool": s.got_tool, "args": s.args, "seconds": round(s.seconds, 3)}
        for s in scores
        if not any(r.startswith("error del modelo") for r in s.reasons)
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def replay(cases: list[AgentCase], path: Path) -> list[AgentScore]:
    """Re-evalúa `check` sobre lo grabado, sin LLM. Los casos sin grabación se omiten."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    by_id = {c.id: c for c in cases}
    scores: list[AgentScore] = []
    for r in rows:
        case = by_id.get(r["case"])
        if case is None:
            continue
        scores.append(_score(case, int(r["run"]), r["got_tool"], r.get("args") or {}, float(r.get("seconds", 0.0))))
    return scores


def summary(scores: list[AgentScore]) -> str:
    n = len(scores)
    if n == 0:
        return "Sin resultados."
    tool = sum(s.tool_ok for s in scores)
    both = sum(s.tool_ok and s.args_ok for s in scores)
    lat = statistics.fmean(s.seconds for s in scores)
    lines = [
        "| Métrica | Valor |",
        "|---|---|",
        f"| Ejecuciones | {n} |",
        f"| Herramienta correcta | {tool / n:.0%} ({tool}/{n}) |",
        f"| Herramienta y argumentos correctos | {both / n:.0%} ({both}/{n}) |",
        f"| Latencia media | {lat:.2f} s |",
    ]
    fails = [s for s in scores if not (s.tool_ok and s.args_ok)]
    if fails:
        lines += ["", "| Caso | Run | Herramienta | Motivos |", "|---|---|---|---|"]
        for s in fails:
            reason = "; ".join(s.reasons).replace("|", "/")
            lines.append(f"| {s.id} | {s.run} | {s.got_tool or 'none'} | {reason} |")
    return "\n".join(lines)
