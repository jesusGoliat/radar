"""Las 8 herramientas del agente (sección 10.1). Contrato fijo: nombres, argumentos y Session.

Ninguna herramienta devuelve texto de terceros sin procesar: README -> ficha validada; descripción -> truncada a
200 caracteres y sin saltos de línea; nombres de repo validados.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from radar.config import Settings
from radar.models import (
    ResearchConfig,
    ResearchResult,
    SortKey,
    validate_repo_name,
    validate_requirement_key,
)
from radar.pipeline import Deps
from radar.storage import Store

# --------------------------------------------------------------------------- resultado y sesión


@dataclass
class ToolResult:
    ok: bool
    summary: str  # texto corto para la interfaz
    payload: Any = None  # lo que ve el modelo (se serializa a JSON)
    data: Any = None  # datos para la interfaz (p. ej. filas de tabla)

    def for_model(self) -> str:
        body = {"ok": self.ok, "summary": self.summary}
        if self.payload is not None:
            body["result"] = self.payload
        return json.dumps(body, ensure_ascii=False, default=str)

    @classmethod
    def error(cls, message: str) -> ToolResult:
        return cls(ok=False, summary=message)


@dataclass
class PendingAction:
    """Escritura que espera confirmación humana en la interfaz."""

    kind: Literal["save_research", "update_now"]
    description: str  # qué se va a hacer, en una frase
    config: ResearchConfig | None = None


@dataclass
class Session:
    settings: Settings
    store: Store
    deps_factory: Callable[[], Deps]  # crea clientes con contadores nuevos (fichas activadas)
    tracking_repo: str | None = None  # owner/mi-radar donde guardar investigaciones (None = solo local)
    github_token: str | None = None  # token con escritura para save/update (solo en memoria)
    result: ResearchResult | None = None  # investigación en curso
    pending: PendingAction | None = None
    deep_dive: Callable[[str, str], dict[str, Any]] | None = None  # (repo, pregunta) -> JSON validado (v0.4)
    # Avance del pipeline («Midiendo …: 120/340 repos»); la interfaz lo sustituye en cada turno.
    progress: Callable[[str], None] = field(default=lambda _m: None)


# --------------------------------------------------------------------------- argumentos


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _repo(v: str) -> str:
    return validate_repo_name(v.strip().removeprefix("https://github.com/").strip("/"))


class SearchReposArgs(_Args):
    request: str = Field(min_length=1, max_length=500, description="Petición del usuario, resumida")
    queries: list[str] = Field(min_length=1, max_length=5, description="3–5 consultas cortas de la Search API")
    sort: SortKey = Field(default="stars_30d", description="Orden inicial según la petición")
    min_stars: int | None = Field(default=None, ge=0, description="Solo si el usuario lo menciona")
    pushed_within_days: int | None = Field(default=None, ge=1, le=3650, description="Solo si el usuario lo menciona")
    requirements: list[str] = Field(default_factory=list, description="no_gpu, no_openai, python>=3.12 ...")

    @field_validator("requirements")
    @classmethod
    def _reqs(cls, v: list[str]) -> list[str]:
        return [validate_requirement_key(x) for x in v]


class RepoArgs(_Args):
    repo: str = Field(description="owner/repo")

    @field_validator("repo")
    @classmethod
    def _r(cls, v: str) -> str:
        return _repo(v)


class CompareArgs(_Args):
    repos: list[str] = Field(min_length=2, max_length=8)

    @field_validator("repos")
    @classmethod
    def _rs(cls, v: list[str]) -> list[str]:
        return [_repo(x) for x in v]


class SortArgs(_Args):
    sort: SortKey


class DeepDiveArgs(RepoArgs):
    question: str = Field(min_length=3, max_length=300)


class SaveArgs(_Args):
    slug: str = Field(description="Nombre corto: minúsculas, números y guiones")

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        from radar.models import SLUG_RE

        if not SLUG_RE.match(v):
            raise ValueError("slug debe cumplir ^[a-z0-9-]{1,50}$")
        return v


class NoArgs(_Args):
    pass


# --------------------------------------------------------------------------- registro


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[_Args]
    run: Callable[[Session, Any], ToolResult]
    writes: bool = False
    enabled: Callable[[Session], bool] = field(default=lambda _s: True)

    def spec(self) -> dict[str, Any]:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": schema}}


# Implementaciones: ver radar.agent.handlers (cada una recibe la Session y los argumentos validados).
from radar.agent import handlers as _h  # noqa: E402

TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool(
            "search_repos",
            "Busca y mide repos: expansión de consulta, Search API, listas awesome, filtros de ruido y "
            "métricas para todos los candidatos; CAF, requisitos y ficha para los 30 primeros.",
            SearchReposArgs,
            _h.search_repos,
        ),
        Tool(
            "repo_details", "Las cuatro métricas de un repo con su desglose, procedencia y explicación.", RepoArgs, _h.repo_details
        ),
        Tool("read_readme", "Resumen validado del README (ficha); nunca el texto crudo.", RepoArgs, _h.read_readme),
        Tool("compare", "Tabla comparativa de varios repos con las cuatro métricas.", CompareArgs, _h.compare),
        Tool(
            "sort_results",
            "Reordena la investigación en curso por una métrica y completa CAF y fichas de los nuevos primeros.",
            SortArgs,
            _h.sort_results,
        ),
        Tool(
            "deep_dive",
            "Pregunta sobre el código de un repo vía DeepWiki (respuesta resumida y validada).",
            DeepDiveArgs,
            _h.deep_dive,
            enabled=lambda s: s.deep_dive is not None,
        ),
        Tool(
            "save_research",
            "Propone guardar y seguir la investigación en curso (el usuario debe confirmar).",
            SaveArgs,
            _h.save_research,
            writes=True,
        ),
        Tool(
            "update_now",
            "Propone disparar ahora el workflow de actualización (el usuario debe confirmar).",
            NoArgs,
            _h.update_now,
            writes=True,
        ),
    ]
}
