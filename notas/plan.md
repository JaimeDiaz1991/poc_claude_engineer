# Plan ARQ-161: puerta de fusión = puerta de despliegue

## Objetivo
El despachador espera exactamente a los checks que exige la ruleset de `main` (`CHECKS_REQUERIDOS` ∪ `checks_requeridos_en_reglas(reglas)`), para no quedarse fusionando/esperando solo `tests` cuando deploy exige más.

## Pasos (todo en `scripts/despachador.py` salvo el 6)
1. Constante `WORKFLOW_DE_CHECK = {"revision-claude": "Revisión Claude", "a11y": "Tests"}`. Filtro por workflow solo para `tests` (`WORKFLOW_CI`); el resto usa el mapa; sin filtro si no está en el mapa. Verificable: test unitario de `clasificar_checks`.
2. `clasificar_checks(checks, requeridos, workflow=...)`: el filtro de workflow pasa a calcularse por check (función auxiliar `_workflow_de(nombre)`; `tests` -> `WORKFLOW_CI`). Regla: `revision-claude` con bucket `cancel` = PENDIENTE (no fallo); `fail` sigue siendo fallo; `a11y` en fail/cancel = fallo.
3. `esperar_fusion(..., requeridos=CHECKS_REQUERIDOS, ...)`: pasa `requeridos` a `clasificar_checks`. En `fallo`:
   - a11y (o cualquier otro) -> `ErrorCI` inmediato con enlace (sin esperar los 25 min).
   - `revision-claude` en failure: si `cambios_pedidos(datos)` (review CHANGES_REQUESTED sobre el head) -> `ErrorCambiosPedidos` (camino ARQ-149; ya se evalúa antes, comprobar que el orden lo garantiza y que nunca llega a `ErrorCI`). Sin review sobre el head: relanzar UNA vez `gh run rerun <id> --failed` (id sacado del `link` `/actions/runs/<id>`), marcar `relanzado=True` y seguir esperando. Si vuelve a fallar sin review -> `ErrorFusion("la revisión externa falló sin revisar", enlace al run)`, sin mencionar el ajuste de Actions. Si el rerun falla al lanzarse, tratarlo como segundo fallo.
   - `ErrorFusion` (no `ErrorCI`) para el segundo fallo: pasa por `_limpiar_pr`/camino existente de `fusionar_con_puerta`; revisar que no hay `except ErrorCI` que lo trate distinto por error.
4. `fusionar_con_puerta`: calcular `requeridos = tuple(CHECKS_REQUERIDOS) + sorted(checks_requeridos_en_reglas(reglas) - set(CHECKS_REQUERIDOS))` (filtrando `None`; si `reglas` no es lista, solo `CHECKS_REQUERIDOS`) y pasarlo a `esperar_fusion`. `puerta` queda igual.
5. Dejar el valor por defecto de `esperar_fusion`/`clasificar_checks` compatible: los tests existentes siguen verdes sin cambios.
6. README, «Puesta en marcha de la puerta», paso 3: la ruleset debe exigir todo lo que necesite el deploy (los checks de `publicar.yml`, p. ej. `a11y`), más `revision-claude`; el despachador espera a esos checks. No tocar `VERSION`.

## Tests (nuevo bloque en `tests/test_revision_pr.py`, ejecutor simulado `EjecutorRevision`/`td.EjecutorFalso` + `td.Reloj`; añadir al ejecutor soporte para registrar `gh run rerun`)
- `clasificar_checks`: `revision-claude` cancel -> pendiente; homónimo de otro workflow ignorado; `tests` sigue filtrado por "Tests"; check desconocido sin filtro.
- Caso 1: `revision-claude` failure + review CHANGES_REQUESTED sobre el head -> `ErrorCambiosPedidos`, sin `ErrorCI`, sin rerun, sin cierre del PR (vía `fusionar_con_puerta`).
- Caso 2: `revision-claude` failure sin review -> un solo `gh run rerun <id> --failed`, sigue esperando; si luego pasa, se fusiona.
- Caso 3: segundo failure sin review -> `ErrorFusion` con «falló sin revisar» y enlace, y sin «Actions» en el mensaje; solo un rerun.
- Caso 4: `a11y` en rojo -> `ErrorCI` inmediato con enlace (reloj en 0, sin dormir).
- `fusionar_con_puerta` con ruleset `tests`+`a11y`+`revision-claude`: `esperar_fusion` recibe los tres; con ruleset solo `tests` o sin ruleset, solo `tests`.
- Final: `python3 -m pytest -q` completo en verde.

## Riesgos y dudas
- Nombre exacto del job/workflow de a11y y revision-claude en `.github/workflows/` (verificar con `git ls-files .github` y leerlos; los nombres del mapa deben coincidir con el campo `workflow` de `gh pr checks`).
- El `link` de `gh pr checks` no siempre trae `/runs/<id>`; si no se puede extraer el id, saltar el rerun y tratarlo como segundo fallo.
- Carrera: review CHANGES_REQUESTED que llega después del check fallido; se cubre porque `cambios_pedidos` se evalúa antes en cada sondeo, pero el rerun podría lanzarse antes de que llegue la review. Aceptable (un solo rerun).
- Cambiar los checks exigidos en GitHub (ruleset) no es del código: queda como pendiente de comprobar por el orquestador/usuario con `gh api` (solo lectura).
