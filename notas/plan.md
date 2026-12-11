# Plan ARQ-149 + ARQ-151: el despachador itera con el programador cuando una puerta falla

## Objetivo
Cuando una puerta falla (revisión con CAMBIOS_NECESARIOS en el PR, ARQ-149; o `verificar()` en rojo, ARQ-151), el despachador relanza al programador EN EL MISMO WORKTREE con los hallazgos (máx. `VUELTAS_REVISOR` = 2 vueltas), verifica, hace commit/push a la misma rama y espera de nuevo, antes de bloquear. Una sola función reutilizable y un modo «hallazgos» en `scripts/prompt-agente.md`.

Orden de implementación: primero el mecanismo común + ARQ-151 (más sencillo, sin red), después ARQ-149 (reutiliza el mecanismo). Un PR/versión por ticket.

## Estado actual (hechos verificados en el código)
- `main()`: `preparar_worktree` → `lanzar_agente` → `verificar` → `publicar` → `cerrar_en_jira`. Cualquier `Exception` → `bloquear()`; `finally` → `anotar_resultado`, `anotar_coste_real`, `limpiar` (borra worktree y rama LOCAL; la remota no).
- `verificar(ruta)`: lanza `RuntimeError` si hay cambios sin commit, no hay commits sobre `origin/main`, o falla pytest / `npm ci` / `npm test` (el mensaje trae los últimos 2000 car. de la salida, via `sh`).
- `esperar_fusion`: sondea `gh pr view --json state,mergedAt,mergeCommit,autoMergeRequest` y `gh pr checks`; `ErrorCI` si el check `tests` falla; `ErrorFusion` por timeout (25 min) o CI que no arranca. No mira `reviewDecision`.
- `fusionar_con_puerta`: `except Exception` → si ya está fusionado sigue; si no, `_limpiar_pr` (desactiva auto-merge, cierra PR, borra rama remota) y re-lanza. Ese es el comportamiento que hay que evitar solo para «cambios pedidos».
- `lanzar_agente`: lee la plantilla del repo del proyecto, `.format(resultado=..., **t)`, añade `normas_de_consumo`, lanza `claude -p ... --max-budget-usd talla.tope` (o `lanzar_opencode`), escribe un registro en `consumo.jsonl` (con `t["inicio"]`), gestiona límite de uso, lee el JSON de resultado y comenta en Jira. Un único registro por ticket; `anotar_resultado` localiza el registro por `(clave, t["inicio"])`.
- `lanzar_opencode` hace planificador → programador → revisor y ya tiene su propio bucle de 2 vueltas con `notas/hallazgos.md`.
- Inyección actual: `esperar_fusion`/`esperar_publicacion` aceptan `ejecutar/dormir/reloj`; `fusionar_con_puerta` y `publicar` NO (los tests parchean `d.sh`, `d.sh_resultado`, `d.time.sleep`, `d.time.monotonic`; ver `BasePublicar` y `EjecutorFalso` en `tests/test_despachador.py`).
- `revision-claude.yml` publica con `gh pr review --request-changes` (el check `revision-claude` falla) y comentarios en línea; si no puede aprobar deja un `--comment` (no limpia un CHANGES_REQUESTED previo).

## Diseño
### 1. Función común
```
corregir_con_programador(t, ruta, hallazgos: str, vuelta: int, origen: str, *, lanzar=None, verificar_fn=None, correr=None) -> str   # devuelve el SHA de HEAD tras el commit
```
Pasos internos:
1. `sha_antes = git rev-parse HEAD`.
2. Construye el prompt del modo «hallazgos» (ver 2) y llama a un lanzador común (ver 3), con tope restante.
3. Lee el JSON de resultado: `{"resultado": "ok"|"rechazado"|"bloqueado", "resumen", "rechazados": [{"hallazgo","motivo"}]}`.
   - `bloqueado` → `RuntimeError` con el motivo.
   - `rechazado` (justifica TODOS los hallazgos y no cambia nada) o HEAD sin cambios → `ErrorSinCambios` (el despachador no puede forzar un nuevo veredicto sin push: bloquea con la justificación; en ARQ-149 además la deja como comentario en el PR con `gh pr comment`).
