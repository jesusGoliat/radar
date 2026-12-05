# Guion del video (60–90 s)

Una sola conversación real en `radar chat`, grabada en pantalla, sin voz en off obligatoria (texto superpuesto breve). Preparación: `.env` con `GITHUB_TOKEN` y `OLLAMA_TOKEN`, `RADAR_TRACKING_REPO=jesusGoliat/mi-radar`, ventana del navegador ancha, tema claro, zoom 110 %. Haz un ensayo antes: las respuestas del LLM varían.

| Toma | Tiempo | Qué escribir | Qué mostrar en pantalla |
|---|---|---|---|
| 1. Pregunta inicial | 0:00–0:12 | `herramientas open source para evaluar agentes LLM en Python` | La app `radar chat` abierta, el mensaje enviado, los indicadores de herramienta en curso (`search_repos`) |
| 2. Tabla de resultados | 0:12–0:27 | (nada; esperar la respuesta) | La tabla con las cuatro métricas por repo (estrellas 30 días, aceleración relativa, dependientes, CAF), última fecha de commit y descripción; texto superpuesto: «medir, no calificar» |
| 3. Cambio de orden | 0:27–0:37 | `ordénalos por dependientes` | La misma tabla reordenada (`sort_results`) sin que el agente use adjetivos |
| 4. Detalle con explicación | 0:37–0:52 | `dame el detalle de deepeval y explícame cómo se calcula el CAF` | `repo_details` con el desglose y la procedencia; la explicación fija de la métrica con su fórmula |
| 5. Comparación | 0:52–1:02 | `compara deepeval, ragas y promptfoo` | Tabla comparativa (`compare`) |
| 6. Guardar con confirmación | 1:02–1:15 | `guarda esta investigación como llm-eval y sigue su evolución cada semana` | La tarjeta de confirmación con la ruta `researches/llm-eval/config.yml` y el botón «Confirmar»; un instante de pausa, clic en confirmar, mensaje de guardado |
| 7. Resultado publicado | 1:15–1:30 | (cambiar de ventana; sin escribir) | Dashboard https://jesusgoliat.github.io/mi-radar/llm-eval/ (tabla ordenable) y el issue semanal https://github.com/jesusGoliat/mi-radar/issues/1 con entradas, salidas y mayores cambios; cierre con el texto: «investigas conversando, y Radar mantiene viva la investigación» |

Notas de edición:

- Si el total pasa de 90 s, acorta la toma 5 (comparación) o acelera la espera de la toma 2.
- No muestres el `.env` ni la terminal con tokens; si usas `--console`, limpia el historial de la terminal antes de grabar.
- No mostrar la ejecución del workflow en vivo: tarda minutos. La toma 7 usa lo ya publicado.
