"""Textos de la página «Cómo se calcula». Datos en texto plano: la plantilla los autoescapa."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class MetricHelp:
    key: str
    title: str
    formula: list[str]
    source: str
    meaning: str
    limits: str
    marks: list[tuple[str, str]] = field(default_factory=list)


HELP: dict[str, MetricHelp] = {
    "stars_30d": MetricHelp(
        key="stars_30d",
        title="Estrellas ganadas (30 d)",
        formula=["E_30 = Σ s_d   (d = t−29 .. t)"],
        source="Origen: GitHub Trending y Trendshift (conversación del momento); el dato es el historial de estrellas de GitHub.",
        meaning=("Alto = el proyecto está en conversación; bajo no es malo: las herramientas maduras ganan pocas estrellas."),
        limits="Una estrella no significa uso; un post viral la infla; se pueden comprar.",
    ),
    "accel_rel": MetricHelp(
        key="accel_rel",
        title="Aceleración relativa",
        formula=[
            "m_w = E_w / min(w, A),   w ∈ {30, 90, 180, 365}",
            "a = 0.25(m30−m90) + 0.25(m90−m180) + 0.5(m180−m365)",
            "a_rel = a / max(m365, 0.1)",
        ],
        source="Origen: downloadsAcceleration de npms.io, aplicada a estrellas y dividida entre el ritmo anual.",
        meaning=(
            "0 = ritmo constante; positivo = acelera; negativo = se frena. Es una medida para comparar y ordenar, no un porcentaje."
        ),
        limits="A es la edad del repo en días. A < 90 días: no se calcula (repo nuevo).",
        marks=[
            ("repo nuevo", "A < 90 días: no se calcula."),
            ("historia parcial", "90 ≤ A < 365 días: la ventana de 365 días no está completa."),
            ("base baja", "m365 < 0.1 estrellas/día: el ritmo anual es tan bajo que la cifra es poco estable."),
        ],
    ),
    "dependents": MetricHelp(
        key="dependents",
        title="Dependientes (paquetes)",
        formula=[
            "Número de paquetes publicados que declaran el repo como dependencia (dependent_packages_count de ecosyste.ms).",
            "Si el repo publica varios paquetes, se toma el de más dependientes; solo registros de lenguaje.",
        ],
        source="Origen: ecosyste.ms (ecosistema y paquete indicados en la ficha de cada repo, con la fecha de consulta).",
        meaning=(
            "Decenas = alguien lo usa en serio; miles = infraestructura. Favorece a los proyectos antiguos. "
            "Los repos dependientes se muestran aparte, sin sumarse."
        ),
        limits="«Sin paquete» si el repo no publica paquete (no es 0).",
        marks=[
            ("sin paquete", "El repo no publica ningún paquete en un registro de lenguaje."),
            ("dato del …", "El servicio falló y se muestra el último valor guardado, con su fecha."),
        ],
    ),
    "caf": MetricHelp(
        key="caf",
        title="CAF (Contributor Absence Factor)",
        formula=[
            "CAF = mínimo k de personas cuyos commits suman al menos la mitad del total de contribuidores humanos (sin bots).",
        ],
        source="Origen: CHAOSS; datos de GitHub contributors. Solo para los 30 finalistas.",
        meaning="1 = una persona hace más de la mitad; 2–3 normal en proyectos pequeños; 5+ trabajo repartido.",
        limits="Todos los commits valen igual.",
        marks=[("lista truncada", "GitHub corta la lista de contribuidores; el valor puede estar sesgado.")],
    ),
    "last_commit": MetricHelp(
        key="last_commit",
        title="Último commit",
        formula=["Fecha del último commit de la rama principal."],
        source="Origen: GitHub GraphQL. Sustituye al check Maintained de OpenSSF, que se satura tras el filtro de actividad.",
        meaning="Los repos sin commits en 90 días van al final de la tabla y se muestran atenuados.",
        limits="Un commit reciente no implica mantenimiento activo.",
    ),
}
