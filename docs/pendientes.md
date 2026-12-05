# Pendientes

Funcionalidades que no se pudieron completar del todo en la sesión de construcción.

- `GITHUB_TOKEN_READONLY` no está en `.env`: el job `collect` usa el `GITHUB_TOKEN` del job (solo lectura, 1000 peticiones/h; una investigación usa ~570). Crear un PAT fine-grained de solo lectura y guardarlo como secret `RADAR_GH_READONLY`.
- Migrar `deepwiki.py` a mcp 2.x (`streamable_http_client`); hoy fijado a `<2`.
