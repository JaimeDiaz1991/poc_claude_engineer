# Diario de desatascos (noche del 18 al 19-12-2026)

Formato: síntoma → causa raíz → desatasco → mejora de arquitectura propuesta.

## 1. Ningún ticket XS/S termina con Claude (ARQ-46, 124, 221)
- Síntoma: «la sesión no confirmó todas las fases (última: iniciada)», con commit y tests en verde.
- Causa: las normas de talla mandan trabajar sin subagentes (XS) o sin planificador (S) y el motor exige los checkpoints de esas fases.
- Desatasco: norma explícita en el prompt, tras las de consumo (rama ARQ-222-checkpoints-por-talla).
- Mejora: las instrucciones por talla y las puertas del motor deben salir de una única definición de fases; test que las cruce.

## 2. Registros incompletos sin worktree bloquean todo reintento (ARQ-125, 126; pendientes 130, 198…)
- Síntoma: «el registro incompleto no corresponde a este worktree», a los 3 segundos y sin gastar.
- Causa: la ruta de worktrees incluye el id de arranque del Mac y está en /tmp; cambia en cada reinicio.
- Desatasco: si el worktree ya no existe, se archiva el puntero y se empieza de cero.
- Mejora: no guardar trabajo retenido en /tmp; barrido de registros huérfanos al arrancar.

## 3. Commits terminados que se pierden (ARQ-222, 6948f43)
- Causa: limpiar() y preparar_worktree() borran la rama local aunque tenga commits sin fusionar.
- Desatasco: commit huérfano recuperado en rescate/ARQ-222-checkpoints; ahora se guarda en rescate/ antes de borrar.

## 4. Un fallo del motor cuenta como fallo del ticket
- Síntoma: 3 fallos seguidos = 60 min de pausa, aunque la causa sea siempre la misma y no del ticket.
- Mejora propuesta: distinguir causa «motor» de causa «ticket»; con 2 fallos iguales del motor, parar y avisar en vez de ir bloqueando un ticket por hora.

## 5. La suite consultaba el Jira real y podía congelar las actualizaciones del motor
- Síntoma: test_rama_previa_… falla también en v1.72.0, que ayer estaba en verde.
- Causa: main() llama a recoger_huerfanos(); con BOLO-192 «En curso» de verdad, el test lo intentaba mover (sh estaba simulado, no llegó a Jira). El runtime solo se actualiza con la suite en verde, así que ningún arreglo se habría instalado.
- Desatasco: fixture autouse que corta la red en todos los tests.
- Mejora: los tests del motor, herméticos por defecto; avisar cuando el runtime descarta una versión (logs/runtime-fallido).

## 6. Hallazgos de la revisión independiente del arreglo (PR 156)
- `completada` se confirmaba antes del commit: un corte entre ambos pasos perdía todo el trabajo. Ahora el commit va primero.
- Con límite de uso se borraba la rama con commits. Ahora se rescata salvo que el ticket acabe bien.
- Si el rescate falla, la rama ya no se borra.
- Pendiente (ticket): `completada` no comprueba en código que el veredicto sea APROBADO con Claude; el comentario de Jira no dice que existe `rescate/…`; falta purga de `rescate/`.
- Lección: los cambios del motor necesitan un revisor que simule cortes, no solo que lea el diff.

## Progreso
- 01:06 PR 155 (ARQ-223) y PR 156 (ARQ-222) fusionados y publicados en v1.73.0. Motor local actualizado.
- 01:08 Desbloqueados ARQ-46, 99, 100, 124, 125 y 126. ARQ-44 y 123 pasan a `manual`.
- Mejoras creadas: ARQ-227 (fallo de motor ≠ fallo de ticket), ARQ-228 (defensas en código), ARQ-229 (test normas × puertas).

## 7. Checkpoints confirmados en bloque al final (BOLO-146, 01:21) → ARQ-230
- Síntoma: «el clasificador de auto mode bloqueó el paso de commit y checkpoints».
- Causa: el agente confirmaba las cuatro fases de golpe, con un APROBADO propio y antes de acabar los tests. La denegación era correcta.
- Desatasco: instrucciones de confirmar cada fase cuando ocurre; NO se añade ninguna regla de permisos.
- Mejora: cuando un control deniega algo, mirar primero si tiene razón. Validación en código en ARQ-228.

## 8. BOLO-146 no cabe en su talla
- 54 conciertos × varias fuentes con tope de 1,80. Queda bloqueado hasta dividirlo: decisión de Jaime (gasto y etiqueta `web`).
- Mejora: el estimador de tallas solo cuenta palabras; debería detectar «para cada X» sobre muchos datos.

