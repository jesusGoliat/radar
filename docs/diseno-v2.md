# Radar — Diseño del sistema (v2)

**Agente investigador de repositorios en GitHub** · versión corregida · Dec 5, 2026 · @jesus

Radar es un agente con chat que investiga qué herramientas hay en GitHub sobre un tema. Filtra el ruido, mide cada repo con **cuatro métricas tomadas de sistemas existentes**, resume los README y vuelve a medir cada semana. No combina las métricas en un puntaje ni pone etiquetas: muestra los números y el usuario decide.

## Cambios respecto a la versión anterior

Esta versión elimina una métrica, corrige tres fórmulas y quita una dependencia circular en el orden. La tabla resume cada cambio y su motivo.

| Área | Cambio | Motivo |
| --- | --- | --- |
| Maintained (OpenSSF) | **Eliminada.** Se sustituye por el dato «último commit» | Con el filtro de actividad de 180 días y ≥ 50 estrellas, casi todos los candidatos llegan al tope de 10. Además, el cálculo de respaldo contaba issues de cualquier persona y no solo de mantenedores |
| Aceleración relativa | Las ventanas se recortan a la edad del repo; el piso baja de 1 a 0.1 estrellas/día; no se calcula con menos de 90 días de historia | El piso de 1/día anulaba la normalización en la mayoría de los repos. Los días previos a la creación inflaban la aceleración de los repos jóvenes |
| Dependientes | El valor principal es `dependent_packages_count`. Los repos dependientes se muestran aparte, sin sumarlos. Se calcula para todos los candidatos | Sumar dos escalas distintas era un puntaje combinado. Calcularlo solo para los finalistas hacía circular el orden por dependientes |
| CAF | El total sale de la misma lista de contribuidores, sin bots | Usar `history.totalCount` incluía bots y autores sin cuenta, y el CAF salía más bajo de lo real |
| Finalistas | Se eligen después de medir a todos con las tres métricas baratas | Cualquier orden inicial es válido sin datos faltantes |
| Novedades | Los cambios de estrellas y dependientes se ordenan por cambio relativo con piso | Con el cambio absoluto siempre ganaban los repos grandes |
| Ficha del LLM | Se quitan `madurez_aparente` y `similares` | La primera era una calificación. La segunda podía inventar repos |
| Evaluación | Se separan el recall del descubrimiento y el recall@30 por orden | El recall@30 dependía del orden elegido |
| Agente | Bucle propio de llamadas a herramientas, sin LangChain | 8 herramientas no justifican el framework; es más fácil depurar y explicar |
| Datos | La medición se guarda una vez por repo y semana, compartida entre investigaciones | Las investigaciones se solapan y repetir peticiones es caro |
| Estimación | 90–130 h (antes 75–108 h) | Evaluaciones y verificación de métricas suelen tomar más de lo previsto |

## 1. Principios de diseño

### 1.1 Medir, no calificar

Cada número viene de una métrica que ya usa un sistema reconocido: CHAOSS, npms.io, GitHub Trending, Trendshift o ecosyste.ms. No hay puntajes con pesos propios ni etiquetas como «despegando». Radar muestra los valores y el usuario decide.

Radar sí hace tres selecciones, documentadas y visibles:

1. **Filtros de ruido** (sección 5): descartan archivados, forks, repos sin licencia y tutoriales.
2. **Filtro de requisitos** (sección 8): solo si el usuario lo pide.
3. **Corte de 30 finalistas**: los primeros 30 según el orden elegido reciben CAF, requisitos y ficha del LLM.

Las tres se nombran en el dashboard. Así la transparencia no depende de que «no se clasifique nada».

### 1.2 Resumen del sistema

| Tema | Diseño |
| --- | --- |
| Medición | 4 métricas estándar, mostradas sin combinar |
| Tendencia | Aceleración relativa de estrellas, sin etiquetas |
| Orden | Por cualquier métrica; el agente elige el orden inicial según la petición |
| Novedades | Hechos: entradas, salidas y mayores cambios relativos |
| Descubrimiento | Search API con expansión de consulta + listas awesome |
| LLM | Un modelo, configurable por rol; solo resume, nunca calcula métricas |
| Notificaciones | Issue semanal + feed + resumen en la app |
| Evaluación | Conjunto de evaluación + verificación de métricas contra sus fuentes |

### 1.3 Contexto de la plataforma

- **La lista de stargazers ya no es pública.** Desde julio de 2026 solo la ven administradores y colaboradores del repo. Radar no la necesita: todas las métricas usan datos agregados.
- **`GET /repos/{owner}/{repo}/stargazers/history`** existe desde el 4 de septiembre de 2026. Devuelve conteos diarios agrupados por semana de calendario, de la más reciente a la más antigua, hasta la creación del repo. En repos públicos no exige autenticación. Los límites de semana no están garantizados en UTC.
- **Pendiente:** medir el rate limit real de ese endpoint con token (sección 16).

## 2. Panorama competitivo y posicionamiento

Ninguna herramienta reúne búsqueda en lenguaje natural, seguimiento propio versionado, aviso semanal de novedades y métricas estándar con su fórmula a la vista.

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

Frase de posicionamiento: *«investigas conversando, y el sistema mantiene viva esa investigación midiendo cada semana con métricas reconocidas»*.

## 3. Cómo se usa

### 3.1 La primera vez

1. Abres la app en tu equipo. Las credenciales se leen del entorno y solo viven en memoria.
2. Escribes: *«Busca herramientas open source para evaluar agentes LLM, en Python y activas.»*
3. El agente genera varias búsquedas, filtra el ruido y mide a todos los candidatos con estrellas, aceleración y dependientes.
4. Ordena según tu petición, completa CAF, requisitos y ficha para los 30 primeros, y te muestra la tabla.
5. Puedes pedir otro orden, comparar repos o preguntar detalles.
6. Te pregunta si quieres guardar y seguir la investigación. Solo escribe en tu repo si confirmas.

### 3.2 Mientras no estás

Cada lunes, GitHub Actions repite las búsquedas guardadas, vuelve a medir, actualiza las fichas cuyo README cambió, publica el dashboard y abre un issue con las novedades.

### 3.3 Cuando vuelves

La app te cuenta qué cambió desde tu última visita: qué repos entraron, cuáles salieron y qué métricas cambiaron más. El issue semanal te llega aunque no abras la app.

