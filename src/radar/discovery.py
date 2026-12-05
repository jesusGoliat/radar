"""Descubrimiento: Search API, listas awesome, GraphQL por lotes y deduplicación (sección 5)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from pydantic import ValidationError

from radar.http import GitHubClient, RadarHTTPError
from radar.models import Candidate, DiscoveryResult, Filters, RepoMeta, validate_repo_name

AWESOME_LINK_RE = re.compile(r"https?://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})")
NON_REPO_OWNERS = frozenset(
    {
        "topics",
        "sponsors",
        "orgs",
        "settings",
        "marketplace",
        "features",
        "collections",
        "about",
        "pricing",
        "login",
        "join",
        "apps",
        "site",
        "explore",
        "trending",
        "users",
    }
)
GRAPHQL_BATCH = 50
SEARCH_PER_PAGE = 100


MAX_QUERIES = 5
README_MAX_BYTES = 512 * 1024
_NOT_REPO_SEGMENTS = frozenset(
    {"issues", "blob", "wiki", "pull", "pulls", "releases", "discussions", "tree", "actions", "commit", "commits", "raw"}
)
_QUALIFIER_RES = {name: re.compile(rf"(?<!\S){name}:", re.IGNORECASE) for name in ("pushed", "stars", "archived", "fork")}
_META_FIELDS = """nameWithOwner isArchived isFork createdAt pushedAt stargazerCount description
  repositoryTopics(first: 10) { nodes { topic { name } } }
  licenseInfo { spdxId } primaryLanguage { name }
  defaultBranchRef { target { ... on Commit { history(first: 1) { nodes { committedDate } } } } }"""


def build_search_query(query: str, filters: Filters, *, now: datetime) -> str:
    """Añade a la consulta los calificadores que falten: `pushed:>=YYYY-MM-DD` (now - pushed_within_days),
    `stars:>=N`, `archived:false`, `fork:false`. No duplica un calificador que el usuario ya puso
    (p. ej. si la consulta ya tiene `stars:`, no se añade otro)."""
    pushed = (now - timedelta(days=filters.pushed_within_days)).date().isoformat()
    wanted = {
        "pushed": f"pushed:>={pushed}",
        "stars": f"stars:>={filters.min_stars}",
        "archived": "archived:false",
        "fork": "fork:false",
    }
    parts = [query.strip()]
    for name, qualifier in wanted.items():
        if not _QUALIFIER_RES[name].search(query):
            parts.append(qualifier)
    return " ".join(p for p in parts if p)


def _search_items(client: GitHubClient, queries: list[str], filters: Filters, *, now: datetime) -> dict[str, dict[str, Any]]:
    """{clave en minúsculas: {"name", "sources", "stars", "topics"}} en orden de aparición."""
    out: dict[str, dict[str, Any]] = {}
    for original in queries[:MAX_QUERIES]:
        q = build_search_query(original, filters, now=now)
        try:
            data = client.get_json("/search/repositories", params={"q": q, "per_page": SEARCH_PER_PAGE, "page": 1})
        except RadarHTTPError:
            continue
        items = data.get("items", []) if isinstance(data, dict) else []
        for it in items:
            name = it.get("full_name") if isinstance(it, dict) else None
            if not isinstance(name, str):
                continue
            entry = out.setdefault(
                name.lower(),
                {
                    "name": name,
                    "sources": [],
                    "stars": int(it.get("stargazers_count") or 0),
                    "topics": list(it.get("topics") or []),
                },
            )
            src = f"search:{original}"
            if src not in entry["sources"]:
                entry["sources"].append(src)
    return out


def search(client: GitHubClient, queries: list[str], filters: Filters, *, now: datetime) -> dict[str, list[str]]:
    """Una página de 100 por consulta (máx. 5 consultas). Devuelve {full_name: ["search:<consulta original>", ...]}.
    Si una consulta falla (RadarHTTPError), se omite y se sigue con las demás."""
    return {e["name"]: e["sources"] for e in _search_items(client, queries, filters, now=now).values()}


def extract_awesome_links(markdown: str, *, limit: int = 150, exclude: str | None = None) -> list[str]:
    """Extrae `owner/repo` de un README con AWESOME_LINK_RE.

    - Descarta owners en NON_REPO_OWNERS.
    - Normaliza: quita sufijo `.git`, y puntuación final (`.`, `,`, `)`), ignora rutas con más segmentos
      como /issues, /blob/, /wiki, /tree/ (el regex solo toma los dos primeros segmentos: tras ellos, si sigue
      `/issues`, `/blob`, `/wiki`, `/pull`, `/releases`, `/discussions` el enlace NO es un repo y se descarta;
      `/tree/...` tampoco).
    - Deduplica sin distinguir mayúsculas, conserva el orden de aparición, excluye `exclude` (la propia lista).
    - Corta en `limit`.
    """
    seen: set[str] = set()
    if exclude:
        seen.add(exclude.lower())
    out: list[str] = []
    for m in AWESOME_LINK_RE.finditer(markdown):
        owner, repo = m.group(1), m.group(2)
        if owner.lower() in NON_REPO_OWNERS:
            continue
        rest = markdown[m.end() :]
        if rest.startswith("/"):
            segment = re.match(r"/([A-Za-z0-9_-]+)", rest)
            if segment and segment.group(1).lower() in _NOT_REPO_SEGMENTS:
                continue
        repo = repo.rstrip(".,)")
        repo = repo.removesuffix(".git").rstrip(".,)")
        if not repo or repo.strip(".") == "":
            continue
        name = f"{owner}/{repo}"
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
        if len(out) >= limit:
            break
    return out


def fetch_readme_text(client: GitHubClient, repo: str) -> str | None:
    """GET /repos/{repo}/readme con Accept `application/vnd.github.raw+json`. 404 -> None. Máx. 512 KB."""
    try:
        validate_repo_name(repo)
    except ValueError:
        return None
    resp = client.request(
        "GET",
        f"/repos/{repo}/readme",
        headers={"Accept": "application/vnd.github.raw+json"},
        allow_404=True,
    )
    if resp.status_code == 404:
        return None
    return resp.content[:README_MAX_BYTES].decode("utf-8", errors="replace")


def _parse_meta(node: Any) -> RepoMeta | None:
    if not isinstance(node, dict):
        return None
    try:
        lic = node.get("licenseInfo")
        spdx = (lic.get("spdxId") or "NOASSERTION") if isinstance(lic, dict) else None
        lang = node.get("primaryLanguage")
        history = ((node.get("defaultBranchRef") or {}).get("target") or {}).get("history") or {}
        commits = history.get("nodes") or []
        topics = [n["topic"]["name"] for n in (node.get("repositoryTopics") or {}).get("nodes") or [] if n]
        return RepoMeta(
            name_with_owner=node["nameWithOwner"],
            is_archived=node["isArchived"],
            is_fork=node["isFork"],
            created_at=node["createdAt"],
            pushed_at=node["pushedAt"],
            stars_total=node["stargazerCount"],
            license_spdx=spdx,
            language=lang.get("name") if isinstance(lang, dict) else None,
            last_commit=commits[0]["committedDate"] if commits else None,
            description=(node.get("description") or "")[:200],
            topics=topics,
        )
    except (KeyError, TypeError, ValidationError):
        return None


def _graphql_batch(client: GitHubClient, names: list[str]) -> dict[str, RepoMeta | None]:
    parts = []
    for i, name in enumerate(names):
        owner, repo = name.split("/", 1)
        parts.append(f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(repo)}) {{ {_META_FIELDS} }}")
    data = client.graphql("query { " + " ".join(parts) + " }")
    return {name: _parse_meta(data.get(f"r{i}")) for i, name in enumerate(names)}


def fetch_meta(client: GitHubClient, repos: list[str]) -> dict[str, RepoMeta | None]:
    """GraphQL por lotes de 50 con alias r0..rN (campos de la sección 7.5 + description + topics(first:10)).

    Devuelve {nombre pedido (tal cual): RepoMeta | None (no existe/sin acceso)}. description se trunca a 200.
    last_commit = defaultBranchRef.target.history.nodes[0].committedDate o None.
    Los nombres se validan con models.validate_repo_name antes de interpolarlos; inválidos -> None.
    """
    result: dict[str, RepoMeta | None] = {}
    valid: list[str] = []
    for name in repos:
        if name in result:
            continue
        try:
            validate_repo_name(name)
        except ValueError:
            result[name] = None
            continue
        result[name] = None
        valid.append(name)
    for start in range(0, len(valid), GRAPHQL_BATCH):
        batch = valid[start : start + GRAPHQL_BATCH]
        try:
            result.update(_graphql_batch(client, batch))
        except RadarHTTPError:
            if len(batch) < 2:
                continue
            mid = len(batch) // 2
            for half in (batch[:mid], batch[mid:]):
                try:
                    result.update(_graphql_batch(client, half))
                except RadarHTTPError:
                    continue
    return result


def _is_awesome(entry: dict[str, Any]) -> bool:
    repo_part = entry["name"].split("/", 1)[-1].lower()
    topics = {str(t).lower() for t in entry["topics"]}
    return repo_part.startswith("awesome") or bool(topics & {"awesome", "awesome-list"})


def discover(
    client: GitHubClient,
    queries: list[str],
    filters: Filters,
    *,
    now: datetime,
    max_lists: int = 2,
    max_repos_per_list: int = 150,
) -> DiscoveryResult:
    """Flujo completo:
    1. `search` -> nombres con fuentes.
    2. Listas awesome: entre los resultados de búsqueda cuyo nombre empiece por `awesome` (sin distinguir mayúsculas)
       o con topic `awesome`/`awesome-list`, toma hasta `max_lists` en orden de estrellas; lee su README y suma
       `extract_awesome_links` con fuente "awesome:<owner/lista>".
    3. `fetch_meta` para todos; deduplica por `meta.key` (nameWithOwner en minúsculas) uniendo `sources`
       (sin repetir). Los no encontrados se cuentan en raw_counts["not_found"] y no se devuelven.
    4. raw_counts: "search" (nombres únicos de búsqueda), "awesome" (enlaces de listas), "dedup" (candidatos finales).
    Las listas awesome SÍ se incluyen como candidatos (noise las marca después).
    """
    found = _search_items(client, queries, filters, now=now)
    # clave minúsculas -> (nombre pedido, fuentes)
    pending: dict[str, tuple[str, list[str]]] = {k: (e["name"], list(e["sources"])) for k, e in found.items()}

    lists = sorted((e for e in found.values() if _is_awesome(e)), key=lambda e: -e["stars"])[: max(max_lists, 0)]
    used_lists: list[str] = []
    awesome_total = 0
    for lst in lists:
        try:
            text = fetch_readme_text(client, lst["name"])
        except RadarHTTPError:
            continue
        if text is None:
            continue
        used_lists.append(lst["name"])
        links = extract_awesome_links(text, limit=max_repos_per_list, exclude=lst["name"])
        awesome_total += len(links)
        src = f"awesome:{lst['name']}"
        for link in links:
            _, sources = pending.setdefault(link.lower(), (link, []))
            if src not in sources:
                sources.append(src)

    metas = fetch_meta(client, [name for name, _ in pending.values()])
    merged: dict[str, Candidate] = {}
    not_found = 0
    for name, sources in pending.values():
        meta = metas.get(name)
        if meta is None:
            not_found += 1
            continue
        cand = merged.get(meta.key)
        if cand is None:
            merged[meta.key] = Candidate(repo=meta.name_with_owner, sources=list(sources), meta=meta)
        else:
            cand.sources.extend(s for s in sources if s not in cand.sources)
    return DiscoveryResult(
        candidates=list(merged.values()),
        awesome_lists=used_lists,
        raw_counts={"search": len(found), "awesome": awesome_total, "dedup": len(merged), "not_found": not_found},
    )
