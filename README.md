# Radar

Agente investigador de repositorios en GitHub. Describes un tema en lenguaje natural, Radar encuentra candidatos, los mide con cuatro métricas estándar (sin combinarlas ni calificarlas) y, si lo guardas, repite la medición cada semana, publica un dashboard y abre un issue con las novedades.

> *«Investigas conversando, y el sistema mantiene viva esa investigación midiendo cada semana con métricas reconocidas.»*

## Enlaces

- Dashboard: <https://jesusgoliat.github.io/mi-radar/>
- Investigación en seguimiento (`llm-eval`): <https://jesusgoliat.github.io/mi-radar/llm-eval/>
- Issue semanal de ejemplo: <https://github.com/jesusGoliat/mi-radar/issues/1>
- Feed Atom: <https://jesusgoliat.github.io/mi-radar/feed.xml>
- Repo de datos (`mi-radar`): <https://github.com/jesusGoliat/mi-radar>

**Video:** (video de 60–90 s pendiente de grabar; guion en [docs/guion-video.md](docs/guion-video.md))

## Instalación

Requiere Python 3.12.

```bash
git clone https://github.com/jesusGoliat/radar && cd radar
pip install -e ".[app]"
# o, sin clonar:
pip install "radar[app] @ git+https://github.com/jesusGoliat/radar"
```

Sin el extra `[app]` (Streamlit y MCP) funcionan la CLI y el workflow; el chat web y `deep_dive` lo necesitan.

## Configuración

Crea un `.env` en el directorio de trabajo (Radar lo lee con `python-dotenv`; los tokens solo viven en memoria):

```
GITHUB_TOKEN=...   # lectura de repos públicos; sin él funciona, con límites más bajos
OLLAMA_TOKEN=...   # clave del LLM
```

El LLM por defecto es **Ollama Cloud** (`https://ollama.com/v1`, API compatible con OpenAI) con el modelo `gpt-oss:120b`. Se puede cambiar por rol (`chat`, `cards`, `narrate`) en un `radar.yml`:

```yaml
data_dir: radar-data
deep_dive: true        # RADAR_DEEP_DIVE=0 lo desactiva
llm:
  chat:  {base_url: https://ollama.com/v1, api_key_env: OLLAMA_TOKEN, model: gpt-oss:120b}
  cards: {base_url: https://ollama.com/v1, api_key_env: OLLAMA_TOKEN, model: gpt-oss:120b}
```

Variables de entorno reconocidas:

| Variable | Efecto |
|---|---|
| `GITHUB_TOKEN` (o `RADAR_GITHUB_TOKEN`, que tiene prioridad) | Token de GitHub |
| `OLLAMA_TOKEN` | Clave del LLM (el nombre se cambia con `api_key_env`) |
| `RADAR_DATA_DIR` | Directorio de datos (por defecto `radar-data`) |
| `RADAR_CONFIG` | Ruta de `radar.yml` (por defecto `./radar.yml`) |
| `RADAR_DEEP_DIVE` | `0` desactiva `deep_dive` (activado por defecto) |
| `RADAR_TRACKING_REPO` | Repo (`owner/mi-radar`) donde el chat guarda investigaciones |

## Uso

### CLI

```bash
radar research "herramientas para evaluar agentes LLM en Python" --sort stars_30d
```

Opciones de `radar research`: `--sort` (`stars_30d`, `accel_rel`, `dependents`, `stars_total`, `last_commit`), `--slug`, `-q/--query` (consulta explícita, repetible, sin LLM), `--min-stars` (50), `--pushed-days` (180), `--finalists` (30), `--require` (`no_gpu`, `no_openai`, `python>=3.12`, ...), `--cards/--no-cards`, `--data-dir`, `--out`.

Otros comandos: `radar update SLUG` (repite una investigación guardada), `radar site`, `radar notify`, `radar commit-artifact`, `radar eval`, `radar eval-agent`, `radar verify` (`stars-checkpoint`, `report`) y `radar chat`.

### Chat

```bash
radar chat             # app web (Streamlit)
radar chat --console   # en la terminal
```