## 4. Arquitectura

La app de chat y el workflow semanal usan el mismo paquete `radar`. El workflow lo instala fijado por SHA y no tiene agente: es un pipeline determinista donde el LLM solo resume README.

&#91;embedded content: Arquitectura de Radar · local, servicios externos, Actions y tu cuenta\]

La autonomía existe solo en el chat, donde tú supervisas. El job `collect` es el único con la API key del LLM y no puede escribir.

### 4.1 Módulos del paquete `radar`

| Módulo | Responsabilidad |
| --- | --- |
| `radar.discovery` | Search API, expansión de consulta, minado de listas awesome, deduplicación |
| `radar.noise` | Filtros de tutoriales, listas, archivados, forks, sin licencia |
| `radar.metrics.stars` | Estrellas ganadas y aceleración relativa |
| `radar.metrics.dependents` | Dependientes (ecosyste.ms) |
| `radar.metrics.caf` | Contributor Absence Factor |
| `radar.requirements` | Parseo de archivos de dependencias |
| `radar.cards` | Fichas del LLM en cuarentena, validación y caché |
| `radar.agent` | Bucle de llamadas a herramientas del chat |
| `radar.storage` | JSONL en la rama `data`, caché por repo y semana |
| `radar.site` | Dashboard estático y feed |
| `radar.notify` | Issue semanal |
| `radar.evals` | Conjunto de evaluación y verificación de métricas |

## 5. Descubrimiento de candidatos y filtros de ruido

Los candidatos salen de dos fuentes, se deduplican y pasan por filtros que casi no cuestan peticiones extra.

### 5.1 Fuente A: Search API con expansión de consulta

El agente genera de 3 a 5 consultas complementarias a partir de tu petición:

```yaml
queries:
  - "llm evaluation framework language:python"
  - "topic:llm-evaluation language:python"
  - "agent evaluation benchmark language:python"
  - "llm testing assertions language:python"
filters:
  pushed: ">=2026-06-08"   # "activas" = últimos 180 días
  stars: ">=50"            # valor por defecto en el código
  archived: false
```

- Los filtros tienen **valores por defecto en el código**. El LLM solo los cambia si tú los mencionas: en una prueba con 5 modelos, el mínimo de estrellas inventado varió entre 5 y 1,000.
- Máximo 5 consultas, una página de 100 resultados cada una: 5 peticiones (límite de Search: 30 por minuto).
- Las consultas se guardan en `config.yml`; el workflow las repite tal cual, sin LLM.

### 5.2 Fuente B: listas awesome

Cuando una búsqueda devuelve una lista awesome relevante, sus enlaces se suman como candidatos. Se hace con código, sin LLM.

1. Descargar el README de la lista (con ETag).
2. Extraer enlaces con `https?://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})`.
3. Descartar rutas que no son repos (`/issues`, `/blob/`, `/wiki`, `/topics`) y normalizar nombres.
4. Límite: 150 repos por lista, 2 listas por investigación.

Los repos de una lista no pasan el filtro de estrellas ni de actividad de la Search API. Se les aplican los mismos filtros con los metadatos de GraphQL, en el mismo lote que la deduplicación.

### 5.3 Deduplicación

La clave es `nameWithOwner` en minúsculas devuelto por GraphQL, que sigue renombres y transferencias. Si un repo llega por varias fuentes se guardan todas (`sources: [search, awesome:owner/lista]`).

### 5.4 Filtros de ruido

| Categoría | Detección | Tratamiento |
| --- | --- | --- |
| Archivados | Campo `archived` | Se descartan |
| Forks | Campo `fork` | Se descartan |
| Sin licencia | `license` nulo | Se descartan |
| Sin actividad | `pushedAt` anterior a 180 días | Se descartan (se vuelve a comprobar cada semana) |
| Tutoriales, cursos, demos | Nombre, topics y descripción; casos ambiguos entre los finalistas: campo `es_tutorial` de la ficha | Se descartan |
| Listas awesome | Nombre y topics; casos ambiguos: campo `es_lista_awesome` | Se usan como fuente (5.2) y se muestran marcadas |

### 5.5 Embudo estimado

| Etapa | Repos |
| --- | --- |
| Search API (5 consultas) | 200–400 |
| Listas awesome (≤ 2) | 0–300 |
| Tras deduplicar | 250–500 |
| Tras filtros de ruido: estrellas, aceleración y dependientes | 150–350 |
| Finalistas: CAF, requisitos y ficha | 30 |

## 6. Las cuatro métricas

Cada repo se mide con cuatro valores que se muestran tal cual, sin combinarse. Junto a ellos van cinco datos de contexto sin fórmula: estrellas totales, fecha del último commit, edad del repo, licencia y lenguaje.

### 6.1 Estrellas ganadas en 30 días: ¿llama la atención ahora?

**Origen:** GitHub Trending («estrellas hoy / esta semana») y Trendshift («ganadas esta semana»).

```latex
E_{30} = \sum_{d = t-29}^{t} s_d
```

| Variable | Significado |
| --- | --- |
| t | Día de la medición |
| s\_d | Estrellas ganadas el día d |
| E\_30 | Suma de los últimos 30 días |

**Cómo leerlo:** alto = el proyecto está en conversación. Bajo no es malo: las herramientas maduras ganan pocas estrellas porque ya todos las conocen.

**Límites:** una estrella no significa uso; un post viral la infla; se pueden comprar.

### 6.2 Aceleración relativa: ¿su ritmo sube o baja?

**Origen:** fórmula *downloadsAcceleration* de npms.io, adaptada en dos puntos: se aplica a estrellas en vez de descargas, y se divide entre el ritmo del último año para comparar repos de distinto tamaño.

Primero, el promedio diario de cada ventana. Si el repo tiene menos días que la ventana, se divide entre los días que existe:

```latex
E_w = \sum_{d = t-w+1}^{t} s_d, \qquad m_w = \frac{E_w}{\min(w,\, A)}, \qquad w \in \{30,\, 90,\, 180,\, 365\}
```

Aceleración de npms, con estrellas:

```latex
a = 0.25\,(m_{30} - m_{90}) + 0.25\,(m_{90} - m_{180}) + 0.5\,(m_{180} - m_{365})
```

Aceleración relativa (adaptación de Radar):