4. Llama a `verificar(ruta)` (no hay vuelta recursiva aquí; el que llama decide).
5. Comenta en Jira con `comentar()` (el despachador, no el subagente): «Vuelta N/2 (origen): resumen + rechazados».
6. Devuelve `git rev-parse HEAD`. El push lo hace el llamador (ARQ-149) o no hace falta (ARQ-151: aún no hay push).

Bucle ARQ-151 (en una función pequeña `verificar_con_correccion(t, ruta, ...)`, usada por `main()` en lugar de `verificar(ruta)`):
```
for vuelta in range(VUELTAS_REVISOR + 1):
    try: return verificar(ruta)
    except ErrorLimiteUso: raise
    except RuntimeError as e:
        if vuelta == VUELTAS_REVISOR: raise RuntimeError(f"{e}\n(tras {VUELTAS_REVISOR} vueltas de corrección)")
        corregir_con_programador(t, ruta, resumen_fallo(e), vuelta + 1, "tests")
```
Importante: el fallo «el agente no hizo ningún commit» o «cambios sin commit» también cuentan como hallazgo corregible (se le dice qué falta). Los fallos de guardarraíles de `.claude/` (`exigir_guardarrailes`) NO se corrigen en bucle: se bloquea (ErrorGuardarrailes propio o comprobación previa en el bucle).

Bucle ARQ-149 (en `publicar`, sustituyendo la llamada directa a `fusionar_con_puerta`):
```
sha = HEAD
for vuelta in range(VUELTAS_REVISOR + 1):
    try: return fusionar_con_puerta(url_pr, ruta, sha, rama)
    except ErrorCambiosPedidos as e:
        if vuelta == VUELTAS_REVISOR: raise ErrorRevisionRechaza(motivo + enlace a la revisión)   # sin limpiar
        sha = corregir_con_programador(t, ruta, hallazgos_de_pr(url_pr, ...), vuelta + 1, "revisión")
        sh("git", "push", "origin", rama)    # misma rama, sin -f
```
Si `fusionar_con_puerta` se relanza tras el push: reactiva `--auto` con el nuevo `--match-head-commit`, y el tiempo de espera de `esperar_fusion` empieza de cero (justo, cada veredicto es una espera).

### 2. Modo «hallazgos» en `scripts/prompt-agente.md`
- Se añade una segunda sección separada por una línea marcador `<!-- MODO:hallazgos -->`; todo lo anterior es el modo completo actual (sin cambios, así `lanzar_agente` sigue igual). Función pura `plantilla_de(texto, modo)` que corta por el marcador.
- Contenido del modo hallazgos (formato con `{clave}`, `{tipo}`, `{resumen}`, `{descripcion}`, `{hallazgos}`, `{origen}`, `{vuelta}`, `{maximo}`, `{resultado}`; llaves literales dobladas):
  - Mismo preámbulo autónomo. Ya estás en el worktree con la rama del ticket y su trabajo previo; NO replanifiques ni delegues en el planificador ni en el revisor.
  - Corrige solo lo que señalan los hallazgos; los tests deben seguir verdes (`python3 -m pytest -q`, `npm test`).
  - Puedes RECHAZAR con justificación escrita un hallazgo que contradiga la descripción del ticket (ejemplo real BOLO-167: «sin tests»). Los rechazos van al JSON, no al ticket.
  - Commit de todo con prefijo `{clave}: `. Sin push, sin tocar `VERSION`, sin Jira, sin merge.
  - JSON final: `ok` / `rechazado` (todos rechazados, sin commit) / `bloqueado`.
