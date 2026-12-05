# Radar · Plan de implementación (fase 2)

## Context
Construir **Radar** (agente investigador de repos en GitHub) según `Radar — Diseño del sistema (v2).md`. Fases 0–1 hechas (reconocimiento y pruebas en `scratch/`). Este plan cubre v0.1–v0.4; tras la aprobación se ejecuta de forma autónoma (fase 3) y se guarda en `docs/plan.md`.

## 1. Hardware y pruebas de viabilidad

**Hardware:** Ubuntu 24.04, i5-6200U (2 núcleos / 4 hilos), 7.6 GB RAM (4.8 libres), sin GPU dedicada (Intel HD 520), 66 GB libres. Python 3.12.3 en `~/venvs/pipeline` (ya trae httpx, respx, pydantic, openai, streamlit, jinja2, mcp, typer, pytest, tenacity; falta `ruff`, `mypy`). git 2.43, gh 2.102, ollama 0.40.8, node 24, docker.
**Decisiones:** 2 subagentes Sonnet en paralelo (RAM justa); LLM en **Ollama Cloud** (`https://ollama.com/v1`, 65 GB para local es imposible); pytest sin `-n` (secuencial); HTTP: 4 peticiones concurrentes a GitHub REST, 1 a la vez a Search (30/min), 4 a ecosyste.ms.

| # | Prueba | Resultado | Impacto en el diseño |
|---|---|---|---|
| 1 | Token GitHub | Usuario `jesusGoliat`, PAT **fine-grained** (expira 2027-03-05). core 5000/h, search 30/min, graphql 5000 pts | El token **no puede** leer/crear secrets de Actions (403) ni leer issues de repos privados → no tiene “todos los permisos”. Ver pregunta 2 |
| 2 | `stargazers/history` (deepeval, ragas, flask, uv, llm-gemini, repo 0★) | Lista JSON `[{week (epoch), total, days[7]}]`, más reciente primero, **30 semanas/página**, `per_page` ignorado, `Link` rel=next/last. **1 petición core por página**. Suma == `stargazerCount` exacta en los 6 (neto de estrellas retiradas). ETag → **304 no consume cuota**. Sin token funciona (60/h). Repo renombrado → **301** | Confirmado diseño (2 págs = 60 semanas ≥ 365 d). Cliente debe seguir redirecciones. Historia pasa por cuota REST normal |
| 3 | Search + GraphQL | Search 1 req/consulta (consulta estrecha devolvió solo 23). Lote GraphQL de 50 repos con alias (+topics, description) = **1 punto**; lote de archivos de requisitos de 30 repos = 1 punto | Presupuesto GraphQL holgado. Expansión de consultas es clave para el recall |
| 4 | `contributors` (uv, deepeval) | uv: 467 contribuidores en 5 págs; bots con `type:"Bot"` **incluido `Copilot` sin sufijo `[bot]`** | Filtro de bots debe usar `type=="Bot"` OR sufijo `[bot]` (como dice el diseño). CAF uv=2, deepeval=2 |
| 5 | ecosyste.ms | Endpoint real: `GET https://packages.ecosyste.ms/api/v1/packages/lookup?repository_url=…&sort=dependent_packages_count&order=desc` (también `POST /packages/bulk_lookup`). Límite 5000/h anónimo (headers `x-ratelimit-*`). Problemas: devuelve **módulos Go auto-generados y paquetes de distros (alpine, conda…)** para casi cualquier repo; tope de 100 resultados sin `sort`; typosquats con la misma URL (`fkask`→flask) | Ajustes A1/A2 |
| 6 | Ollama Cloud | `https://ollama.com/v1` compatible OpenAI (Bearer `OLLAMA_TOKEN`); `gpt-oss:120b` disponible. JSON+pydantic: **3/3 válidos**, 1–2.3 s. Tool calling: `repo_details` 5/5 (0.6 s); `search_repos` 0/5 en el enum `sort` (devolvió `"stars"`) **sin instrucción**, **5/5 con regla en system prompt + error de validación devuelto al modelo** | El bucle valida argumentos con pydantic y devuelve el error como resultado de herramienta (1–2 reintentos) |
| 7 | DeepWiki MCP | Responde (streamable HTTP). Herramientas: `ask_wiki_question`, `read_wiki_contents`, `read_wiki_structure`. Pregunta respondida en 11 s | Viable para v0.4 con timeout 30 s |
| 8 | Pages / Actions | No verificable sin crear repo. Token: secrets 403, workflows lectura OK. `gh` tiene además un login propio (keyring) con scope `repo` | Ver pregunta 2 |
| + | Conjunto de evaluación | Verificado por GraphQL: varios repos famosos tienen `licenseInfo.spdxId = "NOASSERTION"` (pgvector, mypy, pyright, astro, langfuse…) y varios fueron renombrados (ragas→vibrantlabsai/ragas, firecrawl, docusaurus→meta/docusaurus, eleventy→11ty/buildawesome, pyrefly) | Ajuste A3 |

