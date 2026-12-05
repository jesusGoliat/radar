"""Expansión de consulta: de la petición en lenguaje natural a 3–5 consultas de la Search API (sección 5.1).

El LLM solo propone texto de búsqueda y calificadores `language:`/`topic:`/`in:`. Los filtros
(estrellas, actividad, archivados) tienen valores por defecto en el código y se le quitan a lo que proponga.
"""

from __future__ import annotations

import re
import unicodedata

from pydantic import BaseModel, Field

from radar.llm import LLM

_FORBIDDEN_QUALIFIERS = re.compile(r"\b(stars|pushed|archived|fork|created|size|forks|is|sort|order):\S*", re.I)

SYSTEM = """Generas consultas para la Search API de repositorios de GitHub.
Reglas de la Search API: exige TODOS los términos de una consulta y NO reduce palabras a su raíz
("evaluation" no encuentra "evaluations" ni "evaluate"). Por eso:
- cada consulta es corta: 2 o 3 palabras clave en inglés, o un único `topic:` en minúsculas con guiones;
- entre las consultas cubre variantes de forma (singular/plural, sustantivo/verbo, abreviaturas: "evaluation",
  "evaluations", "evals", "evaluate") y sinónimos distintos.
Devuelve JSON {"queries": [...], "sort_hint": "..."} con exactamente 5 consultas: 3 de palabras clave y 2 `topic:`.
`language:` filtra por el lenguaje EN QUE ESTÁ ESCRITO el repo. Añádelo a todas las consultas solo si el usuario
pide herramientas escritas/implementadas en ese lenguaje ("en Python", "written in Go"). Si dice que son PARA un
lenguaje o ecosistema ("para Python", "for JavaScript"), no uses `language:`: pon el nombre del lenguaje como
palabra clave (p. ej. "python package manager").
NO uses calificadores stars:, pushed:, archived:, fork:, created:, ni comillas.
Ejemplo 1: "herramientas para evaluar agentes LLM en Python" ->
{"queries": ["llm evaluation language:python", "llm evals language:python", "evaluate llm agents language:python",
"topic:llm-evaluation language:python", "topic:llm-eval language:python"], "sort_hint": "none"}
Ejemplo 2: "linters para JavaScript" ->
{"queries": ["javascript linter", "javascript linting", "js lint", "topic:linter", "topic:eslint"], "sort_hint": "none"}
sort_hint: "stars_30d" si pide lo nuevo o lo que surge, "accel_rel" si pide lo que acelera,
"dependents" si pide lo más usado o para producción, "none" en otro caso."""


class Plan(BaseModel):
    queries: list[str] = Field(min_length=1, max_length=8)
    sort_hint: str = "none"


def clean_query(q: str) -> str:
    q = _FORBIDDEN_QUALIFIERS.sub("", q)
    return re.sub(r"\s+", " ", q).strip()[:200]


def expand_queries(llm: LLM, request: str) -> Plan:
    plan = llm.json(SYSTEM, "Petición: " + request[:500], Plan, retries=2)
    seen: list[str] = []
    for q in plan.queries:
        c = clean_query(q)
        if c and c.lower() not in {s.lower() for s in seen}:
            seen.append(c)
    if not seen:
        seen = [clean_query(request)]
    hint = plan.sort_hint if plan.sort_hint in ("stars_30d", "accel_rel", "dependents") else "none"
    return Plan(queries=seen[:5], sort_hint=hint)


def slugify(text: str, max_len: int = 40) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    t = t[:max_len].rstrip("-")
    return t or "investigacion"