## 9. `jira issue create` se colgó 6 minutos
- Desatasco: crear y comentar por la API REST. Mejora: no usar la CLI para crear; siempre con timeout.

## Rondas
- 01:34 Sin atascos nuevos. v1.74.0 instalada (ARQ-230 cerrado), sin PRs abiertos. En pausa por fallos hasta las 02:22.

## 10. «El CI no arrancó» (ARQ-46, 02:29; mismo síntoma que los 5 bloqueos de ARQ-124)
- **Síntoma:** el PR 158 se abrió, no apareció ningún check en 3 min, y el motor lo cerró y bloqueó el ticket.
- **Causa:** la rama reanudada salía de v1.72.0 y el motor le puso v1.73.0, que ya existía. El PR chocaba con `main` solo en `VERSION`, y GitHub no lanza el CI en un PR con conflictos (`mergeable: CONFLICTING`).
- **Trampa:** el arreglo ya estaba escrito en ARQ-124, atrapado por el fallo que corrige (rama desfasada).
- **Desatasco:** aparto ARQ-124 y ARQ-100 con `bloqueado` (iban a chocar igual) y termino ARQ-124 a mano: PR 159, publicado en v1.75.0 a las 02:43 (revisor: 2 vueltas; suite 1263). ARQ-124 cerrado y ARQ-100 desbloqueado.
- **Mejora:** integrar `main` antes del PR; si solo choca `VERSION`, gana `main`. Priorizar los tickets que arreglan el propio motor.

## 11. ARQ-46 se queda bloqueado a propósito (decisión del usuario)
- El documento `docs/modelo-amenazas.md` describe debilidades **sin corregir** y el repo es **público**. No lo vuelvo a publicar.
- El PR 158, abierto por el despachador tras desbloquear yo el ticket sin leer el contenido de su commit, sigue visible aunque esté cerrado (`refs/pull/158/head`).
- El trabajo está en la rama local `rescate/ARQ-46-seguridad-4-modelo-de-amenazas-y-endurec-cd97ae3`.
- **Decidir:** publicar ya, corregir antes R1-R5, o guardarlo en privado. Para retirar el PR 158 hay que pedirlo al soporte de GitHub.
- **Mejora:** antes de desbloquear un ticket de `seguridad`, leer su commit; que el motor no despache ni publique tickets de seguridad sin una persona.

## Progreso
- 02:24-02:26: ARQ-46 (S) confirmó sus fases y llegó al PR: el arreglo de checkpoints (ARQ-222/230) funciona en un ticket real.
- Ronda 02:36: sin atascos nuevos. ARQ-46 bloqueado a propósito (sección 11); ARQ-124 en el PR 159 con CI y revisión externa en verde, a falta del subagente revisor; ARQ-100 espera a v1.75.0. BOLO-167: spec propuesta (0,18 $eq), espera `spec-ok`.
- Aprendido: `jira` CLI se cuelga sin terminal porque lee la entrada estándar. Usar `</dev/null` o la API REST (`comentar` del motor).
- 02:43: v1.75.0 publicada (ARQ-124). BOLO-168: spec propuesta, espera `spec-ok`.
- Aprendido del revisor: un test que solo llama a la función no protege que el motor la use. Borrar la llamada y ver si falla algún test.

## 12. PR de riesgo alto entregado con cambios pedidos (BOLO-183, 03:22)
- **Síntoma:** BOLO-183 terminó bien y quedó «para una persona» en el PR 165 de BOLO, pero con `revision-claude` en rojo: no se podía fusionar.
- **Causa:** la puerta de riesgo entrega el PR antes de leer la revisión, así que con riesgo alto no hay vueltas de corrección.
- **Hallazgo del revisor (real):** las ventas nuevas de conciertos ya dados de alta no se validaban; `--write` podía dejar un JSON inválido en `data/`.
- **Desatasco:** corregido a mano en la misma rama (commit 0ffcbc3, 785 tests en verde). **No fusiono:** BOLO tiene autonomía 1 y fusionar publica en la web real.
- **Mejora:** ticket ARQ nuevo, «atender la revisión antes de entregar a una persona un PR de riesgo alto».
- Ronda 03:32: motor en v1.75.0 desde las 02:51. BOLO-183 (M) acabó por 1,63 $eq; BOLO-186 (M) en marcha desde las 03:23.
- **Error mío en BOLO-183:** subí la primera corrección con solo los tests de Python; el CI falló por comentarios en español (`english-code.test.js`). Segundo commit con las dos suites en verde (786 Python, 2361 JS). Lección: pasar siempre todas las suites del repo antes del push.
- 03:45: PR 165 de BOLO en verde y aprobado (c85d2da), listo para que lo fusione el usuario. El vigía no avisó de BOLO-183 por buscar «revisión» en minúscula; corregido.

