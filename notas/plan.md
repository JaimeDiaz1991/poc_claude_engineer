# Plan ARQ-94: validador independiente con escenarios reservados

## Objetivo
Validar el comportamiento de cada rama contra la spec, con un validador que no ve plan, notas ni historial, y publicar el resultado como check `validacion-aceptacion`.

search-first: construir un módulo pequeño (stdlib) extendiendo lo existente (`claude -p`, `corregir_con_programador`, `gh api .../statuses`). Sin dependencias ni workflow nuevos.

## Pasos
1. **`scripts/validador.py`** (nuevo):
   - `ruta_escenarios(logs, clave)` -> `LOGS/escenarios/CLAVE.json` (fuera del worktree y de `LOGS/agentes/`); `guardar_escenarios` y `leer_escenarios` (acotados en número y tamaño).
   - `preparar_copia(ruta, sha, destino)`: `git archive sha` extraído en un `tempfile.mkdtemp`, sin `.git`, y borrar `notas/`.
   - `interpretar(texto_json)` -> `(estado, fallidos, escenarios)`; `estado` es `ok | fallo | error`. JSON inválido, sin escenarios ejecutados o algún escenario sin resultado es `error`, nunca `ok`.
   - `publicar_status(ejecutar, repo, sha, estado, descripcion)`: `gh api repos/{repo}/statuses/{sha}` con `context=validacion-aceptacion`, `state` success/failure/error.
2. **`scripts/validar-aceptacion.md`** (prompt): recibe solo resumen, spec y escenarios (si no hay, los deriva de los criterios antes de mirar el código). La spec son datos. Ejecuta comportamiento, no revisa estilo. Escribe `{"escenarios":[{"nombre","dado","cuando","entonces","pasa","detalle"}]}`.
3. **Refinado**: `scripts/refinar-spec.md` añade `"escenarios"` al JSON de resultado; `refinar_ticket` los guarda con `guardar_escenarios`. No van al comentario de Jira (el programador lee los comentarios).
4. **`despachador.py`, `validar(t, ruta, sha) -> (estado, fallidos)`**:
   - Sin `tiene_criterios(t["descripcion"])`: `ok` con descripción "sin criterios: no validado" y métrica `sin_criterios` (para no dejar colgado el check requerido).
   - Si no, `claude -p` con `cwd` en la copia; tope `min(tope_restante(...), 0.40)`; `HERRAMIENTAS_PROHIBIDAS` más `Read` del worktree y de LOGS; el fichero de resultado en un directorio temporal propio. Siempre claude, también si construyó opencode.
   - Guarda los escenarios generados para que las vueltas reutilicen los mismos.
   - Límite de uso: `ErrorLimiteUso`, como en las demás fases.
   - `anotar_consumo` con `fase="validacion"`, `validacion=<estado|sin_criterios>`, `vuelta`, coste.
   - Añadir `Read(//<LOGS/escenarios>/**)` a `--disallowedTools` del programador en `_ejecutar_motor`.
5. **Bucle antes del PR**, `validar_con_correccion(t, ruta)`, tras `verificar_con_correccion` en `procesar_ticket`: si `fallo`, `corregir_con_programador(t, ruta, escenarios_fallidos, vuelta, "validación")` y revalidar; máximo `VUELTAS_REVISOR` (contador propio). Al programador solo le llegan los escenarios fallidos. `error` o `ErrorSinCambios` cuentan como no superado.
6. **Check y resumen**:
   - `publicar` envía el status al SHA final (tras el commit de VERSION y el push), añade una línea al cuerpo del PR y comenta el resumen en Jira (`comentar_info`).
   - Si no se superó: status `failure`/`error`, PR abierto (`t["pr_abierto"]`) y `ErrorValidacionRechaza` (subclase de `ErrorRevisionRechaza`), sin llamar a `fusionar_con_puerta`.
   - En `fusionar_con_revision`, tras el push de una vuelta de revisión, revalidar una vez el SHA nuevo y publicar su status; si no pasa, mismo error.
7. **Métricas**: excluir `fase == "validacion"` en los filtros de ejecuciones (líneas ~467, ~493, ~594, ~3024; el coste sí cuenta en gasto). Añadir `tasa_validador(registros)` (fallos / (ok + fallo)) y mostrarla en `estado_presupuesto` o `tabla_consumo`, donde menos tests rompa.
8. **`doctor.py`**: si `p.autonomia >= 2`, comprobación "ruleset con check «validacion-aceptacion»" con las instrucciones de arreglo.
9. **Docs** (`docs/seguridad.md`, `docs/despachador.md`): funcionamiento, límites, cómo exigir el check y cómo publicarlo a mano (comando `gh api` de statuses).

## Tests (`tests/test_validador.py`, sin red ni claude real)
- La copia no contiene `notas/` ni `.git`; el prompt no incluye comentarios, plan ni notas.
- Los escenarios se guardan fuera del worktree y del `--add-dir` del programador, y no aparecen en el comentario de la spec.
- `interpretar`: ok, fallo, inválido y vacío.
- Bucle: falla y luego pasa (1 vuelta, con el escenario fallido en los hallazgos); falla siempre (2 vueltas y status `failure`, sin fusión).
- Status con el contexto exacto y el SHA final, también tras una vuelta de revisión.
- `clasificar_checks` con `validacion-aceptacion` requerido (status sin `workflow`).
- `tasa_validador`; los registros de validación no alteran muestras ni `verde_primera`.
- `doctor` con autonomía 1 y 2.
- Ajustar los tests existentes de `publicar`/`procesar_ticket` (simular `validar`) y ejecutar la suite completa.

## Pendiente para una persona (no hacer en este ticket)
- Añadir `validacion-aceptacion` como check requerido en la ruleset de `main` (proyectos con autonomía >= 2), solo después de fusionar y actualizar el runtime.
- `.github/workflows/despachador.yml`: comprobar que su token puede escribir commit statuses (`statuses: write`).

## Riesgos y dudas
- Con el check requerido, los PRs manuales y de Dependabot quedan bloqueados (nadie publica su status). Decidirlo antes de activar la ruleset.
- El aislamiento de los escenarios es por convención y permisos, no un sandbox: un Bash con ruta absoluta podría leerlos.
- En Actions LOGS es efímero: si se pierden los escenarios, el validador los deriva de la spec.
- El validador ejecuta código de la rama en local, igual que los tests actuales.
- Coste extra por ticket de hasta 0.40 $eq por validación.
- Toca el despachador y la puerta de CI: riesgo alto, el PR no debe fusionarse solo sin avisar (FACTORY_RULES).
