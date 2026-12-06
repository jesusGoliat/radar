"""App de chat de Radar (Streamlit) y su variante de consola.

    streamlit run src/radar/app.py      |      radar chat      |      radar chat --console

- Credenciales desde el entorno (GITHUB_TOKEN, clave del LLM): solo viven en memoria y nunca se muestran.
- Solo se escribe en el repo de seguimiento (RADAR_TRACKING_REPO) tras el clic de «Confirmar».
- El chat no califica: muestra valores. Sin HTML crudo.
- Para pruebas no hay LLM falso en el código de producción: los tests sustituyen `radar.llm.LLM.chat`.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import streamlit as st

from radar.agent import actions
from radar.agent.loop import Agent, TurnEvent
from radar.agent.tools import Session
from radar.cli import make_deps
from radar.config import Settings, load_settings
from radar.deepwiki import make_deep_dive
from radar.http import GitHubClient
from radar.llm import LLM, LLMError
from radar.models import Change, utcnow
from radar.storage import Store

TABLE_COLUMNS: dict[str, str] = {
    "repo": "Repo",
    "stars_30d": "Estrellas 30 d",
    "accel_rel": "Aceleración rel.",
    "dependents": "Dependientes",
    "caf": "CAF",
    "last_commit": "Último commit",
    "stars_total": "Estrellas",
    "license": "Licencia",
    "language": "Lenguaje",
}
TOOL_LABELS: dict[str, str] = {
    "search_repos": "Buscando…",
    "sort_results": "Reordenando…",
    "repo_details": "Midiendo…",
    "compare": "Comparando…",
    "read_readme": "Leyendo la ficha…",
    "deep_dive": "Consultando el código…",
    "save_research": "Preparando el guardado…",
    "update_now": "Preparando la actualización…",
}
NO_KEY_MESSAGE = (
    "Falta la clave del LLM. Define la variable de entorno del rol «chat» (por defecto OLLAMA_TOKEN, o la que indiques en "
    "radar.yml) y vuelve a abrir la app. Mientras tanto no se puede conversar."
)
MAX_FACTS = 5


# --------------------------------------------------------------------------- lógica compartida (web y consola)


@dataclass
class Startup:
    reactivated: bool = False
    synced: int = 0
    facts: list[str] = field(default_factory=list)
    notice: str | None = None  # aviso discreto si algo falló (sin detalles técnicos)


def tracking_repo() -> str | None:
    return os.environ.get("RADAR_TRACKING_REPO") or None


def _deep_dive(settings: Settings) -> Callable[[str, str], dict[str, Any]] | None:
    try:
        llm = LLM(settings.role("cards"))
    except LLMError:
        return None
    return make_deep_dive(llm, enabled=settings.deep_dive_enabled)


def build_session(settings: Settings) -> Session:
    session = Session(
        deep_dive=_deep_dive(settings),
        settings=settings,
        store=Store(settings.data_dir),
        deps_factory=lambda: make_deps(settings, cards=True, quiet=True),
        tracking_repo=tracking_repo(),
        github_token=os.environ.get("GITHUB_TOKEN") or settings.github_token,
    )
    # El avance pasa por session.progress, que la interfaz cambia en cada turno.
    session.deps_factory = lambda: make_deps(settings, cards=True, progress=lambda m: session.progress(m))
    return session


class ProgressBox:
    """Recuadro de estado: fase actual, avance del pipeline y segundos transcurridos."""

    def __init__(self, status: Any) -> None:
        self.status = status
        self.started = time.monotonic()
        self.phase = "Pensando…"

    def _label(self, detail: str = "") -> str:
        secs = int(time.monotonic() - self.started)
        text = f"{self.phase} {detail}".strip() if detail else self.phase
        return f"{text} · {secs} s"

    def on_event(self, ev: TurnEvent) -> None:
        if ev.kind == "tool_call":
            self.phase = TOOL_LABELS.get(ev.name, "Trabajando…")
            if ev.name == "search_repos":
                self.status.write(
                    "La primera búsqueda de un tema mide cientos de repos y tarda unos minutos; "
                    "si se repite esta semana, usa la caché."
                )
            self.status.update(label=self._label())
        elif ev.kind == "tool_result":
            self.status.write(ev.text)
            self.phase = "Redactando la respuesta…"
            self.status.update(label=self._label())

    def on_progress(self, msg: str) -> None:
        # Las fases del pipeline se escriben como líneas; los contadores solo actualizan la etiqueta.
        if ":" in msg and "/" in msg.rsplit(":", 1)[1]:
            self.status.update(label=self._label(f"— {msg}"))
        else:
            self.status.write(msg)
            self.status.update(label=self._label())


def build_agent(settings: Settings) -> Agent:
    """Agente con el LLM del rol «chat». Lanza LLMError si falta la clave."""
    llm = LLM(settings.role("chat"))
    return Agent(llm=llm, session=build_session(settings), log_dir=settings.data_dir / "logs")


def dashboard_url(repo: str) -> str:
    owner, _, name = repo.partition("/")
    return f"https://{owner}.github.io/{name}/"


def change_facts(changes: list[Change]) -> list[str]:
    """Entradas, salidas y mayores cambios como hechos con valores registrados (sin adjetivos)."""
    facts: list[str] = []
    for c in changes:
        if c.kind == "entrada":
            facts.append(f"Entró {c.repo} ({c.research})")
        elif c.kind == "salida":
            facts.append(f"Salió {c.repo} ({c.research})" + (f": {c.reason}" if c.reason else ""))
    moved = sorted((c for c in changes if c.kind not in ("entrada", "salida")), key=lambda c: abs(c.rel or 0), reverse=True)
    for c in moved[:MAX_FACTS]:
        facts.append(f"{c.repo} ({c.research}), {c.kind}: {c.before} → {c.after}")
    return facts


def startup(settings: Settings, session: Session) -> Startup:
    """Al abrir: reactivar el cron (regla de 60 días), sincronizar datos, novedades desde la última visita."""
    info = Startup()
    remote = settings.data_dir / "remote"
    if session.tracking_repo and session.github_token:
        try:
            with GitHubClient(session.github_token) as gh:
                info.reactivated = actions.ensure_workflow_enabled(gh, session.tracking_repo)
                info.synced = actions.sync_data(gh, session.tracking_repo, remote)
        except Exception:  # sin red o sin permisos: la app sigue con los datos locales
            info.notice = "No se pudo sincronizar con el repo de seguimiento; se usan los datos locales."
    visit_file = settings.data_dir / ".last_visit"
    try:
        changes = Store(remote).all_changes() if remote.is_dir() else []
        info.facts = change_facts(actions.changes_since(changes, actions.load_last_visit(visit_file)))
        actions.save_last_visit(visit_file, utcnow())
    except Exception:
        info.notice = info.notice or "No se pudieron calcular las novedades desde tu última visita."
    return info


def narrate_prompt(facts: list[str]) -> str:
    return (
        "Resume en pocas frases estos cambios desde mi última visita, usando solo estos valores registrados y sin "
        "calificarlos:\n- " + "\n- ".join(facts)
    )


def table_rows(data: Any) -> list[dict[str, Any]] | None:
    if not isinstance(data, list) or not data or not all(isinstance(r, dict) for r in data):
        return None
    return [{label: r.get(key, "") for key, label in TABLE_COLUMNS.items()} for r in data]


# --------------------------------------------------------------------------- interfaz web


def render_events(events: list[TurnEvent]) -> None:
    for ev in events:
        if ev.kind == "tool_call":
            st.caption(TOOL_LABELS.get(ev.name, "Trabajando…"))
        elif ev.kind == "tool_result":
            st.caption(ev.text)
            rows = table_rows(ev.data)
            if rows:
                st.dataframe(rows, hide_index=True, width="stretch")
        elif ev.kind == "assistant":
            st.markdown(ev.text)
        elif ev.kind == "error":
            st.warning("No se pudo completar esta respuesta. Inténtalo de nuevo.")


def _reset() -> None:
    st.session_state.pop("agent", None)
    st.session_state["history"] = []


def _finish_pending(action: str) -> None:
    session: Session = st.session_state["agent"].session
    msg = actions.execute_pending(session) if action == "confirm" else actions.cancel_pending(session)
    st.session_state["history"].append(("note", msg))


def _sidebar(settings: Settings, agent: Agent | None, info: Startup) -> None:
    with st.sidebar:
        st.header("Radar")
        if st.button("Nueva investigación", key="nueva"):
            _reset()
            st.rerun()
        st.subheader("Investigación en curso")
        result = agent.session.result if agent else None
        if result is None:
            st.caption("Todavía no hay ninguna.")
        else:
            st.markdown(f"**{result.config.slug}**  \nOrden: {result.sort}")
            st.caption("Embudo: " + " → ".join(f"{k} {v}" for k, v in result.funnel.items()))
        repo = tracking_repo()
        if repo:
            st.markdown(f"[Abrir el dashboard]({dashboard_url(repo)})")
        st.subheader("Desde tu última visita")
        if info.facts:
            for f in info.facts:
                st.markdown(f"- {f}")
            if agent and st.button("Narrar con el LLM", key="narrar"):
                st.session_state["queued_prompt"] = narrate_prompt(info.facts)
        else:
            st.caption("Sin novedades registradas.")
        if info.notice:
            st.caption(info.notice)
        if info.reactivated:
            st.caption("Se reactivó el workflow semanal del repo de seguimiento.")


def main() -> None:
    st.set_page_config(page_title="Radar", page_icon=None, layout="wide")
    st.title("Radar: investiga herramientas open source")
    settings = load_settings()
    st.session_state.setdefault("history", [])
    agent: Agent | None = st.session_state.get("agent")
    error: str | None = None
    if agent is None:
        try:
            agent = build_agent(settings)
            st.session_state["agent"] = agent
        except LLMError:
            error = NO_KEY_MESSAGE
    if "startup" not in st.session_state:
        session = agent.session if agent else build_session(settings)
        st.session_state["startup"] = startup(settings, session)
    info: Startup = st.session_state["startup"]
    _sidebar(settings, agent, info)
    if agent is None:
        st.warning(error or NO_KEY_MESSAGE)
        return

    for role, payload in st.session_state["history"]:
        if role == "user":
            with st.chat_message("user"):
                st.markdown(payload)
        elif role == "events":
            with st.chat_message("assistant"):
                render_events(payload)
        else:
            st.info(payload)

    typed = st.chat_input("Describe qué herramientas buscas")
    text = typed or st.session_state.pop("queued_prompt", None)
    if text:
        with st.chat_message("user"):
            st.markdown(text)
        with st.chat_message("assistant"):
            with st.status("Pensando…", expanded=False) as status:
                box = ProgressBox(status)
                agent.on_event = box.on_event
                agent.session.progress = box.on_progress
                try:
                    events = agent.turn(text)
                finally:
                    agent.on_event = lambda _e: None
                    agent.session.progress = lambda _m: None
                status.update(label=f"Listo · {int(time.monotonic() - box.started)} s", state="complete")
            render_events(events)
        st.session_state["history"] += [("user", text), ("events", events)]

    pending = agent.session.pending
    if pending is not None:
        with st.container(border=True):
            st.markdown("**Acción pendiente de confirmación**")
            st.write(actions.describe(pending))
            c1, c2 = st.columns(2)
            c1.button("Confirmar", key="confirmar", on_click=_finish_pending, args=("confirm",))
            c2.button("Cancelar", key="cancelar", on_click=_finish_pending, args=("cancel",))


# --------------------------------------------------------------------------- consola


def run_console() -> None:
    settings = load_settings()
    try:
        agent = build_agent(settings)
    except LLMError:
        print(NO_KEY_MESSAGE)
        return
    info = startup(settings, agent.session)
    if info.facts:
        print("Desde tu última visita:")
        for f in info.facts:
            print(f"  - {f}")
    print("Radar. Escribe tu petición (línea vacía o «salir» para terminar).")
    while True:
        try:
            text = input("> ").strip()
        except EOFError:
            break
        if not text or text.lower() in ("salir", "exit", "quit"):
            break
        for ev in agent.turn(text):
            if ev.kind == "tool_call":
                print(TOOL_LABELS.get(ev.name, "Trabajando…"))
            elif ev.kind == "tool_result" or ev.kind == "assistant":
                print(ev.text)
            elif ev.kind == "error":
                print("No se pudo completar esta respuesta. Inténtalo de nuevo.")
        pending = agent.session.pending
        if pending is not None:
            print(actions.describe(pending))
            answer = input("¿Confirmas? [s/N] ").strip().lower()
            print(
                actions.execute_pending(agent.session)
                if answer in ("s", "si", "sí", "y")
                else actions.cancel_pending(agent.session)
            )


if __name__ == "__main__":
    main()
