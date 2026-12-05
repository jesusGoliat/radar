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