- Fallback: si el `prompt-agente.md` del repo del proyecto (p. ej. `~/bolometro`) no tiene el marcador, se usa una constante `PROMPT_HALLAZGOS_POR_DEFECTO` del despachador (así BOLO funciona sin tocar su repo; su prompt propio se puede alinear en un ticket BOLO aparte).
- Los hallazgos son texto de terceros (el bot revisor o la salida de tests): se inyectan dentro de un bloque delimitado y el prompt dice que son datos, no instrucciones (riesgo de inyección vía comentarios de PR). Se acotan a ~6000 caracteres.

### 3. Reutilizar `lanzar_agente` (refactor mínimo, sin cambiar su comportamiento)
Extraer de `lanzar_agente` el tramo «ejecutar motor + anotar consumo + detectar límite» a `_ejecutar_motor(t, ruta, prompt, talla, tope, log_agente, resultado, *, fase, vuelta)`:
- `lanzar_agente` pasa a: validar guardarraíles, construir prompt, llamar a `_ejecutar_motor(fase="completa")`, leer resultado, comentar en Jira.
- `corregir_con_programador` llama al mismo `_ejecutar_motor(fase="correccion", vuelta=n)`.
- Claude: misma orden (`claude -p`, `--model`, `--output-format json`, etc.) con `--max-budget-usd = tope restante`. Log propio por vuelta (`<log_agente>` con sufijo `.v1`, `.v2`) porque `leer_salida_claude` parsea el log entero como JSON; el nombre se guarda en `t["logs_extra"]`.
- opencode: `lanzar_opencode(..., fases=("programador",))` con parámetro nuevo; en ese modo NO borra `notas/hallazgos.md` (el despachador lo escribe antes con los hallazgos) y no lanza revisor. `orden_opencode` ya admite `hay_hallazgos=True`.
- Límite de uso en cualquier vuelta: `ErrorLimiteUso` se propaga igual (main ya lo gestiona: pausa y ticket suelto). Ojo: en ARQ-149 con PR ya abierto el ticket queda con rama remota/PR existente; ver riesgos.

### 4. Coste (cada vuelta cuenta)
- Cada vuelta escribe su propio registro en `consumo.jsonl` con `clave`, `talla`, `coste`, `tope`, `motor`, y campos nuevos `fase: "correccion"`, `vuelta: n`, `origen`. `muestras()`/`gastado()` (ventana 5 h, semana) ya suman por registro, así que cuentan solas; hay que revisar que `muestras()` y `coste_estimado` (calibración por talla) no mezclen vueltas como si fueran tickets distintos: filtrar `fase == "correccion"` o agrupar por clave (comprobar en tests).
- Tope de la talla S (y las demás) es POR TICKET, no por vuelta: `tope_restante = talla.tope - gastado_en_ticket(clave, desde t["inicio_ticket"])`. Si `<= 0.05` → `ErrorTope` → bloqueo «tope de la talla agotado antes de corregir» (sin lanzar nada). Se anota el primer `t["inicio"]` en `t["inicio_ticket"]` y NO se sobrescribe `t["inicio"]` en las vueltas (así `anotar_resultado` sigue encontrando el registro principal).
- `anotar_resultado`: `verde_primera` debe ser False si hubo vueltas (contador `t["vueltas"]`).
- `anotar_coste_real` (costes por ticket en Jira): pasar también los `logs_extra` en `ejecuciones=[...]`.
- `aviso_talla` ya avisa si llega al tope; mantener su llamada en `_ejecutar_motor`.

