"""Constructores de datos de prueba."""

from __future__ import annotations

from datetime import UTC, date, datetime

from radar.models import CAFResult, Dependents, RepoMeta, RepoRow, StarMetrics

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def meta(
    name: str = "o/r",
    *,
    stars: int = 100,
    last: datetime | None = NOW,
    lang: str | None = "Python",
    created: datetime = datetime(2024, 1, 1, tzinfo=UTC),
    license: str | None = "MIT",
    **kw: object,
) -> RepoMeta:
    base: dict[str, object] = dict(
        name_with_owner=name,
        is_archived=False,
        is_fork=False,
        created_at=created,
        pushed_at=last or NOW,
        stars_total=stars,
        license_spdx=license,
        language=lang,
        last_commit=last,
        description="",
        topics=[],
    )
    base.update(kw)
    return RepoMeta.model_validate(base)


def row(
    name: str,
    *,
    s30: int | None = 10,
    accel: float | None = 0.0,
    deps: int | None = None,
    caf: int | None = None,
    inactive: bool = False,
    stars: int = 100,
) -> RepoRow:
    sm = (
        None
        if s30 is None
        else StarMetrics(
            stars_30d=s30,
            e90=0,
            e180=0,
            e365=0,
            accel_abs=accel,
            accel_rel=accel,
            flags=[] if accel is not None else ["repo_nuevo"],
        )
    )
    return RepoRow(
        repo=name,
        meta=meta(name, stars=stars),
        sources=["search:x"],
        stars=sm,
        dependents=Dependents(packages=deps, repos=None, ecosystem="pypi" if deps is not None else None, fetched=date(2026, 12, 5)),
        caf=CAFResult(value=caf, truncated=False) if caf is not None else None,
        inactive_90d=inactive,
    )
