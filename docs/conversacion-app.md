# Conversación con guion en la app Streamlit (AppTest, LLM y APIs reales, 2026-12-05)

Generada con `streamlit.testing.v1.AppTest` sobre `src/radar/app.py` (criterio de terminado de v0.3). Se guarda solo en local.


---
> **Usuario 1:** ¿Qué hay de nuevo en frameworks de agentes LLM escritos en Python?  _( 336 s )_

---
> **Usuario 2:** Ordénalos por aceleración  _( 26 s )_

---
> **Usuario 3:** Dame los detalles del primero  _( 3 s )_

---
> **Usuario 4:** Guárdala como agentes-llm  _( 1 s )_

Botones visibles: ['Confirmar', 'Cancelar', 'Nueva investigación']

Clic en «Confirmar».

## Estado final de la app
**user:** ¿Qué hay de nuevo en frameworks de agentes LLM escritos en Python?
**assistant:** **Frameworks de agentes LLM escritos en Python (ordenados por estrellas ganadas en los últimos 30 días)**  

| repositorio | estrellas 30 d | aceleración relativa | dependientes | CAF | descripción (GitHub) |
|-------------|----------------|-----------------------|-------------|-----|-----------------------|
| NVIDIA/auto-ontology | +11,469 | +0.91 (historia parcial) | sin paquete | 3 | Auto Ontology is a Python framework for building semantic, graph‑based reasoning layers over data. It enables deterministic query generation, better context retrieval, and more explainable AI for LLM |
| NousResearch/hermes-agent | +8,751 | -0.24 (historia parcial) | 0 | 2 | The agent that grows with you |

**Fuentes de los datos**: resultados de la búsqueda de repositorios en GitHub con filtro `language:python`, ordenados por “stars_30d”.  

¿Te gustaría guardar y seguir investigando sobre estos repositorios? (puedes confirmar para crear una investigación guardada).
**user:** Ordénalos por aceleración
**assistant:** **Frameworks de agentes LLM (Python) ordenados por aceleración relativa**

| repositorio | aceleración relativa | estrellas 30 d | dependientes | CAF | descripción (GitHub) |
|-------------|----------------------|----------------|-------------|-----|------------------------|
| microsoft/agent-framework | +3.05 | +170 | 0 | 7 | A framework for building, orchestrating and deploying AI agents and multi‑agent workflows with support for Python and .NET. |
| mozarkai/optics-framework | +2.69 | +453 | 0 | 1 | Open‑source test automation for Android, iOS, web, smart TV and Bluetooth devices. Write tests as CSV/YAML, record them live, or let an AI agent build them over MCP. |
| google-research/paper-orchestra | +1.58 (historia parcial) | +7,141 | sin paquete | 1 | Multi‑agent framework for automated AI research paper writing. |
| holoviz/lumen | +1.18 | +50 | 1 | 2 | Agent framework turning natural language into SQL, charts, dashboards and reports. |
| NVIDIA/SkillEvaluator | +0.94 (historia parcial) | +4,176 | 0 | 2 | Multi‑tier framework for evaluating AI agent skills and plugins with quality gates, security scanning, harness compatibility checks, semantic overlap detection, synthetic evaluation dataset generation. |
| NVIDIA/auto-ontology | +0.91 (historia parcial) | +11,469 | sin paquete | 3 | Auto Ontology is a Python framework for building semantic, graph‑based reasoning layers over data. It enables deterministic query generation, better context retrieval, and more explainable AI for LLM. |
| alfredfrancis/ai-chatbot-framework | +0.89 | +26 | sin paquete | 1 | A lean, self‑hosted AI agent that everyone can use. Each person gets an assistant with its own private computer, their files, skills, app connections and scheduled jobs. |
| KHenryAegis/VulnBot | +0.81 | +42 | sin paquete | 1 | Autonomous Penetration Testing for a Multi‑Agent Collaborative Framework. |
| heymrun/heym | +0.64 (historia parcial) | +829 | sin paquete | 2 | Build agentic systems. Run them with confidence. Orchestrate agents, automate business processes, inspect every execution, and keep humans in control. Deploy Heym on your own infrastructure (k8s‑docker). |
| Tracer-Cloud/opensre | +0.62 (historia parcial) | +5,552 | 0 | 3 | The open‑source agent for CI/CD reliability. |
| RISE-X-Lab/OpenCollab | +0.46 (historia parcial) | +603 | sin paquete | 1 | A research‑friendly, high‑performance multi‑agent collaboration coding framework. |
| SpriteCook/skills | +0.36 (historia parcial) | +14 | sin paquete | 1 | Skills for autonomous agents generating pixel art using SpriteCook. |
| pbakaus/impeccable | +0.33 | +18,740 | 0 | 1 | The design vocabulary for your coding agent. Steer with polish and bolder, review with critique and audit, catch AI slop before it ships. |
| whitecircle/halo | +0.30 (historia parcial) | +1,586 | 0 | 2 | Halo is an open‑source framework built by White Circle for training large language and multimodal models. |