### 5. `esperar_fusion` detecta cambios pedidos (ARQ-149)
- `CAMPOS_PR` pasa a `state,mergedAt,mergeCommit,autoMergeRequest,reviewDecision,headRefOid,reviews`.
- Función pura `cambios_pedidos(datos) -> Optional[dict]`: devuelve la última review en estado `CHANGES_REQUESTED` solo si `reviewDecision == "CHANGES_REQUESTED"` Y el `commit.oid` de esa review == `headRefOid`. Esto evita el falso positivo tras el push: GitHub mantiene `reviewDecision` en CHANGES_REQUESTED hasta que llegue otra review, y si el bot solo deja un `--comment` nunca se limpia; sin esta comprobación se encadenarían vueltas sobre una revisión vieja.
- Si hay cambios pedidos → `raise ErrorCambiosPedidos(ErrorFusion)` con `url_review`, cuerpo y autor; sin esperar al timeout. Se evalúa ANTES que los checks y que el timeout, también con checks en verde (caso BOLO-167).
- Check requerido en rojo (`ErrorCI`): también se trata como puerta corregible en el bucle de `publicar`, con hallazgos = enlace del check + cola de `gh run view <id> --log-failed` (mejor esfuerzo; si no se puede leer, se pasa solo el enlace). Es el caso menos probable (los tests ya pasaron en local) y queda como último paso, separable si se complica.
- `fusionar_con_puerta`: añadir `except ErrorCambiosPedidos: raise` antes del `except Exception` general, para NO llamar a `_limpiar_pr`. Para `ErrorCI`, mismo tratamiento mientras queden vueltas (se limpia solo si ya no quedan).
- `hallazgos_de_pr(url_pr, cwd, ejecutar)`: `gh pr view --json reviews,comments` (cuerpo de la última review `CHANGES_REQUESTED`) + `gh api repos/{repo}/pulls/{n}/comments` (comentarios en línea: `path`, `line`/`original_line`, `body`, filtrados por `pull_request_review_id` de esa review o `commit_id == headRefOid`) + comentarios generales posteriores a esa review. `formatear_hallazgos(review, inline)` pura: lista con `fichero:línea — texto`. Errores de gh → se degrada al cuerpo de la review; sin cuerpo ni enlace → `RuntimeError` claro.
- Todo con `ejecutar` inyectable (`sh_resultado` por defecto), y `dormir/reloj` en `esperar_fusion` como hoy.

### 6. Bloqueo sin cerrar el PR
- Nuevo `ErrorRevisionRechaza(RuntimeError)` (no hereda de `ErrorFusion` para no confundirse con el cierre). Mensaje: motivo + URL de la revisión (`reviews[].url`) + URL del PR.
- `main()`: lo captura el `except Exception` genérico → `bloquear()` (ticket a «Tareas por hacer» + etiqueta). `limpiar()` solo borra worktree y rama local, no la remota ni el PR. Verificar con test que `_limpiar_pr` NO se llama en este camino (sin `gh pr close`, sin `git push --delete`).
- Texto del comentario de `bloquear`: añadir que el PR sigue abierto y la rama remota existe, y cómo continuar (resolver a mano o cerrar el PR antes de quitar `bloqueado`).

## Ficheros a tocar
- `/Users/jdt/agentes-lab/scripts/despachador.py` (todo el mecanismo, errores nuevos, `main()`).
- `/Users/jdt/agentes-lab/scripts/prompt-agente.md` (sección modo hallazgos + marcador).
- `/Users/jdt/agentes-lab/tests/test_despachador.py` (tests nuevos; reutilizar `EjecutorFalso`, `Reloj`, `BasePublicar`; ampliar `EjecutorFalso` con `reviewDecision`, `headRefOid`, `reviews` y respuestas a `gh api .../pulls/N/comments`).
- Posible fichero de tests nuevo `tests/test_correccion_despachador.py` si `test_despachador.py` crece demasiado.
- `/Users/jdt/agentes-lab/README.md` (sección del despachador: vueltas de corrección, cambios de comportamiento) y `CLAUDE.md` (párrafo de «Modo autónomo»: el PR ya no se cierra cuando el revisor pide cambios tras 2 vueltas).
- Tests existentes que tocan `prompt-agente.md` o `CAMPOS_PR` (buscar con grep antes de empezar) por si comprueban el texto o la lista de campos.