## 2. Ajustes propuestos al diseño
- **A1 · Dependientes: lista blanca de registros.** Solo cuentan paquetes de registros de lenguaje (pypi, npm, cargo, rubygems, maven, nuget, packagist, hex, pub, go **solo si el lenguaje principal es Go**). Se ignoran distros (alpine, debian, ubuntu, conda, homebrew, nix, docker, actions). Motivo: si no, ningún repo sale «sin paquete» (Go crea un módulo para cualquier repo).
- **A2 · Dependientes: usar `sort=dependent_packages_count&order=desc`** y tomar el máximo dentro de la lista blanca (cubre typosquats y el tope de 100). Peticiones individuales (no bulk: el bulk trunca a ~100 resultados totales).
- **A3 · Licencia:** descartar solo `licenseInfo == null`. `NOASSERTION` = «otra licencia» (se muestra así). Si no, se descartan pgvector, mypy, pyright…
- **A4 · HTTP:** seguir redirecciones 301 y usar `nameWithOwner` de GraphQL como clave (ya en el diseño).
- **A5 · Agente:** validación pydantic de argumentos + error devuelto al modelo (máx. 2 reintentos por llamada). Reglas de orden inicial (tabla 7.6) en el system prompt.
- **A6 · DeepWiki:** herramienta MCP `ask_wiki_question` (no `ask_question`).
- **A7 · Rate limit history:** confirmado core normal → la estimación de la sección 16 se mantiene; ETag en la primera página semanal (304 gratis si no hubo estrellas nuevas).

## 3. Plan de implementación
Paquete `radar/` (src layout), `pyproject.toml` (hatchling), ruff + mypy + pytest. Repos: `radar` (código) y `mi-radar` (datos/workflow/Pages).
Contratos que fijo yo antes de delegar (`radar/models.py`, `radar/http.py`): `RepoMeta`, `StarHistory`, `MetricsRecord` (= JSON 11.2), `Dependents`, `CAFResult`, `Card`, `Requirements`, `ResearchConfig` (= YAML 11.3), `Change`; cliente `GitHubClient` (httpx, ETag, backoff, contador de cuota) y firmas de cada módulo.

**v0.1 · Núcleo CLI** (rama `v0.1`)
- Yo: esqueleto, modelos, cliente HTTP, CLI `radar research`, integración, e2e.
- Sonnet, lote 1 en paralelo (2): (a) `metrics.stars` + `metrics.caf` con tests 14.2; (b) `metrics.dependents` (A1/A2) + `noise`.
- Lote 2 (2): (c) `discovery` (Search, awesome regex, GraphQL lotes, dedup) con respx; (d) `cards` (cuarentena, caché SHA+prompt+modelo, reintentos) + informe Markdown.
- Lote 3 (1): `evals` offline (recall_desc, recall@30) con 5 temas y fixtures grabadas.
- **Terminado:** `radar research "herramientas para evaluar agentes LLM en Python" --sort stars_30d` real produce informe; pytest verde, ruff limpio; verificación de métricas (unitarias + 10 repos suma vs `stargazerCount` + 5 dependientes vs ecosyste.ms + 5 CAF a mano); eval offline 5 temas.