El agente tiene 8 herramientas: buscar repos (`search_repos`), detalle de un repo con sus métricas (`repo_details`), ficha validada (`read_readme`), comparar varios (`compare`), reordenar por otra métrica (`sort_results`), preguntar por el código (`deep_dive`), guardar la investigación (`save_research`) y lanzar el workflow (`update_now`). Puedes pedir, por ejemplo, «solo los compatibles con Python 3.12», «ordénalos por dependientes», «explícame cómo se calcula el CAF» o «compara estos tres».

- **Confirmación antes de escribir.** `save_research` no escribe hasta que confirmas (botón «Confirmar» en la app). Las rutas se construyen en código desde un nombre validado (`^[a-z0-9-]{1,50}$`); el agente no elige rutas. `update_now` solo dispara el workflow.
- **`deep_dive`** pregunta sobre el código de un repo al servidor MCP público de DeepWiki (`ask_wiki_question`, timeout de 30 s, solo repos ya indexados). La respuesta pasa por un LLM en cuarentena antes de llegar al agente. Está activado por defecto en el chat; se apaga con `RADAR_DEEP_DIVE=0` o `deep_dive: false` en `radar.yml`. Nunca se usa en el workflow.
- El agente no califica con adjetivos: reporta valores y explica cada métrica con un texto fijo si se lo pides.

### Seguimiento semanal: crea tu propio `mi-radar`

1. Crea un repo público `<owner>/mi-radar` con la rama `data` y copia [`mi-radar/.github/workflows/update.yml`](mi-radar/.github/workflows/update.yml). Cambia `RADAR_REPO` y fija `RADAR_SHA` al commit de radar que quieras usar.
2. Cada investigación vive en `researches/<slug>/config.yml` (el chat lo crea con `save_research`).
3. Secrets del repo: `OLLAMA_API_KEY` (clave del LLM) y, opcional, `RADAR_GH_READONLY` (PAT fine-grained de solo lectura; sin él se usa el `GITHUB_TOKEN` del job, limitado a 1000 peticiones/h).
4. En Settings → Pages, elige como fuente «GitHub Actions».
5. Para que el chat guarde en tu repo: `export RADAR_TRACKING_REPO=<owner>/mi-radar`.

El workflow corre los lunes a las 06:17 UTC. Para dispararlo a mano:

```bash
gh workflow run radar-update -R <owner>/mi-radar
```

## Métricas

Cuatro valores por repo, mostrados tal cual. Cada uno tiene origen reconocido y la fórmula visible en el dashboard (páginas «Cómo se calcula»). Detalle completo en [docs/diseno-v2.md](docs/diseno-v2.md), sección 6.

**1. Estrellas ganadas en 30 días** (origen: GitHub Trending, Trendshift). Fuente: `stargazers/history` de GitHub.

$$E_{30} = \sum_{d=t-29}^{t} s_d$$

**2. Aceleración relativa** (origen: *downloadsAcceleration* de npms.io, aplicada a estrellas y normalizada por el ritmo anual).

$$E_w = \sum_{d=t-w+1}^{t} s_d,\qquad m_w = \frac{E_w}{\min(w,\,A)},\qquad w \in \{30, 90, 180, 365\}$$

$$a = 0.25\,(m_{30}-m_{90}) + 0.25\,(m_{90}-m_{180}) + 0.5\,(m_{180}-m_{365})$$

$$a_{\text{rel}} = \frac{a}{\max(m_{365},\ m_{\min})},\qquad m_{\min} = 0.1\ \text{estrellas/día}$$

**3. Dependientes** (origen: señal de npms.io, best-of-generator y OpenSSF Criticality Score). Fuente: ecosyste.ms.

$$D(r) = \left|\{\, p : p \text{ es un paquete publicado que declara a } r \text{ como dependencia} \,\}\right|$$

**4. Contributor Absence Factor, CAF** (origen: CHAOSS). Fuente: `contributors` de GitHub.

$$\text{CAF} = \min\left\{ k : \sum_{i=1}^{k} c_{(i)} \ge 0.5 \sum_{i=1}^{n} c_{(i)} \right\}$$

Adaptaciones de Radar:

