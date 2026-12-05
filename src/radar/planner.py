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
La Search API exige que aparezcan TODOS los términos de una consulta, así que cada consulta debe ser corta:
2 o 3 palabras clave en inglés, o un único `topic:` con el tema en minúsculas y guiones.
Devuelve JSON {"queries": [...], "sort_hint": "..."} con 4 o 5 consultas complementarias:
- 2 o 3 consultas de palabras clave con sinónimos distintos (p. ej. "llm evaluation", "llm testing", "rag evaluation");
- 1 o 2 consultas `topic:` (p. ej. "topic:llm-evaluation", "topic:llm-eval").
Si el usuario nombra un lenguaje, añade `language:<lenguaje>` a todas. NO uses calificadores stars:, pushed:,
archived:, fork:, created:, ni comillas.
Ejemplo: "herramientas para evaluar agentes LLM en Python" ->
{"queries": ["llm evaluation language:python", "agent evaluation language:python", "llm testing language:python",
"topic:llm-evaluation language:python", "topic:llm-eval language:python"], "sort_hint": "none"}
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
