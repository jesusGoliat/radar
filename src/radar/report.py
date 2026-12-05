"""Informe Markdown de una investigación (v0.1)."""

from __future__ import annotations

from radar import fmt
from radar.models import ResearchResult
from radar.sorting import SORT_LABELS

DROP_LABELS = {
    "archived": "archivados",
    "fork": "forks",
    "no_license": "sin licencia",
    "inactive": "sin push en el plazo",
    "min_stars": "bajo el mínimo de estrellas",
    "tutorial": "tutoriales, cursos o demos",
    "awesome_list": "listas awesome (usadas como fuente)",
    "not_found": "no encontrados",
    "requirements": "no cumplen requisitos",
}


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render(result: ResearchResult) -> str:
    cfg = result.config
    today = result.generated_at.date()
    out: list[str] = []
    out.append(f"# Radar · {cfg.slug} · {result.week}")
    out.append("")
    out.append(f"**Petición:** {_cell(cfg.request)}")
    out.append("")
    out.append("**Consultas:** " + " · ".join(f"`{q}`" for q in cfg.queries))
    out.append("")
    f = result.funnel
    dropped = ", ".join(f"{n} {DROP_LABELS.get(k, k)}" for k, n in sorted(result.dropped.items()) if n)
    out.append(
        f"**Selecciones aplicadas:** {f.get('search', 0)} repos de búsqueda + {f.get('awesome', 0)} de listas awesome "
        f"→ {f.get('dedup', 0)} tras deduplicar → {f.get('filtered', 0)} tras filtros"
        + (f" (descartados: {dropped})" if dropped else "")
        + f". Solo los {f.get('finalists', 0)} primeros según «{SORT_LABELS[result.sort]}» tienen CAF, requisitos y ficha."
        f" Filtros: ≥ {cfg.filters.min_stars} estrellas, push en los últimos {cfg.filters.pushed_within_days} días."
    )
    out.append("")
    out.append(f"Orden: **{SORT_LABELS[result.sort]}** descendente. Repos sin commits en 90 días al final.")
    out.append("")
    out.append(
        "| # | Repo | Estrellas 30 d | Aceleración rel. | Dependientes | CAF | Último commit | Estrellas | Licencia | Lenguaje |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    for i, r in enumerate(result.rows, 1):
        name = f"`{r.repo}`" + (" *(sin commits en 90 días)*" if r.inactive_90d else "")
        out.append(
            "| "
            + " | ".join(
                _cell(x)
                for x in (
                    str(i),
                    name,
                    fmt.stars30(r.stars),
                    fmt.accel(r.stars),
                    fmt.dependents(r.dependents),
                    fmt.caf(r.caf),
                    fmt.ago(r.meta.last_commit or r.meta.pushed_at, today),
                    f"{r.meta.stars_total:,}",
                    fmt.license_label(r.meta.license_spdx),
                    r.meta.language or "—",
                )
            )
            + " |"
        )
    out.append("")
    out.append("## Fichas de los finalistas (resumen del README hecho por el LLM; no son métricas)")
    out.append("")
    for r in result.rows:
        if not r.finalist:
            continue
        out.append(f"### `{r.repo}`")
        if r.card and r.card.status == "ok" and r.card.card:
            c = r.card.card
            out.append(f"- **Qué es:** {_cell(c.que_es)}")
            if c.para_que_sirve:
                out.append("- **Para qué sirve:** " + "; ".join(_cell(x) for x in c.para_que_sirve))
            out.append(f"- **Categoría (según el README):** {_cell(c.categoria)}")
        else:
            out.append(f"- Ficha: {r.card.status if r.card else 'no generada'}")
        out.append(f"- Requisitos: {fmt.requirements(r)}")
        out.append(
            f"- Edad: {fmt.age(r.meta.created_at, today)} · repos dependientes: "
            f"{r.dependents.repos if r.dependents and r.dependents.repos is not None else '—'}"
        )
        out.append("")
    if result.api_usage:
        out.append("## Consumo de API")
        out.append("")
        out.append(", ".join(f"{k}: {v}" for k, v in sorted(result.api_usage.items())))
        out.append("")
    return "\n".join(out)
