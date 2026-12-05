"""Implementación de las herramientas del agente. Cada función: (Session, args validados) -> ToolResult.

Reglas comunes:
- `payload` (lo que ve el modelo) solo lleva valores calculados por código, nombres validados, fichas validadas
  y textos fijos de explicación. Nada de README crudo; descripciones truncadas a 200 y sin saltos de línea.
- Formato de valores con `radar.fmt` (stars30, accel, dependents, caf, ago, license_label).
- `data` (para la interfaz): lista de dicts de fila con claves: repo, stars_30d, accel_rel, dependents, caf,
  last_commit, stars_total, license, language, finalist, inactive_90d (valores ya formateados como texto).
- Ninguna herramienta escribe fuera de la caché local; save_research/update_now solo dejan `session.pending`.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from radar import cards as cards_mod
from radar import discovery, fmt, pipeline
from radar.http import RadarHTTPError
from radar.metrics import caf as caf_mod
from radar.models import Filters, RepoRow, ResearchConfig, ResearchResult, SortKey, iso_week
from radar.planner import slugify
from radar.sorting import sort_rows

if TYPE_CHECKING:
    from radar.agent.tools import (
        CompareArgs,
        DeepDiveArgs,
        NoArgs,
        RepoArgs,
        SaveArgs,
        SearchReposArgs,
        Session,
        SortArgs,
        ToolResult,
    )

TOP_FOR_MODEL = 15  # filas que ve el modelo tras una búsqueda (la interfaz recibe todas en `data`)

# Explicaciones fijas (sección 6) que el agente puede citar.
EXPLANATIONS: dict[str, str] = {
    "stars_30d": (
        "Estrellas ganadas en 30 días (E_30 = suma de estrellas diarias de los últimos 30 días). "
        "Origen: GitHub Trending y Trendshift. Alto = el proyecto está en conversación; bajo no es malo: "
        "las herramientas maduras ganan pocas estrellas. Una estrella no significa uso."
    ),
    "accel_rel": (
        "Aceleración relativa: a = 0.25(m30−m90) + 0.25(m90−m180) + 0.5(m180−m365), a_rel = a / max(m365, 0.1), "
        "con m_w = estrellas por día en la ventana w (recortada a la edad del repo). "
        "Origen: npms.io (downloadsAcceleration) aplicada a estrellas. 0 = ritmo constante; positivo = acelera; "
        "negativo = se frena. No se calcula con menos de 90 días; «historia parcial» entre 90 y 365 días; "
        "«base baja» si m365 < 0.1."
    ),
    "dependents": (
        "Dependientes: paquetes publicados que declaran el repo como dependencia (dependent_packages_count de "
        "ecosyste.ms; el paquete con más dependientes; solo registros de lenguaje). «sin paquete» si no publica "
        "paquete, no es 0. Los repos dependientes se muestran aparte."
    ),
    "caf": (
        "CAF (Contributor Absence Factor, CHAOSS): mínimo de personas cuyos commits suman la mitad del total, "
        "sin bots. 1 = una persona hace más de la mitad; 5 o más = trabajo repartido. Solo para los 30 finalistas."
    ),
    "last_commit": "Último commit en la rama principal. Los repos sin commits en 90 días se muestran al final.",
}

PROVENANCE: dict[str, str] = {
    "stars_30d": "GitHub stargazers/history",
    "accel_rel": "GitHub stargazers/history",
    "dependents": "ecosyste.ms",
    "caf": "GitHub contributors",
    "last_commit": "GraphQL",
    "stars_total": "GraphQL",
    "license": "GraphQL",
    "language": "GraphQL",
}

INACTIVE_DAYS = 90


def _clean(text: str) -> str:
    """Texto de terceros: una línea y como máximo 200 caracteres."""
    return " ".join(text.split())[:200]


def row_dict(row: Any, today: Any) -> dict[str, Any]:
    """RepoRow -> dict de fila formateado (ver claves arriba)."""
    r: RepoRow = row
    d: date = today
    return {
        "repo": r.repo,
        "stars_30d": fmt.stars30(r.stars),
        "accel_rel": fmt.accel(r.stars),
        "dependents": fmt.dependents(r.dependents),
        "caf": fmt.caf(r.caf),
        "last_commit": fmt.ago(r.meta.last_commit or r.meta.pushed_at, d),
        "stars_total": f"{r.meta.stars_total:,}",
        "license": fmt.license_label(r.meta.license_spdx),
        "language": r.meta.language or "—",
        # Texto corto de terceros procesado por código (10.3): descripción de GitHub sin saltos, ≤ 200.
        "description": " ".join(r.meta.description.split())[:200],
        # Resumen del README hecho por el LLM en cuarentena, ya validado (o vacío).
        "que_es": r.card.card.que_es if r.card and r.card.status == "ok" and r.card.card else "",
        "finalist": r.finalist,
        "inactive_90d": r.inactive_90d,
    }


def _listing(result: ResearchResult, today: date, note: str | None = None) -> dict[str, Any]:
    rows = [row_dict(r, today) for r in result.rows]
    return {
        "funnel": result.funnel,
        "dropped": result.dropped,
        "sort": result.sort,
        "note": note or "Solo los 30 primeros tienen CAF y ficha",
        "top": rows[:TOP_FOR_MODEL],
        "total": len(rows),
    }


def _funnel_text(result: ResearchResult) -> str:
    f = result.funnel
    return (
        f"{f.get('search', 0)} de búsqueda + {f.get('awesome', 0)} de listas -> {f.get('dedup', 0)} únicos -> "
        f"{f.get('filtered', len(result.rows))} tras filtros -> {f.get('finalists', 0)} finalistas"
    )


def _find_row(session: Session, repo: str) -> RepoRow | None:
    if session.result is None:
        return None
    key = repo.lower()
    return next((r for r in session.result.rows if r.repo.lower() == key), None)


def _measure_row(session: Session, repo: str) -> RepoRow | None:
    """Mide un repo suelto sin añadirlo a la investigación. None si no existe."""
    deps = session.deps_factory()
    metas = discovery.fetch_meta(deps.gh, [repo])
    meta = metas.get(repo)
    if meta is None:
        return None
    week = iso_week(deps.now)
    stars = pipeline.measure_stars(deps, meta, week)
    dependents = pipeline.measure_dependents(deps, meta, {}, {})
    try:
        caf = caf_mod.fetch_caf(deps.gh, meta.name_with_owner)
    except RadarHTTPError:
        caf = None
    last = meta.last_commit or meta.pushed_at
    return RepoRow(
        repo=meta.name_with_owner,
        meta=meta,
        sources=[],
        stars=stars,
        dependents=dependents,
        caf=caf,
        inactive_90d=last < deps.now - timedelta(days=INACTIVE_DAYS),
    )


def _row_or_measure(session: Session, repo: str) -> RepoRow | None:
    return _find_row(session, repo) or _measure_row(session, repo)


def _today(session: Session) -> date:
    return session.deps_factory().now.date()


def search_repos(session: Session, args: SearchReposArgs) -> ToolResult:
    """Construye ResearchConfig(slug=slugify(args.request), request, queries, sort, filtros por defecto salvo
    min_stars/pushed_within_days si vienen, requirements, finalists=30) y ejecuta
    `run_research(cfg, session.deps_factory(), persist=False)`. Guarda el resultado en `session.result`.
    payload: {"funnel": ..., "dropped": ..., "sort": ..., "note": "Solo los 30 primeros tienen CAF y ficha",
    "top": [row_dict de los TOP_FOR_MODEL primeros], "total": n}. data: todas las filas. summary: una línea con
    el embudo. Si no hay resultados -> ok=True con top vacío y nota."""
    from radar.agent.tools import ToolResult

    filters = Filters()
    if args.min_stars is not None:
        filters = filters.model_copy(update={"min_stars": args.min_stars})
    if args.pushed_within_days is not None:
        filters = filters.model_copy(update={"pushed_within_days": args.pushed_within_days})
    cfg = ResearchConfig(
        slug=slugify(args.request),
        request=args.request,
        queries=args.queries,
        filters=filters,
        requirements=args.requirements,
        default_sort=args.sort,
        finalists=30,
    )
    deps = session.deps_factory()
    result = pipeline.run_research(cfg, deps, persist=False)
    session.result = result
    today = deps.now.date()
    data = [row_dict(r, today) for r in result.rows]
    if not result.rows:
        payload = _listing(result, today, note="Sin resultados con estas consultas y filtros")
        return ToolResult(ok=True, summary="Sin resultados. " + _funnel_text(result), payload=payload, data=data)
    return ToolResult(ok=True, summary=_funnel_text(result), payload=_listing(result, today), data=data)


def _breakdown(row: RepoRow, today: date) -> dict[str, Any]:
    out: dict[str, Any] = dict(row_dict(row, today))
    s = row.stars
    if s is not None:
        out["stars_breakdown"] = {
            "E_30": s.stars_30d,
            "E_90": s.e90,
            "E_180": s.e180,
            "E_365": s.e365,
            "a": s.accel_abs,
            "a_rel": s.accel_rel,
            "marcas": [fmt.FLAG_LABELS[f] for f in s.flags],
        }
    d = row.dependents
    if d is not None:
        out["dependents_breakdown"] = {
            "paquetes": d.packages,
            "repos_dependientes": d.repos,
            "ecosistema": d.ecosystem,
            "paquete": d.package_name,
            "fecha": d.fetched.isoformat(),
            "dato_antiguo": d.stale,
        }
    if row.caf is not None:
        out["caf_breakdown"] = {
            "valor": row.caf.value,
            "lista_truncada": row.caf.truncated,
            "humanos": row.caf.n_humans,
            "commits_totales": row.caf.total_commits,
        }
    out["age"] = fmt.age(row.meta.created_at, today)
    out["description"] = _clean(row.meta.description)
    out["requirements"] = fmt.requirements(row)
    out["sources"] = list(row.sources)
    return out


def repo_details(session: Session, args: RepoArgs) -> ToolResult:
    """Si el repo está en session.result: su fila completa con desglose: E_30, E_90, E_180, E_365, a, a_rel,
    marcas, dependientes (paquetes, repos aparte, ecosistema, paquete, fecha, stale), CAF (valor, truncada),
    último commit, edad, estrellas totales, licencia, lenguaje, requisitos, fuentes (search/awesome) y la
    procedencia de cada dato ("GitHub stargazers/history", "ecosyste.ms", "GitHub contributors", "GraphQL"),
    más EXPLANATIONS. Si no está: mide ese repo solo (fetch_meta + stars + dependents + CAF con los clientes de
    session.deps_factory()) sin añadirlo a la investigación. Repo inexistente -> ok=False."""
    from radar.agent.tools import ToolResult

    row = _row_or_measure(session, args.repo)
    if row is None:
        return ToolResult.error(f"No se encontró el repo {args.repo}")
    today = _today(session)
    payload = {
        "details": _breakdown(row, today),
        "provenance": PROVENANCE,
        "explanations": EXPLANATIONS,
        "in_research": _find_row(session, args.repo) is not None,
    }
    return ToolResult(ok=True, summary=f"Detalle de {row.repo}", payload=payload, data=[row_dict(row, today)])


def read_readme(session: Session, args: RepoArgs) -> ToolResult:
    """Ficha validada (cards.make_card con caché en session.store y el LLM de fichas de deps). payload: los
    campos de la ficha y su estado; nunca el README."""
    from radar.agent.tools import ToolResult

    deps = session.deps_factory()
    cached = session.store.load_card(args.repo)
    if deps.llm_cards is None:
        rec = cached
        if rec is None:
            return ToolResult.error("Las fichas están desactivadas y no hay ninguna guardada para este repo")
    else:
        rec = cards_mod.make_card(deps.llm_cards, deps.gh, args.repo, cached=cached, now=deps.now)
        if rec.status != "pendiente" or cached is None:
            session.store.save_card(rec)
    payload: dict[str, Any] = {"repo": args.repo, "status": rec.status}
    if rec.card is not None:
        payload.update(rec.card.model_dump())
    if rec.status == "ok":
        return ToolResult(ok=True, summary=f"Ficha de {args.repo}", payload=payload, data=payload)
    if rec.status == "sin_readme":
        return ToolResult(ok=True, summary=f"{args.repo} no tiene README", payload=payload, data=payload)
    return ToolResult(ok=False, summary=f"La ficha de {args.repo} está pendiente", payload=payload)


def compare(session: Session, args: CompareArgs) -> ToolResult:
    """Tabla con row_dict de cada repo (de session.result o medido como en repo_details). payload: filas."""
    from radar.agent.tools import ToolResult

    today = _today(session)
    rows: list[dict[str, Any]] = []
    missing: list[str] = []
    for repo in args.repos:
        row = _row_or_measure(session, repo)
        if row is None:
            missing.append(repo)
        else:
            rows.append(row_dict(row, today))
    if not rows:
        return ToolResult.error("No se encontró ninguno de los repos: " + ", ".join(missing))
    payload: dict[str, Any] = {"rows": rows, "not_found": missing, "explanations": EXPLANATIONS}
    return ToolResult(ok=True, summary=f"Comparación de {len(rows)} repos", payload=payload, data=rows)


def sort_results(session: Session, args: SortArgs) -> ToolResult:
    """Requiere session.result. Reordena con sorting.sort_rows; "caf" solo ordena finalistas (los demás después).
    Completa finalistas con pipeline.complete_finalists(deps, rows, cfg, sort, week, ambiguous=set(), dropped)
    y actualiza session.result (sort y rows). payload como search_repos."""
    from radar.agent.tools import ToolResult

    result = session.result
    if result is None:
        return ToolResult.error("No hay ninguna investigación en curso; usa search_repos primero")
    deps = session.deps_factory()
    sort: SortKey = args.sort
    dropped = dict(result.dropped)
    rows = sort_rows(result.rows, sort)
    rows = pipeline.complete_finalists(deps, rows, result.config, sort, iso_week(deps.now), set(), dropped)
    rows = sort_rows(rows, sort)
    funnel = dict(result.funnel)
    funnel["filtered"] = len(rows)
    funnel["finalists"] = sum(1 for r in rows if r.finalist)
    session.result = result.model_copy(update={"rows": rows, "sort": sort, "dropped": dropped, "funnel": funnel})
    today = deps.now.date()
    data = [row_dict(r, today) for r in rows]
    return ToolResult(
        ok=True, summary=f"Ordenado por {sort}. " + _funnel_text(session.result), payload=_listing(session.result, today), data=data
    )


def deep_dive(session: Session, args: DeepDiveArgs) -> ToolResult:
    """Si session.deep_dive es None -> error "deep_dive desactivado". Si no, devuelve su dict validado."""
    from radar.agent.tools import ToolResult

    if session.deep_dive is None:
        return ToolResult.error("deep_dive desactivado")
    answer = session.deep_dive(args.repo, args.question)
    if isinstance(answer, dict) and "error" in answer:
        return ToolResult.error(str(answer["error"]))
    return ToolResult(ok=True, summary=f"Respuesta sobre {args.repo}", payload=answer)


def save_research(session: Session, args: SaveArgs) -> ToolResult:
    """Requiere session.result. Crea session.pending = PendingAction("save_research", descripción con slug y
    destino (tracking_repo o almacén local), config = session.result.config con slug=args.slug y
    default_sort=session.result.sort). NO escribe. payload: {"pending": true, "message": "Pide al usuario que
    confirme en la interfaz"}."""
    from radar.agent.tools import PendingAction, ToolResult

    result = session.result
    if result is None:
        return ToolResult.error("No hay ninguna investigación en curso que guardar")
    cfg = result.config.model_copy(update={"slug": args.slug, "default_sort": result.sort})
    dest = f"{session.tracking_repo} (researches/{args.slug}/config.yml)" if session.tracking_repo else "el almacén local"
    desc = f"Guardar la investigación «{args.slug}» en {dest}"
    session.pending = PendingAction("save_research", desc, config=cfg)
    return ToolResult(
        ok=True,
        summary=desc + " (pendiente de confirmación)",
        payload={"pending": True, "message": "Pide al usuario que confirme en la interfaz"},
    )


def update_now(session: Session, args: NoArgs) -> ToolResult:
    """Requiere session.tracking_repo. session.pending = PendingAction("update_now", ...). NO dispara nada."""
    from radar.agent.tools import PendingAction, ToolResult

    if not session.tracking_repo:
        return ToolResult.error("No hay repositorio de seguimiento configurado (tracking_repo)")
    desc = f"Disparar ahora el workflow de actualización de {session.tracking_repo}"
    session.pending = PendingAction("update_now", desc)
    return ToolResult(
        ok=True,
        summary=desc + " (pendiente de confirmación)",
        payload={"pending": True, "message": "Pide al usuario que confirme en la interfaz"},
    )
