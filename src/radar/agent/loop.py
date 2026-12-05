"""Bucle propio de llamadas a herramientas (sección 10), sin LangChain.

- El LLM con herramientas nunca recibe contenido de terceros crudo: las herramientas devuelven métricas
  calculadas por código y fichas validadas (patrón de dos LLM, 10.3).
- Los argumentos se validan con pydantic; si no validan, el error vuelve al modelo como resultado de la
  herramienta y puede corregirse (ajuste A5).
- Las escrituras no ocurren aquí: `save_research` deja una acción pendiente que la interfaz confirma.
- Un registro JSONL por turno (sin secretos) facilita depurar.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from radar.agent.tools import TOOLS, Session, ToolResult
from radar.llm import LLM

MAX_STEPS = 8  # llamadas a herramientas por turno
MAX_TOOL_CHARS = 12_000  # lo que el modelo ve de cada resultado

SYSTEM_PROMPT = """Eres Radar, un asistente que investiga herramientas open source en GitHub.
Usas herramientas para buscar y medir repos; nunca inventas repos ni cifras: todo número que digas sale de un
resultado de herramienta de este turno o de turnos anteriores.

Reglas para hablar de métricas (obligatorias):
- No califiques con adjetivos propios ("excelente", "en declive", "maduro", "prometedor"). Reporta valores.
- Las cuatro métricas son: estrellas ganadas en 30 días, aceleración relativa, dependientes (paquetes) y CAF.
  Muéstralas sin combinarlas. Si te piden explicarlas, usa la explicación que devuelve `repo_details`.
- «sin paquete» no es 0; «— (repo nuevo)» significa que no se calcula la aceleración.
- No interpretes ni concluyas por tu cuenta: nada de «sugiere adopción», «más resiliente», «lo posiciona como el
  más usado», «crecimiento estable». Di qué valor tiene cada repo y, si piden el significado, cita la explicación
  fija de `repo_details`. El usuario decide.
- Descripciones: usa solo el campo `description` (descripción de GitHub) o `que_es` (resumen del README hecho por
  otro modelo, rotúlalo así) que devuelven las herramientas. Si no lo tienes, no describas el repo. Nunca
  inventes citas ni las atribuyas al README.
- Sin emojis. Tablas con los valores tal como los devuelven las herramientas.

Orden inicial al llamar a search_repos (argumento `sort`):
- «¿qué hay de nuevo?», «¿qué está surgiendo?» -> stars_30d
- «¿qué está acelerando?» -> accel_rel
- «¿qué uso en producción?», «lo más usado» -> dependents
- sin indicación -> stars_30d
Consultas (`queries`): 3 a 5, cortas (2–3 palabras clave en inglés o un único `topic:`), con variantes de forma
(evaluation/evaluations/evals) porque la búsqueda exige todos los términos y no reduce palabras a su raíz.
Añade `language:x` solo si el usuario pide herramientas escritas en ese lenguaje («en Python»); si son para un
ecosistema («para Python»), pon el lenguaje como palabra clave. No uses calificadores stars:, pushed:, archived:.
Filtros (`min_stars`, `pushed_within_days`) y requisitos (`requirements`): pásalos SOLO si el usuario los menciona.
Requisitos válidos: no_gpu, no_openai, no_anthropic, no_llm_provider, python>=3.N. Tradúcelos siempre que el
usuario los mencione: «sin GPU» -> no_gpu; «compatible con Python 3.12» -> python>=3.12; «sin depender de OpenAI»
-> no_openai; «sin Anthropic» -> no_anthropic; «sin proveedor de LLM» -> no_llm_provider. No pongas otra cosa en
`requirements` (los calificadores como language: van en `queries`).
Si la pregunta menciona «producción», «lo más usado» o «lo que más se usa», el orden es dependents.

Elección de herramienta:
- Comparar dos o más repos nombrados -> una sola llamada a `compare` con todos ellos (no `repo_details` uno a uno).
- Un repo concreto -> `repo_details`; qué es o para qué sirve según su README -> `read_readme`.
- Preguntas sobre el código de un repo -> `deep_dive` (si está disponible).

