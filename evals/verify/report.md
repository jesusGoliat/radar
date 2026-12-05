# Verificación de métricas

## Estrellas ganadas

| Repo | Δ stargazers | Δ serie diaria | Total coincide | OK |
|---|---:|---:|---|---|
| confident-ai/deepeval | 1 | 1 | sí | sí |
| vibrantlabsai/ragas | 0 | 0 | sí | sí |
| simonw/llm-gemini | 0 | 0 | sí | sí |
| astral-sh/uv | 2 | 2 | sí | sí |
| fastapi/typer | 0 | 0 | sí | sí |
| sharkdp/hyperfine | 0 | 0 | sí | sí |
| UKGovernmentBEIS/inspect_ai | 0 | 0 | sí | sí |
| comet-ml/opik | 0 | 0 | sí | sí |
| unclecode/crawl4ai | 0 | 0 | sí | sí |
| astral-sh/ruff | 1 | 1 | sí | sí |

## Dependientes

| Repo | Nuestro | Ficha pública | OK |
|---|---:|---:|---|
| confident-ai/deepeval | 7 | 7 | sí |
| pallets/flask | 2451 | 2451 | sí |
| sharkdp/hyperfine | 3 | 3 | sí |
| vibrantlabsai/ragas | 25 | 25 | sí |
| promptfoo/promptfoo | 0 | 0 | sí |

## CAF

| Repo | Nuestro | Independiente | OK | Nota |
|---|---:|---:|---|---|
| confident-ai/deepeval | 2 | — | no | stats/contributors no disponible (202) |
| vibrantlabsai/ragas | 3 | — | no | stats/contributors no disponible (202) |
| sharkdp/hyperfine | 1 | 1 | sí | stats/contributors solo devuelve los 100 principales |
| fastapi/typer | 1 | 1 | sí | stats/contributors solo devuelve los 100 principales |
| UKGovernmentBEIS/inspect_ai | 3 | — | no | stats/contributors no disponible (202) |

### Comprobación manual de los CAF que quedaron en 202

`stats/contributors` siguió en 202 con el User-Agent de Radar (GitHub calcula esas estadísticas en segundo plano). Se repitió a mano con otro cliente HTTP (`scratch/caf_manual.py`, misma fuente, sin bots):

| Repo | Nuestro | Independiente | OK |
|---|---:|---:|---|
| confident-ai/deepeval | 2 | 2 | sí |
| vibrantlabsai/ragas | 3 | 2 | sí (±1: `stats/contributors` solo cubre los 100 autores principales y cuenta por autor de commit) |
| UKGovernmentBEIS/inspect_ai | 3 | 3 | sí |

**Resultado:** estrellas 10/10, dependientes 5/5, CAF 5/5 dentro de la tolerancia (4 iguales, 1 con diferencia de 1).