## 13. El validador suspende lo que no puede ejecutar (BOLO-186, 03:42)
- **Síntoma:** BOLO-186 bloqueado por «2 escenarios fallan»; el programador rechazó los hallazgos con razón.
- **Causa:** el validador trabaja sobre una copia `git archive` sin `node_modules`; lo que no puede comprobar cuenta como fallo. Afecta a todo ticket de BOLO con interfaz.
- **Comprobación propia:** 764 tests de Python y 2365 de JS en verde, pero el e2e (el agente avisó de que no lo había ejecutado) **fallaba** en escritorio: enlaces de 24 px de alto en vez de 44.
- **Desatasco:** corregido el CSS en el PR 166 (commit 1b941ac); e2e completo: 246 en verde.
- **Mejora:** ARQ-232, `npm ci` en la copia del validador (3,6 s con BOLO). Si la instalación falla: «error», no «fallo».
- **Ojo:** los PR 165 y 166 llevan los dos la versión 0.112.0. El motor calcula la versión sin mirar los PR abiertos que esperan a una persona. Ticket creado para corregirlo.
- 03:52: PR 166 de BOLO en verde y aprobado (1b941ac), listo para el usuario.
- **Revisor en ARQ-232 (1ª vuelta: CAMBIOS NECESARIOS):** mi `npm ci` ejecutaba scripts de la rama con el token de Claude en el entorno. Corregido: `--ignore-scripts` y variables permitidas. La revisión externa no lo había visto como bloqueo: en cambios del motor hacen falta las dos revisiones.
- El revisor encontró otro caso parecido, anterior a este cambio: ticket de seguridad nuevo, bloqueado para que no se publique su detalle.
- Pendiente de ticket: lo que el validador no puede comprobar sigue contando como «fallo» (debería ser «sin comprobar»).
- 03:56: v1.76.0 publicada (ARQ-232). BOLO-189 (M) en marcha desde las 03:53, todavía con el motor v1.75.0: su validación aún no instala dependencias.

## 14. Segundo PR de riesgo alto entregado con cambios pedidos (BOLO-189, 04:09)
- **Síntoma y causa:** igual que la sección 12 (ARQ-231): PR 167 «para una persona» con `revision-claude` en rojo.
- **Hallazgo real:** las noticias ya confirmadas se volvían a añadir cada día como rumores nuevos.
- **Desatasco:** corregido en la misma rama: se mira la URL en todos los rumores, no se repite un concierto ya confirmado y no se vuelve a pagar una consulta por un artículo ya usado. 785 tests de Python y 2354 de JS en verde.
- **Para el usuario:** al fusionarlo se activa un workflow diario (06:15 UTC) que llama a la API de Claude, de pago, con un máximo de 20 consultas al día si existe el secreto `ANTHROPIC_API_KEY`. Ahora no existe: hará 0 consultas.
- **Mejora nueva:** cada PR de BOLO pierde unos 10 min esperando un check «preview» que no llega (`"preview": true` en `config/proyecto.json`). BOLO no tiene `preview.yml`: se pierden siempre. Ticket creado.
- 04:09: en pausa por presupuesto de 5 h (5,50 de 4,00 $eq) hasta las 07:51. No me lo salto.
- 04:20: PR 167 de BOLO en verde y aprobado (da24f3f), listo para el usuario. Tres PR esperan: 165, 166 y 167.