```latex
a_{\text{rel}} = \frac{a}{\max(m_{365},\; m_{\min})}, \qquad m_{\min} = 0.1 \text{ estrellas/día}
```

| Variable | Significado |
| --- | --- |
| A | Edad del repo en días |
| w | Tamaño de la ventana en días |
| E\_w | Estrellas ganadas en los últimos w días |
| m\_w | Promedio de estrellas por día en la ventana w, contando solo los días que el repo existe |
| 0.25, 0.25, 0.5 | Pesos de npms para cada comparación entre ventanas |
| a | Aceleración absoluta, en estrellas por día |
| m\_min | Piso del denominador: 0.1 estrellas/día, unas 36 al año |
| a\_rel | Aceleración expresada en múltiplos del ritmo anual |

**Reglas por edad:**

- A < 90 días: no se calcula; se muestra «— (repo nuevo)».
- 90 ≤ A < 365 días: se calcula y se marca «historia parcial».
- m\_365 < m\_min: se marca «base baja», porque el valor depende del piso.

**Ejemplo 1 (repo mediano):** m\_30 = 20, m\_90 = 15, m\_180 = 10, m\_365 = 6. Entonces a = 0.25 × 5 + 0.25 × 5 + 0.5 × 4 = 4.5 y a\_rel = 4.5 / 6 = 0.75.

**Ejemplo 2 (repo pequeño):** m\_30 = 0.5, m\_90 = 0.3, m\_180 = 0.2, m\_365 = 0.1. Entonces a = 0.125 y a\_rel = 1.25. Con el piso anterior de 1 estrella/día habría dado 0.125, y un repo que quintuplicó su ritmo habría parecido estable.

**Ejemplo 3 (repo joven a ritmo constante):** A = 200 días y 3 estrellas diarias desde su creación. Todas las ventanas dan m = 3, así que a = 0. Sin recortar las ventanas, m\_365 habría sido 1.6 y a\_rel habría salido positivo sin que el ritmo cambiara.

**Cómo leerlo:** 0 = ritmo constante; positivo = acelera; negativo = se frena. Es una medida para comparar y ordenar, no un porcentaje exacto de crecimiento.

**Límites:** hereda los de las estrellas y es ruidosa con pocas estrellas; por eso existe la marca «base baja».

### 6.3 Dependientes: ¿otros proyectos lo usan?

**Origen:** señal usada por npms.io, best-of-generator y OpenSSF Criticality Score; dato de ecosyste.ms.

```latex
D(r) = \big|\{\, p \;:\; p \text{ es un paquete publicado que declara a } r \text{ como dependencia} \,\}\big|
```

| Variable | Significado |
| --- | --- |
| r | El repo medido (si publica varios paquetes, el que tiene más dependientes) |
| p | Cualquier otro paquete publicado en un registro (PyPI, npm, etc.) |

**Valor mostrado:** `dependent_packages_count`. El número de repos dependientes (`dependent_repos_count`) aparece en la ficha como dato aparte, sin sumarse: mide otra cosa y su escala es mucho mayor, porque incluye forks y tutoriales.

**Regla:** si el repo no publica paquete, el valor es **«sin paquete»**, no 0. Muchas herramientas (apps, CLIs) no se importan como librería.

**Cómo leerlo:** decenas = alguien lo usa en serio; miles = infraestructura del ecosistema.

**Límites:** favorece a los proyectos antiguos; un repo de 2 meses no tiene dependientes aunque sea excelente.

### 6.4 Contributor Absence Factor (CAF): ¿depende de pocas personas?

**Origen:** métrica de CHAOSS (Linux Foundation), antes llamada *Bus Factor*.

Se ordenan los contribuidores humanos de mayor a menor número de commits; el total se calcula sobre esa misma lista:

```latex
\text{CAF} = \min \left\{ k \;:\; \sum_{i=1}^{k} c_{(i)} \;\ge\; 0.5 \sum_{i=1}^{n} c_{(i)} \right\}
```

| Variable | Significado |
| --- | --- |
| n | Contribuidores humanos listados por GitHub (sin bots) |
| c\_(i) | Commits del contribuidor en el lugar i, ya ordenados |
| 0.5 × suma | La mitad del total de commits de esa misma lista |

**Ejemplo:** commits = \[400, 200, 100, 50, …\], total 1,000. Con k = 2: 400 + 200 = 600 ≥ 500. **CAF = 2.**

**Cómo leerlo:** 1 = una persona hace más de la mitad; 2–3 = normal en proyectos pequeños; 5 o más = trabajo repartido.

**Límites:** todos los commits valen igual; si la persona principal se fue hace tiempo, el CAF no lo refleja. Si GitHub trunca la lista (más de 500 contribuidores con detalle), se marca «lista truncada».

### 6.5 Ficha de presentación de cada repo

| Columna | Ejemplo |
| --- | --- |
| Estrellas ganadas (30 días) | +540 |
| Aceleración relativa | +0.75 · o «— (repo nuevo)» |
| Dependientes (paquetes) | 310 · o «sin paquete» |
| CAF | 2 |
| Último commit | hace 3 días |

En la ficha también aparecen: estrellas totales, repos dependientes, edad, licencia, lenguaje, requisitos (sección 8) y el resumen del LLM (qué es, para qué sirve, categoría según el README).

### 6.6 Métricas y alternativas descartadas

| Elemento | Motivo |
| --- | --- |
| Maintained (OpenSSF Scorecard) | Llega al tope con 12 actividades en 90 días. Tras el filtro de actividad, casi todos los candidatos sacarían 10. Su cálculo de respaldo no podía distinguir a los mantenedores sin muchas peticiones extra. El dato «último commit» cubre lo útil: detectar repos que se paran |
| Puntaje combinado con pesos | Los pesos no tendrían respaldo en un sistema existente |
| Etiquetas de tendencia (p. ej. «Despegando») | Requerirían umbrales propios y calibración |
| Penalización por estrellas sospechosas | StarScout necesita la lista de stargazers, que ya no es pública |
| Criticality Score | Pide 10 señales para medir algo distinto (importancia para el ecosistema) |
| Projectrank de best-of | Repite lo que cubren estrellas y dependientes; mezcla popularidad y calidad |

## 7. Cómo se obtiene cada dato y cómo se ordena

Tres métricas se calculan para todos los candidatos filtrados; solo el CAF se reserva a los 30 finalistas. Así cualquier orden inicial tiene todos sus datos.

