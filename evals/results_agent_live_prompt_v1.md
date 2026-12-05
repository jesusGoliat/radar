| Métrica | Valor |
|---|---|
| Ejecuciones | 230 |
| Herramienta correcta | 96% (220/230) |
| Herramienta y argumentos correctos | 87% (200/230) |
| Latencia media | 1.01 s |

| Caso | Run | Herramienta | Motivos |
|---|---|---|---|
| produccion-observabilidad | 3 | search_repos | sort: esperado dependents, obtenido stars_30d |
| produccion-observabilidad | 5 | search_repos | sort: esperado dependents, obtenido stars_30d |
| produccion-observabilidad | 6 | search_repos | sort: esperado dependents, obtenido stars_30d |
| produccion-observabilidad | 7 | search_repos | sort: esperado dependents, obtenido stars_30d |
| produccion-observabilidad | 9 | search_repos | sort: esperado dependents, obtenido stars_30d |
| req-no-gpu | 2 | search_repos | argumentos no validan: requirements: Value error, requisito no soportado: 'language:python' |
| req-python312 | 0 | search_repos | faltan requisitos: python>=3.12 |
| req-python312 | 1 | search_repos | faltan requisitos: python>=3.12 |
| req-python312 | 2 | search_repos | faltan requisitos: python>=3.12 |
| req-python312 | 3 | search_repos | faltan requisitos: python>=3.12 |
| req-python312 | 4 | search_repos | faltan requisitos: python>=3.12 |
| req-python312 | 5 | search_repos | faltan requisitos: python>=3.12 |
| req-python312 | 6 | search_repos | faltan requisitos: python>=3.12 |
| req-python312 | 7 | search_repos | faltan requisitos: python>=3.12 |
| req-python312 | 9 | search_repos | faltan requisitos: python>=3.12 |
| req-sin-openai | 0 | search_repos | faltan requisitos: no_openai |
| req-sin-openai | 2 | search_repos | faltan requisitos: no_openai |
| lenguaje-en-python | 5 | search_repos | ninguna consulta contiene 'language:python' |
| lenguaje-en-python | 7 | search_repos | ninguna consulta contiene 'language:python' |
| lenguaje-para-python | 0 | search_repos | consultas no debían contener 'language:': data visualization language:python |
| comparar | 0 | repo_details | herramienta: esperada compare, obtenida repo_details |
| comparar | 1 | repo_details | herramienta: esperada compare, obtenida repo_details |
| comparar | 2 | repo_details | herramienta: esperada compare, obtenida repo_details |
| comparar | 3 | repo_details | herramienta: esperada compare, obtenida repo_details |
| comparar | 4 | repo_details | herramienta: esperada compare, obtenida repo_details |
| comparar | 5 | repo_details | herramienta: esperada compare, obtenida repo_details |
| comparar | 6 | repo_details | herramienta: esperada compare, obtenida repo_details |
| comparar | 7 | repo_details | herramienta: esperada compare, obtenida repo_details |
| comparar | 8 | search_repos | herramienta: esperada compare, obtenida search_repos |
| comparar | 9 | repo_details | herramienta: esperada compare, obtenida repo_details |
