"""CLI de Radar: `radar research "..." --sort stars_30d`."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import typer

from radar import report
from radar.config import Settings, load_settings
from radar.http import EcosystemsClient, GitHubClient, RadarHTTPError, UsageCounter
from radar.llm import LLM, LLMError
from radar.models import Change, Filters, ResearchConfig, ResearchResult, SortKey, iso_week, utcnow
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


def make_deps(settings: Settings, *, cards: bool, quiet: bool = False, progress: Callable[[str], None] | None = None) -> Deps:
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
        progress=progress or ((lambda _m: None) if quiet else (lambda m: _err(f"· {m}"))),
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
    prev = deps.store.load_result(cfg.slug)
    result = run_research(cfg, deps)
    _finish(deps.store, result, prev)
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
    prev = store.load_result(cfg.slug)
    result = run_research(cfg, deps)
    _finish(deps.store, result, prev)
    _err(f"{cfg.slug}: {len(result.rows)} repos · consumo: {result.api_usage}")


def _finish(store: Store, result: ResearchResult, prev: ResearchResult | None) -> list[Change]:
    """Tras una corrida: informe, novedades respecto a la anterior y consumo de API de la semana."""
    from radar.changes import compute_changes

    store.save_report(result.config.slug, report.render(result))
    changes = compute_changes(prev, result, top=result.config.notify.top_changes)
    store.append_changes(result.generated_at.strftime("%Y-%m"), changes)
    store.add_usage(result.week, result.api_usage)
    return changes


# --------------------------------------------------------------------------- evaluación y verificación

verify_app = typer.Typer(help="Verifica las métricas contra sus fuentes (sección 14.2).")
app.add_typer(verify_app, name="verify")


def _split(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]


@app.command("eval")
def eval_cmd(
    mode: Annotated[str, typer.Option(help="offline (desde instantáneas, sin red) | live (API real, a mano)")] = "offline",
    topics: Annotated[str, typer.Option(help="Ids de temas separados por comas (por defecto, todos)")] = "",
    repetitions: Annotated[int, typer.Option(min=1, help="Repeticiones por tema (solo live)")] = 1,
    set_path: Annotated[Path, typer.Option("--set", help="Conjunto de evaluación")] = Path("evals/discovery.yml"),
    snapshots: Annotated[Path, typer.Option(help="Directorio de instantáneas")] = Path("evals/snapshots"),
    out: Annotated[Path | None, typer.Option(help="Escribir la tabla en este archivo")] = None,
) -> None:
    """Evalúa el descubrimiento: recall de los repos esperados por tema."""
    from radar import evals

    if mode not in ("offline", "live"):
        _err(f"Modo no válido: {mode}")
        raise typer.Exit(2)
    try:
        all_topics = evals.load_topics(set_path)
    except (OSError, ValueError) as e:
        _err(f"No se pudo leer {set_path}: {e}")
        raise typer.Exit(2) from None
    wanted = set(_split(topics))
    selected = [t for t in all_topics if not wanted or t.id in wanted]
    unknown = wanted - {t.id for t in all_topics}
    if unknown:
        _err("Temas desconocidos: " + ", ".join(sorted(unknown)))
        raise typer.Exit(2)
    if mode == "offline":
        scores = evals.run_offline(selected, snapshots)
        if len(scores) < len(selected):
            _err(f"Aviso: {len(selected) - len(scores)} tema(s) sin instantánea en {snapshots}.")
    else:
        settings = load_settings()
        llm = LLM(settings.role("chat"))
        scores = evals.run_live(
            selected,
            lambda: make_deps(settings, cards=False),
            lambda request: expand_queries(llm, request).queries,
            snapshots,
            repetitions=repetitions,
        )
    table = evals.summary_table(scores)
    if out:
        out.write_text(table + "\n", encoding="utf-8")
    sys.stdout.write(table + "\n")


@app.command("eval-agent")
def eval_agent_cmd(
    mode: Annotated[str, typer.Option(help="offline (re-evalúa lo grabado, sin red) | live (API real, a mano)")] = "offline",
    repetitions: Annotated[int, typer.Option(min=1, help="Repeticiones por caso (solo live)")] = 1,
    cases: Annotated[Path, typer.Option(help="Casos de evaluación")] = Path("evals/agent_cases.yml"),
    recorded: Annotated[Path, typer.Option(help="Respuestas grabadas")] = Path("evals/agent_recorded.json"),
    out: Annotated[Path | None, typer.Option(help="Escribir el resumen en este archivo")] = None,
) -> None:
    """Evalúa el agente: % de casos con la herramienta y los argumentos correctos."""
    from radar import evals_agent

    if mode not in ("offline", "live"):
        _err(f"Modo no válido: {mode}")
        raise typer.Exit(2)
    try:
        loaded = evals_agent.load_cases(cases)
    except (OSError, ValueError) as e:
        _err(f"No se pudo leer {cases}: {e}")
        raise typer.Exit(2) from None
    if mode == "offline":
        try:
            scores = evals_agent.replay(loaded, recorded)
        except (OSError, ValueError) as e:
            _err(f"No se pudo leer {recorded}: {e}")
            raise typer.Exit(2) from None
    else:
        scores = evals_agent.run(loaded, LLM(load_settings().role("chat")), repetitions)
        evals_agent.record(scores, recorded)
    text = evals_agent.summary(scores)
    if out:
        out.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")


@verify_app.command("stars-checkpoint")
def verify_stars_checkpoint(
    repos: Annotated[str, typer.Option(help="Repos owner/repo separados por comas")],
    file: Annotated[Path, typer.Option(help="Archivo JSON donde guardar la medición")],
) -> None:
    """Toma una medición (stargazers + historia completa) de cada repo y la guarda."""
    from radar import verify

    settings = load_settings()
    gh = GitHubClient(settings.github_token)
    now = utcnow()
    try:
        cps = [verify.take_checkpoint(gh, r, now) for r in _split(repos)]
    except RadarHTTPError as e:
        _err(f"Error de red: {e}")
        raise typer.Exit(1) from None
    finally:
        gh.close()
    verify.save_checkpoints(file, cps)
    _err(f"{len(cps)} repo(s) guardados en {file}")


@verify_app.command("report")
def verify_report(
    first: Annotated[Path, typer.Option(help="Primera medición (JSON)")],
    second: Annotated[Path, typer.Option(help="Segunda medición (JSON)")],
    dep_repos: Annotated[str, typer.Option(help="Repos para comparar dependientes con ecosyste.ms")] = "",
    caf_repos: Annotated[str, typer.Option(help="Repos para comparar el CAF con /stats/contributors")] = "",
    out: Annotated[Path, typer.Option(help="Informe Markdown de salida")] = Path("evals/verify/report.md"),
) -> None:
    """Compara las dos mediciones y verifica dependientes y CAF; escribe un informe Markdown."""
    from radar import verify

    a = {c.repo: c for c in verify.load_checkpoints(first)}
    b = {c.repo: c for c in verify.load_checkpoints(second)}
    stars_rows = [verify.compare_checkpoints(a[r], b[r]) for r in b if r in a]
    settings = load_settings()
    gh = GitHubClient(settings.github_token)
    eco = EcosystemsClient()
    today = utcnow().date()
    dep_rows: list[dict[str, Any]] = []
    caf_rows: list[dict[str, Any]] = []
    try:
        for r in _split(dep_repos):
            info = gh.get_json(f"/repos/{r}")
            dep_rows.append(verify.check_dependents(eco, r, (info or {}).get("language"), today))
        for r in _split(caf_repos):
            caf_rows.append(verify.check_caf(gh, r))
    except RadarHTTPError as e:
        _err(f"Error de red: {e}")
        raise typer.Exit(1) from None
    finally:
        gh.close()
        eco.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(verify.render_report(stars_rows, dep_rows, caf_rows), encoding="utf-8")
    _err(f"Informe: {out}")


# --------------------------------------------------------------------------- operaciones del workflow


@app.command()
def site(
    data_dir: Annotated[Path, typer.Option(help="Directorio de datos (rama data)")],
    out: Annotated[Path, typer.Option(help="Directorio de salida del sitio")] = Path("_site"),
    site_url: Annotated[str, typer.Option(help="URL pública del sitio (para el feed)")] = "",
) -> None:
    """Genera el dashboard estático."""
    from radar.site import build_site

    paths = build_site(Store(data_dir), out, site_url=site_url)
    _err(f"Sitio: {len(paths)} archivos en {out}")


@app.command("commit-artifact")
def commit_artifact(
    src: Annotated[Path, typer.Argument(help="Artefacto descargado de collect")],
    dst: Annotated[Path, typer.Argument(help="Copia de trabajo de la rama data")],
) -> None:
    """Valida el artefacto (rutas, tamaños, esquema) y lo copia a la rama data. Falla ante cualquier anomalía."""
    from radar.validate import ArtifactError, copy_validated

    try:
        copied = copy_validated(src, dst)
    except ArtifactError as e:
        _err(f"Artefacto rechazado: {e}")
        raise typer.Exit(1) from None
    _err(f"Validados y copiados {len(copied)} archivos")


@app.command()
def notify(
    data_dir: Annotated[Path, typer.Option(help="Directorio de datos (rama data)")],
    repo: Annotated[str, typer.Option(help="Repo donde abrir el issue (owner/name)")],
    site_url: Annotated[str, typer.Option(help="URL base del dashboard")],
    week: Annotated[str, typer.Option(help="Semana (por defecto, la actual)")] = "",
    dry_run: Annotated[bool, typer.Option(help="Solo imprimir el issue")] = False,
) -> None:
    """Abre el issue semanal de cada investigación con novedades y cierra el anterior. Token: GITHUB_TOKEN."""
    import os

    from radar.notify import publish, render_issue

    store = Store(data_dir)
    wk = week or iso_week(utcnow())
    all_changes = store.all_changes()
    token = os.environ.get("GITHUB_TOKEN")
    for slug in store.list_researches():
        result = store.load_result(slug)
        if result is None or result.week != wk:
            continue
        changes = [c for c in all_changes if c.research == slug and c.week == wk]
        issue = render_issue(result, changes, dashboard_url=f"{site_url.rstrip('/')}/{slug}/")
        if issue is None:
            _err(f"{slug}: sin cambios, no hay issue")
            continue
        title, body = issue
        if dry_run or not token:
            typer.echo(f"# {title}\n\n{body}")
            continue
        with GitHubClient(token) as gh:
            number = publish(gh, repo, title, body, slug=slug)
        _err(f"{slug}: issue #{number}")


@app.command()
def chat(
    console: Annotated[bool, typer.Option("--console", help="Chat en la terminal en vez de la app web")] = False,
) -> None:
    """Abre el chat de Radar (app Streamlit; con --console, en la terminal)."""
    if console:
        from radar.app import run_console

        run_console()
        return
    import subprocess

    app_path = Path(__file__).with_name("app.py")
    raise typer.Exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(app_path)]))


def _sort_key(value: str) -> SortKey:
    return value  # type: ignore[return-value]


if __name__ == "__main__":
    app()
