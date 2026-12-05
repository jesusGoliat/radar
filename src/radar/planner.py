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
A partir de la petición del usuario, devuelve JSON {"queries": [...], "sort_hint": "..."} con 3 a 5 consultas
complementarias (sinónimos, `topic:`, `language:` si el usuario nombra un lenguaje). Cada consulta: palabras
clave en inglés, máx. 6 términos, sin comillas innecesarias. NO uses calificadores stars:, pushed:, archived:,
fork:, created:. sort_hint: "stars_30d" si pide lo nuevo o lo que surge, "accel_rel" si pide lo que acelera,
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
