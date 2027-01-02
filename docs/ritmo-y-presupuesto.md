# Ritmo, presupuesto y consumo

Con **Nitro** activo se ignoran los presupuestos de ritmo y ambos límites de `tope_diario` (total y por proyecto). Los tickets iniciados siguen contando al apagarlo. En `config/despachador.json`, `nitro_horas` admite horas positivas (también fracciones) desde la última modificación de la señal. Si falta, dura 2 h. El repositorio usa `null` y la Oficina muestra «sin caducidad». El botón de apagado borra `logs/nitro`. Se mantienen el tope por ticket, las pausas manual y por límite real de uso, las franjas, los bloqueos, la puerta de riesgo y el CI. Con opencode o Codex se mantiene además el corte por 3 fallos seguidos (ARQ-294).

### Ritmo y presupuesto (tallas)

Para no agotar la cuota semanal de Claude, el despachador solo coge tickets con **etiqueta de talla** y solo si su coste estimado cabe en el presupuesto:

| Etiqueta | Coste por defecto | Tope por ticket (`--max-budget-usd`) | Flujo del agente |
|---|---|---|---|
| `talla-xs` | 0,25 $eq | 1,00 | Solo, sin subagentes |
| `talla-s` | 0,55 $eq | 1,80 | Sin planificador, una revisión |
| `talla-m` | 0,90 $eq | 2,70 | Completo, una vuelta de cambios |
| `talla-l` | 1,60 $eq | 4,50 | Completo, máx. 2 vueltas |
| `talla-xl` | — | — | No se despacha: hay que partirlo |

- «$eq» es el `total_cost_usd` que devuelve `claude -p`: con suscripción no se paga, pero mide el consumo de cuota. Cada ejecución se anota en `logs/consumo.jsonl`.
- **Calibración:** la estimación de cada talla es la media móvil del coste real de sus últimos 10 tickets (la última ejecución de cada uno, sin las cortadas por límite), sin pasar del tope. Con menos de 3 se usa el valor de la tabla. Los topes no cambian.
- Cada registro guarda además `tope`, `tokens`, `rondas_revisor`, `resultado` (`ok`/`fallo`/`limite`) y `verde_primera`.
- `./scripts/despachador-control.sh consumo` muestra por talla muestras, media, desviación, estimación, tope y % del tope.
- Si 2 de las últimas 3 muestras de una talla llegan al tope, o un mismo ticket llega al tope 2 o más veces, el log avisa de «posible talla mal asignada».
- **Equivalencia $eq → % de cuota Pro: pendiente de medir.** Anota el % semanal de Ajustes > Uso al empezar y al acabar una semana, sin uso interactivo (o descontándolo), y divide la diferencia entre los $eq de `consumo.jsonl` en esas fechas.
- Los presupuestos, el reinicio semanal, el descanso entre tickets y el modelo salen de `config/despachador.json` (ver abajo). Si el primer ticket no cabe, prueba con uno más pequeño.
- El agente usa el modelo configurado (`sonnet` por defecto), recibe unas normas de consumo según la talla y no usa la CLI de `jira`: el despachador publica en el ticket su resumen, el veredicto y el coste.
- **Main en rojo (ARQ-167)**: antes de elegir, `siguiente_ticket` consulta con `gh run list --branch main --event push --limit 1` el último run de `publicar.yml` (o `ci.yml`) de cada proyecto. Si concluyó en `failure`, descarta sus candidatos salvo los que tengan la etiqueta `arregla-main` (ponla en el ticket que arregla main), escribe «BOLO en pausa: main en rojo (url)» y no bloquea ningún ticket. Si `gh` falla, no filtra y lo anota en el log.
- Si Claude responde `usage_limit_reached`, el ticket vuelve a «Tareas por hacer» sin `bloqueado` ni comentario y el despachador no lanza nada hasta la hora de reinicio (`logs/pausa-hasta`; para reanudar antes, pon ahí una fecha pasada).
- **Fallo del motor o del ticket (ARQ-227)**: un error del registro de ejecución (`traspasos.ErrorRegistro`) o cualquier fallo antes de lanzar al agente (preflight, worktree, guardarraíles) se anota en `consumo.jsonl` con `causa_fallo: motor`. El ticket vuelve a «Tareas por hacer» sin `bloqueado` y no gasta reintentos; si el motor falla 3 veces seguidas con el mismo ticket (con otros en verde entre medias) se bloquea. Con 2 fallos seguidos de causa `motor` (incluidos los «terminó con código» del agente, que siguen bloqueando su ticket) no se cogen más tickets: el log y `latido.json` (resultado `error`) dicen la causa. La parada es común a todos los motores (dos fallos de opencode o Codex paran también a Claude). No se levanta solo: arregla el motor y ejecuta `./scripts/despachador-control.sh reanudar` (apunta `logs/motor-rearme`). Los fallos de causa ticket mantienen el descanso tras fallo y el corte a los 3.
- En el despachador de la nube (Actions) `logs/` no persiste entre runs: el tope diario de tickets y las pausas basadas en historial no se comparten ni se acumulan entre runs. El tope por ticket sí se aplica en cada ejecución. launchd local conserva `logs/consumo.jsonl` y aplica los topes diarios entre pasadas.
- **Motor opencode (ARQ-181)**: presupuesto, cuota real y pausa por límite de uso son de Claude, así que no frenan a `DESPACHADOR_MOTOR=opencode` (coste 0). Ignora: presupuestos en $eq (día, 5 h, semana y reservas), cuota real, pausa por límite de uso de Claude, descanso normal entre tickets y `tope_diario` (el cupo de tickets al día es de Claude: ni frena a opencode ni lo gastan sus ejecuciones; vale también para la alternativa automática `motor-opencode`). Mantiene: descanso tras fallo y corte por fallos seguidos (3 fallos, 60 min), pausa manual, franjas, sesión interactiva, Ollama, tallas XS/S y dependencias. A diferencia del modo Nitro, un modelo local que falle en serie no vacía la cola. Sus ejecuciones se siguen anotando en `logs/consumo.jsonl` con `motor: opencode` y coste 0.