### 7.1 Resumen

| Dato | Fuente | ¿A quién? | Peticiones por repo |
| --- | --- | --- | --- |
| Estrellas ganadas y aceleración | `stargazers/history` | Todos los candidatos filtrados | 2 la primera vez; 1 por semana después |
| Dependientes | ecosyste.ms | Todos los candidatos filtrados | 1 (cuota de ecosyste.ms, no de GitHub) |
| CAF | REST `contributors` | 30 finalistas | 1–5 |
| Último commit, edad, estrellas totales, licencia, lenguaje | GraphQL por lotes con alias | Todos | Parte de un lote |

### 7.2 Estrellas ganadas y aceleración

Fuente: `GET /repos/{owner}/{repo}/stargazers/history`.

- Cada página trae hasta 30 semanas, con `total` semanal y arreglo `days` (domingo a sábado). Para 365 días hacen falta 2 páginas (53 semanas).
- Se expande a una serie diaria s\_d y se suman las ventanas E\_30, E\_90, E\_180 y E\_365.
- Los límites de semana no están garantizados en UTC: las ventanas pueden desplazarse un día. Con ventanas de 30 días o más el efecto es despreciable.
- La respuesta cruda se guarda una vez por repo (sección 11) y los cálculos se rehacen al leer.
- **Optimización semanal:** la historia anterior no cambia. Cada semana basta con pedir la primera página y unirla con lo guardado.

### 7.3 Dependientes

Fuente: `packages.ecosyste.ms`, búsqueda de paquetes por URL del repositorio.

- Campos: `dependent_packages_count`, `dependent_repos_count`, `ecosystem`.
- Si un repo publica varios paquetes, se toma el de más dependientes.
- Sin resultados = «sin paquete».
- Identificarse con correo en el `User-Agent` para entrar al *polite pool*. Límite citado: 5,000 peticiones por hora por IP; 350 candidatos caben con holgura.
- Caché semanal; si el servicio no responde, se usa el último valor guardado y se marca su fecha.
- **Por verificar:** nombre exacto del endpoint de búsqueda por URL en la especificación OpenAPI.

### 7.4 Contributor Absence Factor

Fuente: `GET /repos/{owner}/{repo}/contributors?per_page=100`.

- GitHub devuelve los contribuidores ordenados por commits en la rama principal, con el campo `contributions`.
- Se excluyen bots: `type == "Bot"` o sufijo `[bot]`.
- Se paginan todas las páginas hasta el final (máximo 5). El total es la suma de esa misma lista, así numerador y denominador cuentan lo mismo.
- La mayoría de los repos tiene menos de 100 contribuidores: 1 petición.

### 7.5 Lote de GraphQL

Un lote con alias por cada 50 repos trae metadatos, filtros y datos de contexto:

```graphql
r0: repository(owner: "confident-ai", name: "deepeval") {
  nameWithOwner isArchived isFork createdAt pushedAt stargazerCount
  licenseInfo { spdxId } primaryLanguage { name }
  defaultBranchRef { target { ... on Commit { history(first: 1) { nodes { committedDate } } } } }
}
```

### 7.6 Cómo se ordenan los resultados

Sin puntaje combinado, el orden es la forma de comparar. Reglas:

1. **Cualquier columna es ordenable**, en el dashboard y en el chat («ordénalos por dependientes»). El orden por CAF solo aplica a los finalistas.
2. **El agente elige el orden inicial** según tu petición:

| Tipo de petición | Orden inicial | Desempate | Al final |
| --- | --- | --- | --- |
| «¿Qué hay de nuevo?», «¿qué está surgiendo?» | E\_30 descendente | a\_rel | — |
| «¿Qué está acelerando?» | a\_rel descendente | E\_30 | Repos nuevos («—») |
| «¿Qué uso en producción?», «lo más usado» | D descendente | E\_30 | «Sin paquete» |
| Sin indicación | E\_30 descendente | D | — |

3. **Repos sin commits en 90 días** (la ventana del check Maintained de OpenSSF) se muestran al final, atenuados, con la nota «sin commits en 90 días». No se ocultan.
4. **Finalistas:** después de medir a todos, los 30 primeros según el orden inicial reciben CAF, requisitos y ficha del LLM. Si cambias el orden en el chat, el agente completa esos datos para los nuevos primeros.

## 8. Filtro de requisitos

Permite pedir *«que no necesite GPU»*, *«compatible con Python 3.12»* o *«que no dependa de OpenAI»*. Se aplica a los finalistas con reglas deterministas.

### 8.1 Obtención

Los archivos se piden en un lote de GraphQL, solo para los finalistas:

```graphql
pyproject: object(expression: "HEAD:pyproject.toml") { ... on Blob { text isTruncated byteSize } }
requirements: object(expression: "HEAD:requirements.txt") { ... on Blob { text isTruncated byteSize } }
packagejson: object(expression: "HEAD:package.json") { ... on Blob { text isTruncated byteSize } }
```

### 8.2 Reglas

| Archivo | Parser | Qué se extrae |
| --- | --- | --- |
| `pyproject.toml` | `tomllib` | dependencias, extras, `requires-python` |
| `requirements.txt` | `packaging.requirements` | nombres y marcadores |
| `package.json` | `json` | `dependencies`, `engines.node` |

| Requisito | Señal |
| --- | --- |
| GPU obligatoria | Dependencia obligatoria en {`cupy`, `tensorflow-gpu`, `vllm`, `flash-attn`, `nvidia-*`, `bitsandbytes`} |
| GPU opcional | Esas dependencias solo en extras |
| Proveedor LLM obligatorio | Dependencia obligatoria en {`openai`, `anthropic`, `google-genai`, `cohere`} |
| Versión de Python | `requires-python` evaluado con `packaging.specifiers.SpecifierSet` |

**Estados:** `cumple`, `no cumple`, `desconocido`. Sin archivo o con archivo truncado el estado es `desconocido`, que **no se descarta**. `torch` por sí solo no implica GPU.

El agente traduce tu petición a valores enumerados (`no_gpu`, `python>=3.12`, `no_openai`); el código rechaza cualquier otro valor.

## 9. El modelo de lenguaje