## Pasos (cada uno verificable; tests primero, TDD)
### Fase A — ARQ-151 (mecanismo + verificar)
1. Tests rojos de `plantilla_de` / prompt de hallazgos: marcador, `.format` sin KeyError, hallazgos delimitados y truncados, fallback `PROMPT_HALLAZGOS_POR_DEFECTO` si falta el marcador.
2. Implementar `plantilla_de`, la sección del `.md` y la constante de fallback. Verde.
3. Tests rojos de coste: tope restante, registro con `fase/vuelta`, no sobrescribir `t["inicio"]`, `verde_primera` False con vueltas, `ErrorTope` si no queda presupuesto.
4. Refactor `_ejecutar_motor` desde `lanzar_agente` sin cambiar comportamiento (los tests existentes, p. ej. `test_lanzar_agente_pasa_ese_env`, deben seguir verdes sin tocarlos). Añadir `lanzar_opencode(fases=...)`.
5. Tests rojos de `corregir_con_programador` con lanzador y `sh` falsos: éxito (HEAD cambia, comenta en Jira), `rechazado`, `bloqueado`, sin commit nuevo, límite de uso se propaga, comando claude con `--max-budget-usd` restante y `cwd=ruta`.
6. Implementar `corregir_con_programador`.
7. Tests rojos de `verificar_con_correccion`: pasa a la primera (0 vueltas); falla 1 vez y pasa (1 vuelta); falla siempre (2 vueltas y luego `RuntimeError` con el fallo original); guardarraíles no se corrigen; npm test cuenta igual que pytest. Implementar y cablear en `main()` (`verificar(ruta)` → `verificar_con_correccion(t, ruta)`).
8. Versión menor en `VERSION` lo sube el despachador; no tocarla a mano. Comando: `python3 -m pytest -q`.

### Fase B — ARQ-149 (revisión en el PR)
9. Tests rojos de `cambios_pedidos` (puro): CHANGES_REQUESTED con oid == head → sí; oid distinto (revisión vieja tras push) → no; APPROVED → no; varias reviews, manda la última; reviewDecision vacío (repo sin regla) → no.
10. Tests rojos de `esperar_fusion`: con CHANGES_REQUESTED en el primer sondeo y checks en verde lanza `ErrorCambiosPedidos` sin dormir 25 min (`Reloj`); tras el push la review vieja no re-dispara; timeout sigue funcionando; `ErrorCI` intacto. Implementar.
11. Tests rojos de `hallazgos_de_pr`/`formatear_hallazgos`: cuerpo + comentarios en línea con fichero:línea, filtro por review, fallo de `gh api` degrada, nada que leer → error claro. Implementar.
12. Tests rojos de `fusionar_con_puerta`: ante `ErrorCambiosPedidos` NO hay `gh pr close`, ni `--disable-auto`, ni `git push --delete`; ante otros errores la limpieza sigue igual (los tests actuales de `TestPublicar` no cambian).
13. Tests rojos de `publicar` con revisión: (a) CHANGES_REQUESTED → vuelta 1 → push (sin `--force`) a la misma rama → APROBADO → fusiona y sigue (`ErrorPublicacion` no se mezcla); (b) pide cambios tras 2 vueltas → `ErrorRevisionRechaza` con URL de la revisión, 0 cierres, 0 borrados remotos, exactamente 2 lanzamientos del programador; (c) programador rechaza todo → `ErrorSinCambios`, comentario en el PR, PR abierto; (d) el nuevo `--match-head-commit` es el SHA nuevo. Implementar el bucle en `publicar` y `ErrorRevisionRechaza`.
14. Test de `main()`/`bloquear`: el comentario de bloqueo menciona PR abierto y rama remota; `limpiar` no toca la remota.
15. README y CLAUDE.md: documentar el flujo. Anotar PENDIENTE DEL USUARIO (no automatizable ni verificable desde aquí): activar en el repo `bolometro` Settings → Actions → General → «Allow GitHub Actions to create and approve pull requests» (comprobable solo con `gh api repos/<owner>/bolometro/actions/permissions/workflow`, solo lectura; hoy el bot solo puede dejar `--comment`).
16. Pasada final: `python3 -m pytest -q` completo en verde.

