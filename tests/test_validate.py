from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import pytest

from radar import validate
from radar.models import (
    CardRecord,
    Change,
    Dependents,
    MetricsRecord,
    ResearchConfig,
    ResearchResult,
    StarHistory,
    WeekStars,
)
from radar.storage import Store
from radar.validate import ArtifactError, copy_validated, validate_tree
from tests.helpers import NOW, row


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "art"
    st = Store(root)
    st.save_stars(
        StarHistory(
            repo="Owner/Repo",
            fetched_at=NOW,
            weeks=[WeekStars(week=1_700_000_000, total=7, days=[1] * 7)],
            complete=True,
        )
    )
    st.save_card(CardRecord(repo="Owner/Repo", status="pendiente", prompt_version="v1", model="m", created=NOW))
    st.upsert_week(
        "2026-W49",
        [
            MetricsRecord(
                repo="Owner/Repo",
                week="2026-W49",
                stars_30d=5,
                accel_rel=None,
                dependents=Dependents(packages=1, repos=None, ecosystem=None, fetched=date(2026, 12, 5)),
                last_commit=None,
                created=date(2024, 1, 1),
                stars_total=10,
                measured_at=NOW,
            )
        ],
    )
    cfg = ResearchConfig(slug="llm-eval", request="x", queries=["q"])
    st.save_config(cfg)
    st.save_candidates("llm-eval", [{"repo": "Owner/Repo", "sources": ["search:q"]}])
    st.save_result(
        ResearchResult(
            config=cfg, week="2026-W49", generated_at=NOW, funnel={}, dropped={}, rows=[row("owner/repo")], sort="stars_30d"
        )
    )
    st.save_report("llm-eval", "# Informe\n")
    st.append_changes("2026-12", [Change(research="llm-eval", week="2026-W49", kind="entrada", repo="owner/repo", after=3)])
    (root / "usage").mkdir()
    (root / "usage" / "2026-W49.json").write_text(json.dumps({"core": 10, "search": 2}))
    return root


def test_valid_tree_and_copy(tree: Path, tmp_path: Path) -> None:
    files = validate_tree(tree)
    posix = {f.as_posix() for f in files}
    assert "repos/owner__repo/stars.json" in posix and "usage/2026-W49.json" in posix and "changes/2026-12.jsonl" in posix
    assert len(files) == 9
    assert files == sorted(files)
    dst = tmp_path / "out"
    copied = copy_validated(tree, dst)
    assert copied == files
    for f in files:
        assert (dst / f).read_bytes() == (tree / f).read_bytes()


def test_empty_tree(tmp_path: Path) -> None:
    assert validate_tree(tmp_path) == []


def fails(root: Path, match: str) -> None:
    with pytest.raises(ArtifactError, match=match):
        validate_tree(root)


def test_disallowed_path(tree: Path) -> None:
    (tree / "repos" / "owner__repo" / "evil.sh").write_text("rm -rf /")
    fails(tree, "evil.sh")


def test_dotdot_name(tree: Path) -> None:
    (tree / "weeks" / "..2026-W50.jsonl").write_text("")
    fails(tree, r"\.\.2026-W50")


def test_symlink(tree: Path, tmp_path: Path) -> None:
    target = tmp_path / "secret.txt"
    target.write_text("s")
    os.symlink(target, tree / "researches" / "llm-eval" / "report.md.bak")
    fails(tree, "no es archivo regular")


def test_symlink_replacing_allowed_file(tree: Path, tmp_path: Path) -> None:
    target = tmp_path / "x.md"
    target.write_text("x")
    p = tree / "researches" / "llm-eval" / "report.md"
    p.unlink()
    os.symlink(target, p)
    fails(tree, "report.md")


def test_size_exceeded(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    patched = dict(validate.ALLOWED)
    pat = r"researches/[a-z0-9-]{1,50}/report\.md"
    patched[pat] = (3, "report")
    monkeypatch.setattr(validate, "ALLOWED", patched)
    fails(tree, "tamaño")


def test_too_many_files_and_total(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(validate, "MAX_FILES", 2)
    fails(tree, "demasiados")
    monkeypatch.setattr(validate, "MAX_FILES", 100)
    monkeypatch.setattr(validate, "MAX_TOTAL", 10)
    fails(tree, "total")


def test_invalid_json(tree: Path) -> None:
    (tree / "repos" / "owner__repo" / "stars.json").write_text("{not json SECRETVALUE")
    with pytest.raises(ArtifactError) as e:
        validate_tree(tree)
    assert "stars.json" in str(e.value) and "SECRETVALUE" not in str(e.value)


def test_week_mismatch(tree: Path) -> None:
    src = tree / "weeks" / "2026-W49.jsonl"
    (tree / "weeks" / "2026-W50.jsonl").write_text(src.read_text())
    fails(tree, "2026-W50.jsonl")


def test_config_slug_mismatch(tree: Path) -> None:
    d = tree / "researches" / "otro"
    d.mkdir()
    (d / "config.yml").write_text((tree / "researches" / "llm-eval" / "config.yml").read_text())
    fails(tree, "otro/config.yml")


def test_result_slug_mismatch(tree: Path) -> None:
    d = tree / "researches" / "otro"
    d.mkdir()
    (d / "result.json").write_text((tree / "researches" / "llm-eval" / "result.json").read_text())
    fails(tree, "otro/result.json")


def test_uppercase_repo_dir(tree: Path) -> None:
    (tree / "repos" / "owner__repo").rename(tree / "repos" / "Owner__Repo")
    fails(tree, "Owner__Repo")


def test_bad_candidates(tree: Path) -> None:
    p = tree / "researches" / "llm-eval" / "candidates.jsonl"
    p.write_text(json.dumps({"repo": "bad name", "sources": []}) + "\n")
    fails(tree, "candidates")
    p.write_text(json.dumps({"repo": "o/r", "sources": [1]}) + "\n")
    fails(tree, "candidates")


def test_report_null_byte_and_bad_utf8(tree: Path) -> None:
    p = tree / "researches" / "llm-eval" / "report.md"
    p.write_bytes(b"ab\x00c")
    fails(tree, "report.md")
    p.write_bytes(b"\xff\xfe")
    fails(tree, "report.md")


def test_bad_usage_and_changes(tree: Path) -> None:
    u = tree / "usage" / "2026-W49.json"
    u.write_text(json.dumps({"core": "x"}))
    fails(tree, "usage")
    u.write_text(json.dumps({"core": True}))
    fails(tree, "usage")
    u.write_text("[1]")
    fails(tree, "usage")
    u.write_text("{}")
    (tree / "changes" / "2026-12.jsonl").write_text('{"kind": "x"}\n')
    fails(tree, "changes")


def test_card_invalid(tree: Path) -> None:
    (tree / "repos" / "owner__repo" / "card.json").write_text("{}")
    fails(tree, "card.json")


def test_copy_validated_does_not_copy_on_failure(tree: Path, tmp_path: Path) -> None:
    (tree / "junk.txt").write_text("x")
    dst = tmp_path / "out"
    with pytest.raises(ArtifactError):
        copy_validated(tree, dst)
    assert not dst.exists()
