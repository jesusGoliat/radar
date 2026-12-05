# Estado de la construcción (pausa 2026-12-05)

Leer junto con `docs/plan.md`, `docs/decisiones.md` y `docs/pendientes.md`.

## Hecho
- **v0.1 (fusionada a main):** CLI `radar research`, métricas, filtros, fichas, informe; evaluación live+offline de 5 temas (`evals/results_offline.md`, recall_desc medio 0.68); verificación de métricas pasada (`evals/verify/report.md`).
- **v0.2 (rama `v0.2`, sin fusionar):** dashboard, novedades, issue, validación del artefacto, requisitos. `jesusGoliat/mi-radar` creado (Pages, secret `OLLAMA_API_KEY`, rama `data`). Ejecución 47543309245: 4 jobs en verde; dashboard en https://jesusgoliat.github.io/mi-radar/. Segunda ejecución (47543608629): 4 jobs en verde, sin novedades (misma semana) → sin issue; consumo 32 core gracias a la caché por repo y semana.
- **v0.3 (en la rama `v0.2`):** bucle del agente, 8 herramientas, acciones con confirmación, app Streamlit y `radar chat --console`; tests offline en verde.

## Siguiente
1. Revisar la segunda ejecución del workflow; si no hubo novedades (misma semana), obtener un issue real (p. ej. añadiendo una consulta a la config, registrado en decisiones).
2. Actualizar `RADAR_SHA` del workflow al último commit de radar.
3. Fusionar v0.2 tras su criterio; v0.3: conversación con guion (AppTest) + sesión real por consola; casos del agente en evals.
4. v0.4: deep_dive (DeepWiki, `ask_wiki_question`), feed Atom, evaluación live 10 temas × repeticiones, README completo.
5. Fase 4: escaneo de tokens en el historial, informe final.