- **Ventanas recortadas a la edad:** si el repo tiene menos días (A) que la ventana, el promedio se divide entre los días que existe. Con A < 90 días no se calcula («— (repo nuevo)»; entre 90 y 365 se marca «historia parcial»).
- **Piso 0.1:** el denominador de la aceleración nunca baja de 0.1 estrellas/día (unas 36 al año); si m₃₆₅ queda por debajo se marca «base baja».
- **«Sin paquete»:** si el repo no publica paquete, los dependientes no valen 0, sino «sin paquete» (muchas apps y CLIs no se importan como librería).
- **Lista blanca de registros (ajuste A1):** solo cuentan paquetes de pypi, npm, cargo, rubygems, maven, nuget, packagist, hex, pub y go (este último solo si el lenguaje principal es Go). Se ignoran distros (alpine, debian, conda, homebrew, nix...), porque ecosyste.ms devuelve módulos Go autogenerados y paquetes de distros para casi cualquier repo. Se toma el máximo con `sort=dependent_packages_count`.
- **CAF sin bots:** se excluyen contribuidores con `type == "Bot"` o sufijo `[bot]`.

**Lo que Radar no hace:** no hay puntaje combinado con pesos propios ni etiquetas como «despegando». Las únicas selecciones son visibles: filtros de ruido (archivados, forks, sin licencia, tutoriales), filtro de requisitos (solo si lo pides) y corte de 30 finalistas.

## Arquitectura

| Módulo | Responsabilidad |
|---|---|
| `radar.discovery`, `radar.planner` | Expansión de consulta, Search API, listas awesome, deduplicación |
| `radar.noise` | Filtros de ruido |
| `radar.metrics.{stars,dependents,caf}` | Las tres fuentes de métricas |
| `radar.requirements` | Parseo de archivos de dependencias (código, no LLM) |
| `radar.cards` | Fichas del LLM en cuarentena, validación y caché |
| `radar.agent` | Bucle de llamadas a herramientas (sin LangChain) |
| `radar.deepwiki` | `deep_dive` vía MCP, en cuarentena |
| `radar.storage`, `radar.validate` | JSONL en la rama `data`, caché por repo y semana, validación del artefacto |
| `radar.site` | Dashboard estático y feed Atom |
| `radar.notify`, `radar.changes` | Novedades e issue semanal |
| `radar.evals`, `radar.evals_agent`, `radar.verify` | Evaluación y verificación de métricas |

### Workflow semanal (`radar-update`, 4 jobs)

| Job | Permisos | Qué hace |
|---|---|---|
| `collect` | `contents: read` | Único con secrets (LLM y PAT de solo lectura). Mide y sube un artefacto. No puede escribir |
| `commit` | `contents: write` | Sin secrets. `radar commit-artifact` valida rutas, tamaños y esquema antes de escribir en la rama `data` |
| `deploy` | `contents: read`, `pages: write`, `id-token: write` | Genera el sitio y lo publica en Pages |
| `notify` | `contents: read`, `issues: write` | Abre el issue semanal y cierra el anterior |

Permisos globales vacíos, actions fijadas por SHA y `radar` instalado fijado por SHA.

### Patrón de dos LLM

```mermaid
flowchart LR
    T["Contenido de terceros<br/>README, DeepWiki, listas awesome,<br/>archivos de dependencias"] --> Q{"¿Se puede<br/>procesar con código?"}
    Q -- sí --> C["Código<br/>regex y parsers"]
    Q -- no --> L["LLM en cuarentena<br/>sin herramientas"]
    C --> V["Datos validados<br/>(esquema pydantic)"]
    L --> V
    V --> A["Agente con herramientas"]
    A --> H{"Confirmación humana"}
    H -- confirma --> W["Escritura<br/>ruta construida en código"]
    H -- no --> X["No se escribe"]
```

El agente nunca ve texto crudo de terceros: recibe fichas y campos ya validados.

## Evaluación

**Descubrimiento** (recall de repos esperados). Evaluación live de los 10 temas, 2 repeticiones (media y rango; `evals/results_live_v04.md`):

