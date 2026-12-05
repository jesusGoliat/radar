"""Almacenamiento en disco con la estructura de la rama `data` (sección 11.1).

<root>/repos/<owner>__<repo>/stars.json     respuestas crudas de stargazers/history (StarHistory)
<root>/repos/<owner>__<repo>/card.json      ficha del LLM (CardRecord)
<root>/weeks/<YYYY-Www>.jsonl               MetricsRecord, una línea por repo y semana
<root>/researches/<slug>/config.yml         configuración (en mi-radar vive en `main`; aquí se copia)
<root>/researches/<slug>/candidates.jsonl   candidatos y su origen
<root>/researches/<slug>/result.json        última investigación completa (sin series diarias)
<root>/researches/<slug>/report.md
<root>/changes/<YYYY-MM>.jsonl              novedades
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from radar.models import (
    SLUG_RE,
    CardRecord,
    Change,
    MetricsRecord,
    ResearchConfig,
    ResearchResult,
    StarHistory,
    repo_dir_name,
)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _dump(model: BaseModel) -> str:
    return model.model_dump_json(exclude_none=False)


def _slug_dir(root: Path, slug: str) -> Path:
    if not SLUG_RE.match(slug):
        raise ValueError("slug inválido")
    return root / "researches" / slug


class Store:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    # ------------------------------------------------------------------ por repo
    def repo_dir(self, repo: str) -> Path:
        return self.root / "repos" / repo_dir_name(repo)

    def load_stars(self, repo: str) -> StarHistory | None:
        p = self.repo_dir(repo) / "stars.json"
        if not p.is_file():
            return None
        try:
            return StarHistory.model_validate_json(p.read_text(encoding="utf-8"))
        except ValidationError:
            return None

    def save_stars(self, history: StarHistory) -> None:
        _write_text(self.repo_dir(history.repo) / "stars.json", _dump(history))

    def card_path(self, repo: str) -> Path:
        return self.repo_dir(repo) / "card.json"

    def load_card(self, repo: str) -> CardRecord | None:
        p = self.card_path(repo)
        if not p.is_file():
            return None
        try:
            return CardRecord.model_validate_json(p.read_text(encoding="utf-8"))
        except ValidationError:
            return None

    def save_card(self, record: CardRecord) -> None:
        _write_text(self.card_path(record.repo), _dump(record))

    # ------------------------------------------------------------------ semanas
    def week_path(self, week: str) -> Path:
        return self.root / "weeks" / f"{week}.jsonl"

    def load_week(self, week: str) -> dict[str, MetricsRecord]:
        p = self.week_path(week)
        out: dict[str, MetricsRecord] = {}
        if not p.is_file():
            return out
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = MetricsRecord.model_validate_json(line)
            except ValidationError:
                continue
            out[rec.repo.lower()] = rec
        return out

    def upsert_week(self, week: str, records: Iterable[MetricsRecord]) -> None:
        current = self.load_week(week)
        for r in records:
            current[r.repo.lower()] = r
        lines = [_dump(current[k]) for k in sorted(current)]
        _write_text(self.week_path(week), "\n".join(lines) + ("\n" if lines else ""))

    def list_weeks(self) -> list[str]:
        d = self.root / "weeks"
        return sorted(p.stem for p in d.glob("*.jsonl")) if d.is_dir() else []

    # ------------------------------------------------------------------ investigaciones
    def save_config(self, cfg: ResearchConfig) -> Path:
        p = _slug_dir(self.root, cfg.slug) / "config.yml"
        _write_text(p, yaml.safe_dump(cfg.model_dump(mode="json"), allow_unicode=True, sort_keys=False))
        return p

    def load_config(self, slug: str) -> ResearchConfig | None:
        p = _slug_dir(self.root, slug) / "config.yml"
        if not p.is_file():
            return None
        return ResearchConfig.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")))

    def list_researches(self) -> list[str]:
        d = self.root / "researches"
        return sorted(p.name for p in d.iterdir() if p.is_dir() and SLUG_RE.match(p.name)) if d.is_dir() else []

    def save_candidates(self, slug: str, rows: list[dict[str, Any]]) -> None:
        text = "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows)
        _write_text(_slug_dir(self.root, slug) / "candidates.jsonl", text + ("\n" if rows else ""))

    def load_candidates(self, slug: str) -> list[dict[str, Any]]:
        p = _slug_dir(self.root, slug) / "candidates.jsonl"
        if not p.is_file():
            return []
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]

    def save_result(self, result: ResearchResult) -> None:
        slim = result.model_copy(deep=True)
        for row in slim.rows:
            if row.stars is not None:
                row.stars.daily_365 = []
        _write_text(_slug_dir(self.root, result.config.slug) / "result.json", _dump(slim))

    def load_result(self, slug: str) -> ResearchResult | None:
        p = _slug_dir(self.root, slug) / "result.json"
        if not p.is_file():
            return None
        try:
            return ResearchResult.model_validate_json(p.read_text(encoding="utf-8"))
        except ValidationError:
            return None

    def save_report(self, slug: str, markdown: str) -> Path:
        p = _slug_dir(self.root, slug) / "report.md"
        _write_text(p, markdown)
        return p

    # ------------------------------------------------------------------ novedades
    def append_changes(self, month: str, changes: list[Change]) -> None:
        if not changes:
            return
        p = self.root / "changes" / f"{month}.jsonl"
        existing = p.read_text(encoding="utf-8") if p.is_file() else ""
        keys = {(c.research, c.week, c.kind, c.repo) for c in self.load_changes(month)}
        new = [c for c in changes if (c.research, c.week, c.kind, c.repo) not in keys]
        if new:
            _write_text(p, existing + "".join(_dump(c) + "\n" for c in new))

    def load_changes(self, month: str) -> list[Change]:
        p = self.root / "changes" / f"{month}.jsonl"
        if not p.is_file():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                out.append(Change.model_validate_json(line))
            except ValidationError:
                continue
        return out

    def all_changes(self) -> list[Change]:
        d = self.root / "changes"
        out: list[Change] = []
        if d.is_dir():
            for p in sorted(d.glob("*.jsonl")):
                out.extend(self.load_changes(p.stem))
        return out

    # ------------------------------------------------------------------ consumo de API
    def add_usage(self, week: str, usage: dict[str, int]) -> None:
        """Suma el consumo de una corrida al de la semana (`usage/<semana>.json`)."""
        p = self.root / "usage" / f"{week}.json"
        current: dict[str, int] = {}
        if p.is_file():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                current = {str(k): int(v) for k, v in raw.items()}
            except (ValueError, AttributeError):
                current = {}
        for k, v in usage.items():
            current[k] = current.get(k, 0) + int(v)
        _write_text(p, json.dumps(current, sort_keys=True))

    def load_usage(self, week: str) -> dict[str, int]:
        p = self.root / "usage" / f"{week}.json"
        if not p.is_file():
            return {}
        return {str(k): int(v) for k, v in json.loads(p.read_text(encoding="utf-8")).items()}