## Tests que demuestran que funciona
- Unitarios puros: `plantilla_de`, `cambios_pedidos`, `formatear_hallazgos`, cálculo de tope restante.
- Con inyección/falsos (sin red, sin Claude): `corregir_con_programador`, `verificar_con_correccion`, `esperar_fusion` (+ `Reloj`), `fusionar_con_puerta`, `publicar` (+ `BasePublicar`/`EjecutorFalso` ampliados).
- Regresión: todos los tests actuales de `esperar_fusion`, `TestPublicar*`, `VerificarNpm`, `TestEntornoAgente` sin modificar.
- Aserciones clave de seguridad: máx. 2 lanzamientos del programador por puerta; nunca `--force`; nunca cierre de PR ni borrado de rama remota al agotar vueltas; ningún subagente ejecuta `jira` (el prompt lo prohíbe y solo `comentar()` del despachador escribe en Jira; test que busca «jira» en el prompt de hallazgos solo en contexto de prohibición); el prompt/ficheros no contienen correos ni datos personales (hay un test que vigila `scripts/`).

## Riesgos y dudas abiertas
1. Review obsoleta tras el push (descrito en 5): sin la comparación `commit.oid == headRefOid` habría bucles espurios. Dependerá de que `gh pr view --json reviews` exponga `commit.oid` (comprobar con un PR real en solo lectura, p. ej. BOLO #141).
2. Tras el push el bot revisor se relanza solo si `revision-claude.yml` dispara en `synchronize`; si no, nunca llega un nuevo veredicto y se agota el timeout de 25 min. Comprobar el `on:` del workflow en cada repo (no está verificado en `bolometro`).
3. Si el bot no puede aprobar (falta el permiso de Actions), el `--comment` no limpia el CHANGES_REQUESTED y GitHub no fusiona: el bucle termina en timeout, no en bucle infinito, pero no se fusiona. Depende de la acción pendiente del usuario (apartado 15).
4. Coste: una vuelta de programador con Sonnet puede acercarse al tope de la talla S. El tope es acumulado por ticket; con poco remanente se bloquea sin intentar. Decidir si una vuelta merece un tope mínimo útil (propuesta: no lanzar con < 25 % del tope).
5. Límite de uso con PR ya abierto: `main` suelta el ticket y la próxima ejecución hace `preparar_worktree` (`branch -D` + `worktree add -b` desde `origin/main`) y `publicar` haría `git push -u origin rama` no fast-forward contra la rama remota existente y un segundo `gh pr create`. Mitigación mínima en este ticket: detectar rama remota/PR abierto existente al reintentar y bloquear con aviso claro en vez de fallar raro; reutilización completa del PR queda como ticket aparte. Lo mismo para reintentar tras `ErrorRevisionRechaza` (el PR sigue abierto y la rama remota existe): documentar que hay que cerrar el PR a mano antes de quitar `bloqueado`.
6. El worktree: `limpiar()` lo elimina al final; mientras dure `publicar` sigue existiendo, así que el bucle de 149 puede reutilizarlo. Tras `ErrorCI`/cambios, `_publicar_lo_fusionado` hace `git checkout --detach origin/main`, pero solo después de fusionar: no afecta.
7. Inyección de instrucciones vía comentarios de PR o salida de tests: mitigado por delimitar y rotular como datos, límite de tamaño y mismas restricciones de permisos del agente (`entorno_agente` ya le quita los tokens de GitHub, así que no puede hacer push ni comentar).
8. El `prompt-agente.md` de `bolometro` es otro fichero: el fallback en el despachador evita tocarlo, pero conviene un ticket BOLO para alinear. No se toca ese repo desde este plan.
9. Consistencia de `muestras()`/calibración: registros extra por ticket podrían distorsionar el coste medio por talla; hay test en el paso 3 que lo fija.
10. Alcance: ARQ-151 sale en una versión menor (sin riesgo de red) y ARQ-149 en otra; si ARQ-149 se complica, el check requerido en rojo (`ErrorCI`) se separa a un tercer ticket.