Un solo modelo cubre los tres roles en el MVP: chat con herramientas, fichas de README y narración en la app. Es gpt-oss:120b, el más rápido en llamadas a herramientas en una prueba con 5 modelos, con JSON válido y disponible también en Groq como respaldo. La configuración es por rol (`base_url`, clave y modelo), así que separar modelos después es editar `config.yml`.

### 9.1 Ficha de cada repo

El LLM en cuarentena lee el README y devuelve JSON con cinco campos:

| Campo | Contenido |
| --- | --- |
| `que_es` | Una frase descriptiva |
| `para_que_sirve` | Casos de uso que el README declara |
| `categoria` | Tipo de herramienta según el README (librería, CLI, app, benchmark…) |
| `es_tutorial` | Booleano, para el filtro de ruido |
| `es_lista_awesome` | Booleano, para el filtro de ruido |

La ficha no tiene campos de calificación. El dashboard la presenta como «resumen del README», separada de las métricas.

- **Caché:** clave = SHA del README + versión del prompt + modelo.
- **JSON garantizado:** esquema en el prompt, validación con pydantic, hasta 2 reintentos con el error; si falla, ficha `pendiente`.
- **El LLM no calcula ninguna métrica.** Todas las cifras salen de código.

## 10. El agente de chat

El agente es un bucle propio de llamadas a herramientas sobre el SDK del proveedor (API compatible con OpenAI), sin LangChain. Con 8 herramientas, el bucle cabe en unas 150 líneas, se depura con un log por turno y se explica fácil en el README.

### 10.1 Herramientas

| Herramienta | Qué hace | ¿Escribe? |
| --- | --- | --- |
| `search_repos` | Expansión de consulta, Search API, listas awesome, filtros y métricas para todos los candidatos | No |
| `repo_details` | Las cuatro métricas con su desglose y procedencia | No |
| `read_readme` | Ficha validada (nunca el texto crudo) | No |
| `compare` | Tabla comparativa de varios repos | No |
| `sort_results` | Reordena por una métrica y completa CAF y fichas de los nuevos primeros | No |
| `deep_dive` | Pregunta sobre el código vía DeepWiki (opcional, v0.4) | No |
| `save_research` | Guarda `config.yml` en `researches/<slug>/` | Sí, con confirmación |
| `update_now` | Dispara el workflow | Solo lo dispara |

### 10.2 Regla para hablar de métricas

El agente no califica con adjetivos propios («excelente», «en declive»). Reporta valores y, si se lo pides, explica cada métrica con el texto fijo de la sección 6.

### 10.3 Patrón de dos LLM

| Contenido de terceros | ¿Quién lo lee? | ¿Qué recibe el agente? |
| --- | --- | --- |
| README | LLM en cuarentena (sin herramientas) | Ficha validada |
| Respuesta de DeepWiki | LLM en cuarentena | JSON validado |
| Listas awesome | Código (regex) | Lista de `owner/repo` |
| Archivos de dependencias | Código (parsers) | Campo `requisitos` |
| Descripción del repo | Código; truncada a 200 caracteres | Texto corto |

Las rutas de escritura se construyen en el código desde un nombre validado (`^[a-z0-9-]{1,50}$`) y toda escritura pide confirmación.

### 10.4 `deep_dive` (opcional)

- Servidor MCP de DeepWiki (`https://mcp.deepwiki.com/mcp`): gratuito y sin autenticación para repos públicos.
- La respuesta pasa por el LLM en cuarentena antes de llegar al agente.
- Solo funciona con repos ya indexados; timeout de 30 s; se desactiva con un *feature flag*.
- Solo en el chat, nunca en el workflow.

## 11. Datos y automatización

Cada repo se mide una vez por semana aunque aparezca en varias investigaciones; las investigaciones solo guardan qué repos les pertenecen.

### 11.1 Estructura de `mi-radar`

```
main/
  .github/workflows/update.yml               # cron semanal + botón manual
  researches/<slug>/config.yml               # petición, consultas, filtros, orden inicial
data/ (rama separada; la escribe solo el job commit)
  repos/<owner>__<repo>/stars.json           # respuestas crudas de stargazers/history
  repos/<owner>__<repo>/card.json            # ficha del LLM
  weeks/2026-W49.jsonl                       # métricas de cada repo medido esa semana
  researches/<slug>/candidates.jsonl         # candidatos y su origen
  researches/<slug>/report.md
  changes/2026-12.jsonl                      # novedades
```

### 11.2 Registro de métricas

Una línea por repo y semana. Cada valor guarda su procedencia para que el dashboard la muestre:

```json
{"repo": "confident-ai/deepeval", "week": "2026-W49",
 "stars_30d": 540, "accel_rel": 0.75, "accel_flags": [],
 "dependents": {"packages": 310, "repos": 930, "ecosystem": "pypi", "fetched": "2026-11-30"},
 "caf": {"value": 2, "truncated": false},
 "last_commit": "2026-12-02", "created": "2023-08-10", "stars_total": 9120}
```

`accel_flags` puede contener `historia_parcial`, `base_baja` o `repo_nuevo`.

### 11.3 Ejemplo de `config.yml`

```yaml
slug: llm-eval
request: "herramientas open source para evaluar agentes LLM en Python y activas"
queries:
  - "llm evaluation framework language:python"
  - "topic:llm-evaluation language:python"
awesome_lists: {max_lists: 2, max_repos_per_list: 150}
filters: {min_stars: 50, pushed_within_days: 180,
          exclude: [tutorial, archived, no_license, fork]}
requirements: [no_gpu]
default_sort: stars_30d
finalists: 30
notify: {issue: true, feed: true, top_changes: 5}
```

### 11.4 Workflow semanal

| Job | Qué hace | Permisos | Secrets |
| --- | --- | --- | --- |
| `collect` | Descubre, filtra, mide, genera fichas; sube el resultado como artefacto | `contents: read` | API key del LLM + PAT de solo lectura |
| `commit` | Valida el artefacto contra el esquema y escribe en la rama `data` | `contents: write` | — |
| `deploy` | Genera el dashboard y el feed; publica en Pages | `pages: write`, `id-token: write` | — |
| `notify` | Crea el issue semanal y cierra el anterior | `issues: write` | — |

