import re
from datetime import date
from importlib import resources
from pathlib import Path

import pytest
from markupsafe import escape

from radar.models import (
    CAFRecord,
    Card,
    CardRecord,
    Change,
    Dependents,
    MetricsRecord,
    ResearchConfig,
    ResearchResult,
    StarHistory,
    WeekStars,
)
from radar.site import CSP, METRIC_PAGES, build_site, sparkline_svg
from radar.storage import Store
from tests.helpers import NOW, meta, row

XSS = "<script>alert(1)</script>"
IMG = "<img src=x onerror=alert(2)>"


def make_store(root: Path) -> Store:
    store = Store(root)
    a = row("o/active", s30=50, accel=0.4, deps=12, caf=2, stars=900)
    a.finalist = True
    a.meta = meta("o/active", stars=900, description=XSS)
    a.card = CardRecord(
        repo="o/active",
        status="ok",
        card=Card(que_es=IMG, para_que_sirve=[IMG], categoria="x", es_tutorial=False, es_lista_awesome=False),
        prompt_version="v1",
        model="m",
        created=NOW,
    )
    nopkg = row("o/nopkg", s30=20, accel=0.1, deps=None, stars=500)
    new = row("o/newrepo", s30=5, accel=None, deps=3, stars=40)
    dead = row("o/dead", s30=90, accel=0.2, deps=7, inactive=True, stars=2000)
    cfg = ResearchConfig(slug="demo", request=f"buscar {XSS}", queries=["q"])
    result = ResearchResult(
        config=cfg,
        week="2026-W49",
        generated_at=NOW,
        funnel={"search": 10, "awesome": 2, "dedup": 11, "filtered": 4, "finalists": 30},
        dropped={"archived": 3, "fork": 4},
        rows=[dead, a, nopkg, new],  # la inactiva viene primero a propósito
        sort="stars_30d",
    )
    store.save_config(cfg)
    store.save_result(result)
    days = [0, 1, 2, 3, 4, 5, 6]
    store.save_stars(
        StarHistory(
            repo="o/active",
            fetched_at=NOW,
            weeks=[WeekStars(week=1_764_460_800 - 604_800 * i, total=10 * i, days=days) for i in range(60)],
            complete=False,
        )
    )
    for w, s30 in (("2026-W48", 40), ("2026-W49", 50)):
        store.upsert_week(
            w,
            [
                MetricsRecord(
                    repo="o/active",
                    week=w,
                    stars_30d=s30,
                    accel_rel=0.4,
                    dependents=Dependents(
                        packages=12, repos=99, ecosystem="pypi", package_name="active", fetched=date(2026, 12, 5)
                    ),
                    caf=CAFRecord(value=2, truncated=True),
                    last_commit=date(2026, 12, 1),
                    created=date(2024, 1, 1),
                    stars_total=900,
                    measured_at=NOW,
                )
            ],
        )
    store.append_changes(
        "2026-12",
        [Change(research="demo", week="2026-W49", kind="stars_30d", repo="o/active", before=40, after=50, rel=0.25)],
    )
    return store


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("s")
    out = base / "out"
    build_site(make_store(base / "store"), out, now_iso="2026-12-05T12:00:00+00:00")
    return out


def pages(site: Path) -> list[Path]:
    return sorted(site.rglob("*.html"))


def test_expected_files(site: Path) -> None:
    for rel in ("index.html", "demo/index.html", "repos/o__active/index.html", "repos/o__dead/index.html", ".nojekyll"):
        assert (site / rel).exists(), rel
    for k in METRIC_PAGES:
        assert (site / "como-se-calcula" / f"{k}.html").exists()
    assert (site / "static/sort.js").exists() and (site / "static/style.css").exists()


def test_csp_everywhere_and_no_inline_script_or_style(site: Path) -> None:
    for p in pages(site):
        t = p.read_text(encoding="utf-8")
        assert f'<meta http-equiv="Content-Security-Policy" content="{escape(CSP)}">' in t, p
        for m in re.finditer(r"<script\b[^>]*>", t):
            assert re.fullmatch(r'<script src="(\.\./)*static/sort\.js">', m.group(0)), (p, m.group(0))
        assert "<script>" not in t and " style=" not in t and "<style" not in t


