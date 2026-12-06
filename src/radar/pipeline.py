"""Pipeline determinista de una investigación (secciones 5, 7 y 11).

Lo usan la CLI, el workflow semanal y las herramientas del agente. El LLM solo interviene en las fichas.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from radar import cards as cards_mod
from radar import discovery, noise
from radar.http import EcosystemsClient, GitHubClient, RadarHTTPError
from radar.llm import LLM
from radar.metrics import caf as caf_mod
from radar.metrics import dependents as dep_mod
from radar.metrics import stars as stars_mod
from radar.models import (
    CAFRecord,
    CAFResult,
    Candidate,
    Dependents,
    MetricsRecord,
    RepoMeta,
    RepoRow,
    Requirements,
    ResearchConfig,
    ResearchResult,
    SortKey,
    StarMetrics,
    iso_week,
)
from radar.sorting import sort_rows
from radar.storage import Store

RequirementsFn = Callable[[GitHubClient, list[str], list[str]], dict[str, Requirements]]

INACTIVE_DAYS = 90  # ventana del check Maintained de OpenSSF (regla 7.6.3)
MAX_FINALIST_ROUNDS = 4


@dataclass
class Deps:
    gh: GitHubClient
    eco: EcosystemsClient
    store: Store
    now: datetime
    llm_cards: LLM | None = None
    requirements_fn: RequirementsFn | None = None
    concurrency: int = 4
    progress: Callable[[str], None] = field(default=lambda _msg: None)


# --------------------------------------------------------------------------- medición


def _previous_dependents(store: Store, week: str) -> dict[str, Dependents]:
    """Último valor guardado de dependientes por repo (para el respaldo si ecosyste.ms falla)."""
    out: dict[str, Dependents] = {}
    for w in store.list_weeks():
        if w >= week:
            continue
        for key, rec in store.load_week(w).items():
            if rec.dependents is not None:
                out[key] = rec.dependents
    return out


def measure_stars(deps: Deps, meta: RepoMeta, week: str) -> StarMetrics | None:
    repo = meta.name_with_owner
    cached = deps.store.load_stars(repo)
    try:
        if cached is not None and iso_week(cached.fetched_at) == week:
            hist = cached  # medido esta semana: se comparte entre investigaciones
        else:
            hist = stars_mod.fetch_history(deps.gh, repo, cached, now=deps.now)
            deps.store.save_stars(hist)
    except RadarHTTPError:
        if cached is None:
            return None
        hist = cached
    return stars_mod.compute(hist, meta.created_at, deps.now.date())


def measure_dependents(
    deps: Deps, meta: RepoMeta, this_week: dict[str, MetricsRecord], previous: dict[str, Dependents]
) -> Dependents | None:
    rec = this_week.get(meta.key)
    if rec is not None and rec.dependents is not None and not rec.dependents.stale:
        return rec.dependents
    return dep_mod.with_fallback(
        deps.eco,
        meta.name_with_owner,
        primary_language=meta.language,
        today=deps.now.date(),
        cached=previous.get(meta.key),
    )


def measure_all(deps: Deps, candidates: list[Candidate], week: str) -> list[RepoRow]:
    this_week = deps.store.load_week(week)
    previous = _previous_dependents(deps.store, week)
    inactive_before = deps.now - timedelta(days=INACTIVE_DAYS)

    def one(c: Candidate) -> RepoRow:
        assert c.meta is not None
        meta = c.meta
        s = measure_stars(deps, meta, week)
        d = measure_dependents(deps, meta, this_week, previous)
        last = meta.last_commit or meta.pushed_at
        return RepoRow(
            repo=meta.name_with_owner,
            meta=meta,
            sources=c.sources,
            stars=s,
            dependents=d,
            inactive_90d=last < inactive_before,
        )

    rows: list[RepoRow] = []
    total = len(candidates)
    step = 5 if total <= 100 else 10
    with ThreadPoolExecutor(max_workers=deps.concurrency) as pool:
        # pool.map entrega en orden en este hilo: progress nunca se llama desde un hilo del pool.
        for i, row in enumerate(pool.map(one, candidates), 1):
            rows.append(row)
            if i % step == 0 or i == total:
                deps.progress(f"Midiendo estrellas y dependientes: {i}/{total} repos")
    return rows


# --------------------------------------------------------------------------- finalistas


def _caf_for(deps: Deps, row: RepoRow, this_week: dict[str, MetricsRecord]) -> CAFResult | None:
    rec = this_week.get(row.repo.lower())
    if rec is not None and rec.caf is not None:
        return CAFResult(value=rec.caf.value, truncated=rec.caf.truncated)
    try:
        return caf_mod.fetch_caf(deps.gh, row.repo)
    except RadarHTTPError:
        return None


def _card_for(deps: Deps, row: RepoRow) -> cards_mod.CardRecord | None:
    cached = deps.store.load_card(row.repo)
    if deps.llm_cards is None:
        return cached
    rec = cards_mod.make_card(deps.llm_cards, deps.gh, row.repo, cached=cached, now=deps.now)
    if rec.status != "pendiente" or cached is None:
        deps.store.save_card(rec)
    return rec


def complete_finalists(
    deps: Deps,
    rows: list[RepoRow],
    cfg: ResearchConfig,
    sort: SortKey,
    week: str,
    ambiguous: set[str],
    dropped: dict[str, int],
) -> list[RepoRow]:
    """CAF, requisitos y ficha para los N primeros según `sort`. Los finalistas que la ficha marca como
    tutorial o lista (si eran ambiguos) o que no cumplen un requisito pedido salen y se rellena con los
    siguientes."""
    this_week = deps.store.load_week(week)
    done: set[str] = set()
    rows = sort_rows(rows, sort)
    for _round in range(MAX_FINALIST_ROUNDS):
        top = rows[: cfg.finalists]
        pending = [r for r in top if r.repo not in done]
        if not pending:
            break
        deps.progress(f"Finalistas: CAF y ficha del README 0/{len(pending)}")
        reqs: dict[str, Requirements] = {}
        if deps.requirements_fn is not None and cfg.requirements:
            try:
                reqs = deps.requirements_fn(deps.gh, [r.repo for r in pending], cfg.requirements)
            except RadarHTTPError:
                reqs = {}

        def work(row: RepoRow, reqs: dict[str, Requirements] = reqs) -> RepoRow:
            row.caf = _caf_for(deps, row, this_week)
            row.card = _card_for(deps, row)
            row.requirements = reqs.get(row.repo)
            row.finalist = True
            return row

        with ThreadPoolExecutor(max_workers=deps.concurrency) as pool:
            for i, _row in enumerate(pool.map(work, pending), 1):
                deps.progress(f"Finalistas: CAF y ficha del README {i}/{len(pending)}")
        done.update(r.repo for r in pending)

        removed: set[str] = set()
        for r in pending:
            card = r.card.card if r.card and r.card.status == "ok" else None
            if card is not None and r.repo.lower() in ambiguous:
                if card.es_lista_awesome:
                    removed.add(r.repo)
                    dropped["awesome_list"] = dropped.get("awesome_list", 0) + 1
                    continue
                if card.es_tutorial:
                    removed.add(r.repo)
                    dropped["tutorial"] = dropped.get("tutorial", 0) + 1
                    continue
            if r.requirements and any(v == "no cumple" for v in r.requirements.checks.values()):
                removed.add(r.repo)
                dropped["requirements"] = dropped.get("requirements", 0) + 1
        if not removed:
            break
        rows = [r for r in rows if r.repo not in removed]
    return rows


# --------------------------------------------------------------------------- orquestación


def to_record(row: RepoRow, week: str, now: datetime) -> MetricsRecord:
    return MetricsRecord(
        repo=row.repo,
        week=week,
        stars_30d=row.stars.stars_30d if row.stars else None,
        accel_rel=row.stars.accel_rel if row.stars else None,
        accel_flags=list(row.stars.flags) if row.stars else [],
        dependents=row.dependents,
        caf=CAFRecord(value=row.caf.value, truncated=row.caf.truncated) if row.caf else None,
        last_commit=(row.meta.last_commit or row.meta.pushed_at).date(),
        created=row.meta.created_at.date(),
        stars_total=row.meta.stars_total,
        license=row.meta.license_spdx,
        language=row.meta.language,
        measured_at=now,
    )


def run_research(cfg: ResearchConfig, deps: Deps, *, sort: SortKey | None = None, persist: bool = True) -> ResearchResult:
    """Ejecuta la investigación. Siempre guarda la caché compartida por repo y semana (stars.json, fichas,
    weeks/*.jsonl); con persist=False no guarda la investigación (config, candidatos, resultado): lo usa el chat
    antes de que el usuario confirme."""
    sort = sort or cfg.default_sort
    week = iso_week(deps.now)
    deps.progress(f"Buscando en GitHub con {len(cfg.queries)} consultas")
    disc = discovery.discover(
        deps.gh,
        cfg.queries,
        cfg.filters,
        now=deps.now,
        max_lists=cfg.awesome_lists.max_lists,
        max_repos_per_list=cfg.awesome_lists.max_repos_per_list,
    )
    filtered = noise.apply_filters(disc.candidates, cfg.filters, now=deps.now)
    dropped = {k: len(v) for k, v in filtered.dropped.items()}
    dropped_repos = {k: sorted(v) for k, v in filtered.dropped.items()}
    deps.progress(f"{len(filtered.kept)} candidatos tras filtros; midiendo estrellas y dependientes")
    deps.progress(f"Midiendo estrellas y dependientes: 0/{len(filtered.kept)} repos")
    rows = measure_all(deps, filtered.kept, week)
    ambiguous = {a.lower() for a in filtered.ambiguous}
    rows = complete_finalists(deps, rows, cfg, sort, week, ambiguous, dropped)
    rows = sort_rows(rows, sort)

    deps.store.upsert_week(week, [to_record(r, week, deps.now) for r in rows])
    if persist:
        deps.store.save_candidates(
            cfg.slug,
            [{"repo": r.repo, "sources": r.sources, "finalist": r.finalist, "week": week} for r in rows],
        )
    usage = deps.gh.usage.snapshot()
    usage.update({k: v for k, v in deps.eco.usage.snapshot().items()})
    funnel = {
        "search": disc.raw_counts.get("search", 0),
        "awesome": disc.raw_counts.get("awesome", 0),
        "dedup": disc.raw_counts.get("dedup", len(disc.candidates)),
        "filtered": len(rows),
        "finalists": sum(1 for r in rows if r.finalist),
    }
    result = ResearchResult(
        config=cfg,
        week=week,
        generated_at=deps.now,
        funnel=funnel,
        dropped=dropped,
        dropped_repos=dropped_repos,
        rows=rows,
        sort=sort,
        api_usage=usage,
    )
    if persist:
        deps.store.save_config(cfg)
        deps.store.save_result(result)
    return result