| Tema | Candidatos | recall_desc | recall@30 E_30 | recall@30 dependientes | No encontrados |
|---|---:|---:|---:|---:|---|
| llm-eval | 344 | 0.43 (0.43–0.43) | 0.14 (0.14–0.14) | 0.43 (0.43–0.43) | UKGovernmentBEIS/inspect_ai, comet-ml/opik, langfuse/langfuse, promptfoo/promptfoo |
| python-packaging | 56 | 0.36 (0.29–0.43) | 0.36 (0.29–0.43) | 0.36 (0.29–0.43) | prefix-dev/pixi, pypa/hatch, pypa/pip, pypa/pipx, python-poetry/poetry |
| vector-db | 163 | 0.93 (0.86–1.00) | 0.79 (0.71–0.86) | 0.71 (0.71–0.71) | chroma-core/chroma |
| web-scraping | 184 | 0.67 (0.67–0.67) | 0.67 (0.67–0.67) | 0.58 (0.50–0.67) | firecrawl/firecrawl, microsoft/playwright-python |
| static-sites | 228 | 0.71 (0.71–0.71) | 0.71 (0.71–0.71) | 0.57 (0.57–0.57) | meta/docusaurus, squidfunk/mkdocs-material |
| observability | 360 | 0.71 (0.71–0.71) | 0.21 (0.14–0.29) | 0.36 (0.29–0.43) | getsentry/sentry, prometheus/prometheus |
| js-testing | 158 | 0.75 (0.67–0.83) | 0.50 (0.33–0.67) | 0.75 (0.67–0.83) | jestjs/jest, vitest-dev/vitest |
| python-linting | 352 | 1.00 (1.00–1.00) | 0.43 (0.43–0.43) | 0.57 (0.57–0.57) | — |
| local-llm | 451 | 1.00 (1.00–1.00) | 0.50 (0.50–0.50) | 0.33 (0.33–0.33) | — |
| orchestration | 170 | 0.57 (0.57–0.57) | 0.43 (0.43–0.43) | 0.57 (0.57–0.57) | apache/airflow, dagster-io/dagster, spotify/luigi, temporalio/temporal |
| **Media** | | 0.71 | 0.47 | 0.52 | |

La primera evaluación live (v0.1, 5 temas, `evals/results_live_v01.md`) dio un recall_desc medio de 0.59; el ajuste del prompt de expansión (ver `docs/decisiones.md`) subió «python-packaging» de 0.14 a 0.36–0.57 según la corrida (el LLM varía las consultas). La CI recalcula los recall sin red desde las instantáneas grabadas (`evals/snapshots/`, `radar eval --mode offline`). Es normal que recall@30 por estrellas ganadas sea más bajo en temas maduros (observability, orchestration): las herramientas establecidas ganan pocas estrellas.

**Agente** (22 casos × 10 repeticiones, LLM real; `evals/results_agent_live.md`):

| Métrica | Valor |
|---|---|
| Ejecuciones | 230 |
| Herramienta correcta | 100% (229/230) |
| Herramienta y argumentos correctos | 96% (220/230) |
| Latencia media | 1.04 s |

Con el primer prompt, la herramienta salía correcta el 96 % de las veces y herramienta más argumentos el 87 % (`evals/results_agent_live_prompt_v1.md`). Los fallos eran sistemáticos (no traducía «compatible con Python 3.12» a `python>=3.12`, usaba `repo_details` en vez de `compare`, ignoraba «producción»). El prompt se ajustó con reglas explícitas, como se documenta en `docs/decisiones.md`.

**Verificación de métricas** ([evals/verify/report.md](evals/verify/report.md)): estrellas 10/10 (suma de la serie diaria igual a la diferencia de `stargazerCount` entre dos mediciones), dependientes 5/5 (igual a la ficha pública de ecosyste.ms) y CAF 5/5 dentro de la tolerancia (4 iguales, 1 con diferencia de 1; `stats/contributors` solo cubre los 100 autores principales).

## Seguridad

Reglas no negociables del diseño (sección 15.2) y cómo se cumplen:

| Regla | Cómo se cumple |
|---|---|
| Los tokens nunca aparecen en archivos, logs, commits, issues ni prompts | Tokens solo en memoria (entorno); `Settings.__repr__` los oculta; errores sin detalle; sin telemetría |
| Ningún contenido de terceros llega crudo al LLM con herramientas | README y respuestas de DeepWiki pasan por un LLM en cuarentena que devuelve JSON validado |
| Lo que se puede procesar con código se procesa con código | Enlaces, dependencias y métricas se calculan con regex y parsers; la descripción del repo se trunca a 200 caracteres |
| Cada job pide solo los permisos que necesita; el que tiene secrets no escribe y el que escribe valida | `collect` (secrets, solo lectura) → `commit` (escribe, sin secrets, valida el artefacto con `radar commit-artifact`) |
| Las fuentes externas opcionales nunca bloquean el pipeline | Caché con fecha y timeouts para ecosyste.ms y DeepWiki |

Además: el dashboard usa Jinja2 con autoescape, sin HTML crudo y con CSP `default-src 'none'; script-src 'self'` (sin scripts externos ni en línea); el issue semanal se genera con una plantilla sin LLM y con saneamiento de menciones (`@usuario`, `#123`); las escrituras del chat exigen confirmación.

## Consumo de API medido

Primera medición de `llm-eval` (primera semana, sin caché): 569 peticiones core de GitHub, 4 de Search, 8 de GraphQL y 289 a ecosyste.ms. En la ejecución siguiente, con la caché por repo y semana, bajó a 32–70 peticiones core (detalle en `docs/consumo.md`). El diseño estimaba 370–900 peticiones la primera semana y 220–550 las siguientes.

## Trabajo relacionado

| Producto | Búsqueda por tema | IA | Métricas / tendencias | Seguimiento propio | Automatización | Abierto |
| --- | --- | --- | --- | --- | --- | --- |
| OSS Insight | Lenguaje natural (SQL) | Data Explorer, MCP | Rankings, colecciones | No | De plataforma | Sí |
| Trendshift | Topic, lenguaje | No | Estrellas ganadas por periodo | No | De plataforma | Sí |
| GitHub Trending | Lenguaje | No | Momento actual | No | — | No |
| best-of-generator | Lista manual | No | Projectrank, sube/baja | Sí | Actions semanal | Sí |
| AI Research Agent | Consultas fijas | Resúmenes | Ranking diario | Sí | Actions diario | Sí |
| DeepGit | Lenguaje natural | Reranking | Al buscar | No | No | Sí |
| DeepWiki | Un repo | Wiki y chat | No | No | — | No |
| **Radar** | **Lenguaje natural + listas awesome** | **Fichas y chat** | **4 métricas estándar** | **Sí, versionado** | **Actions semanal + issue** | **Sí** |

## Limitaciones y pendientes

- **Recall bajo cuando la descripción no usa las palabras de la consulta:** la Search API exige todos los términos y no reduce palabras a su raíz. En «llm-eval» no aparecen inspect_ai, opik, langfuse ni promptfoo (recall_desc 0.43).
- **Dependencias dinámicas en `pyproject.toml`** (p. ej. vllm con `dynamic = ["dependencies"]`): no se pueden conocer sin ejecutar código; sin `requirements.txt` raíz, el requisito de GPU sale «no» si el resto no da señal.
- **Dependientes** favorecen a proyectos antiguos; las **estrellas** no son uso y pueden inflarse o comprarse.
- **CAF** usa `stats/contributors`, que solo cubre los 100 autores principales y puede responder 202 mientras GitHub calcula.
- **Falta el PAT de solo lectura** `RADAR_GH_READONLY`: mientras tanto `collect` usa el `GITHUB_TOKEN` del job (1000 peticiones/h; una investigación usa unas 570 la primera semana).
- La regla de GitHub que desactiva crons tras 60 días sin actividad no está verificada; el chat puede reactivar el workflow.
- Video pendiente de grabar (guion en `docs/guion-video.md`).

## Desarrollo

```bash
pip install -e ".[app,dev]"
pytest -q            # tests (sin red; las pruebas "live" están excluidas por defecto)
ruff check .         # lint
mypy                 # tipos (src/radar)
radar eval           # descubrimiento, offline sobre instantáneas
radar eval-agent     # agente, offline sobre respuestas grabadas
```

`radar eval --mode live` y `radar eval-agent --mode live` llaman a las APIs reales y se ejecutan a mano.

## Licencia

MIT. Ver [LICENSE](LICENSE).