- **Cron:** `17 6 * * 1` (lunes 06:17 UTC) + botón manual.
- El job con secrets no puede escribir. El job que escribe valida todo lo que recibe, porque `collect` procesa contenido de terceros.
- Actions fijadas por SHA; Dependabot activo.
- **Regla de los 60 días:** GitHub desactiva el cron en repos públicos sin actividad. El commit semanal a `data` probablemente cuenta como actividad (por verificar). Como respaldo, la app lo reactiva al abrirse y la falta del issue semanal sirve de aviso.

## 12. Novedades semanales

Las novedades son hechos con sus valores: qué entró, qué salió y qué cambió más en proporción a su tamaño.

### 12.1 Qué se reporta

1. **Entradas:** repos nuevos en la investigación.
2. **Salidas:** repos archivados, borrados o que dejaron de pasar los filtros (por ejemplo, sin push en 180 días).
3. **Mayores cambios en estrellas ganadas y dependientes:** los 5 repos con mayor cambio relativo en cada métrica.
4. **Cambios de CAF:** los finalistas cuyo CAF cambió respecto a la semana anterior. Es un número entero que cambia poco, así que se listan todos.

La aceleración no entra en las novedades: ya es una medida de cambio, y su diferencia semana a semana es sobre todo ruido. Se consulta en el dashboard.

```latex
\Delta^{\text{rel}}_M(r) = \frac{M_t(r) - M_{t-1}(r)}{\max\big(M_{t-1}(r),\; p\big)}, \qquad p = 10
```

| Variable | Significado |
| --- | --- |
| M | E\_30 o D |
| M\_t(r) | Valor de la métrica para el repo r esta semana |
| M\_t−1(r) | Valor la semana anterior |
| p | Piso de 10 para que un repo que pasa de 1 a 3 no aparezca como +200 % |

Se ordena por el valor absoluto del cambio relativo y se muestran los 5 mayores, siempre con los valores absolutos. Es un orden, no un umbral.

### 12.2 Issue semanal

```markdown
Título: Radar · semana 2026-W50 · llm-eval

## Entradas (2)
- `foo/evalkit` — estrellas 30 d: 310 · dependientes: sin paquete
- `bar/judge` — estrellas 30 d: 95 · dependientes: 12

## Salidas (1)
- `baz/old-eval` — archivado

## Mayores cambios
**Estrellas ganadas (30 d):** `foo/evalkit` 210 → 540 (+157 %) · `x/y` 12 → 41 (+242 %)
**Dependientes:** `bar/judge` 4 → 12 (+80 %, piso 10)
**CAF:** `qux/tool` 3 → 1

Dashboard: https://<usuario>.github.io/mi-radar/llm-eval/
```

- Plantilla determinista, sin LLM: el issue se escribe sin supervisión.
- **Saneamiento:** nombres en `código`; `@` y `#123` escapados (evita notificar a usuarios ajenos o enlazar issues); descripciones truncadas a 120 caracteres; sin HTML ni imágenes.
- Etiqueta `radar-semanal`; se cierra el issue anterior; sin cambios no hay issue.

### 12.3 En la app y en el feed

«Desde tu última visita» usa los mismos datos. En la app el LLM puede narrarlos porque tú supervisas, pero solo con los valores registrados (regla 10.2). El `feed.xml` (Atom) en Pages lleva el mismo contenido y el mismo saneamiento que el issue.

## 13. Dashboard

Sitio estático generado con Jinja2 y publicado en GitHub Pages.

### 13.1 Páginas

- **Índice:** todas las investigaciones con la fecha de la última medición.
- **Una página por investigación:**
  - Una línea arriba con las selecciones aplicadas: cuántos repos descartó cada filtro y que solo los 30 primeros tienen CAF y ficha.
  - Tabla con las cuatro métricas, último commit, estrellas totales, licencia, requisitos y enlace a la ficha.
  - Ordenable por cualquier columna (JavaScript propio de unas 40 líneas, incluido en el repo).
  - Minigráfica SVG de estrellas diarias (365 días), sin JavaScript.
  - Repos sin commits en 90 días al final, atenuados.
  - Novedades recientes.
- **Página por repo:** las cuatro métricas con su historial semanal, la procedencia y fecha de cada dato, y el resumen del README.

### 13.2 Ayuda en pantalla

Cada encabezado de columna enlaza a una página **«Cómo se calcula»** con la fórmula, el significado, las marcas («historia parcial», «base baja») y la fuente de la métrica. Es lo que más valor da a quien revisa el proyecto.

### 13.3 Seguridad del sitio

Autoescape de Jinja2, sin HTML crudo ni imágenes remotas, y política CSP `script-src 'self'`. Chart.js y el script de ordenamiento se sirven desde el repo, no desde un CDN.

## 14. Evaluación

La evaluación mide por separado si el descubrimiento encuentra los repos esperados y si cada orden los pone arriba. Además, comprueba que cada métrica coincide con su fuente.

### 14.1 Descubrimiento

Conjunto de prueba en `evals/discovery.yml`: 10 temas, cada uno con 5–8 repos que un experto esperaría ver.

```yaml
- id: llm-eval
  request: "herramientas open source para evaluar agentes LLM en Python"
  expected:   # ilustrativo; se revisa a mano al crear el conjunto
    - confident-ai/deepeval
    - explodinggradients/ragas
    - promptfoo/promptfoo
    - UKGovernmentBEIS/inspect_ai
```

Dos medidas:

```latex
\text{recall}_{\text{desc}} = \frac{\lvert \text{esperados} \cap \text{candidatos filtrados} \rvert}{\lvert \text{esperados} \rvert} \qquad \text{recall@30}_O = \frac{\lvert \text{esperados} \cap \text{primeros 30 según } O \rvert}{\lvert \text{esperados} \rvert}
```

| Variable | Significado |
| --- | --- |
| esperados | Repos que el experto incluyó para ese tema |
| candidatos filtrados | Todos los candidatos tras los filtros de ruido |
| O | Un orden: E\_30 o D |

El primer recall evalúa la búsqueda. El segundo evalúa cada orden; es normal que recall@30 con E\_30 sea más bajo para herramientas maduras.

### 14.2 Verificación de métricas

| Métrica | Verificación |
| --- | --- |
| Estrellas ganadas | En 10 repos: la suma de la serie diaria entre dos mediciones = diferencia de `stargazerCount` (tolerancia por estrellas retiradas) |
| Aceleración | Pruebas unitarias con series sintéticas: ritmo constante → 0; repo de 200 días a ritmo constante → 0; creciente → positivo; decreciente → negativo; menos de 90 días → no se calcula |
| Dependientes | 5 repos comparados con la página pública de ecosyste.ms |
| CAF | Pruebas unitarias con listas conocidas, con y sin bots; 5 repos comparados a mano |

