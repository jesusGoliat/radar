"""Feed Atom 1.0 (`feed.xml`): mismo contenido y mismo saneamiento que el issue semanal (`notify.render_issue`).

El XML se genera con ElementTree (escapa todo el texto); nunca se concatena texto de terceros."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import defaultdict

from radar.models import SLUG_RE, Change, ResearchResult
from radar.notify import render_issue
from radar.storage import Store

ATOM_NS = "http://www.w3.org/2005/Atom"
MAX_ENTRIES = 50


def _sub(parent: ET.Element, tag: str, text: str | None = None, **attrs: str) -> ET.Element:
    el = ET.SubElement(parent, f"{{{ATOM_NS}}}{tag}", attrs)
    if text is not None:
        el.text = text
    return el


def build_feed(store: Store, site_url: str, now_iso: str) -> str:
    """XML Atom con una entrada por (investigación, semana) con novedades; más recientes primero, máx. 50."""
    base = site_url.rstrip("/")
    prefix = f"{base}/" if base else ""
    results: dict[str, ResearchResult] = {}
    for slug in store.list_researches():
        if not SLUG_RE.match(slug):
            continue
        res = store.load_result(slug)
        if res is not None and res.config.slug == slug:
            results[slug] = res
    groups: dict[tuple[str, str], list[Change]] = defaultdict(list)
    for c in store.all_changes():
        if c.research in results:
            groups[(c.research, c.week)].append(c)

    ET.register_namespace("", ATOM_NS)
    feed = ET.Element(f"{{{ATOM_NS}}}feed")
    _sub(feed, "title", "Radar · novedades semanales")
    _sub(feed, "id", "tag:radar,feed")
    _sub(feed, "updated", now_iso)
    _sub(feed, "link", rel="self", type="application/atom+xml", href=f"{prefix}feed.xml")
    _sub(feed, "link", rel="alternate", type="text/html", href=f"{prefix}index.html" if prefix else "index.html")
    _sub(_sub(feed, "author"), "name", "Radar")

    for (slug, week), changes in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[0][0]), reverse=True)[:MAX_ENTRIES]:
        res = results[slug]
        dash = f"{prefix}{slug}/"
        rendered = render_issue(res.model_copy(update={"week": week}), changes, dashboard_url=dash)
        if rendered is None:
            continue
        title, body = rendered
        entry = _sub(feed, "entry")
        _sub(entry, "title", title)
        _sub(entry, "id", f"tag:radar,{slug},{week}")
        _sub(entry, "updated", now_iso)
        _sub(entry, "link", rel="alternate", type="text/html", href=dash)
        _sub(entry, "content", body, type="text")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(feed, encoding="unicode") + "\n"
