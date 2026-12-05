| Métrica | Valor |
|---|---|
| Ejecuciones | 230 |
| Herramienta correcta | 100% (229/230) |
| Herramienta y argumentos correctos | 96% (220/230) |
| Latencia media | 1.04 s |

| Caso | Run | Herramienta | Motivos |
|---|---|---|---|
| min-estrellas | 6 | search_repos | nº de consultas 1 fuera de [3, 5] |
| sin-filtros-mencionados | 7 | search_repos | consultas no debían contener 'language:': fine-tuning small model language:python |
| req-python312 | 7 | search_repos | faltan requisitos: python>=3.12 |
| lenguaje-en-python | 4 | search_repos | ninguna consulta contiene 'language:python' |
| lenguaje-en-python | 6 | search_repos | ninguna consulta contiene 'language:python' |
| lenguaje-en-python | 7 | search_repos | ninguna consulta contiene 'language:python' |
| lenguaje-en-python | 8 | search_repos | ninguna consulta contiene 'language:python' |
| lenguaje-para-python | 0 | search_repos | consultas no debían contener 'language:': data visualization language:python |
| lenguaje-para-python | 6 | search_repos | consultas no debían contener 'language:': data visualization language:python |
| concepto-caf | 2 | search_repos | herramienta: esperada none, obtenida search_repos |
