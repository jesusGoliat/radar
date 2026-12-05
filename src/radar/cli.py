"""CLI de Radar: `radar research "..." --sort stars_30d`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated

import typer

from radar import report
from radar.config import Settings, load_settings
from radar.http import EcosystemsClient, GitHubClient, UsageCounter
from radar.llm import LLM, LLMError
from radar.models import Filters, ResearchConfig, SortKey, utcnow
from radar.pipeline import Deps, RequirementsFn, run_research
from radar.planner import expand_queries, slugify
from radar.storage import Store

app = typer.Typer(add_completion=False, help="Radar: investiga repos de GitHub y los mide con métricas estándar.")


def _err(msg: str) -> None:
    typer.echo(msg, err=True)


def _requirements_fn() -> RequirementsFn | None:
    try:
        from radar.requirements import fetch_requirements
    except ImportError:
        return None
    return fetch_requirements


def make_deps(settings: Settings, *, cards: bool, quiet: bool = False) -> Deps:
    usage = UsageCounter()
    llm_cards: LLM | None = None
    if cards:
        try:
            llm_cards = LLM(settings.role("cards"))
        except LLMError as e:
            _err(f"Aviso: fichas desactivadas ({e}).")
    return Deps(
        gh=GitHubClient(settings.github_token, usage=usage),
        eco=EcosystemsClient(usage=usage),
        store=Store(settings.data_dir),
        now=utcnow(),
        llm_cards=llm_cards,
        requirements_fn=_requirements_fn(),
        concurrency=settings.http_concurrency,
        progress=(lambda _m: None) if quiet else (lambda m: _err(f"· {m}")),
    )


@app.command()
def research(
    request: Annotated[str, typer.Argument(help="Petición en lenguaje natural")],
    sort: Annotated[str, typer.Option(help="stars_30d | accel_rel | dependents | stars_total | last_commit")] = "",
    slug: Annotated[str, typer.Option(help="Nombre de la investigación ([a-z0-9-])")] = "",
    query: Annotated[list[str] | None, typer.Option("--query", "-q", help="Consulta explícita (repetible; sin LLM)")] = None,
    min_stars: Annotated[int, typer.Option(help="Mínimo de estrellas")] = 50,
    pushed_days: Annotated[int, typer.Option(help="Actividad: push en los últimos N días")] = 180,
    finalists: Annotated[int, typer.Option(help="Número de finalistas")] = 30,
    requirement: Annotated[list[str] | None, typer.Option("--require", help="no_gpu, no_openai, python>=3.12 ...")] = None,
    cards: Annotated[bool, typer.Option(help="Generar fichas con el LLM")] = True,
    data_dir: Annotated[Path | None, typer.Option(help="Directorio de datos")] = None,
    out: Annotated[Path | None, typer.Option(help="Escribir el informe aquí además de en el almacén")] = None,
) -> None:
    """Investiga un tema de punta a punta y escribe un informe Markdown."""
    settings = load_settings()
    if data_dir:
        settings = Settings(**{**settings.__dict__, "data_dir": data_dir})
    queries = list(query or [])
    sort_key: str = sort
    if not queries:
        try:
            plan = expand_queries(LLM(settings.role("chat")), request)
        except (LLMError, Exception) as e:  # el LLM es opcional para expandir
            _err(f"No se pudieron expandir las consultas ({type(e).__name__}); uso la petición tal cual.")
            from radar.planner import Plan, clean_query

            plan = Plan(queries=[clean_query(request)])
        queries = plan.queries
        if not sort_key and plan.sort_hint != "none":
            sort_key = plan.sort_hint
    sort_key = sort_key or "stars_30d"
    if sort_key not in ("stars_30d", "accel_rel", "dependents", "stars_total", "last_commit"):
        _err(f"Orden no válido: {sort_key}")
        raise typer.Exit(2)
    try:
        cfg = ResearchConfig(
            slug=slug or slugify(request),
            request=request,
            queries=queries[:5],
            filters=Filters(min_stars=min_stars, pushed_within_days=pushed_days),
            requirements=list(requirement or []),
            default_sort=sort_key,  # type: ignore[arg-type]
            finalists=finalists,
        )
    except ValueError as e:
        _err(f"Configuración inválida: {e}")
        raise typer.Exit(2) from None
    _err("Consultas: " + " | ".join(cfg.queries))
    deps = make_deps(settings, cards=cards)
    result = run_research(cfg, deps)
    md = report.render(result)
    path = deps.store.save_report(cfg.slug, md)
    if out:
        out.write_text(md, encoding="utf-8")
    _err(f"Informe: {path}  ·  repos: {len(result.rows)}  ·  consumo: {result.api_usage}")
    sys.stdout.write(md + "\n")


@app.command()
def update(
    slug: Annotated[str, typer.Argument(help="Investigación guardada")],
    config: Annotated[Path | None, typer.Option(help="Ruta a config.yml (por defecto, la del almacén)")] = None,
    cards: Annotated[bool, typer.Option(help="Generar fichas con el LLM")] = True,
    data_dir: Annotated[Path | None, typer.Option(help="Directorio de datos")] = None,
) -> None:
    """Repite una investigación guardada tal cual (sin LLM salvo fichas). Lo usa el workflow semanal."""
    settings = load_settings()
    if data_dir:
        settings = Settings(**{**settings.__dict__, "data_dir": data_dir})
    store = Store(settings.data_dir)
    if config:
        import yaml

        cfg = ResearchConfig.model_validate(yaml.safe_load(config.read_text(encoding="utf-8")))
    else:
        loaded = store.load_config(slug)
        if loaded is None:
            _err(f"No existe la investigación {slug}")
            raise typer.Exit(2)
        cfg = loaded
    deps = make_deps(settings, cards=cards)
    result = run_research(cfg, deps)
    deps.store.save_report(cfg.slug, report.render(result))
    _err(f"{cfg.slug}: {len(result.rows)} repos · consumo: {result.api_usage}")


def _sort_key(value: str) -> SortKey:
    return value  # type: ignore[return-value]


if __name__ == "__main__":
    app()