def test_no_remote_resources_and_external_links(site: Path) -> None:
    for p in pages(site):
        t = p.read_text(encoding="utf-8")
        for tag in re.findall(r"<(?:link|script|img|iframe|source)\b[^>]*>", t):
            assert "http://" not in tag and "https://" not in tag, (p, tag)
        for tag in re.findall(r"<a\b[^>]*>", t):
            m = re.search(r'href="([^"]*)"', tag)
            assert m
            href = m.group(1)
            if href.startswith("http"):
                assert href.startswith("https://github.com/")
                assert 'rel="noopener noreferrer"' in tag


def test_internal_links_relative_and_resolve(site: Path) -> None:
    for p in pages(site):
        t = p.read_text(encoding="utf-8")
        for href in re.findall(r'(?:href|src)="([^"]+)"', t):
            if href.startswith("https://github.com/"):
                continue
            assert not href.startswith(("/", "http", "//")), (p, href)
            assert (p.parent / href).exists(), (p, href)


def test_malicious_payloads_escaped(site: Path) -> None:
    for rel in ("demo/index.html", "repos/o__active/index.html", "index.html"):
        t = (site / rel).read_text(encoding="utf-8")
        assert "<script>alert" not in t and "<img" not in t
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in (site / "demo/index.html").read_text(encoding="utf-8")
    assert "&lt;img src=x onerror=alert(2)&gt;" in (site / "repos/o__active/index.html").read_text(encoding="utf-8")


def test_inactive_row_last_and_classed(site: Path) -> None:
    t = (site / "demo/index.html").read_text(encoding="utf-8")
    trs = re.findall(r"<tr(?: class=\"inactive\")?>.*?</tr>", t, flags=re.S)[1:]
    assert len(trs) == 4
    assert 'class="inactive"' in trs[-1] and "o/dead" in trs[-1] and "sin commits en 90 días" in trs[-1]
    assert all("inactive" not in x for x in trs[:-1])
    assert "sin paquete" in t and "repo nuevo" in t


def test_headers_link_to_help_and_content(site: Path) -> None:
    t = (site / "demo/index.html").read_text(encoding="utf-8")
    for k in METRIC_PAGES:
        assert f'href="../como-se-calcula/{k}.html"' in t
    assert "Selecciones aplicadas" in t and "3 archivados" in t and "Novedades recientes" in t and "stars_30d" in t
    assert "<button" in t and 'class="sortable"' in t and 'data-value="50.0"' in t
    h = (site / "como-se-calcula/accel_rel.html").read_text(encoding="utf-8")
    assert "a_rel = a / max(m365, 0.1)" in h and "historia parcial" in h


def test_repo_page(site: Path) -> None:
    t = (site / "repos/o__active/index.html").read_text(encoding="utf-8")
    assert "2026-W48" in t and "2026-W49" in t
    assert "ecosyste.ms" in t and "GitHub contributors" in t and "GraphQL" in t
    assert "generado por un LLM" in t and "lista truncada" in t


def test_sparkline() -> None:
    svg = sparkline_svg([0] * 365)
    assert len(re.search(r'points="([^"]*)"', svg).group(1).split()) == 365  # type: ignore[union-attr]
    assert "nan" not in svg and "inf" not in svg and "total 0" in svg
    svg2 = sparkline_svg(list(range(365)))
    assert "total 66430" in svg2 and "<script" not in svg2
    assert sparkline_svg([]).startswith("<svg")


def test_sparkline_in_page_has_365_points(site: Path) -> None:
    t = (site / "demo/index.html").read_text(encoding="utf-8")
    pts = re.findall(r'points="([^"]*)"', t)
    assert pts and all(len(p.split()) == 365 for p in pts)


def test_templates_packaged() -> None:
    root = resources.files("radar.site")
    for name in ("base", "index", "research", "repo", "metric"):
        assert root.joinpath("templates", f"{name}.html").is_file()
    assert root.joinpath("static", "sort.js").is_file() and root.joinpath("static", "style.css").is_file()
    assert len(root.joinpath("static", "sort.js").read_text(encoding="utf-8").splitlines()) <= 50


def test_empty_store(tmp_path: Path) -> None:
    out = tmp_path / "o"
    build_site(Store(tmp_path / "s"), out)
    assert "Todavía no hay" in (out / "index.html").read_text(encoding="utf-8")
