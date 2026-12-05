"""Issue semanal (sección 12.2). Plantilla determinista, sin LLM: el issue se escribe sin supervisión."""

from __future__ import annotations

import re

from radar import fmt
from radar.http import GitHubClient, RadarHTTPError
from radar.models import Change, ResearchResult, validate_repo_name

LABEL = "radar-semanal"
MAX_DESC = 120
FLOOR_LABEL = 10
ZWSP = "​"

_HTML = re.compile(r"<[^<>]*>")
_URL = re.compile(r"https?://([^\s/?#)\]>]+)[^\s)\]>]*", re.IGNORECASE)
_STRIP = re.compile(r"[`\[\]!|<>]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]+")
_REF = re.compile(r"#(?=\d)")
_GH = re.compile(r"\b(GH)-(?=\d)", re.IGNORECASE)


def sanitize(text: str, max_len: int = MAX_DESC) -> str:
    """Texto de terceros para Markdown de GitHub:
    - quita HTML (cualquier `<...>`), saltos de línea, backticks, `[`, `]`, `!`, `|` y caracteres de control;
    - neutraliza menciones y referencias: `@` -> `@​` (con espacio de ancho cero) y `#<dígitos>` -> `#​<dígitos>`;
      también `GH-123` -> `GH​-123`; URLs `http(s)://` se reducen a su dominio entre paréntesis sin esquema;
    - trunca a `max_len` caracteres añadiendo `…`.
    """
    t = _HTML.sub(" ", text)
    t = _CONTROL.sub(" ", t)
    t = _URL.sub(lambda m: f"({m.group(1)})", t)
    t = _STRIP.sub("", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = t.replace(ZWSP, "")
    t = t.replace("@", "@" + ZWSP)
    t = _REF.sub("#" + ZWSP, t)
    t = _GH.sub(lambda m: m.group(1) + ZWSP + "-", t)
    if len(t) > max_len:
        t = t[: max(max_len - 1, 0)].rstrip() + "…"
    return t


def code(repo: str) -> str:
    """Nombre de repo en `código` (valida con validate_repo_name; inválido -> '`(nombre inválido)`')."""
    try:
        validate_repo_name(repo)
    except ValueError:
        return "`(nombre inválido)`"
    return f"`{repo}`"


def _num(v: float | int | None) -> str:
    return "—" if v is None else f"{round(v):,}"


def _pct(c: Change) -> str:
    rel = c.rel if c.rel is not None else 0.0
    txt = f"{round(rel * 100):+d} %"
    if c.before is not None and c.before < FLOOR_LABEL:
        txt += f", piso {FLOOR_LABEL}"
    return txt


def _move(c: Change) -> str:
    return f"{code(c.repo)} {_num(c.before)} → {_num(c.after)} ({_pct(c)})"


def render_issue(result: ResearchResult, changes: list[Change], *, dashboard_url: str) -> tuple[str, str] | None:
    """(título, cuerpo) o None si no hay cambios. Formato exacto:

    Título: `Radar · semana {week} · {slug}`
    Cuerpo:
    ## Entradas (N)
    - `owner/repo` — estrellas 30 d: 310 · dependientes: sin paquete
    ## Salidas (N)
    - `owner/repo` — archivado
    ## Mayores cambios
    **Estrellas ganadas (30 d):** `a/b` 210 → 540 (+157 %) · `x/y` 12 → 41 (+242 %)
    **Dependientes:** `c/d` 4 → 12 (+80 %, piso 10)
    **CAF:** `e/f` 3 → 1

    Dashboard: {dashboard_url}
    - Secciones vacías se omiten (la de «Mayores cambios» si no hay ninguna de sus líneas).
    - Porcentaje: round(rel*100) con signo; se añade ", piso 10" si before < 10.
    - Valores de entradas tomados de result.rows (fmt.stars30 sin el «+», fmt.dependents).
    - Todo texto variable pasa por `code` o `sanitize`. Sin HTML ni imágenes.
    """
    if not changes:
        return None
    rows = {r.repo.lower(): r for r in result.rows}
    entries = [c for c in changes if c.kind == "entrada"]
    exits = [c for c in changes if c.kind == "salida"]
    stars = [c for c in changes if c.kind == "stars_30d"]
    deps = [c for c in changes if c.kind == "dependents"]
    cafs = [c for c in changes if c.kind == "caf"]

    sections: list[list[str]] = []
    if entries:
        lines = [f"## Entradas ({len(entries)})"]
        for c in entries:
            r = rows.get(c.repo.lower())
            s30 = fmt.stars30(r.stars if r else None).lstrip("+")
            dep = fmt.dependents(r.dependents if r else None)
            lines.append(f"- {code(c.repo)} — estrellas 30 d: {sanitize(s30)} · dependientes: {sanitize(dep)}")
        sections.append(lines)
    if exits:
        lines = [f"## Salidas ({len(exits)})"]
        lines += [f"- {code(c.repo)} — {sanitize(c.reason or 'sin motivo')}" for c in exits]
        sections.append(lines)
    big: list[str] = []
    if stars:
        big.append("**Estrellas ganadas (30 d):** " + " · ".join(_move(c) for c in stars))
    if deps:
        big.append("**Dependientes:** " + " · ".join(_move(c) for c in deps))
    if cafs:
        big.append("**CAF:** " + " · ".join(f"{code(c.repo)} {_num(c.before)} → {_num(c.after)}" for c in cafs))
    if big:
        sections.append(["## Mayores cambios", *big])
    if not sections:
        return None
    sections.append([f"Dashboard: {dashboard_url}"])
    title = f"Radar · semana {sanitize(result.week)} · {sanitize(result.config.slug)}"
    return title, "\n\n".join("\n".join(s) for s in sections)


def publish(client: GitHubClient, repo: str, title: str, body: str, *, slug: str) -> int:
    """Crea el issue en `repo` (owner/name) con la etiqueta LABEL (la crea si no existe: POST /repos/{repo}/labels,
    422 = ya existe) y cierra los issues abiertos anteriores con esa etiqueta cuyo título termina en `· {slug}`
    (GET /repos/{repo}/issues?labels=radar-semanal&state=open; PATCH state=closed). Devuelve el número del nuevo issue."""
    validate_repo_name(repo)
    try:
        client.request(
            "POST", f"/repos/{repo}/labels", json={"name": LABEL, "color": "0e8a16", "description": "Novedades semanales de Radar"}
        )
    except RadarHTTPError as e:
        if e.status != 422:
            raise
    open_issues = client.get_json(f"/repos/{repo}/issues", params={"labels": LABEL, "state": "open", "per_page": 100}) or []
    created = client.request("POST", f"/repos/{repo}/issues", json={"title": title, "body": body, "labels": [LABEL]}).json()
    number = int(created["number"])
    suffix = f"· {slug}"
    for issue in open_issues:
        if "pull_request" in issue or int(issue["number"]) == number:
            continue
        if str(issue.get("title", "")).endswith(suffix):
            client.request(
                "PATCH", f"/repos/{repo}/issues/{issue['number']}", json={"state": "closed", "state_reason": "completed"}
            )
    return number