### 14.3 Otras pruebas

| Nivel | Métrica |
| --- | --- |
| Filtros | Precisión y recall de tutoriales y listas descartados |
| Fichas | % de JSON válido; % de categoría correcta (muestra etiquetada a mano) |
| Agente | % de casos con la herramienta y los argumentos correctos |

### 14.4 Modos de ejecución

| Modo | Cuándo | Datos | Costo |
| --- | --- | --- | --- |
| Offline | En cada PR (CI) | Respuestas grabadas (`respx` sobre `httpx`) | 0 |
| Live | A mano o antes de cambiar de modelo | API real, 3 repeticiones | ≈ 0.30 USD |

Los resultados (los dos recall y la verificación de métricas) se publican en el README.

## 15. Seguridad

### 15.1 Riesgos y mitigaciones

| Riesgo | Prob. | Mitigación |
| --- | --- | --- |
| Prompt injection desde un README | Alta | Dos LLM; ficha validada; rutas fijas; confirmación humana |
| Prompt injection vía DeepWiki | Media | Respuesta → LLM en cuarentena → JSON validado |
| Artefacto envenenado entre `collect` y `commit` | Media | `commit` valida el esquema y los tamaños antes de escribir |
| XSS en el dashboard | Media | Autoescape, sin HTML crudo, CSP, scripts locales |
| Menciones en el issue (`@usuario`, `#123`) | Media | Plantilla sin LLM, saneamiento |
| Repos maliciosos en listas awesome | Media | Mismos filtros; solo se leen metadatos y README, nunca se ejecuta código |
| Fuga de tokens por logs o errores | Media | Errores sin detalle, sin telemetría, tokens solo en memoria |
| Robo de la API key del LLM | Baja–Media | Job con secrets sin escritura; núcleo fijado por SHA; key con tope de gasto |
| Inyección de comandos en el workflow | Media | Entradas por variables de entorno validadas con regex |
| Action de terceros comprometida | Baja–Media | Actions fijadas por SHA, Dependabot |
| Archivos de dependencias enormes o malformados | Baja | Límite de 100 KB, `isTruncated`, parseo protegido → `desconocido` |
| Caída de ecosyste.ms o DeepWiki | Media | Caché con fecha, timeouts; nunca bloquean el pipeline |
| Token con demasiado alcance | Baja | PAT fine-grained de solo lectura en `collect`; `GITHUB_TOKEN` con permisos por job |
| Investigaciones públicas | Alta (aceptado) | Nombres neutros, nada personal |

### 15.2 Reglas no negociables

- Los tokens nunca aparecen en archivos, logs, commits, issues ni prompts.
- Ningún contenido de terceros llega crudo al LLM con herramientas.
- Lo que se puede procesar con código (enlaces, dependencias, métricas) se procesa con código.
- Cada job pide solo los permisos que necesita; el que tiene secrets no escribe, y el que escribe valida.
- Las fuentes externas opcionales nunca bloquean el pipeline.

## 16. Costos y consumo de API

El costo monetario es menor a 1 USD al mes; el límite real es el número de peticiones a GitHub.

### 16.1 Costos

| Concepto | Costo |
| --- | --- |
| LLM (un modelo, \~30 fichas por investigación, caché) | Menos de 1 USD/mes con 5 investigaciones semanales |
| GitHub (Actions, Pages, Issues en repos públicos) | 0 |
| ecosyste.ms | 0 |
| DeepWiki MCP | 0 |
| Evaluación live | ≈ 0.30 USD por corrida |
| Hosting de la app | 0 (local) |

### 16.2 Peticiones a GitHub por investigación semanal

| Operación | Peticiones |
| --- | --- |
| Search API | 5 |
| README de listas awesome | 1–2 |
| GraphQL por lotes (metadatos, filtros, contexto, archivos de requisitos) | \~10–15 puntos |
| `stargazers/history` | 1 por candidato → 150–350 (el doble la primera semana) |
| `contributors` | 1–5 por finalista → 30–150 |
| README de finalistas (con ETag; un 304 no cuenta) | ≤ 30 |
| **Total aproximado** | **220–550** (370–900 la primera semana) |

Los dependientes van contra la cuota de ecosyste.ms: 150–350 peticiones por investigación.

Con 5 investigaciones el peor caso es 1,100–2,750 peticiones por semana. Eso supera las 1,000 por hora de `GITHUB_TOKEN` en Actions. **Decisión:** usar en `collect` un PAT fine-grained de solo lectura (5,000 por hora), más la caché por repo de la sección 11, que evita medir dos veces un repo compartido. El consumo real se mide en la v0.2.

**Por verificar:** el rate limit de `stargazers/history` con token; se asume que cuenta contra la cuota REST normal.

## 17. Plan por entregas

Cuatro versiones, cada una funciona por sí sola y se puede enseñar; el total estimado es de 90–130 horas.

| Versión | Contenido | Horas | Terminado cuando |
| --- | --- | --- | --- |
| v0.1 · Núcleo en CLI | Validar endpoints (primeras 2 h); modelos de datos; descubrimiento; filtros; las cuatro métricas; fichas con caché; informe Markdown | 30–42 | Una investigación real de punta a punta; tests en verde; verificación de métricas pasada; evaluación offline con 5 temas |
| v0.2 · Piloto automático y dashboard | Rama `data` con caché por repo; workflow de 4 jobs; dashboard ordenable con páginas «Cómo se calcula»; novedades e issue; filtro de requisitos | 25–35 | Dos ejecuciones semanales en verde; dashboard en línea; un issue real recibido; consumo de API medido |
| v0.3 · Chat con agente | App Streamlit; bucle de herramientas; confirmación antes de escribir; orden inicial según la petición; «desde tu última visita» | 22–35 | Una conversación real que crea, guarda, reordena y consulta una investigación; casos del agente en la evaluación |
| v0.4 · Extras | `deep_dive` con DeepWiki; evaluación live con 10 repeticiones; feed Atom; conjunto de evaluación completo (10 temas) | 12–18 | Los cuatro extras publicados y documentados |

**Comando de la v0.1:** `radar research "herramientas para evaluar agentes LLM en Python" --sort stars_30d`

