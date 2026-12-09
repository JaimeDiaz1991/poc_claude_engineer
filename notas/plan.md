# Plan CONV-25: ritmo y protecciones del despachador

## Objetivo
Hacer configurable el ritmo del despachador (descanso por talla, topes diarios, reparto por proyecto, intervalo de launchd) y protegerlo con un circuito de corte por fallos seguidos y reintentos con espera creciente en fallos transitorios.

## Estado actual (resumen)
- `despachador.py`: `cabe()` aplica un único `Presupuesto.descanso` (de `descanso_minutos`, 20 por defecto) contra el último `inicio` de `logs/consumo.jsonl`. `elegir_ticket()` corta al primer «descanso entre tickets». `siguiente_ticket()` hace una sola JQL multiproyecto (CONV, BOLO) y coge el primero que cabe.
- `config_despachador.py`: `CLAVES` cerradas, validación estricta; `Config` es un dataclass inmutable.
- `main()` ya acepta un `reloj` inyectable, y `consumo.jsonl` guarda `clave`, `inicio`, `resultado` (`ok`/`fallo`/`limite`).
- `despachador.plist` fija `StartInterval` en 600; `despachador-control.sh encender` copia el plist tal cual.
- Tests: `tests/test_despachador.py` (ya tiene `Reloj` y `EjecutorFalso`) y `tests/test_workflow_despachador.py`.

## Diseño
Lógica pura y testeable en un módulo nuevo `scripts/ritmo.py` (sin red ni reloj real). `despachador.py` solo lo invoca. Configuración nueva en `config/despachador.json`, validada en `config_despachador.py`:

| Clave | Por defecto |
|---|---|
| `descanso_por_talla` (minutos por `xs`/`s`/`m`/`l`) | `{xs: 2, s: 10, m: 20, l: 30}`. `descanso_minutos` queda como valor de las tallas que no se indiquen, para no romper configuraciones existentes. |
| `tope_diario` (`total` y `por_proyecto`, tickets por día natural) | total 12, por proyecto sin tope salvo que se indique. Hay que decidir los valores definitivos al implementar. |
| `corte_fallos` (N de fallos seguidos) | 3 |
| `reintentos` (`max`, `espera_base_s`, `factor`) | 3, 30, 4 (30 s, 2 min, 8 min) |
| `pesos_proyectos` (clave a peso) | `{CONV: 1, BOLO: 1}` |

Qué cuenta como fallo:
- Cuenta el resultado `fallo`.
- `limite` no cuenta, porque ya tiene su propia pausa.
- `ok` reinicia la racha.