**v0.2 · Piloto automático y dashboard**
- Yo: crear `mi-radar`, rama `data`, secrets, Pages, workflow 4 jobs (actions por SHA, permisos por job, Dependabot), medición de consumo.
- Sonnet (2 en paralelo): (a) `storage` (JSONL, caché repo/semana, validación de esquema/tamaños para `commit`) + `notify` (cambios relativos con piso 10, issue saneado); (b) `site` (Jinja2 autoescape, CSP `script-src 'self'`, JS de orden propio, sparkline SVG, páginas «Cómo se calcula», página por repo). Después: `requirements` (1).
- **Terminado:** 2 ejecuciones `workflow_dispatch` en verde (la 2.ª produce novedades reales), dashboard accesible por URL, issue `radar-semanal` creado, consumo de API registrado.

**v0.3 · Chat**
- Yo: bucle del agente (~150 líneas, OpenAI SDK, log por turno, A5).
- Sonnet (2): (a) 8 herramientas + confirmación de escritura + slug regex; (b) app Streamlit + «desde tu última visita» + reactivación del cron. Luego casos del agente en `evals`.
- **Terminado:** conversación con guion ejecutada con `streamlit.testing` (crea, guarda, reordena, consulta) + otra por consola contra el bucle real; % herramienta/argumentos correctos en la evaluación.

**v0.4 · Extras**
- Sonnet (2): (a) `deep_dive` DeepWiki (cuarentena, timeout 30 s, feature flag); (b) feed Atom + conjunto completo de 10 temas. Yo: evaluación live con 10 repeticiones, README (métricas, trabajo relacionado, diagrama de dos LLM, tablas).
- **Terminado:** los cuatro extras publicados y documentados.

## 4. Criterios que requieren tiempo real
- «Dos ejecuciones semanales en verde» → dos `workflow_dispatch` seguidos (el segundo con la medición previa en `data`, para ejercer novedades) + cron configurado.
- «Un issue real recibido» → issue creado por el job `notify` en la 2.ª ejecución (y cierre del anterior en una 3.ª si hace falta).
- «Una conversación real» → guion con `streamlit.testing.v1.AppTest` + una sesión por consola (`radar chat`) contra el LLM real, transcripción en `docs/`.
- Verificación «suma entre dos mediciones = Δ stargazerCount» → dos mediciones separadas por unas horas en la misma sesión (o al inicio y fin de la sesión).
- Regla de 60 días del cron → no verificable; queda en `docs/pendientes.md`.
- Video → guion en el informe final.

## 5. Conjunto de evaluación propuesto (nombres canónicos verificados)
1. llm-eval: confident-ai/deepeval, vibrantlabsai/ragas, promptfoo/promptfoo, UKGovernmentBEIS/inspect_ai, Arize-ai/phoenix, comet-ml/opik, langfuse/langfuse
2. python-packaging: astral-sh/uv, pypa/pip, python-poetry/poetry, pdm-project/pdm, pypa/hatch, prefix-dev/pixi, pypa/pipx
3. vector-db: qdrant/qdrant, milvus-io/milvus, weaviate/weaviate, chroma-core/chroma, lancedb/lancedb, pgvector/pgvector, facebookresearch/faiss
4. web-scraping: scrapy/scrapy, apify/crawlee-python, unclecode/crawl4ai, firecrawl/firecrawl, D4Vinci/Scrapling, microsoft/playwright-python
5. static-sites: gohugoio/hugo, withastro/astro, 11ty/buildawesome, getzola/zola, jekyll/jekyll, squidfunk/mkdocs-material, meta/docusaurus
6. observability: grafana/loki, open-telemetry/opentelemetry-collector, prometheus/prometheus, SigNoz/signoz, VictoriaMetrics/VictoriaMetrics, getsentry/sentry, jaegertracing/jaeger
7. js-testing: vitest-dev/vitest, jestjs/jest, microsoft/playwright, cypress-io/cypress, mochajs/mocha, avajs/ava
8. python-linting: astral-sh/ruff, python/mypy, microsoft/pyright, pylint-dev/pylint, PyCQA/flake8, pyrefly-org/pyrefly, astral-sh/ty
9. local-llm: ollama/ollama, ggml-org/llama.cpp, vllm-project/vllm, sgl-project/sglang, mudler/LocalAI, exo-explore/exo
10. orchestration: apache/airflow, PrefectHQ/prefect, dagster-io/dagster, spotify/luigi, kestra-io/kestra, flyteorg/flyte, temporalio/temporal
(Temas 1–5 para la evaluación offline de v0.1.)

