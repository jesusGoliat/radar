# Consumo de API medido (2026-12-05)

Fuente: líneas `llm-eval: N repos · consumo: {...}` del job `collect` (Actions de jesusGoliat/mi-radar) y de la CLI local.

| Ejecución | Repos medidos | core | search | GraphQL | ecosyste.ms | Nota |
|---|---:|---:|---:|---:|---:|---|
| CLI local, 1.ª investigación llm-eval (5 consultas + 2 listas awesome) | 423 | 762 | 5 | 12 | 423 | primera semana: 2 páginas de historia por repo |
| Workflow run 47543309245 (1.ª medición en Actions) | 289 | 569 | 4 | 8 | 289 | primera semana |
| Workflow run 47543608629 (misma semana) | 289 | 32 | 4 | 8 | 0 | caché por repo y semana |
| Workflow run 47573420053 (consulta añadida) | 314 | 70 | 5 | 9 | 25 | solo los 25 repos nuevos se midieron |

Estimación del diseño (16.2): 370–900 peticiones la primera semana y 220–550 después por investigación.
La primera semana quedó dentro del rango (569–762). Las semanas siguientes miden con 1 página (ETag) por repo:
≈ 1 core por candidato + `contributors` de los finalistas, y dentro de la misma semana la caché evita repetir.
El job usa el `GITHUB_TOKEN` del workflow (1000/h): una investigación cabe; con varias, usar el PAT de solo lectura.