*Solo los repositorios que aparecen en el top 30 con métricas disponibles están listados. Los valores provienen de la herramienta `repo_details` y de la ordenación solicitada.*  

¿Quieres guardar esta investigación o profundizar en alguno de estos repositorios?
**user:** Dame los detalles del primero
**assistant:** **Detalles del repositorio `microsoft/agent-framework`**

| métrica | valor |
|--------|-------|
| **estrellas 30 días** | +170 |
| **aceleración relativa** | +3.05 |
| **dependientes** | 0 |
| **CAF** | 7 |
| **último commit** | hace 1 día |
| **estrellas totales** | 172 |
| **licencia** | MIT |
| **lenguaje** | Python |
| **descripción (GitHub)** | A framework for building, orchestrating and deploying AI agents and multi‑agent workflows with support for Python and .NET. |
| **qué es (README)** | Microsoft Agent Framework es un framework abierto y multiplataforma para crear agentes de IA y flujos de trabajo multi‑agente de nivel producción en .NET, Python y Go. |
| **edad** | 1.6 años |
| **requisitos** | — (ninguno especificado) |

**Explicaciones de las métricas (según `repo_details`)**

- **estrellas 30 días**: número de estrellas obtenidas en los últimos 30 días. Un valor alto indica reciente interés, pero no implica uso.  
- **aceleración relativa**: medida de la variación del ritmo de estrellas respecto a periodos anteriores. Valor positivo (+3.05) indica que el proyecto está acelerando rápidamente.  
- **dependientes**: número de paquetes que declaran este repo como dependencia en el ecosistema (pypi). “0” significa que no hay paquetes registrados que lo utilicen.  
- **CAF** (Contributor Absence Factor): número de personas cuya contribución suma al menos la mitad de los commits totales, excluyendo bots. Un CAF de 7 indica que al menos 7 contribuyentes están activamente involucrados.  

¿Deseas guardar esta investigación o profundizar en algún otro aspecto del repositorio?
**user:** Guárdala como agentes-llm
**assistant:** He creado la investigación con el identificador **agentes-llm**. Por favor, confirma en la interfaz para que se guarde de forma definitiva.
(tabla: 336 filas; primeras: morluto/rea, stablyai/orca, mattpocock/skills)
(tabla: 344 filas; primeras: morluto/rea, stablyai/orca, mattpocock/skills)
(tabla: 347 filas; primeras: morluto/rea, stablyai/orca, mattpocock/skills)
(tabla: 347 filas; primeras: microsoft/agent-framework, mozarkai/optics-framework, google-research/paper-orchestra)
(tabla: 1 filas; primeras: microsoft/agent-framework)
(info: Investigación «agentes-llm» guardada en el almacén local.)

Excepciones: []
