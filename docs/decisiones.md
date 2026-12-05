# Decisiones tomadas durante la implementación

Formato: fecha · contexto · opción elegida · alternativa descartada.

Los ajustes A1–A7 aprobados en la fase 2 están en `docs/plan.md` (sección 2).

## 2026-12-05 · SDK de LLM en package.json
- **Contexto:** la regla «proveedor LLM obligatorio» lista nombres de PyPI; en npm el SDK de Anthropic es `@anthropic-ai/sdk`.
- **Elegida:** mapear `@anthropic-ai/sdk`→anthropic, `@google/genai`→google-genai, `cohere-ai`→cohere (`openai` coincide).
- **Descartada:** dejar solo los nombres de PyPI (no detectaría proyectos Node).

## 2026-12-05 · Dependencias dinámicas en pyproject
- **Contexto:** proyectos como vllm declaran `dynamic = ["dependencies"]` y no se puede saber su lista sin ejecutar código.
- **Elegida:** el estado sale de los archivos leídos; con dependencias dinámicas y sin `requirements.txt` raíz, la GPU sale «no» si el resto no da señal. Se documenta como límite conocido.
- **Descartada:** leer `requirements/*.txt` (más peticiones y rutas no estándar).

## 2026-12-05 · Prompt de expansión de consultas
- **Contexto:** la primera corrida real generó consultas de 4–5 términos; la Search API exige todos los términos y devolvió 30 repos sin deepeval, ragas ni promptfoo.
- **Elegida:** prompt con consultas de 2–3 términos o un único `topic:`, y un ejemplo.
- **Descartada:** búsqueda con OR (la Search API la limita a 5 operadores y empeora la precisión).

## 2026-12-05 · `language:` solo para el lenguaje de implementación; variantes de forma
- **Contexto:** evaluación live v0.1: «gestores de paquetes para Python» dio recall 0.14 porque el LLM añadió `language:python` (uv y pixi están escritos en Rust) y la Search API no reduce palabras a su raíz («evaluation» no encuentra «evaluations»).
- **Elegida:** el prompt distingue «en Python» (→ `language:`) de «para Python» (→ palabra clave) y pide variantes de forma entre las 5 consultas. Es una regla general, no específica de los temas del conjunto.
- **Descartada:** quitar siempre `language:` (empeora la precisión cuando el usuario sí pide el lenguaje de implementación).

## 2026-12-05 · Evaluación offline con instantáneas en vez de cientos de respuestas HTTP
- **Contexto:** un tema mide 100–400 repos (≈ 800 peticiones); grabarlas con respx haría fixtures enormes.
- **Elegida:** la evaluación live guarda el `ResearchResult` de cada tema (sin series diarias) en `evals/snapshots/`; el modo offline recalcula los recall desde ahí, sin red (CI). Los módulos se prueban con respx y fixtures reales pequeñas.
- **Descartada:** cassettes HTTP completos por tema.

## 2026-12-05 · Verificación de CAF con `stats/contributors`
- **Contexto:** la verificación «a mano» de 5 CAF necesita una fuente independiente; `stats/contributors` devuelve 202 mientras GitHub calcula (la caché depende también del User-Agent).
- **Elegida:** reintentos (8 × 5 s) y repetir la verificación si sigue en 202; diferencia tolerada ≤ 1 porque el endpoint solo devuelve los 100 autores principales.
- **Descartada:** contar commits del historial completo (miles de peticiones).

## 2026-12-05 · Issue real dentro de una sola sesión
- **Contexto:** las novedades comparan semanas; dos ejecuciones en la misma semana reutilizan la medición (caché por repo y semana) y no generan issue.
- **Elegida:** refinar la investigación guardada añadiendo la variante de consulta «llm evals language:python» (regla de variantes del planner) y volver a ejecutar: las entradas del issue son reales (repos nuevos en la investigación). Las ejecuciones semanales reales quedan programadas por cron.
- **Descartada:** falsificar una medición de una semana anterior.

## 2026-12-05 · Prompt del agente ajustado con la evaluación
- **Contexto:** evaluación live del agente (22 casos × 10): herramienta 96 %, herramienta+argumentos 87 %. Fallos sistemáticos: no traducía «compatible con Python 3.12» a `python>=3.12`, usaba `repo_details` en vez de `compare`, ignoraba «producción». En una conversación real además interpretaba («sugiere adopción») e inventaba descripciones.
- **Elegida:** reglas explícitas en el prompt (correspondencia de requisitos, elección de herramienta, prohibición de interpretaciones y de citas no devueltas por herramientas) y filas con `description` (GitHub, ≤ 200) y `que_es` (ficha validada). Resultado: 100 % / 96 %. Resultados previos en `evals/results_agent_live_prompt_v1.md`.
- **Descartada:** validar el texto de la respuesta con un segundo LLM (más coste y latencia).

## 2026-12-05 · DeepWiki activado por defecto
- **Contexto:** el diseño lo define como opcional con *feature flag* («se desactiva con un feature flag»).
- **Elegida:** activado por defecto en el chat; `RADAR_DEEP_DIVE=0` o `deep_dive: false` lo apagan. Nunca se usa en el workflow.

## 2026-12-05 · mcp fijado a <2
- **Contexto:** la CI instaló mcp 2.3, que renombra `streamablehttp_client` y cambia el cliente HTTP; mypy falló en `deepwiki.py`.
- **Elegida:** `mcp>=1.20,<2` (versión probada en vivo contra DeepWiki: 1.28). Migrar a 2.x queda en pendientes.