Tras mostrar resultados, ofrece guardar y seguir la investigación. Solo llama a save_research si el usuario lo
pide o acepta; la interfaz le pedirá confirmación antes de escribir. Responde en el idioma del usuario, breve,
con tablas Markdown cuando compares repos."""


@dataclass
class TurnEvent:
    kind: str  # "tool_call" | "tool_result" | "assistant" | "error"
    name: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    text: str = ""
    data: Any = None  # p. ej. filas para la tabla de la interfaz


@dataclass
class Agent:
    llm: LLM
    session: Session
    log_dir: Path | None = None
    messages: list[dict[str, Any]] = field(default_factory=list)
    on_event: Callable[[TurnEvent], None] = field(default=lambda _e: None)

    def __post_init__(self) -> None:
        if not self.messages:
            self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    # ------------------------------------------------------------------ API
    def tool_specs(self) -> list[dict[str, Any]]:
        return [t.spec() for t in TOOLS.values() if t.enabled(self.session)]

    def turn(self, user_text: str) -> list[TurnEvent]:
        """Procesa un mensaje del usuario hasta que el modelo responde sin pedir herramientas."""
        events: list[TurnEvent] = []
        log: list[dict[str, Any]] = []

        def emit(ev: TurnEvent) -> None:
            events.append(ev)
            self.on_event(ev)

        self.messages.append({"role": "user", "content": user_text[:4000]})
        started = time.monotonic()
        for _step in range(MAX_STEPS + 1):
            try:
                msg = self.llm.chat(self.messages, tools=self.tool_specs())
            except Exception as e:  # el SDK puede lanzar varios tipos; no se muestra el detalle
                emit(TurnEvent("error", text=f"El modelo no respondió ({type(e).__name__})."))
                break
            calls = list(msg.tool_calls or [])
            assistant: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
            if calls:
                assistant["tool_calls"] = [
                    {"id": c.id, "type": "function", "function": {"name": c.function.name, "arguments": c.function.arguments}}
                    for c in calls
                ]
            self.messages.append(assistant)
            if not calls:
                emit(TurnEvent("assistant", text=msg.content or ""))
                break
            if _step == MAX_STEPS:
                # Cada tool_call necesita su respuesta para que el historial siga siendo válido.
                for c in calls:
                    self.messages.append(
                        {"role": "tool", "tool_call_id": c.id, "content": '{"ok": false, "summary": "límite de herramientas"}'}
                    )
                emit(TurnEvent("error", text="Se alcanzó el límite de herramientas en este turno."))
                break
            for c in calls:
                result = self._run_tool(c.function.name, c.function.arguments, emit)
                log.append({"tool": c.function.name, "args": _safe_json(c.function.arguments), "ok": result.ok})
                self.messages.append({"role": "tool", "tool_call_id": c.id, "content": result.for_model()[:MAX_TOOL_CHARS]})
        self._log(user_text, log, events, time.monotonic() - started)
        return events

    # ------------------------------------------------------------------ internos
    def _run_tool(self, name: str, raw_args: str, emit: Callable[[TurnEvent], None]) -> ToolResult:
        tool = TOOLS.get(name)
        if tool is None or not tool.enabled(self.session):
            return ToolResult.error(f"Herramienta desconocida: {name}. Usa una de: {', '.join(TOOLS)}")
        try:
            args = tool.args_model.model_validate_json(raw_args or "{}")
        except ValidationError as e:
            errs = "; ".join(f"{'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors()[:5])
            return ToolResult.error(f"Argumentos inválidos para {name}: {errs}. Corrige y vuelve a llamar.")
        emit(TurnEvent("tool_call", name=name, args=args.model_dump()))
        try:
            result = tool.run(self.session, args)
        except Exception as e:  # una herramienta nunca rompe el chat; sin detalle (puede llevar datos externos)
            result = ToolResult.error(f"La herramienta {name} falló ({type(e).__name__}).")
        emit(TurnEvent("tool_result", name=name, text=result.summary, data=result.data))
        return result

    def _log(self, user_text: str, tools: list[dict[str, Any]], events: list[TurnEvent], seconds: float) -> None:
        if self.log_dir is None:
            return
        self.log_dir.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "user": user_text[:500],
            "tools": tools,
            "reply": next((e.text[:1000] for e in events if e.kind == "assistant"), ""),
            "errors": [e.text for e in events if e.kind == "error"],
            "seconds": round(seconds, 2),
        }
        path = self.log_dir / f"agent-{time.strftime('%Y%m%d', time.gmtime())}.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _safe_json(raw: str) -> Any:
    try:
        return json.loads(raw or "{}")
    except ValueError:
        return raw[:200]