### Horarios y reserva de cuota

Todo en `config/despachador.json`. Solo impiden **arrancar**: un ticket ya en marcha termina.

- `franjas`: `permitidas` y `prohibidas`, en hora de `Europe/Madrid` (`{}` = sin restricción; las prohibidas mandan). Cada franja admite `dias` (`lun`...`dom`; sin él, todos), `desde` y `hasta` (`HH:MM`, `hasta` incluso `24:00`; sin ellas, el día entero). El intervalo es `[desde, hasta)` y, si cruza medianoche, `dias` es el día en que empieza.
  - Solo noches y fines de semana: `{"permitidas": [{"desde": "00:00", "hasta": "08:00"}, {"dias": ["sab", "dom"]}]}`
  - Fuera del horario laboral: `{"prohibidas": [{"dias": ["lun", "mar", "mie", "jue", "vie"], "desde": "09:00", "hasta": "18:00"}]}`
- `reserva_pct` (40): parte de la cuota del plan que queda para ti. El tope real de 5 h y de semana es `min(presupuesto, cuota × (1 − reserva_pct/100))`. Cuotas totales estimadas en $eq (5 h / semana): `pro` 8/110, `max5` 40/550, `max20` 160/2200 (extrapoladas); `api` no tiene reserva. Con los presupuestos por defecto y 40 % no recorta nada (`pro`: 4,8 y 66 frente a 4 y 35); actúa si subes los presupuestos o la reserva. Solo cuenta el gasto del despachador, no el tuyo en web o escritorio.
- **Cuota real de Codex (ARQ-304)**: con `DESPACHADOR_MOTOR=codex`, en cada pasada (y antes de encadenar otro ticket), y en cada selección de Codex en Auto se leen con `account/rateLimits/read` el % usado y el reinicio de la ventana de 5 h y de la semanal, sin iniciar ningún turno ni gastar cuota; es la misma lectura que usa `scripts/cuadre.py`. `reserva_codex_sesion_pct` (15) y `reserva_codex_semana_pct` (40) son la parte de cada ventana que queda para ti, independientes de las de Claude. Al llegar a la reserva no se reclama ningún ticket ni se marca `bloqueado`, y el latido dice qué ventana es y cuándo se reinicia. El modo Nitro ignora las reservas, pero tampoco reclama con una ventana al 100 %. Si un turno acaba en `usageLimitExceeded`, la pausa usa el reinicio de la API (el texto del error es el respaldo). Si la lectura falla o falta una ventana, se anota en el log. El modo explícito conserva el comportamiento anterior; Auto (ARQ-355) exige porcentajes válidos para ambas ventanas y prueba el siguiente motor si Codex no tiene cuota verificable. El dato no se escribe en `logs/cuota.json`. En modo Auto, la pausa por límite de Codex se guarda en `logs/pausa-hasta-codex` y no pausa Claude ni opencode; en modo explícito se conserva la pausa común `logs/pausa-hasta`. Los presupuestos en $eq, sus estimaciones de admisión, las alertas semanales y el cupo diario de Claude solo cuentan filas de Claude (incluidas las antiguas sin motor); los USD de Codex no consumen ese presupuesto ni ese cupo. El descanso y los frenos por fallos siguen siendo comunes.
- `pausa_sesion_interactiva` (`false`): no arranca si hay un `claude` abierto en una terminal (aunque esté inactivo).
- `enfoque` (`[]`): lista de etiquetas de Jira (p. ej. `["innovacion", "investigacion"]`). Si no está vacía, Claude solo coge tickets con alguna de ellas; los de prioridad Highest y los `arregla-main` pasan siempre, y opencode no se ve afectado. Sirve para dedicar el resto de la cuota semanal a un departamento; `[]` vuelve al reparto normal. Desde la oficina de agentes (sección «Salud del despachador») se elige con casillas y se guarda en `logs/enfoque` (pisa al fichero; «todos» lo anula). La variable `DESPACHADOR_ENFOQUE` (`innovacion,investigacion`, o vacía para quitarlo) pisa al fichero.
- `aceptar_talla_auto` (`true` en el repositorio, `false` si se omite). Antes de buscar trabajo, el despachador estima la talla de los tickets pendientes sin ninguna etiqueta `talla-*`. La heurística de `scripts/estimar_talla.py` usa longitud, puntos de lista, palabras clave, elementos repetidos con número explícito y recuento de escenarios del refinado. Con `true`, confirma XS y S tanto al estimar como al revisar propuestas pendientes, según las [condiciones del despachador](despachador.md#configuración-y-perfil-de-plan). Con `false`, solo pone `talla-propuesta-x` a los tickets sin talla y comenta el motivo. Para confirmar una propuesta a mano, cámbiala por `talla-x`. XL se propone con la recomendación de partirlo. `--estimar` ejecuta solo el paso de tallas. Antes de lanzar al agente, si la estimación supera la talla confirmada, el despachador comenta una vez cómo dividir el trabajo y conserva la talla (ARQ-187).
- Previsión al planificar (`scripts/estimar_coste.py`, ARQ-103): complementa a la heurística anterior. Al lanzar al agente, el despachador le pasa talla, coste (mediana) y rango observado en $eq de los tickets fusionados más parecidos, y la adjunta al comentario del plan. Comparables: palabras en común con el plan y resumen guardados; el coste suma todos los intentos y descarta tickets sin medición completa en $eq. Con menos de 2 comparables lo dice («sin evidencia suficiente»). No cambia etiquetas, topes ni presupuestos. A mano: `python3 scripts/estimar_coste.py CLAVE-N "resumen" "descripción" --logs <carpeta de logs>`.
- `./scripts/despachador-control.sh pausar 3` / `reanudar`: pausa manual (admite decimales); `reanudar` también levanta la parada por fallos del motor. `estado` muestra consumo, reserva, franja, pausas y sesión.

Los tickets con la etiqueta `manual` (trabajo de una persona) o `aplazado` (en pausa) no se despachan nunca, aunque tengan talla y estén en «Tareas por hacer».

La pausa manual y la detección de sesión son locales: el despachador en la nube solo aplica franjas y reserva.

### Coste por ticket (presupuesto y real)

El despachador rellena en cada ticket de `ARQ` y `BOLO` lo presupuestado y lo gastado. La lógica está en `scripts/costes.py`.

- **Al reclamar** el ticket fija el presupuesto según su talla: previsto = coste medio y tope = tope de la tabla anterior. Se fija una sola vez, con los factores de conversión de ese momento; cambiar después la talla o los factores no lo altera, y el coste real de ese ticket usa los mismos factores.
- **Al terminar cada ejecución** (bien, con error, publicación fallida, límite de uso o tiempo agotado) anota su coste y sus tokens (la suma de `modelUsage`). El real de un ticket suma todas sus ejecuciones, así que uno reintentado puede superar el tope, que es por ejecución.
- El detalle (presupuesto, tope y cada ejecución con los cuatro tipos de tokens) va en la propiedad de incidencia `consumo-agentes`. Un fallo al anotar costes solo se registra en el log: no cambia el resultado del ticket.

| Campo numérico en Jira | Contenido |
|---|---|
| `Presupuesto (EUR)` | Previsto de la talla (si ya tiene valor, no se toca) |
| `Coste real (EUR)` | Suma de las ejecuciones, en EUR imputados |
| `Cuota real (%)` | Lo mismo como % de la cuota semanal |
| `Tokens` | Entrada + salida + lectura y creación de caché (domina la lectura de caché) |

**Sumas por épica** (`costes.sumas_por_epica`): un ticket pertenece a la épica que sea su `parent` directo de tipo Epic; si no lo tiene (o su padre es de otro tipo), se agrupa como «sin épica». Cada ticket se convierte a EUR con sus factores congelados antes de sumar. No escribe nada en Jira ni se ejecuta en las pasadas del despachador; los cuadres se comprueban en `tests/test_consistencia_costes.py`.

Los campos se crean a mano (administrador de Jira) y se añaden a las pantallas de edición y vista de ambos proyectos; se localizan por nombre. En proyectos team-managed no hay pantallas: cada campo se añade a **cada tipo de ticket** (tarea, error, historia…). Si no existen, el dato queda igualmente en la propiedad.

Parámetros (variables de entorno; admiten coma decimal):

| Variable | Por defecto |
|---|---|
| `DESPACHADOR_PRO_EUR_MES` | 18 |
| `DESPACHADOR_IVA` | 21 |
| `DESPACHADOR_CAPACIDAD_SEMANAL` | 120 ($eq) |

El workflow de la nube (`despachador.yml`) no pasa estas tres variables, así que usa los valores por defecto; si se cambian en el Mac, hay que añadirlas también al workflow.

Fórmulas: EUR/semana = mes × (1 + IVA/100) / (365,25 / 84) = 5,009; EUR por $eq = EUR/semana / capacidad = 0,04174; % de cuota = $eq / capacidad × 100 (0,833 por $eq).

**Recuperar el histórico** desde los logs de ejecución (`CLAVE-N-FECHA-HORA.log`):

```bash
python3 scripts/recuperar_costes.py                              # simula: tabla por ticket, sin red
python3 scripts/recuperar_costes.py --aplicar --ticket ARQ-1    # probar antes con un ticket
python3 scripts/recuperar_costes.py --aplicar                    # escribe en Jira; se puede repetir sin duplicar
```

`--logs DIR` (repetible, incluye subcarpetas) añade, por ejemplo, artefactos de la nube descargados; si se usa, hay que indicar también la carpeta local. Los tickets antiguos quedan sin presupuesto.

Limitaciones: no cuentan la revisión de PRs en GitHub Actions ni las sesiones interactivas; las ejecuciones en la nube anteriores a este cambio solo se recuperan mientras exista el artefacto (7 días); con ejecuciones `sin-dato` (log sin resultado) el coste real es un mínimo; los EUR son imputados (reparto de la cuota fija), no un gasto adicional; y la capacidad de 120 $eq (rango 110-130) no está contrastada, así que EUR y % pueden desviarse en torno a un 10 %.

## Informe de consumo y alertas

`./scripts/resumen-semanal.sh` (wrapper de `scripts/informe_consumo.py`) lee los logs locales (`logs/`) y muestra el gasto de la semana de cuota en EUR y % de cuota, por proyecto, talla y ticket, con un aviso del gasto acumulado respecto a la cuota semanal (gastado, presupuesto semanal en $eq y porcentaje), topes superados y ejecuciones fallidas. Los tickets sin talla o sin coste salen aparte como «sin dato», nunca como 0.

- **Por épica** (ARQ-106): el script añade `--epicas`, que muestra por épica el previsto, el gastado y la desviación en EUR y %, en texto, JSON (`por_epica`) y HTML. Previsto: suma de «Presupuesto (EUR)» de los tickets con gasto en la semana (es el presupuesto del ticket entero, aunque su gasto se reparta en varias semanas). Gastado: gasto de esa semana según los logs. Desviación: gastado de los tickets con presupuesto menos previsto (positivo = por encima); con previsto 0 no hay %. Los tickets sin presupuesto salen aparte y los que no cuelgan de una épica van a «Sin épica». Solo lee Jira (token en `JIRA_API_TOKEN` o en el llavero); si falla, el informe sale igual con el desglose «no disponible» (`null` en JSON).
- `--json`, `--semana-pasada`, `--logs DIR`, `--html [RUTA]` (por defecto `logs/informe-semanal.html`: un solo fichero con CSS y SVG inline, sin JS ni URLs externas) y `--alertas`.
- El despachador avisa en su log al 80 % y 100 % del presupuesto semanal, una vez por semana (estado en `logs/alertas-semana.json`).
- `config/despachador.json`, claves opcionales: `notificar` (true: notificación de macOS al pausarse por límite de uso; por defecto false) y `ticket_tracker` (clave de ticket, p. ej. `ARQ-30`, donde comentar las alertas; sin ella solo log).
- Solo vale en local: la ejecución en Actions no conserva `logs/`.

El informe muestra también los intentos por ticket de la ventana (ARQ-259; en texto, HTML y `--json`, clave `intentos`), sin contar correcciones, refinado, validación ni retrospectiva.

**Revisión del tope de talla M (ARQ-259, datos locales a 24-12-2026)**: de 37 ejecuciones M con éxito, la mediana costó 1,06 $eq y la más cara 1,65 $eq; solo una fallida llegó al tope de 1,8 $eq. Ninguna de las 3 marcadas como límite de uso llegó a 1,8 $eq (máximo 0,94 $eq). No hay indicios de que el tope corte trabajo útil de forma habitual, así que no se cambia.

## Modelo, esfuerzo y contexto por talla (ARQ-27)

`config/despachador.json`, clave `tallas` (`xs`, `s`, `m`, `l`): `turnos`, `contexto` (`max_skills`, `max_tokens`) y `roles` (`principal`, `planificador`, `programador`, `revisor`) con `modelo` (sonnet o haiku, nunca Opus) y `esfuerzo`. `null` deja el comportamiento de siempre. No afecta a opencode.

**Skills por talla (ARQ-28)**: `skills` (siempre) y `skills_web` (solo si se tocan `web/` o `web-pyodide/`). El despachador las indica en el prompt y veta las demás con `--disallowedTools`. `[]` es «ninguna»; `null`, sin restricción.

| Talla | `skills` | `skills_web` |
|---|---|---|
| XS | ninguna | ninguna |
| S | `python-testing` | `modern-web-guidance`, `accessibility` |
| M y L | `python-testing`, `search-first`, `security-review` | `modern-web-guidance`, `accessibility` |

`verification-loop`, `tdd-workflow` y `code-reviewer` no están vendorizadas (ARQ-15): sus pautas ya van en los agentes. `python3 scripts/despachador.py --consumo` compara coste y rondas del revisor con y sin cada skill (las declaradas por el agente); con suficientes tickets, se quitan de la tabla las que no compensen. No es un experimento controlado: tickets distintos, tómese como indicio. Medición y límites de la CLI en `docs/innovacion/ARQ-27-medicion.md`.

## Modelo y esfuerzo por fase (ARQ-316)

`config/despachador.json`, clave `fases`: `modelo` y `esfuerzo` de Claude para `refinado`, `validacion`, `correccion` y `retrospectiva`. Admite lo mismo que las tallas (Sonnet o Haiku, nunca Opus; `low` a `max`). Todo `null` por defecto: los comandos no cambian.

```json
"fases": {"validacion": {"modelo": null, "esfuerzo": "low"}}
```

- **Corrección y refinado**: el valor de la fase pisa al de `tallas.<talla>.roles.principal`, clave a clave; lo que sea `null` sigue saliendo de la talla. Solo afecta al agente principal, no a los subagentes que tengan modelo propio.
- **Validación y retrospectiva**: sin valor usan `sonnet` y el esfuerzo por defecto de la CLI.
- **Libro de gasto**: cada llamada anota `modelo` y `esfuerzo` (vacío si no se envió `--effort`).
- **Codex y opencode** no usan esta sección.
- **Cómo medirlo**: cambiar una sola fase y lanzar `python3 scripts/evaluar_factoria.py --fase validacion` (con las opciones habituales). Los tickets dorados se ejecutan con el modelo y esfuerzo de esa fase, no con su prompt: comparan valores, no reproducen la fase. Lo que la fase deje en `null` cae en `sonnet` sin esfuerzo, no en el ajuste de la talla del dorado. `--fase` exige `--real`.

## Modelo y esfuerzo de Codex (ARQ-309)

La sección `codex` de `config/despachador.json` elige modelo y esfuerzo de Codex sin depender de tu configuración personal. Va vacía (`null`) y así Codex usa lo que tengas en tu sesión, como hasta ahora. No cambia nada de Claude.

```json
"codex": {
  "tallas": {"xs": {"modelo": "gpt-6-luna", "esfuerzo": "high"}},
  "fases": {"validacion": {"modelo": "gpt-6.2-sol", "esfuerzo": "medium"}}
}
```

- `tallas` (`xs`, `s`, `m`, `l`) se aplica a la ejecución del ticket. `refinado` y `validacion` van solo por `fases`. La corrección usa lo de la talla y `fases.correccion` pisa lo que defina.
- El valor configurado se envía por el protocolo (`thread/start` y `turn/start`) y gana al personal.
- Un modelo sin precio completo en `config/tarifas.json` es un error de configuración.
- El preflight pregunta a `model/list` (no inicia ningún turno) si el modelo existe y admite el esfuerzo. Si no, el ticket no se reclama y el mensaje dice qué opciones hay.
- El consumo y el libro de gasto guardan el modelo del hilo y el esfuerzo enviado (o el que informe Codex). La Oficina muestra el modelo del ticket en curso.

**Propuesta sin medir** (se confirma o cambia con el canario de Codex, ARQ-310):

| Trabajo | Modelo | Esfuerzo | Créditos por millón, entrada / salida |
|---|---|---|---|
| Refinado y XS | `gpt-6-luna` | `high` | 2,5 / 12,5 |
| S | `gpt-6.1-terra` | `medium` | 25 / 125 |
| M y validación | `gpt-6.2-sol` | `medium` | 50 / 250 |
| Corrección | el de la talla del ticket | el mismo | según modelo |

L queda sin propuesta. Fuera de ella: Astra 6.3 (200 / 1.000) y el modo rápido, por el gasto de cuota. Créditos según las páginas oficiales de [precios](https://learn.chatgpt.com/docs/pricing.md) (copia del 23/12/2026); usos según [modelos](https://learn.chatgpt.com/docs/models.md).

## Duración de la caché de prompts (ARQ-315)

`config/despachador.json` permite elegir cuánto dura la caché del agente principal de Claude: `null` (por defecto, no se toca nada), `"5m"` o `"1h"`. Cualquier otro valor se rechaza al cargar la configuración.

```json
"cache_ttl": null,
"cache_ttl_fases": {"validacion": null, "correccion": null, "retrospectiva": null},
"tallas": {"s": {"cache_ttl": "5m"}}
```

Manda la fase (`cache_ttl_fases`), luego la talla (`tallas.<talla>.cache_ttl`) y luego el global (`cache_ttl`). En una talla o fase, `null` significa «hereda». La construcción usa la talla o el global. Con valor, el subproceso `claude -p` recibe `CLAUDE_CODE_PROMPT_CACHE_TTL` (requiere Claude Code 2.1.242 o posterior; [documentación](https://code.claude.com/docs/en/prompt-caching)). Con `null`, el despachador no añade la variable (si ya está en su entorno, se hereda como antes). Codex y opencode no la reciben.

**Cómo activarlo**: poner `"5m"` en la clave global o en una talla, como cambio aparte.

**Cómo medirlo**: comparar el coste por ticket de la misma talla, antes y después, en 3-5 tickets. El libro de gasto guarda en `tokens` `cache_creacion_5m` y `cache_creacion_1h` cuando la CLI los informa (`usage.cache_creation`; puede no incluir a los subagentes, así que pueden no sumar `cache_creacion`). El ahorro puede desaparecer si hay pausas de más de 5 minutos dentro de una ejecución o si dos ejecuciones seguidas dejan de compartir caché.

## Libro de gasto por motor (ARQ-247, fase 1)

`scripts/gasto.py` mantiene un libro **solo de añadir** en `logs/gasto/AAAA-Wnn.jsonl` (semana de cuota: la que empieza en el último reinicio, viernes 16:00; la etiqueta es la semana ISO de ese inicio). Un evento por llamada a un motor, al terminar (ok, error, límite, tope o timeout). La única puerta es `gasto.apuntar(evento, raiz=...)`; la llaman `_ejecutar_motor`, `validar` y `retrospectiva_de_fallo` a través de `_apuntar_gasto` del despachador. `gasto.py` no importa el despachador y un fallo al apuntar solo va al log: nunca cambia el resultado del ticket.

- **Evento**: `id` (idempotente: reapuntar el mismo id no duplica), `origen` (ejecucion, validacion, retrospectiva, importado), `motor_pagador` y `motor_ticket` (pueden diferir: validar un ticket Codex con Claude), `modelo`, `proyecto`, `ticket`, `departamentos`, `talla`, `fase`, `vuelta`, `intento`, `tokens` (`entrada`, `salida`, `cache_lectura`, `cache_creacion`, `razonamiento`; en Claude, además `cache_creacion_5m` y `cache_creacion_1h` si la CLI los informa), `coste_nativo_micro` + `unidad` (`eq_usd` Claude, `usd` Codex) + `fuente` (`total_cost_usd`, `tokens_x_precio`, `tope_supuesto`), `eur_micro` + `version_tarifa`, `minutos`, `resultado`, `causa`.
- **Unidades**: importes en enteros de micro-unidades (1e-6); el céntimo solo al mostrar. Coste desconocido es `null`, nunca 0.
- **Correcciones**: el libro no se reescribe; una corrección es un evento nuevo con `corrige: <id>`. Al leer el libro (`gasto.leer_libro`: auditoría, cuadre, frenos y enrutado) el evento corregido deja de contar y manda el nuevo.
- **Anular un evento de prueba**: se añade un evento con `origen: anulacion` y `corrige: <id>`; no cuenta ni él ni el anulado, y ambos siguen en el fichero. Se busca el `id` en `logs/gasto/AAAA-Wnn.jsonl` y, desde la raíz del repo (una vez por evento):

  ```sh
  python3 -c 'import sys; sys.path.insert(0, "scripts"); import gasto; gasto.apuntar({"origen": "anulacion", "corrige": sys.argv[1]}, raiz="logs/gasto")' <id>
  ```

- **Tests aislados (ARQ-292)**: `tests/__init__.py` apunta `DESPACHADOR_LOGS` a una carpeta temporal y, además, un proceso de pruebas no puede escribir libro ni consumo fuera de la carpeta temporal del sistema.
- **Tarifas**: `config/tarifas.json` versionado (Claude Pro 18 EUR/mes + IVA 21 %, capacidad 120 $eq/semana; Codex Plus 23 EUR/mes, precios USD por millón de tokens y `usd_eur`; opencode con `eur_hora_maquina` 0, se apuntan minutos). Cada evento congela la versión que usó; al cambiar precios, súbase `version`.
- **Importación**: `python3 scripts/importar_consumo.py [consumo.jsonl] [logs/gasto]` crea un evento `importado` por línea (id derivado de clave+inicio+fase, reimportar no duplica). Imprime `suma_micro` de consumo.jsonl y la del libro, que coinciden al micro.
- **`logs/consumo.jsonl` no cambia**: se sigue escribiendo igual (calibración y frenos).

## Freno por gasto perdido y topes calibrados (ARQ-254)

En `config/despachador.json`:

```json
"freno_gasto_perdido": {"activo": false, "umbral_pct": 30, "min_tickets": 5, "dias": 7},
"topes_fases": {"validacion_max": 0.60, "retrospectiva_max": 0.45, "margen": 1.5, "correccion_min": 0.40}
```

**Freno** (apagado por defecto). Si un motor pierde más del `umbral_pct` de su gasto en los últimos `dias`, con `min_tickets` tickets cerrados y con coste conocido, baja su prioridad: cuando es el motor de la pasada (Claude o Codex), antes se intenta un ticket `motor-opencode`; si no hay ninguno, sigue el motor de siempre. No veta, y el desvío puede adelantar un ticket local a otros de más prioridad (salvo que opencode también esté frenado). Si el frenado es opencode, en las pasadas de Claude o Codex los tickets `motor-opencode` aptos van al final de la cola (salvo prioridad Highest). Cuando opencode es el motor de la pasada o la única alternativa (sin presupuesto o con límite de uso) no hay otro motor: solo se avisa y sigue trabajando.

**Guardarraíl.** Desde que el freno empieza a actuar, compara el éxito a la primera y la tasa de rollback (como máximo los últimos 7 días) con los 7 días anteriores; cada métrica necesita 5 tickets en ambas ventanas. La vigilancia (y el no repetir avisos) dura al menos 7 días aunque el porcentaje baje antes del umbral. Si empeora una, el freno se desactiva solo y queda anotado en `logs/freno-gasto.json`, el log y el ticket. Para rearmarlo: `activo: false` durante una pasada (o borra ese fichero). El rollback se anota en `logs/consumo.jsonl` desde esta versión, con el resultado de la prueba de humo, así que las primeras semanas puede faltar muestra.

**Topes.** La validación de aceptación y la retrospectiva de Claude usan la media de sus 10 últimos costes reales por `margen`, sin pasar del `*_max`. Con menos de 3 muestras valen 0,40 y 0,30 $eq. El margen evita que el tope se encoja al cortar ejecuciones. El validador de Codex conserva su tope.

**Mínimo de corrección (ARQ-314).** Una vuelta de corrección usa lo que queda del **tope de correcciones**, que es el de la talla siguiente (XS→S, S→M, M→L; L se queda igual; ARQ-353): la construcción sigue cortada por su talla y las validaciones no dejan el PR sin margen para arreglarse. Si queda menos de `correccion_min` (0,40 $eq por defecto), se le reserva ese mínimo, aunque el ticket pase algo de su tope (como mucho hay 2 vueltas), y queda anotado en el log. Con el tope agotado (0,05 $eq o menos) no se lanza y el ticket se bloquea con el motivo. Si la corrección termina con `error_max_budget_usd`, el comentario de Jira indica el gasto y el tope.

## Cuadre semanal contra la cuota real (ARQ-249, fase 3)

`python3 scripts/cuadre.py` (por defecto la semana de cuota anterior; `--actual` o `--semana AAAA-Wnn` para otra) compara el libro de gasto con la cuota real. `logs/cuota.json` solo guarda la última lectura, así que cada lectura semanal se añade también a `logs/gasto/cuota-lecturas.jsonl` (solo de añadir; la escribe `statusline-cuota.py` y el propio cuadre).

- **Claude**: suma del libro en $eq entre la primera y la última lectura de la semana frente a la variación del % semanal. Da la **capacidad observada** ($eq por 1 % y por semana) y el **residuo** (cuota consumida que el libro no explica) en $eq, EUR y %.
- **Alerta de cobertura**: si el residuo pasa del 10 %, sale en el log y, con `--ticket-tracker CLAVE`, como comentario en ese ticket.
- **Propuesta de tarifas**: si la capacidad observada se aleja más del 5 % de la vigente, se imprime una versión nueva de `config/tarifas.json` (`capacidad_eq_semana`); nunca se aplica sola.
- **Codex Plus**: el % de uso del plan entra en el mismo cuadre (USD y EUR del libro por 1 % de plan). Cada ejecución intenta leerlo sola del app-server de Codex (`codex app-server`, petición `account/rateLimits/read`, ventana semanal de 10080 min; si no hay `codex` o no lo expone, se omite sin error). A mano: `./scripts/despachador-control.sh codex-pct N` (o `cuadre.py --codex-pct N`); `./scripts/despachador-control.sh cuadre` lanza el cuadre.
- **Sin dato**: con menos de 2 lecturas en la semana (o si el % no avanza) el cuadre dice «sin dato», nunca 0.
- No está enlazado al despachador (riesgo alto): se lanza a mano o desde launchd tras el reinicio (vie 16:00). Tests: `python3 -m unittest tests.test_cuadre`.

### Coste por rol dentro de la ejecución (ARQ-252, fase 5a)

Comprobación en la CLI instalada (claude 2.1.353): `-p --output-format json` da `modelUsage` y `subagent_stats` (nº por tipo), **sin coste ni tokens por subagente**. Sí quedan tokens medidos por subagente en los transcripts `~/.claude/projects/<cwd codificado>/<sesión>/subagents/agent-*.jsonl` (con `agent-*.meta.json` y su `agentType`), pero ningún coste.

- Evento con `roles`: lista de `{rol, coste_nativo_micro, fuente, tokens}`. La suma de `coste_nativo_micro` por roles es **exactamente** el del evento (reparto por mayor resto; `apuntar` rechaza lo que no cuadre).
- **Claude**: el coste se reparte en proporción a los tokens de cada subagente (`gasto.uso_subagentes` + `gasto.desglose_claude`) y se marca `reparto_estimado`. Nunca `medido`. El orquestador solo aparece si se pasan los tokens totales.
- **Codex**: el rol sale de su turno (`gasto.desglose_codex`), sin estimar: fuente `medido` (el redondeo al micro se absorbe para que la suma cuadre). Requiere una lista de turnos con `rol` y `tokens` en el uso del motor; hoy Codex solo expone `num_turns` (un entero), así que mientras no haya esa fuente `roles` queda `null`.
- Sin transcripts o sin coste conocido, `roles` es `null`.

### Recogida diaria de Actions (ARQ-248)

Ejecuta `python3 scripts/recoger_gasto.py` a diario desde el repositorio con `gh` autenticado y acceso de lectura a Actions. Los artefactos `gasto-revision_pr-<run>-<intento>` y `gasto-nube-<run>-<intento>` caducan a los siete días. El script lee los ZIP en memoria y añade a `logs/gasto/` solo los identificadores nuevos. Se puede repetir tras un fallo.

La revisión toma la clave de la rama o del título. Si falta, usa `sin-ticket`. Para cada evento con ticket, Actions intenta guardar la propiedad Jira `gasto-<id>`. Los fallos de registro y descarga solo dejan avisos. Las evaluaciones reales conservan su informe y añaden un evento `evaluacion` por dorado con `sin-ticket`. Las simulaciones no consumen cuota y se excluyen.

### Auditoría semanal de gasto (ARQ-250)

Ejecuta `python3 scripts/informe_consumo.py --por motor`. También admite `fase`, `departamento` o `cubo` para elegir la primera tabla. Combina con `--semana-pasada`, `--html informe.html` o `--json`. La Oficina muestra el cruce de motor pagador y cubo en **/factoria**.

El despachador añade al libro una marca sin coste con origen y fase `cierre` por intento. La auditoría agrupa las llamadas anteriores del ticket hasta esa marca, incluso entre semanas, y atribuye el gasto a la semana de la llamada. Con resultado `fusionado`, la cadena útil es entregado y las correcciones, vueltas y validaciones son retrabajo. Los errores, topes, límites y cadenas descartadas son perdido con su causa. Una publicación fallida tras fusionar conserva la entrega. El histórico sin cierre y los PR pendientes de revisión humana quedan pendientes. El despachador guarda los PR enviados a revisión humana en logs/gasto/revision-*.json y consulta GitHub en las siguientes pasadas reales. Al confirmar la fusión o el cierre sin fusión, registra fusionado o abandonado con la fecha del intento. El error de estimación compara la previsión con el coste completo del PR, incluso si cruza el reinicio semanal.

- EUR y cuota por PR dividen el gasto completo de ese motor y talla para las PR fusionadas con actividad en la semana entre el número de esas PR. Claude usa capacidad configurada y Codex el USD por punto observado en el cuadre. El error porcentual compara el coste nativo de llamadas con fusión frente a la suma de las estimaciones del despachador por PR, en la escala de presupuesto de cada motor. Si una cadena cruza semanas, el cálculo por PR incluye la cadena completa.
- Perdido y retrabajo se expresan sobre EUR del motor. El Pareto acumula sobre todos los tickets o causas antes de cortar en 10 y 5. El gasto se reparte entre los departamentos distintos del catálogo de la Oficina, o se asigna a «sin departamento» si ninguno coincide, y los roles en proporción a su coste nativo.
- Caché mide lecturas sobre entrada registrada. Estimados cuenta eventos con tope supuesto. El residuo procede del cuadre de Claude. El guion indica dato ausente. Con menos de cinco tickets distintos por fila (cinco PR distintas en motor y talla) solo se muestran cifras descriptivas, sin conclusión.

## Tickets trabajados en sesión interactiva

`scripts/costes_sesion.py` rellena los mismos campos a partir de las transcripciones locales de Claude Code y del historial de estados de Jira, también en los proyectos añadidos desde la Oficina.

```bash
python3 scripts/costes_sesion.py --ticket ARQ-1             # escribe; se puede repetir sin duplicar
python3 scripts/costes_sesion.py --ticket ARQ-1 --simular   # lee Jira, no escribe
python3 scripts/costes_sesion.py --recuperar                # tickets cerrados con campos vacíos (simula; --aplicar escribe)
```

- Cada turno se asigna al ticket que estaba «En curso» o «En revisión»; si había varios, a partes iguales. Lo que no cae en ningún ticket queda sin asignar.
- El total de cada sesión cerrada es el que registra Claude Code; las sesiones sin cerrar se estiman con una tabla de precios. Todo se guarda con estado `estimado`.
- Se excluyen las sesiones `claude -p` y las ventanas de ejecución del despachador, que ya tienen su coste exacto.
- El presupuesto solo se fija si el ticket tiene etiqueta de talla.
- Solo se leen fechas, modelos y contadores, nunca el contenido de los mensajes.
### Enrutado por coste por PR (ARQ-253)

Apagado por defecto. Se activa en `config/despachador.json`:

```json
"enrutado_coste": {"activo": true, "min_muestras": 5}
```

Con él activo, antes del preflight el despachador compara, para la talla del ticket, los motores que permite la pasada (una pasada `claude` puede ir con `codex` u `opencode`; una `codex`, con `opencode`; una `opencode` no cambia):

- **EUR por PR fusionado**: todas las llamadas cerradas del [libro de gasto](#libro-de-gasto-por-motor-arq-247-fase-1) de ese motor y talla (incluido lo perdido), entre los PR fusionados. Todo el coste de un PR, incluida su revisión en CI, se carga al motor que lo entregó; una revisión sin entregador conocido no cuenta. Con algún importe desconocido o sin PR, no hay dato.
- **Éxito a la primera**: de `logs/consumo.jsonl`, por motor y talla.
- Un motor solo compite con al menos `min_muestras` PR fusionados y `min_muestras` tickets con éxito a la primera anotado. Gana el más barato cuyo éxito no esté más de 10 puntos por debajo del mejor. Si el motor actual no tiene muestras, no se cambia nada.
- Se respetan el contrato de cada motor (tallas y prioridades excluidas), las condiciones de `motor-opencode`, el preflight de presupuesto y un motor ya fijado en el ticket. Cada cambio queda en el log con sus cifras.

**Guardarraíl**: compara los últimos 7 días (desde la activación) con los 7 anteriores a ese corte (la primera semana, la semana anterior a la activación), con todos los motores juntos. Si baja el éxito a la primera o sube la tasa de rollback, con al menos `min_muestras` datos en cada ventana, el enrutado se desactiva, se anota en el log y se comenta en `ticket_tracker` (si el comentario falla, se reintenta). El estado está en `logs/enrutado_coste.json`; la configuración no se reescribe. Para reactivarlo, revisa la causa y borra ese fichero. Si está corrupto, no se enruta.

Limitaciones conocidas:

- Un límite de uso del motor desviado pausa la pasada igual que uno del motor original, y el aviso de `anotar_limite` no indica qué motor lo alcanzó; míralo en el log del cambio de motor.
- Apagar y volver a encender `activo` conserva la fecha `activado` anterior. Para empezar con una base nueva, borra `logs/enrutado_coste.json`.

El rollback se anota como `rollback` en `consumo.jsonl` tras la prueba de humo de producción (sin dato si es inconclusa o no la hay).