## 15. PR con `a11y` en rojo (BOLO-190, 04:26)
- **Síntoma:** PR 168 con `tests` y revisión en verde, pero `a11y` falla en `target-size.spec.js`.
- **Causa:** el enlace «Todos los rumores» mide 20 px (mínimo 24). El motor solo pasa pytest y `npm test` antes del PR, no el e2e: el agente escribe e2e «sin ejecutar» (igual que en BOLO-186).
- **Defecto extra:** `ariaLabelledby` no existe como propiedad del DOM; la sección se quedaba sin nombre accesible. Ni el CI ni la revisión lo vieron.
- **Desatasco:** corregido en local con las tres suites en verde (250 e2e). Se sube cuando el despachador suelte el ticket.
- **Mejora:** en repos con e2e local, ejecutar antes del PR los que cubren lo cambiado (ampliar ARQ-125, «no marcar ok con e2e sin ejecutar»).
- Ronda 04:32: motor en v1.76.0 (04:20). El freno de 5 h no se aplicó porque la cuota real manda sobre la estimación (ARQ-171): sesión al 84 %, para al 85 % y se reinicia a las 07:20. Es lo previsto. Esta vigilancia consume la misma cuota.
- 04:42: PR 168 de BOLO en verde y aprobado (1201ce9). Cuatro PR esperan al usuario: 165-168. Cola parada por cuota real (86 %) hasta las 07:20.
- Ronda 05:32: sin atascos. Cola en pausa por cuota; PR 165-168 de BOLO a la espera del usuario.
- Ronda 06:32: sin atascos ni bloqueados nuevos. Latido 06:28 en v1.76.0; cuota real de sesión al 89 % (para al 85 %), reanuda a las 07:20. PR 165-168 de BOLO siguen en CLEAN, a la espera del usuario.

## 16. Cola parada con la cuota ya reiniciada (07:20)
- **Síntoma:** la sesión se reinició a las 07:20, pero la pasada de 07:29 siguió en espera: «ventana de 5 h (5.97 + 0.31 > 4.00 $eq); se libera a las 08:23».
- **Causa:** `cuota.json` solo se refresca con una sesión de Claude Code en uso. Tras el reinicio pierde el dato de sesión y el motor vuelve a la ventana móvil, que suma el gasto de la sesión anterior.
- **Desatasco:** ninguno manual; no se tocó el presupuesto. La ronda de las 07:32, al usar la sesión, refrescó el dato real (0 %).
- **Mejora:** contar solo el gasto posterior al último reinicio real conocido (ARQ-236).
- Ronda 07:32: cola reanudada a las 07:39 con ARQ-99 (talla M), cuota de sesión al 0 %. Sin bloqueados nuevos; PR 165-168 de BOLO siguen en CLEAN, a la espera del usuario.

## 17. PR de riesgo alto aprobado, con métricas que mentían (ARQ-99, 07:45)
- **Síntoma:** PR 161 en verde y aprobado por la revisión automática, con la validación de aceptación «ok».
- **Causa:** al pasarle el `consumo.jsonl` real daba 0 % de rollback y 100 % sin humano, campos que nadie registra. `--real` daba «ok» sin commits del agente, contaba 0 si el coste era ilegible y lanzaba el agente sin el entorno limitado. Los tests usaban datos inventados que sí traían esos campos.
- **Desatasco:** corregido en la rama del PR con tests (1283 en verde) y probado con git real y agente simulado; CI y revisión en verde sobre el commit nuevo, fusionado y publicado en v1.77.0 (07:53).
- **Mejora:** en tickets de métricas o informes, exigir una prueba con los datos reales de `logs/` antes del PR; en la revisión, preguntar «¿quién escribe este campo?».

## 18. Conflicto con `main` al publicar, y reanudación que se saltaba al revisor (ARQ-100, 07:55)
- **Síntoma:** ARQ-100 terminado y validado, pero bloqueado: conflicto en `scripts/oficina.py`.
- **Causa:** fusioné ARQ-99 (07:53) mientras el agente trabajaba en ARQ-100; los dos añadían un `import` en la misma línea. `integrar_main` solo resuelve VERSION.
- **Desatasco:** trabajo recuperado de `rescate/ARQ-100-…-e0a448f`, conflicto resuelto y PR 162. Al revisarlo, la reanudación nueva reutilizaba un resultado «ok» aunque el revisor no hubiera aprobado; corregido junto con la verificación al reanudar, la traza adelantada, los PR a la espera de una persona y el motivo del fallo. CodeQL avisó además de la ruta de la traza (no explotable: la clave ya se validaba); se añadió una segunda barrera. Suite: 1307 en verde.
- **Mejora:** (a) integrar `main` antes de validar, no solo al publicar, y dar el conflicto al programador como una vuelta de corrección en vez de bloquear; (b) todo atajo que evite `lanzar_agente` debe comprobar lo mismo que `lanzar_agente`.

