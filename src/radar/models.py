"""Contratos de datos de Radar.

Todos los módulos intercambian estos modelos. Cambiarlos exige actualizar el
diseño (`docs/diseno-v2.md`) y `docs/decisiones.md`.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SLUG_RE = re.compile(r"^[a-z0-9-]{1,50}$")
REPO_RE = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")

SortKey = Literal["stars_30d", "accel_rel", "dependents", "caf", "stars_total", "last_commit"]
AccelFlag = Literal["historia_parcial", "base_baja", "repo_nuevo"]
ReqState = Literal["cumple", "no cumple", "desconocido"]
DropReason = Literal["archived", "fork", "no_license", "inactive", "min_stars", "tutorial", "awesome_list", "not_found"]

_REQ_FIXED = {"no_gpu", "no_openai", "no_anthropic", "no_llm_provider"}
_REQ_PY = re.compile(r"^python>=3\.\d{1,2}$")


def validate_requirement_key(value: str) -> str:
    """Valores enumerados que el agente puede pedir (sección 8.2). Cualquier otro se rechaza."""
    if value in _REQ_FIXED or _REQ_PY.match(value):
        return value
    raise ValueError(f"requisito no soportado: {value!r}")


def validate_repo_name(value: str) -> str:
    if not REPO_RE.match(value):
        raise ValueError(f"nombre de repo inválido: {value!r}")
    return value


def iso_week(d: date | datetime) -> str:
    """Semana ISO en formato `2026-W49`."""
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def repo_dir_name(repo: str) -> str:
    """`owner/repo` -> `owner__repo` (minúsculas) para rutas de almacenamiento."""
    validate_repo_name(repo)
    return repo.lower().replace("/", "__")


def utcnow() -> datetime:
    return datetime.now(UTC)


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- descubrimiento


class RepoMeta(_Base):
    """Metadatos de un repo obtenidos por GraphQL (sección 7.5)."""

    name_with_owner: str  # nombre canónico (sigue renombres)
    is_archived: bool
    is_fork: bool
    created_at: datetime
    pushed_at: datetime
    stars_total: int
    license_spdx: str | None  # None = sin licencia; "NOASSERTION" = otra licencia (ajuste A3)
    language: str | None
    last_commit: datetime | None
    description: str = Field(default="", max_length=200)  # truncada por código a 200
    topics: list[str] = Field(default_factory=list)

    @property
    def key(self) -> str:
        return self.name_with_owner.lower()


class Candidate(_Base):
    repo: str  # nameWithOwner canónico tras GraphQL
    sources: list[str]  # "search:<consulta>" o "awesome:owner/lista"
    meta: RepoMeta | None = None


class DiscoveryResult(_Base):
    candidates: list[Candidate]  # deduplicados, con meta (los no encontrados se omiten)
    awesome_lists: list[str] = Field(default_factory=list)  # listas usadas como fuente
    raw_counts: dict[str, int] = Field(default_factory=dict)  # "search", "awesome", "dedup", "not_found"


class NoiseResult(_Base):
    kept: list[Candidate]
    dropped: dict[str, list[str]]  # DropReason -> repos
    ambiguous: list[str] = Field(default_factory=list)  # casos a resolver con la ficha del LLM


# --------------------------------------------------------------------------- métricas


class WeekStars(_Base):
    """Una semana de `GET /repos/{o}/{r}/stargazers/history`."""

    week: int  # epoch (segundos) del primer día (domingo)
    total: int
    days: list[int] = Field(min_length=7, max_length=7)  # domingo..sábado


class StarHistory(_Base):
    repo: str
    fetched_at: datetime
    weeks: list[WeekStars]  # más reciente primero, sin semanas repetidas
    complete: bool  # True si llega hasta la creación del repo
    etag: str | None = None  # ETag de la primera página


class StarMetrics(_Base):
    stars_30d: int
    e90: int
    e180: int
    e365: int
    accel_abs: float | None  # a (estrellas/día); None si A < 90
    accel_rel: float | None  # a_rel; None si A < 90
    flags: list[AccelFlag] = Field(default_factory=list)
    daily_365: list[int] = Field(default_factory=list)  # serie diaria, más antiguo primero, para la minigráfica


class Dependents(_Base):
    packages: int | None  # dependent_packages_count; None = «sin paquete»
    repos: int | None  # dependent_repos_count (se muestra aparte)
    ecosystem: str | None
    package_name: str | None = None
    fetched: date
    stale: bool = False  # True si se usó el último valor guardado porque el servicio falló


class CAFResult(_Base):
    value: int | None  # None si no hay contribuidores humanos
    truncated: bool
    n_humans: int = 0
    total_commits: int = 0


# --------------------------------------------------------------------------- fichas y requisitos


class Card(_Base):
    """Ficha que devuelve el LLM en cuarentena (sección 9.1). Sin calificaciones."""

    que_es: str = Field(min_length=1, max_length=300)
    para_que_sirve: list[str] = Field(max_length=6)
    categoria: str = Field(min_length=1, max_length=40)
    es_tutorial: bool
    es_lista_awesome: bool

    @field_validator("para_que_sirve")
    @classmethod
    def _short_items(cls, v: list[str]) -> list[str]:
        return [s[:200] for s in v]


class CardRecord(_Base):
    repo: str
    status: Literal["ok", "pendiente", "sin_readme"]
    card: Card | None = None
    readme_sha: str | None = None
    prompt_version: str
    model: str
    created: datetime
    error: str | None = None  # descripción corta sin datos sensibles


class Requirements(_Base):
    gpu: Literal["obligatoria", "opcional", "no", "desconocido"]
    llm_providers: list[str] = Field(default_factory=list)  # proveedores obligatorios detectados
    requires_python: str | None = None
    node_engine: str | None = None
    files: list[str] = Field(default_factory=list)  # archivos leídos
    checks: dict[str, ReqState] = Field(default_factory=dict)  # requisito pedido -> estado


# --------------------------------------------------------------------------- configuración de una investigación (11.3)


class AwesomeCfg(_Base):
    max_lists: int = Field(default=2, ge=0, le=2)
    max_repos_per_list: int = Field(default=150, ge=1, le=150)


ExcludeKey = Literal["tutorial", "archived", "no_license", "fork"]
_DEFAULT_EXCLUDE: tuple[ExcludeKey, ...] = ("tutorial", "archived", "no_license", "fork")


class Filters(_Base):
    min_stars: int = Field(default=50, ge=0)
    pushed_within_days: int = Field(default=180, ge=1, le=3650)
    exclude: list[ExcludeKey] = Field(default_factory=lambda: list(_DEFAULT_EXCLUDE))


class NotifyCfg(_Base):
    issue: bool = True
    feed: bool = True
    top_changes: int = Field(default=5, ge=1, le=20)


class ResearchConfig(_Base):
    slug: str
    request: str = Field(min_length=1, max_length=500)
    queries: list[str] = Field(min_length=1, max_length=5)
    awesome_lists: AwesomeCfg = Field(default_factory=AwesomeCfg)
    filters: Filters = Field(default_factory=Filters)
    requirements: list[str] = Field(default_factory=list)
    default_sort: SortKey = "stars_30d"
    finalists: int = Field(default=30, ge=1, le=100)
    notify: NotifyCfg = Field(default_factory=NotifyCfg)

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not SLUG_RE.match(v):
            raise ValueError("slug debe cumplir ^[a-z0-9-]{1,50}$")
        return v

    @field_validator("requirements")
    @classmethod
    def _reqs(cls, v: list[str]) -> list[str]:
        return [validate_requirement_key(x) for x in v]

    @field_validator("queries")
    @classmethod
    def _queries(cls, v: list[str]) -> list[str]:
        out = []
        for q in v:
            q = q.strip()
            if not q or len(q) > 256:
                raise ValueError("consulta vacía o de más de 256 caracteres")
            out.append(q)
        return out


# --------------------------------------------------------------------------- registro semanal (11.2)


class CAFRecord(_Base):
    value: int | None
    truncated: bool


class MetricsRecord(_Base):
    """Una línea de `weeks/<semana>.jsonl`. Se mide una vez por repo y semana."""

    repo: str
    week: str
    stars_30d: int | None
    accel_rel: float | None
    accel_flags: list[AccelFlag] = Field(default_factory=list)
    dependents: Dependents | None
    caf: CAFRecord | None = None  # solo finalistas
    last_commit: date | None
    created: date
    stars_total: int
    license: str | None = None
    language: str | None = None
    measured_at: datetime


# --------------------------------------------------------------------------- resultado de una investigación


class RepoRow(_Base):
    repo: str
    meta: RepoMeta
    sources: list[str]
    stars: StarMetrics | None  # None si falló la petición
    dependents: Dependents | None
    caf: CAFResult | None = None  # solo finalistas
    requirements: Requirements | None = None  # solo finalistas
    card: CardRecord | None = None  # solo finalistas
    finalist: bool = False
    inactive_90d: bool = False  # sin commits en 90 días: al final, atenuado


class ResearchResult(_Base):
    config: ResearchConfig
    week: str
    generated_at: datetime
    funnel: dict[str, int]  # etapa -> número de repos (sección 5.5)
    dropped: dict[str, int]  # motivo -> número descartado
    dropped_repos: dict[str, list[str]] = Field(default_factory=dict)  # motivo -> repos (para las «salidas»)
    rows: list[RepoRow]  # ya ordenadas según `sort`
    sort: SortKey
    api_usage: dict[str, int] = Field(default_factory=dict)


class Change(_Base):
    """Una novedad (sección 12.1)."""

    research: str
    week: str
    kind: Literal["entrada", "salida", "stars_30d", "dependents", "caf"]
    repo: str
    before: float | int | None = None
    after: float | int | None = None
    rel: float | None = None  # cambio relativo con piso
    reason: str | None = None  # p. ej. "archivado", "sin push en 180 días"