**Validación de endpoints (primer paso de la v0.1):** pedir `stargazers/history` de 5 repos con token y revisar los encabezados de rate limit; confirmar el endpoint de búsqueda por URL de ecosyste.ms y sus campos.

**Fuera de alcance:** GitHub App con inicio de sesión; multiusuario y hosting; detección de estrellas falsas; clasificación o etiquetas de tendencia; instalación automática desde la app.

**Portafolio:**

- Video de 60–90 s en el README con una conversación real.
- Tabla de evaluación (los dos recall) y de verificación de métricas.
- Sección «Métricas» con las cuatro fórmulas, sus fuentes y las adaptaciones de Radar.
- Sección «Trabajo relacionado» con los competidores.
- Diagrama del patrón de dos LLM.

## 18. Decisiones, riesgos y pendientes

### 18.1 Decisiones

| Decisión | Elección | Motivo |
| --- | --- | --- |
| Medición | 4 métricas estándar sin combinar | Cada número tiene fuente; nada que calibrar |
| Maintained | Eliminada; se muestra «último commit» | Se satura tras el filtro de actividad |
| Aceleración | npms adaptada: estrellas, relativa, ventanas recortadas a la edad, piso 0.1 | Comparable entre repos de distinto tamaño y edad |
| Dependientes | Paquetes dependientes; «sin paquete» en vez de 0; para todos los candidatos | Una sola escala; el orden por dependientes no es circular |
| CAF | Total sobre la misma lista, sin bots | Numerador y denominador cuentan lo mismo |
| Selecciones | Filtros, requisitos y corte de 30 visibles en el dashboard | Transparencia sin fingir que no hay selección |
| Novedades | Entradas, salidas, top 5 por cambio relativo con piso, cambios de CAF | Los repos pequeños también aparecen |
| LLM | Un modelo; configuración por rol; ficha sin calificaciones | Menos puntos de falla; coherente con «no calificar» |
| Agente | Bucle propio sobre el SDK, sin LangChain | Menos dependencias; más fácil de depurar |
| Interfaz | Streamlit | Chat integrado, mantenimiento estable |
| Datos | JSONL en rama `data`, medición compartida por repo y semana | Historial en git; evita peticiones repetidas |

### 18.2 Riesgos y pendientes

| Riesgo o pendiente | Acción |
| --- | --- |
| Rate limit de `stargazers/history` | Medir en las primeras 2 h de la v0.1 |
| `stargazers/history` es nuevo y podría cambiar | Guardar respuestas crudas; tests de contrato |
| No está documentado si el historial descuenta estrellas retiradas | Verificación 14.2 (suma contra diferencia de conteos) |
| Endpoint y campos de ecosyste.ms | Verificar en su OpenAPI al inicio de la v0.1 |
| Límite de 1,000 peticiones por hora en Actions | PAT de solo lectura + caché por repo; medir en v0.2 |
| Aceleración ruidosa con pocas estrellas | Marcas «base baja» e «historia parcial» |
| Catálogo del proveedor LLM | Un modelo, respaldo en Groq, caché por modelo |
| Regla de los 60 días del cron | Comprobar si el commit a `data` cuenta; reactivación desde la app; issue como señal |
| Conjunto de evaluación sesgado | Incluir temas fuera de tu especialidad |
| Estimación de horas | Revisar al cerrar la v0.1 |

## 19. Glosario

| Término | Significado |
| --- | --- |
| CHAOSS | Proyecto de la Linux Foundation que define métricas de salud de comunidades open source |
| CAF | Contributor Absence Factor: mínimo de personas que suman la mitad de los commits |
| npms.io | Servicio que puntuaba paquetes de npm por calidad, popularidad y mantenimiento |
| Aceleración relativa | Cambio de ritmo de estrellas dividido entre el ritmo del último año |
| Dependientes | Paquetes publicados que declaran a un proyecto como dependencia |
| recall@30 | Fracción de repos esperados que aparecen entre los 30 primeros de un orden |
| Agente | LLM que decide qué herramientas usar y en qué orden |
| Prompt injection | Instrucciones maliciosas escondidas en un texto que lee el LLM |
| GraphQL / alias | Lenguaje de consulta; los alias permiten pedir muchos repos en una petición |
| ETag / 304 | Identificador de versión; si no cambió, GitHub responde 304 sin gastar cuota |
| Fine-grained PAT | Token personal de GitHub con permisos y repos concretos |
| Secret (Actions) | Valor cifrado que el workflow usa y nadie puede volver a leer |

## 20. Fuentes

**Métricas**

- [CHAOSS — Contributor Absence Factor](https://chaoss.community/?p=3944)
- [npms.io — cálculo de popularidad (aceleración)](https://github.com/npms-io/npms-analyzer/blob/master/lib/analyze/evaluate/popularity.js)
- [Trendshift (estrellas ganadas por periodo)](https://trendshift.io)
- [ecosyste.ms API](https://ecosyste.ms/api)
- [OpenSSF Scorecard (ventana de 90 días del check Maintained; métrica descartada)](https://github.com/ossf/scorecard)
- [OpenSSF Criticality Score (descartado)](https://github.com/ossf/criticality_score)
- [best-of-generator (descartado como métrica)](https://github.com/best-of-lists/best-of-generator)

**GitHub**

- [Restricción de stargazers (30 jun 2026)](https://github.blog/changelog/2026-06-30-upcoming-access-restrictions-to-public-api-endpoints-and-ui-views/)
- [Endpoint de historial de estrellas (4 sep 2026)](https://github.blog/changelog/2026-09-04-new-api-endpoint-provides-privacy-safe-star-history-data)
- [Diseño del endpoint](https://github.blog/engineering/architecture-optimization/from-2500-requests-to-24-rebuilding-star-history-without-the-stargazers/)
- [Star History: adopción del nuevo endpoint](https://www.star-history.com/blog/new-github-star-history-api)

**Herramientas relacionadas**

- [OSS Insight](https://ossinsight.io/docs)
- [AI Research Agent](https://atharv279.github.io/ai-research-agent/)
- [DeepGit](https://huggingface.co/blog/zamal/deepgit)
- [DeepWiki MCP](https://docs.devin.ai/work-with-devin/deepwiki-mcp)
- [StarScout (ICSE 2026)](https://arxiv.org/abs/2412.13459)
