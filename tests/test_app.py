"""Pruebas sin red de la app de chat (AppTest) y de `radar chat --console`.

El LLM falso se inyecta sustituyendo `radar.llm.LLM.chat` por una función con guion (cola de mensajes); la app
construye el LLM real con una clave falsa en el entorno y nunca llega a la red. Las herramientas se parchean
sustituyendo `TOOLS[nombre].run`, y las acciones de `radar.agent.actions`.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest
from typer.testing import CliRunner

from radar.agent import actions
from radar.agent.tools import TOOLS, PendingAction, Session, ToolResult
from radar.app import build_session
from radar.cli import app as cli_app
from radar.config import load_settings
from radar.llm import LLM
from radar.models import Change
from radar.storage import Store

APP = str(Path(__file__).resolve().parent.parent / "src" / "radar" / "app.py")
FAKE_GH = "ghp_FAKE_SECRET_TOKEN_123"
ROWS = [
    {
        "repo": "acme/evalkit",
        "stars_30d": "+120",
        "accel_rel": "+15 %",
        "dependents": "340",
        "caf": "4",
        "last_commit": "hace 2 d",
        "stars_total": "5400",
        "license": "MIT",
        "language": "Python",
    }
]


def call(name: str, args: str, cid: str = "c1") -> Any:
    return SimpleNamespace(id=cid, function=SimpleNamespace(name=name, arguments=args))


def msg(content: str = "", calls: list[Any] | None = None) -> Any:
    return SimpleNamespace(content=content, tool_calls=calls)


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> deque[Any]:
    """Cola de respuestas del LLM falso."""
    q: deque[Any] = deque()

    def fake_chat(self: LLM, messages: list[dict[str, Any]], *, tools: Any = None, **kw: Any) -> Any:
        return q.popleft()

    monkeypatch.setattr(LLM, "chat", fake_chat)
    return q


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.chdir(tmp_path)  # sin radar.yml
    monkeypatch.setattr("radar.config.load_dotenv", lambda *a, **k: False)  # nunca leer el .env real
    monkeypatch.setenv("OLLAMA_TOKEN", "fake-llm-key")
    monkeypatch.setenv("GITHUB_TOKEN", FAKE_GH)
    monkeypatch.delenv("RADAR_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("RADAR_TRACKING_REPO", raising=False)
    monkeypatch.delenv("RADAR_CONFIG", raising=False)
    monkeypatch.setenv("RADAR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(actions, "changes_since", lambda changes, last: changes)
    monkeypatch.setattr(actions, "load_last_visit", lambda p: None)
    monkeypatch.setattr(actions, "save_last_visit", lambda p, when: None)
    return tmp_path


def start() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception
    return at


def all_text(at: AppTest) -> str:
    parts: list[str] = []
    for group in (at.markdown, at.caption, at.text, at.warning, at.error, at.info, at.success, at.title, at.header, at.subheader):
        parts += [str(e.value) for e in group]
    parts += [repr(df.value) for df in at.dataframe]
    return "\n".join(parts)


def patch_search(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(session: Session, args: Any) -> ToolResult:
        return ToolResult(ok=True, summary="1 repo medido", payload={"top": ["acme/evalkit"]}, data=ROWS)

    monkeypatch.setattr(TOOLS["search_repos"], "run", run)


SEARCH_ARGS = '{"request": "evaluar agentes", "queries": ["llm evaluation"]}'


def test_arranca_sin_clave_muestra_aviso(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OLLAMA_TOKEN")
    at = start()
    assert any("Falta la clave del LLM" in w.value for w in at.warning)
    assert len(at.chat_input) == 0


def test_turno_con_busqueda_muestra_tabla_y_respuesta(monkeypatch: pytest.MonkeyPatch, script: deque[Any]) -> None:
    patch_search(monkeypatch)
    script += [msg(calls=[call("search_repos", SEARCH_ARGS)]), msg("Encontré 1 repo: acme/evalkit.")]
    at = start()
    at.chat_input[0].set_value("Busca herramientas para evaluar agentes LLM").run()
    assert not at.exception
    assert len(at.dataframe) == 1
    df = at.dataframe[0].value
    assert list(df.columns) == [
        "Repo",
        "Estrellas 30 d",
        "Aceleración rel.",
        "Dependientes",
        "CAF",
        "Último commit",
        "Estrellas",
        "Licencia",
        "Lenguaje",
    ]
    assert df.iloc[0]["Repo"] == "acme/evalkit"
    assert any("Encontré 1 repo" in m.value for m in at.markdown)
    assert any("Buscando" in c.value for c in at.caption)


def _save_script(monkeypatch: pytest.MonkeyPatch, script: deque[Any]) -> None:
    def run(session: Session, args: Any) -> ToolResult:
        session.pending = PendingAction("save_research", "Guardar la investigación «demo» en mi-radar")
        return ToolResult(ok=True, summary="Pendiente de confirmación")

    monkeypatch.setattr(TOOLS["save_research"], "run", run)
    script += [msg(calls=[call("save_research", '{"slug": "demo"}')]), msg("Te pido confirmación para guardar.")]


def test_guardar_cancelar_no_escribe(monkeypatch: pytest.MonkeyPatch, script: deque[Any]) -> None:
    _save_script(monkeypatch, script)
    executed: list[int] = []
    cancelled: list[int] = []
    monkeypatch.setattr(actions, "execute_pending", lambda s: executed.append(1) or "guardado")

    def cancel(s: Session) -> str:
        cancelled.append(1)
        s.pending = None
        return "Cancelado"

    monkeypatch.setattr(actions, "cancel_pending", cancel)
    at = start()
    at.chat_input[0].set_value("guarda esto").run()
    assert any("Guardar la investigación" in w.value for w in at.markdown)
    assert at.button(key="confirmar") is not None
    at.button(key="cancelar").click().run()
    assert executed == [] and cancelled == [1]
    assert len(at.button) == 1 or all(b.key != "confirmar" for b in at.button)  # solo queda «Nueva investigación»
    assert any("Cancelado" in i.value for i in at.info)


def test_guardar_confirmar_ejecuta_una_vez(monkeypatch: pytest.MonkeyPatch, script: deque[Any]) -> None:
    _save_script(monkeypatch, script)
    executed: list[int] = []

    def execute(s: Session) -> str:
        executed.append(1)
        s.pending = None
        return "Investigación guardada"

    monkeypatch.setattr(actions, "execute_pending", execute)
    at = start()
    at.chat_input[0].set_value("guarda esto").run()
    assert executed == []  # nada se escribe sin el clic
    at.button(key="confirmar").click().run()
    assert executed == [1]
    assert any("Investigación guardada" in i.value for i in at.info)
    at.run()
    assert executed == [1]


def test_desde_tu_ultima_visita_lista_cambios(monkeypatch: pytest.MonkeyPatch, script: deque[Any], env: Path) -> None:
    remote = Store(env / "data" / "remote")
    remote.append_changes(
        "2026-12",
        [
            Change(research="demo", week="2026-W49", kind="entrada", repo="acme/nuevo"),
            Change(research="demo", week="2026-W49", kind="salida", repo="acme/viejo", reason="archivado"),
            Change(research="demo", week="2026-W49", kind="stars_30d", repo="acme/evalkit", before=10, after=50, rel=4.0),
        ],
    )
    saved: list[datetime] = []
    monkeypatch.setattr(actions, "save_last_visit", lambda p, when: saved.append(when))
    at = start()
    text = all_text(at)
    assert "Entró acme/nuevo" in text
    assert "Salió acme/viejo" in text and "archivado" in text
    assert "acme/evalkit (demo), stars_30d: 10 → 50" in text
    assert len(saved) == 1 and saved[0].tzinfo is not None
    # narrar: el botón pide al agente un resumen con esos valores
    script += [msg("Resumen narrado.")]
    at.button(key="narrar").click().run()
    assert any("Resumen narrado." in m.value for m in at.markdown)
    user_msgs = [m for m in at.session_state["agent"].messages if m["role"] == "user"]
    assert "10 → 50" in user_msgs[-1]["content"]


def test_ningun_token_en_la_salida(monkeypatch: pytest.MonkeyPatch, script: deque[Any]) -> None:
    monkeypatch.setenv("RADAR_TRACKING_REPO", "yo/mi-radar")
    calls: list[str] = []
    monkeypatch.setattr(actions, "ensure_workflow_enabled", lambda gh, repo: calls.append("ensure") or True)
    monkeypatch.setattr(actions, "sync_data", lambda gh, repo, dest: calls.append("sync") or 0)
    patch_search(monkeypatch)
    script += [msg(calls=[call("search_repos", SEARCH_ARGS)]), msg("Hecho.")]
    at = start()
    assert calls == ["ensure", "sync"]
    at.chat_input[0].set_value("busca").run()
    text = all_text(at)
    assert FAKE_GH not in text and "fake-llm-key" not in text
    assert "https://yo.github.io/mi-radar/" in text
    assert "reactivó" in text
    assert FAKE_GH not in repr(at.session_state["agent"].messages)


def test_nueva_investigacion_reinicia(monkeypatch: pytest.MonkeyPatch, script: deque[Any]) -> None:
    patch_search(monkeypatch)
    script += [msg("Hola.")]
    at = start()
    at.chat_input[0].set_value("hola").run()
    first = at.session_state["agent"]
    at.button(key="nueva").click().run()
    assert at.session_state["agent"] is not first
    assert at.session_state["history"] == []


# --------------------------------------------------------------------------- consola


class FakeAgent:
    def __init__(self, pending_first: bool) -> None:
        self.session = build_session(load_settings())
        self.pending_first = pending_first
        self.texts: list[str] = []

    def turn(self, text: str) -> list[Any]:
        from radar.agent.loop import TurnEvent

        self.texts.append(text)
        if self.pending_first:
            self.session.pending = PendingAction("save_research", "Guardar «demo»")
            self.pending_first = False
        return [
            TurnEvent("tool_call", name="search_repos"),
            TurnEvent("tool_result", text="1 repo"),
            TurnEvent("assistant", text="Listo."),
        ]


@pytest.mark.parametrize(("answer", "expect_exec"), [("s", True), ("", False)])
def test_chat_console(monkeypatch: pytest.MonkeyPatch, answer: str, expect_exec: bool) -> None:
    agent = FakeAgent(pending_first=True)
    done: list[str] = []
    monkeypatch.setattr(actions, "execute_pending", lambda s: done.append("exec") or "Guardado")
    monkeypatch.setattr(actions, "cancel_pending", lambda s: done.append("cancel") or "Cancelado")
    it = iter(["busca agentes", answer, "salir"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(it))
    monkeypatch.setattr("radar.app.build_agent", lambda settings: agent)
    result = CliRunner().invoke(cli_app, ["chat", "--console"])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "Listo." in out
    assert "Guardar «demo»" in out
    assert agent.texts == ["busca agentes"]
    assert done == (["exec"] if expect_exec else ["cancel"])
    assert ("Guardado" in out) == expect_exec
    assert FAKE_GH not in out


def test_chat_lanza_streamlit(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr("subprocess.call", lambda cmd: seen.append(cmd) or 0)
    result = CliRunner().invoke(cli_app, ["chat"])
    assert result.exit_code == 0
    assert seen[0][1:4] == ["-m", "streamlit", "run"] and seen[0][4].endswith("radar/app.py")
