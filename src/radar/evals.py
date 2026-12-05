"""Evaluación del descubrimiento (sección 14.1, 14.4).

Dos medidas por tema:
- recall_desc = |esperados ∩ candidatos filtrados| / |esperados|  (evalúa la búsqueda)
- recall@30_O = |esperados ∩ primeros 30 según O| / |esperados|, O ∈ {stars_30d, dependents}  (evalúa cada orden)

Modo offline: recalcula desde instantáneas (`evals/snapshots/<id>.json`, un ResearchResult sin series diarias).
Modo live: ejecuta el pipeline real y guarda la instantánea.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Callable
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from radar.models import RepoRow, ResearchConfig, ResearchResult, SortKey, validate_repo_name
from radar.pipeline import Deps, run_research
from radar.sorting import sort_rows

_ID_RE = re.compile(r"^[a-z0-9-]{1,50}$")


class EvalTopic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    request: str = Field(min_length=1, max_length=500)
    expected: list[str] = Field(min_length=5, max_length=8)
    queries: list[str] | None = None  # si se dan, no se usa el LLM para expandir

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _ID_RE.match(v):
            raise ValueError("id debe cumplir ^[a-z0-9-]{1,50}$")
        return v

    @field_validator("expected")
    @classmethod
    def _expected(cls, v: list[str]) -> list[str]:
        return [validate_repo_name(x) for x in v]


class TopicScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    n_candidates: int
    recall_desc: float = Field(ge=0, le=1)
    recall30_stars: float = Field(ge=0, le=1)
    recall30_dependents: float = Field(ge=0, le=1)
    missing_desc: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    run: int = 0


def load_topics(path: Path) -> list[EvalTopic]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path}: se esperaba una lista de temas")
    return [EvalTopic.model_validate(t) for t in data]


def _found(expected: list[str], names: list[str]) -> set[str]:
    have = {n.lower() for n in names}
    return {e.lower() for e in expected} & have


def recall_desc(expected: list[str], repos: list[str]) -> float:
    """Fracción de esperados presentes entre los candidatos (sin distinguir mayúsculas)."""
    if not expected:
        return 0.0
    return len(_found(expected, repos)) / len({e.lower() for e in expected})


def recall_at(expected: list[str], rows: list[RepoRow], sort: SortKey, k: int = 30) -> float:
    """Fracción de esperados entre las primeras `k` filas según `sort`."""
    if not expected:
        return 0.0
    top = sort_rows(rows, sort)[:k]
    return len(_found(expected, [r.repo for r in top])) / len({e.lower() for e in expected})


def score(topic: EvalTopic, result: ResearchResult, run: int = 0) -> TopicScore:
    names = [r.repo for r in result.rows]
    found = _found(topic.expected, names)
    return TopicScore(
        id=topic.id,
        n_candidates=len(result.rows),
        recall_desc=round(recall_desc(topic.expected, names), 3),
        recall30_stars=round(recall_at(topic.expected, result.rows, "stars_30d"), 3),
        recall30_dependents=round(recall_at(topic.expected, result.rows, "dependents"), 3),
        missing_desc=[e for e in topic.expected if e.lower() not in found],
        queries=list(result.config.queries),
        run=run,
    )


def _snap_path(snap_dir: Path, topic_id: str) -> Path:
    if not _ID_RE.match(topic_id):
        raise ValueError("id de tema inválido")
    return snap_dir / f"{topic_id}.json"


def save_snapshot(snap_dir: Path, topic_id: str, result: ResearchResult) -> None:
    slim = result.model_copy(deep=True)
    for r in slim.rows:
        if r.stars is not None:
            r.stars.daily_365 = []
    p = _snap_path(snap_dir, topic_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(slim.model_dump_json(), encoding="utf-8")


def load_snapshot(snap_dir: Path, topic_id: str) -> ResearchResult | None:
    p = _snap_path(snap_dir, topic_id)
    if not p.is_file():
        return None
    return ResearchResult.model_validate_json(p.read_text(encoding="utf-8"))


def run_offline(topics: list[EvalTopic], snap_dir: Path) -> list[TopicScore]:
    out: list[TopicScore] = []
    for t in topics:
        res = load_snapshot(snap_dir, t.id)
        if res is not None:
            out.append(score(t, res))
    return out


def run_live(
    topics: list[EvalTopic],
    deps_factory: Callable[[], Deps],
    plan_fn: Callable[[str], list[str]],
    snap_dir: Path,
    repetitions: int = 1,
) -> list[TopicScore]:
    out: list[TopicScore] = []
    for t in topics:
        last: ResearchResult | None = None
        for i in range(repetitions):
            queries = t.queries or plan_fn(t.request)
            cfg = ResearchConfig(slug=t.id, request=t.request, queries=queries[:5], default_sort="stars_30d")
            last = run_research(cfg, deps_factory())
            out.append(score(t, last, run=i))
        if last is not None:
            save_snapshot(snap_dir, t.id, last)
    return out


def _fmt(values: list[float]) -> str:
    mean = statistics.fmean(values)
    if len(values) > 1:
        return f"{mean:.2f} ({min(values):.2f}–{max(values):.2f})"
    return f"{mean:.2f}"


def summary_table(scores: list[TopicScore]) -> str:
    """Tabla Markdown por tema (con repeticiones: media y rango) y fila final «Media»."""
    lines = [
        "| Tema | Candidatos | recall_desc | recall@30 E_30 | recall@30 dependientes | No encontrados |",
        "|---|---:|---:|---:|---:|---|",
    ]
    ids: list[str] = []
    for s in scores:
        if s.id not in ids:
            ids.append(s.id)
    means: list[tuple[float, float, float]] = []
    for tid in ids:
        g = [s for s in scores if s.id == tid]
        d = [s.recall_desc for s in g]
        st = [s.recall30_stars for s in g]
        dp = [s.recall30_dependents for s in g]
        missing = sorted({m for s in g for m in s.missing_desc})
        n = statistics.fmean(s.n_candidates for s in g)
        lines.append(f"| {tid} | {n:.0f} | {_fmt(d)} | {_fmt(st)} | {_fmt(dp)} | {', '.join(missing) or '—'} |")
        means.append((statistics.fmean(d), statistics.fmean(st), statistics.fmean(dp)))
    if means:
        m = [statistics.fmean(x[i] for x in means) for i in range(3)]
        lines.append(f"| **Media** | | {m[0]:.2f} | {m[1]:.2f} | {m[2]:.2f} | |")
    else:
        lines.append("| **Media** | | | | | |")
    return "\n".join(lines)
