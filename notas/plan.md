# Plan ARQ-95: preview por PR y E2E de recorrido (motor + plantillas)

## Objetivo
Que el motor sepa qué proyectos tienen preview, publique su URL en Jira y ofrezca plantillas para que BOLO tenga preview por PR, E2E con capturas y borrado al cerrar.

## search-first
- Repo del motor: no hay nada de preview. **Extender** `config_proyecto.py` y el despachador.
- BOLO ya tiene Playwright 1.65.2, axe, `wrangler` y `e2e/`: **adoptar**, sin dependencias nuevas.
- Capturas y artefactos: `page.screenshot` y `actions/upload-artifact`. Sin web ni registros de paquetes consultados.

## Alcance
Dentro: clave `preview`, URL en Jira, plantillas y guía de adopción.
Fuera: cambios en el repo BOLO, `.github/` de este repo, Lighthouse, validador (ver Pendiente).

## Pasos
1. `scripts/config_proyecto.py`: clave `preview` (booleano, `false` por defecto). Con `true` exige `web` de la forma `https://<worker>.<subdominio>.workers.dev`. Función pura `url_preview(proyecto, n_pr)` -> `https://<worker>-pr-<n>.<subdominio>.workers.dev`, o `""` si está desactivada.
2. `config/proyecto.json`: `"preview": true` solo en BOLO.
3. `scripts/despachador.py` (cambio mínimo): con preview activa y el check `preview` del PR en verde, comentar la URL en Jira (antes de que el PR se cierre o se bloquee el ticket, si el check ya pasó). Sin ese check no se comenta nada. Un fallo al consultar o comentar solo se registra en el log.
4. `docs/plantillas/preview/preview.yml` (ver ADR):
   - Solo PRs de ramas del propio repo (ni forks ni Dependabot), con environment `preview` y concurrencia por PR.
   - Job `build` sin secretos; job `preview` que despliega `<worker>-pr-<n>` y comenta la URL en el PR (un único comentario que se actualiza).
   - Job `e2e` sin secretos de Cloudflare: Playwright contra la URL, sube capturas e informe como artefacto y enlaza el artefacto en el PR.
   - Job `limpiar` en `closed`: `wrangler delete --name <worker>-pr-<n>`, sin ejecutar código del PR.
   - Sin `${{ }}` dentro de `run:`, sin `set -x`, sin imprimir el entorno.
5. `docs/plantillas/preview/`: `playwright.preview.config.js` (`baseURL` de `E2E_BASE_URL`, sin `webServer`) y `recorridos.spec.js` con los 4 recorridos (próximos conciertos, filtro por fecha, favoritos, enlace a entradas, comprobando el `href` sin visitar el sitio externo) y una captura por recorrido. Si hay acceso de lectura a `/Users/jdt/bolometro/e2e` y `web/`, sacar de ahí los selectores; si no, marcarlos como sin verificar.
6. `docs/preview.md`: activación, pasos de adopción en BOLO, permisos del token, riesgos y limpieza manual. Añadir `preview` a `docs/config-proyecto.md`.

## Tests
- `tests/test_config_proyecto.py`: por defecto desactivada; tipo no booleano; `preview` sin `web` o con web no `workers.dev`; `url_preview` activa e inactiva; el `proyecto.json` real (BOLO sí, ARQ no).
- `tests/test_despachador.py`: check `preview` en verde comenta la URL; ausente, en rojo o proyecto sin preview no comenta; error de `gh` no rompe el flujo.
- `tests/test_preview_plantilla.py` (texto, como `test_workflow_publicar.py`): disparador `closed` con borrado, exclusión de forks, sin `${{ }}` en `run:`, jobs `build` y `e2e` sin secretos, nombre del check `preview`, nombre del Worker igual al de `url_preview`.
- `python3 -m pytest -q` completo en verde. La plantilla no se ejecuta de verdad hasta adoptarla en BOLO.

## Pendiente en BOLO (ticket aparte; este PR no cumple solo los criterios de aceptación)
- Copiar workflow, config y spec; ajustar selectores; que el `testDir` de la config actual no ejecute los recorridos dos veces ni al revés.
- Crear environment `preview` con `CLOUDFLARE_API_TOKEN` y `CLOUDFLARE_ACCOUNT_ID` (lo hace el usuario).
- Exigir el check `e2e` en la ruleset.
- `noindex` en los hosts `-pr-` (la preview es pública).

## Riesgos y dudas
- Riesgo alto: toca el despachador y `config/proyecto.json` (autorizado). No se fusiona solo.
- Un token que despliega Workers puede tocar también producción; la separación de jobs reduce la exposición, no la elimina.
- Si el PR se cierra con `GITHUB_TOKEN`, no se dispara `closed` y el Worker queda huérfano.
- El plan de Cloudflare limita el número de Workers (dato sin verificar aquí).
- "Capturas adjuntas al PR": se entrega como enlace al artefacto, no como imágenes incrustadas.
- El validador usando la preview queda para otro ticket (el criterio de aceptación no lo exige).