## 19. El aviso de e2e no detectaba los casos que lo pidieron (ARQ-125, 08:00)
- **Síntoma:** PR 163 con validación «ok». Con los bloqueos y resúmenes reales de `logs/`, no detectaba BOLO-153, avisaba en falso con BOLO-172 y BOLO-176, y las causas salían mal («El agente no pudo completar» → «verificacion»).
- **Causa:** buscaba palabras sueltas en todo el texto, que incluye lo que dijo el agente y la salida de los tests. Los tests del PR usaban frases inventadas. Mismo patrón que ARQ-99 (sección 17).
- **Desatasco:** causa según el comienzo del mensaje del despachador, aviso frase a frase y textos reales como tests (1313 en verde). Integrado con ARQ-100 y ARQ-126: PR 163 como v1.80.0.
- **Mejora:** que el plan exija probar con datos reales de `logs/` todo lo que lea logs o resúmenes; y pedir al agente `e2e: ejecutados|sin_ejecutar|no_aplica` como campo del resultado, en vez de leerlo del texto.

- 08:06: la factoría publicó sola ARQ-126 en v1.79.0 (PR 164, riesgo bajo). ARQ-100 publicado en v1.78.0. Motor: «Topes diarios de tickets alcanzados».
- 08:06: cola parada por `tope_diario.total: 12` de `config/despachador.json` (límite del usuario, no se toca). **Mejora:** `--estado` dice «Freno actual: ninguno» aunque el tope esté agotado; debería mostrarlo.

## Tickets creados con las mejoras (08:20)
- ARQ-237 Validador: distinguir «sin comprobar» de «fallo»
- ARQ-238 Despachador: integrar main antes de validar y dar los conflictos al programador
- ARQ-239 Agentes: probar con datos reales lo que lea logs, consumo o resúmenes
- ARQ-240 Agentes: declarar los e2e como campo del resultado, no en el texto
- ARQ-241 Despachador: --estado y la Oficina muestran el tope diario de tickets agotado
- ARQ-242 Despachador: los tickets de seguridad no se publican sin una persona
- ARQ-187: comentario con el caso de BOLO-146 (estimar «para cada X»).
- 08:17: motor en v1.80.0. ARQ-125 publicado y cerrado. Cola en espera por el tope diario.
- Ronda 08:32: sin atascos ni bloqueados nuevos. Motor en v1.80.0, latido 08:27; cola parada por el tope diario (12 de 12). Sin PR abiertos en ARQ; PR 165-168 de BOLO en CLEAN, a la espera del usuario.

## Tickets creados para el resumen (09:00)
- ARQ-243 Despachador: ejecutar antes del PR los e2e que cubren lo cambiado
- ARQ-244 Despachador: guardar los worktrees fuera de /tmp para no perder trabajo al reiniciar
- ARQ-245 Runtime: avisar cuando el motor descarta una versión nueva
- ARQ-246 Despachador: dar prioridad a los tickets que arreglan el propio motor
- Fin de la vigilancia nocturna.
- 09:45: PR 165 de BOLO desbloqueado (conflicto en data/README.md tras fusionar 166-168; conservadas ambas secciones, versión 0.113.0, 807 pytest + 2393 JS + 254 e2e). Fusionado y desplegado. lighthouse en rojo por presupuesto de JS (78971 > 78400 B), no por este PR.

## ARQ-247 parado en «En revisión» (2026-12-20, ~10:00)
- **Síntoma:** ARQ-247 llevaba horas en «En revisión» y bloqueaba la familia «Gasto» (ARQ-248, 249, 250, 252 y, por ARQ-250, la 253 y 254).
- **Causa:** el PR 166 tocaba `scripts/despachador.py`, `scripts/gasto.py` y `config/tarifas.json` (diff de 515 líneas), así que el riesgo era alto y lo fusiona siempre una persona. Además `revision-claude` pedía cambios: opencode se apuntaba como `eq_usd` con el tope de Claude como coste, cuando es un motor local de coste 0. El revisor interno lo había aprobado, así que no vio lo mismo que el de Actions.
- **Desatasco:** `_coste_gasto` apunta opencode en minutos y con coste vacío, con tests (commit `a2029ce`). `revision-claude` pasó a verde, auto-merge del PR 166 y publicación correcta. Ticket movido a «Finalizada».
- **Efecto secundario:** ARQ-130 (PR 167) también subió `VERSION` a 1.81.0 y se fusionó antes. El tag `v1.81.0` apunta a su commit y ARQ-247 se desplegó sin tag propio.
- **Mejoras (tickets creados):** ARQ-256, que el despachador recalcule `VERSION` si choca con `main` o con un tag existente; ARQ-257, alinear el revisor interno con `revision-claude` para que no discrepen.