## 6. Respuestas incorporadas (cambios al plan)
- **Tokens:** tú amplías el PAT del `.env` (Administration, Secrets, Pages, Actions, Issues, Contents, Workflows: write; acceso a todos tus repos o al menos a `radar` y `mi-radar`) y añades al `.env` un **segundo PAT fine-grained de solo lectura** como `GITHUB_TOKEN_READONLY` (repos públicos, Contents/Metadata read). Yo lo subo como secret `RADAR_GH_READONLY` del job `collect`; `OLLAMA_TOKEN` como `OLLAMA_API_KEY`. Antes de crear nada compruebo ambos (solo longitud/prefijo); si faltan, avanzo con todo lo local de v0.1 y lo registro en `docs/pendientes.md`.
- **Re-prueba del PAT del `.env` (tras tu cambio):** ahora responde OK en Secrets, Administration, Pages, Actions, Issues y Contents (incluidos repos privados) con lecturas que exigen esos permisos. Crear repos solo se puede comprobar creándolos (tras la aprobación). **Falta en `.env` `GITHUB_TOKEN_READONLY`**: si no está cuando llegue a v0.2, el secret de `collect` queda pendiente en `docs/pendientes.md` y el workflow usa el `GITHUB_TOKEN` del job (1000/h) mientras tanto, nunca el PAT con escritura.
- **Repos:** `jesusGoliat/radar` y `jesusGoliat/mi-radar`, públicos.
- **User-Agent:** `radar/0.1 (+https://github.com/jesusGoliat/radar)`, sin correo.
- **Investigación en seguimiento:** `llm-eval` con las consultas del ejemplo 5.1.
- **Conjunto de evaluación:** los 10 temas de la sección 5 tal cual (puedes corregirlos al responder a la aprobación).
- **Preguntas 6–7:** se adoptan los valores por defecto (asumir cuota suficiente de Ollama Cloud, fichas `pendiente` si se agota; Groq configurable y desactivado).

## 6b. Preguntas originales (con recomendación por defecto)
1. **Repos:** `jesusGoliat/radar` y `jesusGoliat/mi-radar`, ambos **públicos** (Pages y Actions gratis). Rec.: sí.
2. **Token / permisos.** El PAT del `.env` no puede gestionar secrets (403) y no sé si puede crear repos/Pages. Rec.: (a) crea un PAT fine-grained **solo lectura** (Contents/Metadata read, repos públicos) para el secret `collect` — si se filtra desde un job que procesa contenido de terceros, no puede escribir nada; y (b) amplía el PAT del `.env` (Administration, Secrets, Pages, Actions, Issues, Contents: write) **o** permíteme usar tu login de `gh` (keyring, scope `repo`) para las tareas de configuración.
3. **Correo para el User-Agent de ecosyste.ms.** Rec.: tu correo de GitHub, o `radar-bot` sin correo (pool anónimo 5000/h alcanza).
4. **Investigación de prueba guardada en seguimiento.** Rec.: tema «llm-eval» (`herramientas open source para evaluar agentes LLM en Python y activas`) con consultas del ejemplo 5.1.
5. **Conjunto de evaluación** (sección 5): ¿apruebas o corriges?
6. **Tope de gasto / modelo:** ¿tu plan de Ollama Cloud tiene cuota suficiente para ~1–2 k llamadas (fichas + evals live x10)? Rec.: asumir que sí; si se agota, degradar fichas a `pendiente`.
7. **Groq como respaldo:** no hay clave en `.env`. Rec.: dejarlo configurable y desactivado.

## Verificación final (fase 4)
`git log -p | grep` con prefijos de tokens en ambos repos; CSP y ausencia de scripts externos en el HTML generado; permisos por job en `update.yml`; pytest + ruff verdes; dashboard por URL; issue enlazado.