## Pasos (cada uno verificable)
1. Configuración: añadir las claves nuevas a `CLAVES` y a `Config` con valores por defecto y validación (números positivos, tallas y proyectos conocidos, pesos >= 0 y al menos uno > 0). Test: valores por defecto, errores claros y compatibilidad con `descanso_minutos` solo.
2. Descanso por talla: `ritmo.descanso_para(talla, config)`. Cambiar `cabe()` para usar el descanso de la talla del candidato, medido desde el último `inicio`. Ajustar `elegir_ticket()` para no romper (hoy hace `break` al primer descanso; con descansos por talla un XS puede caber aunque un L no). Test con reloj falso: XS arranca a los 3 min, L no; el comportamiento antiguo con un solo valor se mantiene.
3. Tope diario: `ritmo.tickets_hoy(registros, ahora, proyecto=None)`, contando tickets distintos con `inicio` en el día natural, por proyecto (prefijo de `clave`) y en total. Se comprueba en `elegir_ticket`/`cabe`, con motivo en el log («tope diario de CONV: 5/5»). Test: llegar al tope, cambio de día con el reloj y que BOLO siga pudiendo con CONV al tope.
4. Reparto entre proyectos: `ritmo.ordenar_por_pesos(candidatos, registros, pesos)`. Reordena los candidatos de la JQL eligiendo primero el proyecto más por debajo de su cuota (arrancados en la ventana, por ejemplo hoy, divididos por el peso). Conserva la prioridad de Jira dentro de cada proyecto. Un proyecto con peso 0 no se despacha. Un proyecto sin candidatos no bloquea a los demás. Test: pesos 2:1 producen secuencias CONV, CONV, BOLO; sin candidatos de un proyecto se coge el otro.
5. Circuito de corte: `ritmo.racha_fallos(registros, desde)` y un fichero `logs/corte` (marca de tiempo y motivo). Al llegar a N fallos seguidos, `main()` escribe `CORTE: N fallos seguidos (CLAVES...)` en el log y no arranca nada mientras exista el corte. `despachador.py --reanudar` (y `despachador-control.sh reanudar`) lo borra y reinicia la racha. `--estado` informa del corte. Test con fallos simulados en `consumo.jsonl`: dos fallos no cortan, tres sí, un `ok` reinicia, `limite` no cuenta, `--reanudar` limpia.
6. Reintento con espera creciente: `ritmo.con_reintentos(fn, es_transitorio, esperar, config)` con `esperar` inyectable (sin `sleep` real en tests). `es_transitorio(e)` reconoce errores de red y de GitHub (timeouts, 5xx, «connection reset», «could not resolve host», 502/503, rate limit secundario). No reintenta fallos de tests, CI en rojo ni `ErrorLimiteUso`. Aplicarlo a las llamadas de `sh`/`gh` de `publicar`/`preparar_worktree` en un solo punto (envoltorio), sin reintentar pasos no idempotentes como `gh pr create` ya hecho. Cada reintento se registra en el log; solo al agotarlos se llama a `bloquear`. Test: falla 2 veces y funciona (esperas 30 s y 120 s), falla siempre y bloquea, error no transitorio y no reintenta.
7. Intervalo de launchd: `despachador-control.sh intervalo <min>`. Valida un entero >= 1, genera el plist desde `scripts/despachador.plist` sustituyendo `StartInterval` por `min*60` (sed/plutil sobre la copia en `~/Library/LaunchAgents`, sin editar el plist del repo), recarga con bootout/bootstrap si está encendido y confirma. `encender` respeta el último intervalo guardado (por ejemplo `logs/intervalo`; el plist del repo mantiene 600). Actualizar el uso y el texto «cada 10 minutos». Test: `tests/test_control_intervalo.py` ejecuta el script con `HOME` temporal y un `launchctl` falso en el `PATH`, y comprueba el plist resultante, los valores inválidos y el mensaje.
8. README: en «Ritmo y presupuesto» y «Configuración» añadir la tabla de las claves nuevas con sus valores por defecto, la explicación del corte y su reanudación, el reintento, el reparto y el comando `intervalo`. Actualizar el aviso del descanso de 20 min y la cabecera de uso de `despachador-control.sh`. Test: uno que compruebe que cada valor por defecto documentado coincide con el código (patrón de los tests de `scripts/`).
9. Integración: test de `main()` con `reloj` falso y ejecutor falso que encadene fallos hasta el corte, y comprobar que no queda ningún ticket sin cerrar. Ejecutar toda la suite.

## Tests que demuestran que funciona
`tests/test_ritmo.py` (nuevo: descanso, tope, pesos, racha, reintentos, con `Reloj` y fallos simulados), ampliaciones en `tests/test_despachador.py` y `tests/test_config_despachador.py` (si existe; si no, en el primero), `tests/test_control_intervalo.py` y el test de README/valores por defecto. Se ejecutan con `python3 -m unittest discover tests` (o `pytest`, según lo que use el repo), y deben pasar también en el check `tests` de CI.

## Riesgos y dudas abiertas
- Los valores por defecto del descanso por talla y del tope diario son propuestas. Con el perfil `pro` el presupuesto de 6 $eq/día ya limita a unos 6-10 tickets XS/S, así que el tope por tickets es una segunda barrera.
- Contar «tickets por día» a partir de `consumo.jsonl` hace que `logs/` no persista en Actions (el workflow de la nube). Allí solo valdrán el descanso y los reintentos; hay que dejarlo documentado.
- Reintentos: la clasificación de errores transitorios por texto es frágil; hay que mantener la lista corta y probada. Hay que evitar reintentar operaciones con efectos secundarios (crear PR, merge, release).
- El corte usa `consumo.jsonl`, que solo se anota si el agente llegó a lanzarse. Los fallos previos (por ejemplo en `preparar_worktree`) podrían no contar: hay que decidir si se anotan o se lleva una racha propia en `logs/corte`.
- El reparto por pesos con un único candidato elegible no debe dejar al despachador parado.
- `launchctl` con el intervalo: confirmar que `bootout/bootstrap` no interrumpe un despachador en marcha (el cerrojo `despachador.lock` ya evita ejecuciones solapadas). No tocar `web/` ni Jira (restricciones del ticket).
- Cambio de `elegir_ticket` (el `break` por descanso): revisar con cuidado los tests existentes de presupuesto.
