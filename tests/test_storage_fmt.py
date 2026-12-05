from datetime import date

import pytest

from radar import fmt
from radar.models import Change, MetricsRecord, ResearchConfig
from radar.storage import Store
from tests.helpers import NOW, row


def rec(repo: str, week: str = "2026-W49", s30: int = 1) -> MetricsRecord:
    return MetricsRecord(
        repo=repo,
        week=week,
        stars_30d=s30,
        accel_rel=None,
        dependents=None,
        last_commit=date(2026, 12, 1),
        created=date(2024, 1, 1),
        stars_total=5,
        measured_at=NOW,
    )


def test_week_upsert_and_load(tmp_path):
    s = Store(tmp_path)
    s.upsert_week("2026-W49", [rec("A/b"), rec("c/d")])
    s.upsert_week("2026-W49", [rec("a/b", s30=9)])
    w = s.load_week("2026-W49")
    assert set(w) == {"a/b", "c/d"} and w["a/b"].stars_30d == 9
    assert s.list_weeks() == ["2026-W49"]


def test_config_roundtrip_and_slug_guard(tmp_path):
    s = Store(tmp_path)
    cfg = ResearchConfig(slug="llm-eval", request="x", queries=["q"])
    s.save_config(cfg)
    assert s.load_config("llm-eval") == cfg
    assert s.list_researches() == ["llm-eval"]
    with pytest.raises(ValueError):
        s.load_config("../etc")


def test_changes_dedup(tmp_path):
    s = Store(tmp_path)
    c = Change(research="x", week="2026-W49", kind="entrada", repo="a/b")
    s.append_changes("2026-12", [c])
    s.append_changes("2026-12", [c])
    assert len(s.load_changes("2026-12")) == 1


def test_requirement_keys_validated():
    with pytest.raises(ValueError):
        ResearchConfig(slug="x", request="x", queries=["q"], requirements=["rm -rf"])
    assert ResearchConfig(slug="x", request="x", queries=["q"], requirements=["python>=3.12"]).requirements


def test_fmt_values():
    r = row("a/b", s30=540, accel=0.75, deps=None, caf=2)
    assert fmt.stars30(r.stars) == "+540"
    assert fmt.accel(r.stars) == "+0.75"
    assert fmt.dependents(r.dependents) == "sin paquete"
    assert fmt.caf(r.caf) == "2"
    assert fmt.accel(row("n/n", accel=None).stars) == "— (repo nuevo)"
    assert fmt.license_label("NOASSERTION") == "otra licencia"
    assert fmt.ago(date(2026, 12, 2), date(2026, 12, 5)) == "hace 3 días"
