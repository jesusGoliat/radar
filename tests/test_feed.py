import xml.etree.ElementTree as ET
from pathlib import Path

from radar.models import Change, ResearchConfig, ResearchResult
from radar.site import build_site
from radar.site.feed import ATOM_NS, MAX_ENTRIES, build_feed
from radar.storage import Store
from tests.helpers import NOW, row

NOW_ISO = "2026-12-05T12:00:00+00:00"
NS = {"a": ATOM_NS}
EVIL = "<script>alert(1)</script> @user #12"


def make_store(root: Path, changes: list[Change]) -> Store:
    store = Store(root)
    cfg = ResearchConfig(slug="demo", request="x", queries=["q"])
    store.save_config(cfg)
    store.save_result(
        ResearchResult(
            config=cfg,
            week="2026-W49",
            generated_at=NOW,
            funnel={},
            dropped={},
            rows=[row("o/new", s30=7, deps=3)],
            sort="stars_30d",
        )
    )
    if changes:
        store.append_changes("2026-12", changes)
    return store


def test_feed_entries_per_week(tmp_path: Path) -> None:
    ch = [
        Change(research="demo", week="2026-W49", kind="entrada", repo="o/new"),
        Change(research="demo", week="2026-W48", kind="salida", repo="o/old", reason="archivado"),
    ]
    xml = build_feed(make_store(tmp_path, ch), "https://x.github.io/radar/", NOW_ISO)
    root = ET.fromstring(xml)
    assert root.tag == f"{{{ATOM_NS}}}feed"
    entries = root.findall("a:entry", NS)
    assert [e.findtext("a:id", namespaces=NS) for e in entries] == ["tag:radar,demo,2026-W49", "tag:radar,demo,2026-W48"]
    first = entries[0]
    assert first.findtext("a:updated", namespaces=NS) == NOW_ISO
    assert first.find("a:content", NS).get("type") == "text"  # type: ignore[union-attr]
    assert "`o/new`" in (first.findtext("a:content", namespaces=NS) or "")
    assert first.find("a:link", NS).get("href") == "https://x.github.io/radar/demo/"  # type: ignore[union-attr]
    assert "Semana" not in xml and len(entries) <= MAX_ENTRIES


def test_feed_relative_links(tmp_path: Path) -> None:
    ch = [Change(research="demo", week="2026-W49", kind="entrada", repo="o/new")]
    root = ET.fromstring(build_feed(make_store(tmp_path, ch), "", NOW_ISO))
    assert root.find("a:entry/a:link", NS).get("href") == "demo/"  # type: ignore[union-attr]


def test_feed_sanitizes_text(tmp_path: Path) -> None:
    ch = [Change(research="demo", week="2026-W49", kind="salida", repo="o/old", reason=EVIL)]
    xml = build_feed(make_store(tmp_path, ch), "", NOW_ISO)
    assert "<script>" not in xml
    content = ET.fromstring(xml).findtext("a:entry/a:content", namespaces=NS) or ""
    assert "<script" not in content and "@user" not in content and "#12" not in content


def test_feed_without_changes(tmp_path: Path) -> None:
    root = ET.fromstring(build_feed(make_store(tmp_path, []), "", NOW_ISO))
    assert root.findall("a:entry", NS) == []
    assert root.findtext("a:updated", namespaces=NS) == NOW_ISO


def test_build_site_writes_feed(tmp_path: Path) -> None:
    ch = [Change(research="demo", week="2026-W49", kind="entrada", repo="o/new")]
    out = tmp_path / "out"
    build_site(make_store(tmp_path / "s", ch), out, now_iso=NOW_ISO)
    assert ET.parse(out / "feed.xml").getroot().tag == f"{{{ATOM_NS}}}feed"
    assert 'rel="alternate" type="application/atom+xml" href="feed.xml"' in (out / "index.html").read_text()
    assert 'href="../feed.xml"' in (out / "demo/index.html").read_text()
    assert 'href="../../feed.xml"' in (out / "repos/o__new/index.html").read_text()
