# Despachador

## Desarrollo autónomo desde Jira

El despachador selecciona tickets elegibles de los proyectos atendidos según `config/proyecto.json`. Ordena por prioridad y aplica alternancia, filtros de cola, enfoque, spec, contrato de motor y frenos. Procesa un ticket cada vez y puede encadenar más en la misma pasada. El [runtime verificado](#runtime-del-despachador) aporta los prompts neutrales. Cada proyecto conserva sus reglas y el ticket se trabaja en su [worktree aislado](#worktrees-persistentes-arq-244).

El despachador verifica los tests, abre el PR y aplica las puertas de aceptación, riesgo y CI que correspondan. La [política de autonomía](../FACTORY_RULES.md#puerta-de-revisión-por-riesgo) decide quién fusiona. Con `publicar.yml`, la versión se asigna en su propio PR después del PR de código. Los otros caminos de [publicación](publicacion.md) pueden versionar en la rama del ticket. Si falla la publicación tras la fusión, el ticket queda «En curso» con `bloqueado` para resolver la publicación y el cierre. Para distinguir cola, motor, PR y frenos, consulta la [guía de diagnóstico](diagnostico-oficina.md).

```bash
./scripts/despachador-control.sh encender   # cada 10 min mientras el Mac esté encendido
./scripts/despachador-control.sh apagar
./scripts/despachador-control.sh log
python3 scripts/despachador.py --simular    # simula la selección, con diferencias respecto a una pasada real
python3 scripts/despachador.py --estado     # consumo de hoy, de las últimas 5 h y de la semana
```

El cuerpo del PR que abre el despachador incluye «Lo que pide el ticket»: un **extracto saneado** (unos 1500 caracteres, conservando el inicio) de la descripción de Jira, delimitado con `=====TICKET=====`, para que `revision-claude` (que no ve Jira) sepa el alcance. Como el repo es público, se sustituyen correos por `[correo]` y menciones Jira por `[mención]`, y se neutralizan las `@usuario` y `#N`.

Login de Jira: el despachador **no lleva el correo en el código** (el repo es público). Lo toma de la variable de entorno `JIRA_LOGIN` o, si no está, de la línea `login:` del config de jira-cli (`~/.config/.jira/.config.yml`, o `$JIRA_CONFIG_FILE`), así que en el Mac funciona sin tocar nada. El token sigue saliendo de `JIRA_API_TOKEN` o del llavero. Requiere `gh` >= 2.40 (`gh pr checks --json` con el campo `bucket`, y `gh run list --commit`).

### Panel «Control» (oficina)

En la portada solo quedan la acción principal (pausar o reanudar, según el estado) y «⚙ Control», un panel lateral con despertar, Nitro, horario, motor, proyectos, enfoque y reinicio; se cierra con Escape. Lo que se aparta del estado normal (pausa, Nitro con el tiempo restante, otro motor, proyectos o enfoque limitados, sin tope diario, horario) aparece como chip en la portada con la forma de quitarlo.

### Despertar ya (oficina)

El botón «⏰ Despertar ya» del panel «Control» lanza una pasada inmediata del despachador (`launchctl kickstart gui/<uid>/dev.agentes-lab.despachador`, sin `-k`). Si ya hay una pasada en curso (cerrojo `logs/despachador.lock` tomado) no hace nada; si el servicio está apagado avisa de cómo encenderlo (`./scripts/despachador-control.sh encender`); si hay pausa manual, por límite o fuera de franja, la pasada terminará sin coger ticket y lo dice.

## Ritmo desde la Oficina (ARQ-197)

El panel «Ritmo del despachador» permite elegir el intervalo de sondeo (5, 10, 15, 30 o 60 min), el descanso entre tickets (0, 15, 30, 60, 120 o 240 min) y hasta 20 franjas permitidas. No toca presupuestos. Hay que pedir la vista previa (`POST /ritmo/previa`, no escribe) antes de guardar (`POST /ritmo`).

- Descanso y franjas se guardan en `logs/ritmo.json`, con precedencia sobre `config/despachador.json` (las franjas prohibidas siguen saliendo de la configuración). Se aplican desde la siguiente pasada, siempre que la versión en ejecución (runtime) incluya este cambio. Un `ritmo.json` inválido es un error de configuración; para volver a la configuración versionada, bórralo.
- El intervalo se guarda en `logs/intervalo` y en el `StartInterval` del plist instalado. Si launchd está cargado, se recarga al momento; con una pasada en curso no se guarda nada (409). Si launchd rechaza el cambio, se restaura el plist anterior.

### Modo Nitro (oficina)

Interruptor para gastar a toda máquina cuando tú lo decides. Se activa con el botón «🚀 Nitro» del panel «Control» de la oficina (`python3 scripts/oficina.py`, pide confirmación) o a mano con `touch logs/nitro`; se desactiva con el mismo botón o `rm logs/nitro`. `python3 scripts/despachador.py --estado` indica si está activo. La confirmación de la oficina se genera desde la configuración (caducidad, límites ignorados y vigentes); si no se puede leer, el botón no activa Nitro y `POST /nitro` responde 409 (`touch` no pasa por esa comprobación).

- **Se ignora**: el presupuesto de ritmo (día, ventana de 5 h, semana), la reserva de cuota, el descanso entre tickets y el tope diario de tickets total y por proyecto.
- **Sigue vigente**: el tope por ticket (`--max-budget-usd`), la pausa por límite real de uso de Claude, la pausa manual, las franjas, la pausa por sesión interactiva, los bloqueos, las dependencias, la puerta de riesgo y el CI.
- **Duración**. En `config/despachador.json`, `nitro_horas` admite horas positivas (también fracciones) desde la última modificación de la señal. Si falta, dura 2 h. El repositorio usa `null` y la Oficina muestra «sin caducidad». El gasto puede dispararse. Desactívalo al terminar. El despachador y la oficina deben usar el mismo `logs/` (se lanzan desde el mismo clon; `DESPACHADOR_LOGS` solo lo cambia en el despachador).

### Motor: Claude, opencode o Codex (oficina, ARQ-182 y ARQ-218)

El selector «Motor» del panel «Control» de la oficina (se marca y se pulsa «Cambiar motor») elige entre Claude (por defecto), opencode con Ollama local (ver «Motor alternativo» más abajo) y Codex. También admite Auto (ver más abajo). Desde terminal: `./scripts/despachador-control.sh motor auto` (o `codex`, `opencode`, `claude`), que guarda la elección de forma atómica para la siguiente pasada sin interrumpir la actual; Claude borra el fichero, como antes.

- **Precedencia**: `DESPACHADOR_MOTOR` (si no está vacía) > `logs/motor` > `claude`. El despachador lo resuelve una vez al principio de cada pasada, así que el cambio vale desde la siguiente; `--estado` muestra el motor efectivo.
- **Valor no válido** en `logs/motor`: la pasada no arranca y queda «Motor no válido: …» en el log (y error en el latido). La oficina avisa; el botón vuelve a Claude.
- **Ollama**: si eliges opencode y Ollama no responde en `127.0.0.1:11434`, la oficina pide confirmación y muestra un aviso; el despachador no coge tickets hasta que responda.
- **Proyectos atendidos (ARQ-221)**: la oficina tiene casillas por proyecto (claves de `config/proyecto.json` y las [añadidas en esta máquina](oficina-mac.md#añadir-un-proyecto-arq-352)) y `POST /proyectos` con `{"proyectos": ["ARQ"]}` (solo desde esta máquina, igual que `/motor`) escribe `logs/proyectos`; lista vacía, `"todos"` o exactamente las claves de `config/proyecto.json` lo borran. Precedencia: `DESPACHADOR_PROYECTOS` > `logs/proyectos` > todos. «Todos» son siempre los de `config/proyecto.json`: un proyecto añadido en local solo se atiende si se nombra (ARQ-352). Sin nombrarlo, tampoco lo miran el vigía, las señales de producción ni las discrepancias de revisión. Se lee al principio de cada pasada, así que el cambio vale desde el siguiente ciclo; el log dice la selección y su origen. Un fichero inválido (clave desconocida o ilegible) no detiene al despachador: avisa y atiende todos. Si `logs/proyectos-locales.json` está roto, avisa y sigue sin esos proyectos; si además `logs/proyectos` nombraba alguno, esa selección deja de ser válida y se atienden **todos** los de `config/proyecto.json`, también los desmarcados, hasta arreglar el fichero o guardar otra selección. La alternancia y `solo_opencode` usan la selección.
- **Solo local**: `POST /motor` acepta únicamente `{"motor": "claude"|"opencode"|"codex"|"auto"}` desde esta máquina (como `/nitro`).
- **Runtime**: launchd ejecuta el runtime publicado (`~/agentes-lab-runtime`); la señal solo surte efecto cuando el runtime se actualiza a una versión que la incluya. Igual que Nitro, la oficina y el despachador deben compartir `logs/`: una oficina lanzada desde otra copia (worktree) escribe en otro `logs/` y la señal no llega.
- **Contrato común (ARQ-215)**: `scripts/motores.py` define contratos, roles, tallas y políticas de coste. El despachador y la Oficina permiten Claude, OpenCode y Codex (ARQ-218). El preflight comprueba el motor antes de reclamar un ticket. El coste no medible queda desconocido y el registro cuenta el tope completo de esa ejecución.
- **Roles, prompts y checkpoints (ARQ-212)**: los roles canónicos están en el contrato de la factoría; los prompts y definiciones de agentes se leen desde el runtime de la factoría, no desde el checkout de producto. Los checkpoints viven en `logs/ejecuciones/` y conservan ticket, rama, fase, plan, hallazgos, revisión Git, archivos cambiados, estado de pruebas y pendientes. La evidencia admite solo nombres/estados breves, no salidas ni credenciales; si falta, el estado indica `not_run` y pendientes explícitos, y marca cualquier fallo al leer Git.
- **RRSS opcional (ARQ-213)**: el módulo aislado `scripts/rrss.py` solo se invoca desde una integración explícita; el ciclo normal del despachador no lo importa. Genera borradores locales, exige aprobación y presupuesto antes de llamar a un adaptador de publicación. Contrato y migración compatible en [docs/rrss.md](rrss.md).
- **Adaptador Codex (ARQ-216/219)**: está registrado para uso explícito con `DESPACHADOR_MOTOR=codex` y es el primer candidato de Auto (ARQ-355). La Oficina lo ofrece con su diagnóstico (ARQ-218). El preflight confirma CLI/app-server antes de reclamar. Cada turno limita escritura al worktree, desactiva red y omite tokens de Jira/GitHub/Cloudflare/AWS del entorno del hijo; la salida JSON y checkpoints se normalizan en el despachador. `APROBADO` exige al menos un test declarado como `passed` y cruza cada comando declarado como pasado con un `item/completed` de tipo `commandExecution` del mismo turno: comando compatible, estado `completed`, salida que confirme ejecución y código de salida 0. Para comparar, se desenvuelven solo wrappers exactos `/bin/zsh -lc <comando>` y `/bin/bash -lc <comando>`; se admiten comandos simples de pytest, unittest, npm test o node --test, sin operadores ni opciones de consulta. Para Node se admite el patrón descrito en la sección [Intérprete de las pruebas locales](#intérprete-de-las-pruebas-locales). Pytest debe informar al menos un `passed`; unittest, `Ran N tests` con N positivo y `OK`; Node/npm, `tests >= 1`, `pass >= 1` y `fail = 0`. El prompt de Codex pide el reporter Node predeterminado para conservar esos contadores. El canario de `codex-cli 0.179.0` confirmó contadores e interrupción a `$0.00206330` API-eq. Falta completar el ticket sintético hasta PR/checks con coste observado bajo `0.30 $eq`. Desde ARQ-288, Codex no hace commit ni ejecuta la suite completa (su sandbox no escribe en Git ni abre sockets): el despachador confirma los cambios, ejecuta la suite fuera y le devuelve los fallos. La ventana es de 128.000 tokens, los temporales van en `.tmp-codex/` dentro del worktree y se arranca sin conectores ni plugins y con un `CODEX_HOME` temporal que solo contiene la sesión iniciada (y hereda modelo y esfuerzo): las reglas `allow` y los servidores MCP personales correrían fuera del sandbox. Si el repo trae una carpeta `.codex/`, no se lanza. Desde ARQ-308 arranca además sin subagentes, objetivos automáticos ni búsqueda web ([perfil mínimo](seguridad.md#perfil-mínimo-de-codex-arq-308)). Si se rechaza su respuesta, queda en el log del agente. [Protocolo app-server](https://learn.chatgpt.com/docs/app-server).
- **Continuación de un ticket a medias (ARQ-295)**. Si la ejecución completa de Codex responde `bloqueado`, ha dejado cambios sin commit en el worktree y quedan al menos `0,20 $` del tope de la talla, el despachador lanza otro turno sobre los mismos cambios con el motivo y el plan, hasta 2 continuaciones. El tope suma todos los turnos; en el consumo cada continuación figura como `correccion` con origen `continuacion`. Sin cambios o sin presupuesto, el ticket se bloquea. No afecta a Claude, a opencode ni a las vueltas de corrección.
- **Correcciones de Codex cortadas antes del commit (ARQ-408)**. Antes de cada corrección, el despachador anota en `logs/turnos-codex/CLAVE.json` la rama, el worktree, el commit de partida y el puntero `.git`. Al acabar el turno anota cómo terminó y el árbol Git exacto que dejó. Si el turno se cortó por límite de uso o por red, o acabó en `ok` y el despachador cayó antes del commit, el intento siguiente confirma esos cambios sin volver a lanzar el modelo y los pasa por los tests, la validación y el resto de puertas. Exige que todo coincida con lo anotado, que no haya repositorios anidados y que ningún fichero parezca contener secretos. El PR cuenta como no visto por el revisor interno.
  - No se confirma lo que Codex dio por `bloqueado` (diga lo que diga el motivo), un fallo de contrato o de tope, una corrección pedida por la revisión del PR, ni cambios sin registro o posteriores al turno. Antes de abrir el PR, esos casos bloquean el ticket sin gastar modelo, con una copia en la rama local `rescate/<rama>-wip-<árbol>` y el worktree intacto. Si se reintenta sin tocar nada, el aviso no repite la explicación. Siguen valiendo los límites de intentos.
  - Con el PR ya abierto y un reintento de validación pendiente, la corrección cortada se recupera igual si el PR no ha avanzado; si no, se copia en `rescate/` y se repite. Si el turno cortado atendía checks en rojo o la revisión de un PR, se copia en `rescate/` antes de retirar su worktree y la pasada siguiente vuelve a corregir. Un conflicto con main a medio resolver se descarta, como antes, y se resuelve de nuevo desde el PR.
  - Para desbloquearlo: revisa el worktree, haz commit de lo que valga o descártalo, y quita `bloqueado`.
  - Solo afecta a Codex. Claude y opencode hacen su propio commit y siguen igual.
- **Reconexión de Codex y reclamos de Jira (ARQ-299)**. El adaptador espera los avisos reintentables del turno activo dentro del mismo plazo y presupuesto. Los fallos finales de transporte siguen la política de reintentos de la cola. Si Jira corta la conexión durante el reclamo, el despachador compara el estado, el responsable y el último cambio de titularidad antes de repetir la transición. Usa el identificador de reclamo del historial de Jira para confirmar una transición ya aplicada y para recuperar reclamos huérfanos.

### Configuración y perfil de plan

`config/despachador.json` se lee en cada arranque. El repo es público: no pongas datos personales. Si está mal (JSON roto, clave desconocida, número negativo, reinicio mal escrito), el despachador no arranca y dice qué corregir. Puedes comprobarlo con `python3 scripts/despachador.py --estado`, que lee la configuración sin adquirir el cerrojo de la pasada y funciona también durante una pausa activa.

| Clave | Qué es | Por defecto |
|---|---|---|
| `plan` | `pro`, `max5`, `max20` o `api` | `pro` |
| `presupuestos` | `dia`, `5h` y `semana` en $eq; solo lo que quieras cambiar del perfil | `{}` |
| `reinicio` | Día y hora en punto del reinicio semanal, p. ej. `vie 16` | el del perfil |
| `descanso_minutos` | Entre el inicio de dos tickets (ARQ-165: sin descanso fijo) | 0 |
| `descanso_tras_fallo_minutos` | Espera tras un ticket fallido | 15 |
| `reserva_sesion_pct` | % de la sesión de 5 h que se deja libre según la cuota real | 15 |
| `reserva_codex_sesion_pct` / `reserva_codex_semana_pct` | % de las ventanas de 5 h y semanal de Codex que se deja libre (solo motor Codex; ver `ritmo-y-presupuesto.md`) | 15 / 40 |
| `aprovechar_cuota_horas` | Plazo final de la semana en que se gasta primero la cuota que caduca (0 a 168; 0 lo desactiva). En el repositorio, 36 | 0 |
| `modelo` | `sonnet`, `haiku` o `claude-sonnet-*`/`claude-haiku-*` (nunca Opus) | `sonnet` |
| `aceptar_talla_auto` | Confirma estimaciones y propuestas pendientes XS/S en «Por hacer» cuando hay descripción. Está en `true` en el repositorio. | `false` si se omite |
| `tareas` | Otras tareas: `{"nombre": {"horario": "08:30", "tope": 0.5}}`. De momento solo se valida; ninguna tarea lo usa aún | `{}` |

Con `aceptar_talla_auto` activo, el despachador cambia la propuesta XS o S por `talla-xs` o `talla-s` y comenta el motivo una vez. Conserva las tallas ya confirmadas. M, L, XL y los tickets sin descripción requieren confirmación humana, igual que los marcados con `manual`, `aplazado` o `bloqueado`. Los criterios, la política de `spec-ok`, las dependencias y la revisión del PR siguen aplicándose. Con `false`, el despachador solo propone tallas para tickets que aún no tienen etiqueta de talla.

**Frenos del ritmo (ARQ-165)**, en el orden en que se aplican (`--estado` muestra «Freno actual» con el que manda):

| Freno | Cuándo frena | Por defecto |
|---|---|---|
| Cuota real | `logs/cuota.json` (origen `claude-code`, de menos de 20 min): sesión >= 100 - `reserva_sesion_pct` o semana >= 100 - `reserva_pct` (que baja al acercarse el reinicio, [ARQ-421](#gastar-primero-la-cuota-que-caduca-arq-421)). Con el dato fresco **sustituye** a los topes en $eq (sesión → día y 5 h; semana → semana; si falta uno de los dos %, su tope en $eq sigue vigente). Con el dato viejo o ausente mandan los topes en $eq. Tras reiniciarse la sesión sin dato vigente, la ventana de 5 h solo cuenta el gasto posterior a ese último reinicio (hasta 5 h después; `cuota.json` lo conserva en `ultimo_reinicio_sesion_ts`); sin reinicio conocido, ventana móvil de 5 h | 15 % y 40 % |
| Cuota real de Codex | Con motor Codex, lectura en vivo (`account/rateLimits/read`): ventana >= 100 - su reserva; con Nitro, solo al 100 %. Se suma a los demás frenos |
| Descanso | Entre tickets; tras un fallo, `descanso_tras_fallo_minutos` | 0 y 15 min |
| Fallos seguidos | 3 fallos seguidos: pausa con la línea «corte por fallos»; con opencode o Codex, también con Nitro. Se mide desde el último fallo contado, sin desplazarlo por tickets aplazados ni validaciones posteriores | 60 min |
| Día | Tope diario dinámico = (semana - gastado en la semana) / días hasta el reinicio (mínimo 1). Con `presupuestos.dia` explícito se respeta ese valor | dinámico |
| 5 h y semana | Presupuestos en $eq (y su reserva); solo frenan si no hay cuota real fresca que los sustituya | ver perfil |

**Tope diario de tickets (ARQ-241)**: además de los frenos de ritmo, `tope_diario` limita cuántos tickets distintos se empiezan cada día, en total y por proyecto. Cuenta claves distintas con un registro de hoy de Claude o sin motor anotado (como las retrospectivas), **también las propuestas de spec (refinados)**, que gastan un cupo igual que un ticket implementado; Codex y opencode no gastan ese cupo y reintentar una clave de hoy no gasta otro. Con un tope agotado, «Freno actual» (`--estado` y la Oficina) dice cuál es, cuántos tickets van y que se libera a las 00:00 (un tope a 0 no se libera solo); el de un proyecto solo frena a ese proyecto. Con Nitro u opencode no se aplica: si se agotó, `--estado` y la Oficina lo muestran como informativo e indican que ese motor no queda frenado. En modo `auto` solo limita a Claude. La cola de la Oficina tampoco anuncia como siguiente un ticket frenado por un tope.

**Encadenado.** Tras HECHO o BLOQUEADO, la misma pasada puede buscar otro ticket. Los ejecuta en serie, hasta los [límites de encadenado](generado/inventario.md#límites-de-encadenado). El límite de tiempo se comprueba antes de iniciar el siguiente ticket. Un fallo al reclamar corta la pasada. Un límite de uso la corta en modo fijo. En Auto (ARQ-423), si el error corresponde al motor seleccionado, la pausa está registrada (o el veto de Claude sigue vigente), el ticket se devolvió a Jira o era un refinado sin reclamar, y no comenzó una publicación, se excluye ese ticket de la pasada y se vuelve a seleccionar otro con los frenos y límites habituales. El trabajo empezado conserva la afinidad; si no hay motor y ticket admisibles, la pasada termina. Si falla la devolución o hay incertidumbre sobre un PR, no se encadena.

Un ticket ya procesado queda excluido de la selección de esa pasada. Antes de reclamar, se comprueban su estado y sus etiquetas. Si tiene `bloqueado`, `manual` o `aplazado`, o ya no está en «Tareas por hacer», se prueba el siguiente (ARQ-294). Antes de encadenar se reevalúan el freno por fallos, la pausa manual, la franja, la sesión interactiva y el tope de PR abiertos. En Auto, la nueva selección comprueba pausa y margen de cuota o presupuesto por motor. En modo fijo se vuelve a comprobar la pausa por límite antes de seleccionar, salvo con `DESPACHADOR_MOTOR=opencode`, que prescinde del presupuesto, la cuota real y la pausa por límite de Claude (ARQ-181).

**Arreglos del motor (ARQ-246)**: un ticket con la etiqueta `arregla-motor` va antes que los demás de su misma prioridad de Jira. No adelanta a una prioridad superior ni salta dependencias, presupuesto, topes, enfoque ni pesos; entre varios `arregla-motor` sigue la alternancia entre proyectos. Con opencode frenado, los tickets aptos para él siguen yendo al final (ARQ-254). Pónsela a los tickets que arreglan el propio motor; los que crea el resolutor llevan además `manual` y no se despachan hasta quitarla.

**Apartar lo que no es del motor (ARQ-312)**: el agente puede terminar con `resultado` `manual` (el ticket necesita una persona) o `aplazado` (faltan datos o evidencia), siempre con `motivo`. El despachador pone esa etiqueta (no `bloqueado`), devuelve el ticket a «Tareas por hacer» y comenta el motivo. No cuenta como fallo ni lanza retrospectiva. Sin `motivo`, o si Jira no acepta la etiqueta, se bloquea; los fallos del motor o transitorios siguen igual. Vale para Claude y Codex, también al refinar; opencode no lo declara.

**Tope de intentos por ticket (ARQ-259)**: con 2 fallos seguidos en el mismo ticket, el despachador le pone `bloqueado`, comenta un resumen (fecha, causa y coste de cada intento) y no lanza otro. Se cuenta desde `logs/consumo.jsonl`: un éxito reinicia la cuenta; los fallos de red (tienen su propio tope) y el límite de uso ni suman ni reinician, y las correcciones, el refinado, la validación y la retrospectiva no son intentos. Quitar la etiqueta es la intervención humana: la cuenta empieza de cero. Si Jira no acepta la etiqueta, tampoco se lanza. Vale para Claude y opencode. Los tickets que ya acumulaban 2 fallos antes de este cambio se bloquean una vez al volver a cogerlos. En el despachador de la nube, donde `logs/` no persiste, no actúa.

| Perfil | Día | 5 h | Semana | Reinicio |
|---|---|---|---|---|
| `pro` | 6 | 4 | 35 | viernes 9 |
| `max5` | 30 | 20 | 175 | viernes 9 |
| `max20` | 120 | 80 | 700 | viernes 9 |
| `api` | 5 | sin ventana | 25 | no hay cuota (la semana de gasto empieza el lunes) |

**El perfil `pro`** (el de por defecto) deja al despachador gastar como mucho 6 $eq al día, 4 $eq en cualquier ventana de 5 h (≈ la mitad de lo que da una ventana) y 35 $eq por semana (≈ 30 % de la cuota semanal); el resto queda para tu uso. Las cifras de `max5` y `max20` son las de `pro` multiplicadas por 5 y por 20: son orientativas, recalíbralas con tu consumo real. En `api` solo hay topes de gasto (día y semana) y no se admite `presupuestos.5h`.

**Hora de reinicio real**: con motor `auto` o `claude`, el despachador la lee de Claude en cada pasada, salvo con Claude vetado ([ARQ-421](#gastar-primero-la-cuota-que-caduca-arq-421)). `reinicio` solo se usa si esa lectura falla. Mírala en Claude, **Ajustes > Uso** (límite semanal), y anótala a mano en `reinicio` como día y hora local en punto (si cae a y pico, redondea hacia arriba). Revísala si cambias de plan.

Las variables `DESPACHADOR_PRESUPUESTO_DIA`, `DESPACHADOR_PRESUPUESTO_5H`, `DESPACHADOR_PRESUPUESTO_SEMANA` y `DESPACHADOR_REINICIO` mandan sobre el fichero (útil en Actions), también en `api`: si defines allí la de 5 h o la de reinicio, se aplican.

### Runtime del despachador

El despachador de launchd no corre desde esta copia de trabajo, sino desde un worktree propio, `~/agentes-lab-runtime`, detached en el último tag `vX.Y.Z` **verificado**, con Python >= 3.11 y los logs en `~/agentes-lab/logs`. Así, cambiar de rama o editar a mano aquí no afecta al despachador.

- `./scripts/despachador-control.sh encender` genera el plist desde la plantilla `scripts/despachador.plist` (sustituye `__HOME__` y `__PYTHON__`), crea el runtime y arranca. Exige Python >= 3.11 (`DESPACHADOR_PYTHON` o `python3.12`/`python3.11`/`python3`); `/usr/bin/python3` no vale. `estado` muestra la versión del runtime.
- Antes de cada pasada, el plist ejecuta el `scripts/actualizar-runtime.sh` del propio runtime (el del último tag verificado, no el de la rama del clon de trabajo), cargado en memoria para que moverlo de tag no altere la ejecución en curso. Ese script hace `git fetch --tags`, y si hay un tag más nuevo lo prueba en un worktree temporal (`pytest -q` y `despachador.py --simular`). Solo si pasa mueve el runtime a ese tag. Si falla, no toca el runtime, anota una línea en `logs/despachador.log`, guarda el tag en `logs/runtime-fallido` (no se reintenta) y deja la salida en `logs/runtime-verificacion.txt`.
- **Aviso de versión descartada** (ARQ-245): mientras el runtime siga por debajo de un tag de `logs/runtime-fallido`, `despachador.py --estado` y la Oficina muestran la versión descartada, la que está en uso (`VERSION` del runtime) y la ruta de la salida de los tests. La pasada lo anota en el log y lanza una sola notificación de macOS por versión (si `notificar` está activo); las ya avisadas quedan en `logs/runtime-avisado`. Al instalarse una versión posterior, el aviso desaparece.
- El plist instalado no se regenera solo: si cambia la plantilla, hay que volver a lanzar `encender` desde una copia que ya la tenga, p. ej. `DESPACHADOR_LOGS=~/agentes-lab/logs ~/agentes-lab-runtime/scripts/despachador-control.sh encender`.
- Si un `actualizar-runtime.sh` publicado estuviera roto y el runtime no avanzara, `./scripts/despachador-control.sh encender` desde una copia corregida lo actualiza con el script de esa copia.
- **El Python del runtime necesita `pytest`**: `$PY -m pip install pytest`. Sin él, la verificación falla y el runtime nunca se actualiza.
- Volver atrás: `git -C ~/agentes-lab-runtime checkout --detach vX.Y.Z` y borrar ese tag de `logs/runtime-fallido` si estaba.

### Guardián (ARQ-318)

`dev.agentes-lab.guardian` (`scripts/guardian.plist` y `scripts/guardian.py`) es un segundo servicio de launchd, sin modelos ni tokens, que cada 5 minutos comprueba si el despachador sigue vivo. `despachador-control.sh encender` y `apagar` gestionan los dos, `estado` muestra ambos y `scripts/doctor.py` avisa si el guardián no está cargado.

- **Cuándo actúa**: `logs/latido.json` lleva más de 2 intervalos de sondeo (`logs/intervalo`; 10 min por defecto) sin actualizarse. Lanza `launchctl kickstart` sin `-k`, que no mata una pasada en marcha.
- **Con el cerrojo tomado** observa la última fase de la pasada en `logs/<CLAVE>.estado.json`. Distingue espera, ejecución y host no observable a partir del plazo de fase y el último despertar. Un agente que excede su plazo en más de 5 minutos, con el host observable, genera un aviso por incidente, registrado en `logs/guardian-fase.json`. En OpenCode cada turno (planificador, programador, revisor) estrena plazo. El veto de Claude no lo silencia: puede estar trabajando otro motor. Límites: si el Mac durmió durante la fase, no avisa hasta el siguiente cambio de estado, una pasada de innovación no escribe estado, así que no se vigila, y un turno de Codex, que se corta solo a los 30 minutos, se mide contra el plazo general de 60. No tiene interruptor propio: se apaga con el guardián. El relanzamiento requiere que el cerrojo esté libre.
- **Suspensión** durante la pausa manual, la pausa por límite (excepto con `opencode`) o si el servicio del despachador está apagado.
- **Tope**: 3 relanzamientos por hora. Si el latido no vuelve, avisa una sola vez con una notificación de macOS (se rearma al recuperarse).
- **Registro**: `logs/guardian.jsonl`, una línea por actuación con `hora`, `minutos_parados`, `accion` (`kickstart`, `kickstart_fallido` o `aviso`), `reposo` y `despertado`. `reposo: true` indica que el Mac despertó después del último latido; `false`, que no; `null`, que no se sabe (no se pudo leer `sysctl kern.waketime` o no hay latido legible). El estado interno está en `logs/guardian.json`.
- **Instalación**: tras publicarse la versión hay que volver a lanzar `encender` en el Mac (ver «Runtime del despachador»); el actualizador de runtime trae el código, pero no carga el servicio.
- **Límite**: con el Mac en reposo tampoco corre el guardián; actúa al despertar.

### Despachador en la nube

`.github/workflows/despachador.yml` ejecuta el mismo `scripts/despachador.py` en GitHub Actions (cron cada 10 min, con los retrasos habituales de GitHub, y lanzamiento manual). Solo atiende `ARQ` (BOLO vive en el Mac). launchd sigue siendo una alternativa y su comportamiento no cambia: sin las variables de abajo, el script funciona como siempre.

Cómo funciona: el job `buscar` (solo Python) ejecuta `--simular` y publica `hay_ticket`; el job `despachar` solo se monta si hay ticket (instala `claude` y `jira-cli` con versión fijada; el sha256 de jira-cli se verifica), ejecuta el despachador y sube los logs como artefacto (7 días). Concurrencia 1. Git y `gh` usan un PAT propio (`DESPACHADOR_GH_TOKEN`), no `GITHUB_TOKEN`, porque con este último ni el PR ni la fusión dispararían los tests ni `publicar.yml`. El script quita los tokens de GitHub del entorno del agente `claude`, que lee texto de tickets y no debe poder hacer push.

**Motor alternativo (opencode + Ollama, ARQ-51)**: con `DESPACHADOR_MOTOR=opencode` (por defecto `claude`) el despachador lanza tres `opencode run` seguidos (planificador → programador → revisor, máx. 2 vueltas de corrección) con el modelo `ollama/nemotron-bolt-64k:latest`; el contexto se conserva por ejecución en `LOGS/ejecuciones/` y se pasa explícitamente a las fases. Solo coge tickets talla XS/S, exige que Ollama responda en `127.0.0.1:11434` (si no, no coge ni bloquea el ticket), registra `motor` en `logs/consumo.jsonl` con coste 0 y no entra en la calibración de costes. Con opencode (ARQ-181), al elegir y al encadenar, **se ignoran** presupuesto ($eq de día, 5 h y semana, y reservas), cuota real de Claude, pausa por límite de uso de Claude y el descanso normal entre tickets (queda en el log «Motor opencode: ignoro…»); **se mantienen** el descanso tras fallo y el corte por fallos seguidos (3 fallos, 60 min), pausa manual, franjas, sesión interactiva, Ollama, tallas XS/S, bloqueos y dependencias. No es el modo Nitro: el parámetro `sin_cuota_claude` de `cabe` no se salta los fallos. Estas reglas son del modo fijo. Auto puede elegir OpenCode para un ticket nuevo según su contrato y los frenos de Auto.

**Arranque sin modelo**. OpenCode sale a veces con `provider.no-route` («Model unavailable») porque empieza antes de cargar el proveedor de Ollama. Si aún no había hecho nada, el despachador repite el arranque hasta 2 veces (también en el validador). Cualquier otro fallo no se repite.

**Evidencia del revisor de opencode (ARQ-358)**. En cada llamada al revisor (también tras una corrección o al reanudar), el despachador obtiene `git diff origin/main...HEAD`, ejecuta los tests del proyecto y añade ambos al mensaje, recortados si son largos. Si el diff está vacío no llama al revisor y el ticket falla con «el programador no hizo cambios». Si todo lo que bloquea es que «falta» el diff o la salida de los tests, repite la revisión una vez; si insiste, es un fallo del motor (el ticket vuelve a la cola, ver ARQ-227). Un bloqueo con algún hallazgo sobre el código sigue bloqueando. La detección es por frases, así que una queja redactada de otra forma cuenta como hallazgo normal.

**Contrato de traspasos (ARQ-189)**. Claude y OpenCode entregan plan y hallazgos con las mismas reglas (`validar_traspaso` en `scripts/traspasos.py`): texto no vacío, de 200.000 caracteres como máximo y sin credenciales; la última línea de los hallazgos es el veredicto, con las reglas del párrafo siguiente. Si se incumple, se muestra el diagnóstico y la fase no se confirma; `completada` exige `APROBADO`. Los registros validados llevan `contrato: 1` y se vuelven a comprobar al reanudar; los anteriores se reanudan como antes. Codex queda fuera.

**Veredicto de OpenCode (ARQ-186)**. Cada rol se ejecuta en una sesión independiente. El despachador recoge el último mensaje completo del asistente en JSONL, descarta las salidas de herramientas y guarda el plan y los hallazgos de cada ejecución. El revisor trabaja en modo de lectura. La última línea debe indicar `APROBADO` (`OK`), `CAMBIOS NECESARIOS` (`CAMBIOS`) o `BLOQUEADO`. Se admite el prefijo `Veredicto:` y una línea `Skills usadas: …` después. Una respuesta incompleta, ausente o contradictoria impide publicar. Cada corrección se revisa de nuevo.

Desde opencode: `/dispatcher` (simula) y `/dispatcher ejecutar` (una pasada real, que puede encadenar varios tickets). Abre opencode en `~/agentes-lab` y con `main` limpio: así comparte cerrojo y `logs/despachador.log` con launchd y no ejecuta código sin revisar. Ambos comprueban antes que Ollama responda (`curl -s -m 3 http://127.0.0.1:11434/api/version`) y solo invocan `DESPACHADOR_MOTOR=opencode python3 scripts/despachador.py [--simular]`; nunca hacen a mano los pasos del ciclo (Jira, worktree, `VERSION`, PR, publicación). Con opencode no se aplica el presupuesto de Claude (ARQ-181): si la simulación dice «espero», es por fallos seguidos recientes, no por cuota; la skill `dispatcher-launch` lo explica al informar. La etiqueta `motor-opencode` (ARQ-35, abajo) solo hace falta para la alternativa automática con motor claude.

**OpenCode como alternativa de Claude en modo fijo (ARQ-35)**. Si el presupuesto o la pausa por límite de uso impiden lanzar Claude, el despachador puede intentar un solo ticket con OpenCode, sujeto a sus comprobaciones de disponibilidad y al tope de PR abiertos. El ticket debe llevar la etiqueta `motor-opencode` (la pone una persona), tener talla XS/S y una descripción con OBJETIVO, FICHEROS y HECHO CUANDO. En [modo Auto](#modo-auto-y-veto-a-claude-arq-291), la disponibilidad se evalúa por motor y la afinidad conserva el motor de los trabajos empezados según su contrato.

Si OpenCode toca ficheros fuera de FICHEROS (salvo `tests/` y `notas/`) o fallan los tests, se quita la etiqueta y el ticket vuelve a la cola normal de Claude sin `bloqueado`. Si sale bien, el despachador abre el PR con la [regla de versión del proyecto](publicacion.md), pasa el ticket a «In Review» y aplica las puertas de fusión de esta vía, incluidos `tests` y `revision-claude`. **Esta vía no aplica la validación de aceptación.** La puerta de riesgo solo la aplica en proyectos con `fusion_automatica`: ahí lo reservado y, al no haber validación, el riesgo medio y alto esperan a una persona. Un proyecto añadido desde la Oficina también pasa por ella y espera siempre a una persona (ARQ-352). En el resto no hay puerta: no pongas `motor-opencode` en tickets de riesgo alto.

Variables de entorno del script (todas opcionales): `DESPACHADOR_PROYECTOS` (p. ej. `ARQ`; sin ella, todos los de `config/proyecto.json`), `DESPACHADOR_LOGS`, `DESPACHADOR_WORKTREES` (carpeta dedicada con prefijo `.agentes-lab-worktrees` directamente en el directorio personal, o subruta de `RUNNER_TEMP` en Actions), `DESPACHADOR_PERMISOS` (por defecto `auto`; alternativa `bypassPermissions` si `auto` no funciona con el token OAuth en el runner), `JIRA_API_TOKEN` (sin ella, llavero de macOS; fuera de macOS es obligatoria).

## Candidatos con el PR ya fusionado (ARQ-357)

Antes de reclamar un candidato (y antes de refinarlo), `cerrar_si_ya_fusionado` mira los PR de su rama. Con alguno fusionado en `main` y ninguno abierto no se lanza ningún motor: se cierra como en ARQ-261 (PR de versión si falta, fixVersion, «Finalizada»), se anota en el log y se pasa al siguiente. Si el cierre falla, tampoco se lanza y se reintenta en otra pasada.

Es una reapertura, y se trabaja con normalidad, si el ticket salió de «Finalizada» después de la fusión. Una vuelta a «Tareas por hacer» desde «En curso» o «En revisión» (p. ej. por límite de uso) no cuenta: para pedir más trabajo en un ticket que no llegó a cerrarse, déjalo cerrar y reábrelo desde «Finalizada». Si GitHub no responde no se cierra nada y el ticket sigue su curso.

## Tickets «En revisión» fusionados a mano (ARQ-261)

En cada pasada (salvo `--simular`, pausa manual o fuera de franja; sí en pausa por límite de uso) `conciliar_revisiones` mira los tickets «En revisión» y sus PR (rama `CLAVE-N-…` contra `main`, sin forks; decide el de número mayor). Con un PR abierto, sin PR o con `spec-propuesta` sin `spec-ok` no toca nada. También mira los tickets `bloqueado` en «Por hacer»: solo los cierra si el PR se fusionó después de volver a la cola. Fusionado: release si procede ([publicación](publicacion.md)), fixVersion, «Finalizada» y comentario con el enlace. Cerrado sin fusionar: `bloqueado`, «Por hacer» y comentario. Los tickets «En curso» no se consultan. Un PR fusionado o cerrado antes de la última entrada del ticket en «En revisión» no cuenta (ticket reabierto). Al cerrar un ticket fusionado a mano en un repo con `publicar.yml` no se espera a ese workflow: comprueba su run. Si su merge no cambió `VERSION`, antes abre y fusiona el PR de versión (ARQ-322). Decisión: [ADR-261](adr/ADR-261-conciliar-revision-manual.md).

## Poner al día los PR abiertos (ARQ-336)

En cada pasada, justo después de la conciliación (también en pausa por límite de uso; no con `--simular`, pausa manual ni fuera de franja), `scripts/atender_pr.py` mira los PR abiertos que abrió el despachador (rama `CLAVE-N-…` contra `main`, sin forks y con su firma en el cuerpo), también los de `revision-humana`. Atiende **como mucho uno por proyecto y pasada**, primero el más cercano a fusionarse (sin cambios pedidos, menos checks sin pasar, aprobado, más antiguo).

| Situación | Qué hace |
|---|---|
| Verde o con checks en marcha y sin conflicto | No lo toca |
| Solo choca `VERSION` | Integra `main`, recalcula la versión y sube a la misma rama, sin modelo |
| Sin conflicto, con un check en rojo que en `main` está en verde | Integra `main` una sola vez por check, para que se repita |
| Check en rojo (`tests`, `a11y`, CodeQL, `validacion-aceptacion`…) que no falla también en `main` | Vuelve al programador en la misma rama con el extracto del log, como datos y sin secretos (ARQ-337) |
| Cambios pedidos por el revisor sobre el commit actual | Igual, con sus hallazgos |
| `revision-claude` en rojo sin veredicto | Se relanza una vez por commit; si no se puede o vuelve a fallar, `bloqueado`. No gasta intento |
| Lo mismo en un PR de versión | No bloquea ni cierra el PR: espera la cuota o reintenta hasta 3 veces ([publicación](publicacion.md#el-pr-de-versión-revisión-y-esperas-arq-347)) |
| Choca en otros ficheros | Vuelve al programador en la misma rama |

**Rojo también en `main`.** No lo arregla el diff: si sigue así 3 pasadas y no hay otra cosa que hacer, se bloquea el ticket con check, causa y enlace (hay que arreglar `main`).

**Intentos (ARQ-337).** 2 por PR, compartidos entre todas las causas (incluidos los reintentos de validación) y dentro del tope del ticket. Si tras un intento de estos la validación vuelve a fallar, el PR se sigue atendiendo aquí aunque quede un reintento de ARQ-311 pendiente (sin `bloqueado` no se liberaría). Agotados, devuelve el ticket a «Tareas por hacer» con `bloqueado` y comenta check, causa y enlace; no se reintenta hasta que actúe una persona. Si esa persona fusiona el PR después de la devolución, la [conciliación de fusiones manuales](#tickets-en-revisión-fusionados-a-mano-arq-261) cierra el ticket cuando se cumplen sus condiciones. Al quitar `bloqueado`, si el PR del despachador sigue abierto no se lanza `ErrorRamaPrevia`: los intentos agotados vuelven a cero, se arregla lo que falle y el ticket queda «En revisión» para fusionarlo a mano. Un check requerido en rojo durante la fusión deja PR y rama para reconciliar, con auto-merge desactivado. Si la fusión dependía del permiso ARQ-321 y falla una puerta, el PR queda para una persona. `continuar_pr_si_hay` exige un PR propio sobre la rama esperada y la aprobación del ticket que corresponda. Si solo existe la rama remota, el PR es ajeno o falla la verificación, se conserva `ErrorRamaPrevia`.

**La validación no se pierde (ARQ-348).** El commit status `validacion-aceptacion` pertenece a un SHA, así que un push sin validar lo dejaría atrás y el PR parecería en verde. Tras poner al día sin revalidar, y en cada pasada sobre los PR abiertos, se busca el último status en los commits de la rama: si es `failure`, `error` o `pending` («sin comprobar», ARQ-237) y no está en la cabeza, se republica en ella con la misma descripción, sin modelo. Un verde no se copia a un contenido sin validar (queda en el log). Si no se puede leer o publicar el status, se anota en el log y el PR no se considera listo para fusionar hasta conseguirlo.

Esta puesta al día no fusiona ni usa `--force`. Si el PR tenía auto-merge activo lo desactiva antes de subir (si no puede confirmarlo, no sube), así que ese PR queda para fusionarlo a mano. Los intentos se guardan en `logs/atender-pr.json`; un límite de uso no gasta intento. Un PR en el que falló la puesta al día pasa detrás de los demás hasta que se consiga. Con el motor `opencode`, el programador solo atiende tickets aptos para él. El programador solo se lanza si hay presupuesto y no hay pausa ni freno de motor; lo trivial se hace igualmente.

Si un conflicto requiere al programador, la reparación se aplaza mientras el motor no esté disponible. En Auto se comprueba el motor con el que empezó el ticket. Las operaciones que el reconciliador puede hacer sin llamar al modelo siguen su curso durante la pausa por cuota.

## Fusionar los PR listos y frenar la entrada (ARQ-323)

**Fusionar.** Antes de poner PR al día, cada pasada fusiona como mucho uno por proyecto que esté en verde, sin conflicto y sin cambios pedidos. Al pasar la puerta de riesgo se guarda en `logs/pr-registro.json`, por URL, el commit, la validación, el veredicto y la talla. Solo se fusiona si el commit del PR sigue siendo ese; la puerta se vuelve a evaluar y la fusión usa `--match-head-commit`, sin auto-merge: un fallo deja el PR abierto para una persona. Después publica, cierra el ticket y quita `bloqueado`.

En la fusión diferida, tras comprobar el registro local y los checks, se exige que el último commit status `validacion-aceptacion` del SHA de la cabeza sea `success` (ARQ-440). Un status ausente, ilegible, pendiente o en rojo detiene ese intento y el log registra la causa y el SHA. La comprobación no publica statuses ni consume un reintento de corrección. La comparación con la cabeza descargada y `--match-head-commit` mantienen la protección frente a un push concurrente.

El informe de PR abiertos que usa la Oficina consulta el mismo status cuando las comprobaciones técnicas dan el PR por listo o `gh pr checks` incluye la aceptación en rojo. En ambos casos, un bloqueo por aceptación muestra su causa y el SHA consultado. Si el registro local contiene un OK para ese SHA, el rojo de aceptación por sí solo tampoco inicia una corrección. Los PR que esperan a una persona o han agotado sus intentos siguen fuera del límite de entrada.

La pausa por cuota permite fusionar un PR listo si supera las puertas de fusión. Si hay que recalcular `VERSION`, se valida el SHA nuevo desde cero. En Auto, cuando hay criterios de aceptación, primero se comprueba que el motor del ticket esté disponible, aunque el proyecto no tenga preview.

No se fusiona (espera a una persona): PR sin registro (los anteriores a este cambio), con el commit cambiado (también al integrar `main`: la validación anterior no vale), con la etiqueta `revision-humana`, en borrador, que la puerta no permita o de un ticket `manual`/`aplazado`. Con auto-merge activo lo fusiona GitHub. La etiqueta `bloqueado` no lo impide (el despachador la pone también ante fallos de CI): para retener un PR, ponle `revision-humana` o déjalo en borrador.

**Límite.** `max_pr_abiertos` en `config/despachador.json` (3 por defecto; `null` = sin límite). Con **más** PR que el límite no se coge ningún ticket (tampoco al encadenar ni con opencode) y el latido dice cuáles son y por qué esperan. No cuentan los que solo esperan a una persona ni los que agotaron sus intentos. Tras un cambio en `main`, GitHub responde `mergeable: UNKNOWN` mientras recalcula los conflictos: antes de contar se vuelve a consultar (3 intentos, 3 s de espera cada uno) y, si sigue sin calcularse, un PR con los checks en verde y la etiqueta `revision-humana` tampoco cuenta (ARQ-379). Un PR en `UNKNOWN` nunca se da por listo ni se fusiona. El estado de cada PR (causa, antigüedad, intentos y de quién depende) queda en `logs/pr-abiertos.json`, para la Oficina.

### Incidente de aceptación ARQ-431

El 02/01/2027, el PR #462 tenía los checks técnicos en verde y el commit status `validacion-aceptacion=failure` sobre `b4368cb7ac065e79b1dfb95d542f7ec482c5de7a`. Fallaron dos escenarios, registrados en los comentarios Jira 13870 y 13871. El merge `32f610b6e5a457fd0c5dd2b8e6353ec0d890b802` a las 12:50:15 UTC quedó incluido en v1.233.1. El PR de versión #469 asignó después v1.234.0 a ese merge. El incidente sigue siendo de aceptación fallida. [ARQ-431](https://jaime-is-a-dev.atlassian.net/browse/ARQ-431) · [ARQ-440](https://jaime-is-a-dev.atlassian.net/browse/ARQ-440)

Para reproducir el diagnóstico con el histórico local del Mac, desde la raíz del checkout principal:

```sh
rg 'PR abierto ARQ-431|BLOQUEADO ARQ-431|ARQ-431: su PR ya está fusionado' logs/despachador.log
rg -A 2 '/pull/462"' logs/atender-pr.json
rg -n 'ARQ-431|b4368cb7' logs/acciones-humanas.jsonl
git show -s --format='%H %cI %s' 32f610b 58200ad 18c6cdc
git merge-base --is-ancestor 32f610b 58200ad
```

La traza del despachador muestra el bloqueo a las 12:50:33 local (11:50:33 UTC) y la detección del PR ya fusionado a las 14:53:47 local (13:53:47 UTC). El registro de acciones humanas consultado carece de entradas para ese ticket y SHA. La instantánea del reconciliador tiene `validacion_vista` para esa cabeza y la del registro de riesgo carece de una entrada para #462. Son instantáneas posteriores al incidente. La cuenta que devuelve la API de GitHub no distingue entre cliente manual, script externo y automatización. La vía histórica queda sin acreditar.

La [prueba de regresión](../tests/test_atender_pr.py) combina los [datos observados en #462](../tests/fixtures/arq440-pr462.json) con un permiso local simulado para ese SHA. Sin la puerta de aceptación, la comprobación de checks ya detenía la fusión si `gh pr checks` incluía el `StatusContext` rojo. Con solo los checks técnicos en la salida, el preflight anterior permitía intentar la fusión. Ahora ambas variantes se detienen y muestran la causa y el SHA en el log y en la Oficina. El comando reproducible es `python3 -m pytest -q tests/test_atender_pr.py`. Las pruebas usan Git local y GitHub simulado, con coste de modelos cero. La ejecución del incidente registró 2,0832 USD de Codex entre implementación, correcciones y validaciones. El coste del turno de ARQ-440 queda en la contabilidad de la factoría.

El seguimiento de protección para entradas ajenas a este preflight corresponde a [ARQ-270](https://jaime-is-a-dev.atlassian.net/browse/ARQ-270), aplazado. La ruleset 28566222 exigía `tests` y `revision-claude`, por lo que un cliente que dependa solo de esa ruleset podía superar la puerta con aceptación roja. Cualquier cambio de protecciones o permisos requiere revisión separada. La reparación del comportamiento entregado en #462 se recoge en el [seguimiento funcional de ARQ-431](#seguimiento-funcional-de-arq-431).

#### Seguimiento funcional de ARQ-431

Conservar los motivos explícitos de `BLOQUEADO` y `RECHAZADO` de OpenCode en el comentario de Jira, además del veredicto y la referencia al log. La validación del incidente encontró que el flujo fijo descartaba el motivo al construir el error. La prueba de reparación debe comprobar el motivo en Jira para ambos veredictos y preservar la precedencia de la decisión sobre el relevo. El seguimiento requiere un PR nuevo con su propia aceptación.

## Intérprete de las pruebas locales

Los comandos de `proyectos[].tests` que empiezan por `python` o `python3` usan `sys.executable`, el Python con el que arrancó el despachador (3.12 en el Mac cuando el runtime usa esa versión). Esto se aplica a ARQ, BOLO y cualquier otro proyecto con esos comandos. Si ese intérprete no puede importar `pytest`, el diagnóstico identifica la ruta y el módulo. Se tramita como fallo de entorno por la vía de fallos del motor (ARQ-227), sin pedir una corrección de código.

Un proyecto con un intérprete absoluto en su comando, como el de la `.venv` de THERMO, conserva esa ruta. `npm` y `node` se ejecutan según la configuración del proyecto. El programador, las correcciones y la verificación usan los mismos comandos efectivos. Al delegar en Claude se pasan con el encargo de implementación o corrección. OpenCode los incluye directamente en el mensaje del turno. Ambos roles conservan la ruta del intérprete al acotar las pruebas.

Codex coteja lo declarado con lo ejecutado y admite los intérpretes autorizados para el proyecto. Para `node --test` también admite un patrón de archivo `*.test.js` en una ruta relativa simple, como el de ARQ `examples/conversor-temperaturas/tests-js/*.test.js`. El log anota la ruta y la versión de Python una vez por ticket en cada ejecución del despachador, incluidas las comprobaciones para el revisor de OpenCode.

## E2E antes del PR (ARQ-243)

Tras los tests, `verificar` ejecuta los e2e si el diff toca la interfaz (por defecto `web/`, `web-pyodide/`, `worker/`, `tokens/`, `*.html` y `*.css`). Hay e2e si el proyecto declara `e2e` en `config/proyecto.json` o su `package.json` tiene `test:e2e`. Sin cambios de interfaz no se lanzan.

- **Cuáles**: todos, salvo que `cubren` explique cada fichero de interfaz cambiado; entonces solo esos specs y los specs modificados.
- **Fallan**: es una vuelta de corrección, como cualquier test (máximo 2).
- **No se pueden ejecutar** (sin navegador, puerto ocupado, el servidor no arranca, tiempo agotado): se sigue con el aviso de ARQ-125, un comentario en el ticket y resultado `aviso_e2e`. El CI del PR sigue siendo la puerta.
- **Tiempo**: `e2e.tiempo_max` (900 s); al agotarse se cierra el grupo de procesos. Se lanzan con `CI=1`, sin reutilizar un servidor ya levantado.

## Modo «auto» y veto a Claude (ARQ-291)

`auto` en `logs/motor`, en `DESPACHADOR_MOTOR` o con el radio «Auto» del panel «Control» de la Oficina hace que en cada ticket (también al encadenar) se use el primer motor disponible de `motores_auto` ([preferencia del repo](generado/inventario.md#preferencia-en-auto)). La configuración existente solo cambia la prioridad del modo auto, no las selecciones explícitas.

**opencode fuera de Auto (ARQ-429)**. Entre el 26-12-2026 y el 01-01-2027 opencode no entregó ninguno de los 8 tickets que intentó, y varios acabaron bloqueados por fallos del motor y no del ticket (ARQ-376, ARQ-377, BOLO-250), lo que vació la cola. Por eso `motores_auto` es `["codex", "claude"]`: sin cuota en ambos, la factoría espera al reinicio. opencode sigue instalado y se elige a mano (selector «Motor», `motor opencode`, `DESPACHADOR_MOTOR=opencode` o la alternativa `motor-opencode` del modo fijo). Para devolverlo a Auto, añade `"opencode"` al final de `motores_auto` en `config/despachador.json` y regenera la documentación con `python3 scripts/documentacion.py generar`.

- **Codex primero**: antes de consultar candidatos se realiza el preflight y se leen las ventanas reales de 5 h y semanal (`account/rateLimits/read`, sin turno de modelo). Solo se usa cuando ambas tienen porcentajes válidos y margen por encima de las reservas personales (15 % y 40 % por defecto). Con Nitro solo frenan las ventanas al 100 %; un dato desconocido sigue descartando Codex en Auto. Se vuelve a leer en la siguiente elección y recupera prioridad cuando se libera cuota.
- Implementado: Auto conserva las pausas por motor y la afinidad de trabajos empezados, con las excepciones de autenticación y reserva web descritas abajo. Pendiente: canario real de extremo a extremo (ARQ-310).

- Un veto, una pausa por límite de uso o un fallo de disponibilidad del motor hace que Auto pase al siguiente motor permitido. Si un ajuste de modelo, esfuerzo o tarifa es incompatible con la talla y fase del candidato, Auto sigue buscando con el mismo motor. Sigue aplicando el contrato de tallas y prioridades (sin exigir `motor-opencode`) y el presupuesto de Claude. El refinado comprueba su configuración XS. El preflight de selección se reutiliza por motor, talla, tope y fase durante la pasada. Si el preflight detecta un fallo que afecta a todo el motor, Auto lo salta también al encadenar selecciones en esa pasada. Justo antes de intentar reclamar se comprueba de nuevo el motor y se conserva la comprobación fresca del ticket.
- **Búsqueda paginada (ARQ-410)**. Se completa cada grupo de prioridad antes de elegir para aplicar pesos, alternancia y preferencia por `arregla-motor` entre páginas. Con OpenCode frenado puede hacer falta leer toda la cola porque el freno reordena también entre prioridades. Los motores de una elección Auto comparten las páginas ya leídas. La búsqueda de pendientes y la lectura del grafo usan la paginación del proveedor Jira con 20 páginas de hasta 100 tickets y un plazo de 15 segundos para la búsqueda. Si se agota el límite antes de obtener los datos necesarios, se repite el cursor o falla la consulta (por ejemplo, con HTTP 429 o si se corta la lectura del cuerpo), se informa «Búsqueda parcial» y se vuelve a intentar en otra pasada. La paginación también se aplica al modo explícito, que mantiene su preflight previo al claim. [PoC y rollback](innovacion/poc/ARQ-410-selector.md).
- **Revalidación en Auto (ARQ-410)**. Antes de reclamar o refinar se vuelve a comprobar la disponibilidad del motor, incluida su pausa y, para Codex, la cuota en vivo de sesión y semana con las reservas configuradas. Si el motor deja de ser admisible, la pasada termina en espera y el ticket queda pendiente.
- Tras el enrutado por coste, el log («Motor: X (auto)»), el campo `motor` de `logs/latido.json` y `logs/consumo.jsonl` registran el motor efectivo del ticket.
- **Ticket empezado**: su motor queda en `logs/motor-ticket/CLAVE` hasta que termina (y, sin ese fichero, se deduce de `logs/consumo.jsonl`, también tras un fallo). Si el ticket se suelta por límite, veto o red, conserva la afinidad mientras su motor siga en `motores_auto`. Si ese motor se retira de la lista, lo puede retomar otro motor de Auto (ARQ-429).
- **Pausas**: `logs/pausa-hasta` es la de Claude; un límite de otro motor en `auto` se anota en `logs/pausa-hasta-<motor>` y no pausa a Claude.
- **Cuota de Codex en la Oficina**. En Auto, la previsión muestra el agotamiento y el reinicio de una ventana conocida aunque falte la otra. Durante una pausa por límite de Codex, la portada distingue el reinicio que comunica la API del fin de la pausa de seguridad.
- **Veto**: el botón «Vetar Claude» del panel «Control» crea `logs/veto-claude`; solo una persona lo quita (con confirmación). Mientras exista, el despachador no lanza Claude para construir, validar, corregir ni en la retrospectiva (con motor `claude` solo avanza la alternativa `motor-opencode`). Un veto durante una corrección deja el PR abierto. El reconciliador respeta el veto y la cuota al evaluar si puede volver a llamar al motor. Un veto antes de validar contra la preview deja el PR para revisión humana. No cubre la revisión de PR en GitHub Actions (`revision-claude`) ni la evaluación manual (`scripts/evaluar_factoria.py`).
- **PR abiertos**. En Auto, las correcciones y validaciones que requieren un modelo usan el motor con el que se empezó el ticket (`logs/motor-ticket/` o `logs/consumo.jsonl`) y esperan si no está disponible. Si ese motor ya no está en `motores_auto` (ARQ-429), el PR lo releva el primer motor disponible de la lista. Un PR ya listo puede avanzar sin consultar la cuota del motor, siempre que pase las puertas de fusión. En esa ruta se comprueba la disponibilidad del motor si hay que recalcular `VERSION` y el nuevo SHA requiere repetir una validación con modelo (validación previa `ok`, criterios de aceptación y preview configurada).
- El enrutado por coste experimental (ARQ-253), apagado por defecto, solo elige entre motores disponibles de `motores_auto`; un motor frenado por gasto perdido (ARQ-254) se prueba el último.
- **Sesión de Claude Code (ARQ-409)**. En auto se consulta `claude auth status` antes de usar Claude. Si la sesión está caducada o cerrada, se prueba el siguiente motor de `motores_auto`. Se registra un aviso por incidencia y se usa el canal de notificación configurado. Para recuperar Claude, inicia sesión en el Mac con `claude auth login`. Una comprobación válida vuelve a habilitar el motor y permite avisar de una incidencia posterior.
- **Sesión de Codex (ARQ-420)**. El preflight consulta `codex login status` sin iniciar un turno. Si la CLI confirma que la sesión está cerrada, el motor queda fuera y se avisa una vez por incidencia por el mismo canal que Claude (log y notificación de macOS si `notificar` está activo). Inicia sesión con `codex login`. Una comprobación exitosa rearma el aviso. Si la consulta falla por otra causa, se conserva el diagnóstico del app-server.
- Si la autenticación falla durante el refinado, la implementación, la corrección, la validación o la retrospectiva, se registra como fallo del motor. El ticket queda disponible en la cola sin etiqueta `bloqueado` y sin gastar un intento. Si ya hay un PR que requiere validación, esta se reanuda sobre el commit vigente antes de poder proseguir con la fusión. Las salidas de autenticación se descartan y solo se conserva el diagnóstico fijo.
- Si la sesión de Claude se interrumpe con un checkpoint parcial, el despachador archiva el puntero dentro de esa ejecución. El checkpoint queda disponible para diagnóstico y el motor de la siguiente pasada inicia su propio registro.
- **Consulta web (ARQ-360)**. En auto, la etiqueta `web` reserva el ticket para Claude y el despachador registra el motivo al saltarlo con Codex u opencode. Si Claude no tiene cuota o está fuera de `motores_auto`, el ticket espera en Jira sin etiquetas nuevas y la selección sigue con otros tickets. Si un motor sin acceso en vivo devuelve `aplazado` o `bloqueado` con un motivo que expresa que necesita consultar la web, el despachador lo reserva una vez en `logs/reserva-web/CLAVE` y lo deja en «Tareas por hacer». La reserva tiene prioridad sobre el historial de motor y también se respeta en el enrutado por coste. La elección explícita de motor conserva su comportamiento y los permisos de red y sandbox se mantienen.
- El tope por ticket, la validación, la puerta de riesgo y el CI no cambian.

## Gastar primero la cuota que caduca (ARQ-421)

La cuota semanal que sobra al reiniciarse se pierde. Con `aprovechar_cuota_horas` mayor que 0, el despachador la gasta antes.

- **Saber cuánta queda**: al empezar la pasada y al encadenar, `scripts/cuota_claude.py` ejecuta `claude -p /usage`, que no usa el modelo ni gasta cuota, y guarda el resultado en `logs/cuota.json` si el dato tiene más de 5 minutos. Codex se lee con `account/rateLimits/read`. Si una lectura falla, no se inventa nada: ese motor conserva su puesto y su reserva. Con Claude vetado o con `--simular` no se llama a la CLI de Claude.
- **Elegir motor**: en `auto`, un motor con cuota semanal libre que se reinicia dentro del plazo se prueba antes que los demás. Si hay varios, primero el que se reinicia antes. Fuera del plazo manda `motores_auto`. Un motor frenado por gasto perdido sigue al final.
- **Reserva**: sin Nitro, la reserva semanal baja en proporción al tiempo que falta: `reserva × horas que quedan / aprovechar_cuota_horas`. Llega a 0 en el reinicio. La de la ventana de 5 h no cambia. Con Nitro ya no hay reserva.
- **Verlo**: el log de cada pasada en `auto` y `python3 scripts/despachador.py --estado` muestran la cuota que queda y el orden de motores. La Oficina prevé el siguiente ticket con ese mismo orden.

No cambian el veto a Claude, las pausas por límite, el motor de un ticket ya empezado, los topes por ticket, la puerta de riesgo ni el CI. Tampoco crea trabajo: si no hay tickets que ese motor pueda coger, la cuota se queda sin usar.

**Ejemplo real (jueves 31/12/2026, 11:40)**

| Motor | Ventana de 5 h | Semana | Reinicio semanal |
|---|---|---|---|
| Claude | queda 87 %, hasta las 15:30 | queda 15 % | viernes 1, 16:00 (28 h) |
| Codex | agotada hasta las 15:43 | queda 34 % | miércoles 6, 03:42 (136 h) |

- Antes: Codex iba siempre primero. A las 15:43 recuperaba su ventana y volvía a adelantar a Claude, aunque a Claude le quedara un día para perder su 15 %.
- Ahora: a Claude le quedan 28 h, menos de 36, así que va primero hasta agotarse o hasta el viernes a las 16:00. Después Codex recupera el primer puesto. El lunes 4 a las 15:42 Codex entra en su propio plazo.
- Sin Nitro, la reserva de Claude sería del 31,5 % a las 11:40, del 13,3 % el viernes a las 04:00 y del 2,2 % a las 14:00. Ese 15 % libre empezaría a gastarse sobre las 02:30 del viernes.

## Órdenes en los PR que esperan a una persona (ARQ-338)

En la misma pasada, antes de poner nada al día, `scripts/ordenes_pr.py` lee los comentarios de la conversación (no los de línea ni los de una review) de los PR propios con `revision-humana`. La orden va en la primera línea:

| Orden | Qué hace la factoría |
|---|---|
| `/cambios <texto>` | El programador corrige en la misma rama, sube sin `--force`, repite la validación y los checks y vuelve a avisar |
| `/rechazar <motivo>` | Cierra el PR, guarda los commits en `rescate/` y borra la rama remota. El ticket vuelve a «Tareas por hacer» con `bloqueado` en la conciliación siguiente; el motivo queda en Jira |

No hay orden para aprobar: aprobar es pulsar «Squash and merge».

- Solo valen las cuentas de `cuentas_revision` (`config/despachador.json`; vacía = no se obedece a nadie). El resto se ignora.
- Los comentarios del despachador llevan la marca oculta `<!-- despachador -->` y nunca son órdenes, aunque use la misma cuenta.
- Cada comentario se procesa una vez (`logs/atender-pr.json` y la marca `<!-- orden:ID -->` de la respuesta); editarlo no lo repite. La factoría contesta en el PR.
- Como mucho una orden por proyecto y pasada, en orden de escritura; un `/rechazar` pendiente gana y anula las demás.
- Sin hueco de modelo, `/cambios` queda pendiente (se avisa una vez). El límite de uso no la consume; el tope del ticket agotado sí. No gasta los 2 intentos de conflictos.
- Si falla la autenticación de Claude, `/cambios` queda pendiente. Si los cambios ya están en la rama remota, se retoma la validación sin volver a pedir la misma corrección.
- **Aviso**: solo cuando el PR es `MERGEABLE`, los checks requeridos están en verde, la validación no ha fallado ni está pendiente y el revisor no pide cambios; una vez por SHA, en el PR y en Jira, con las tres opciones.

## Integrar `main` antes del PR (ARQ-124)
**Antes de verificar (ARQ-238).** Al empezar la verificación (y en cada vuelta) el despachador fusiona `origin/main` en la rama. Si choca, deja el merge a medias y lo pasa al programador como vuelta de corrección, con el mismo máximo de vueltas y tope de gasto, y repite los tests; si sigue sin resolver, aborta el merge y bloquea con los commits rescatados. En el camino solo-opencode no hay vueltas de corrección: un conflicto bloquea.

**Antes del PR.** GitHub no lanza el CI en un PR con conflictos, así que una rama reanudada y desfasada acababa en «El CI no arrancó». Antes de abrir el PR, `integrar_main` fusiona `origin/main` en la rama. Si solo choca `VERSION`, usa la de `main` (justo después se calcula la siguiente). Con otro conflicto aborta y bloquea con los ficheros que chocan. Lo que `main` avance después de validar lo prueba el check `tests` del PR. Si aun así el check no aparece, cierra y reabre el PR una vez por cada espera (cada vuelta del revisor abre una nueva); nunca fusiona sin `tests`. Mientras espera la fusión, si el PR da conflicto (`mergeable=CONFLICTING` o `mergeStateStatus=DIRTY`) en dos sondeos seguidos, bloquea al momento con «PR en conflicto con main», sin esperar a los tiempos máximos (ARQ-145); la limpieza del PR y la rama es la de cualquier fallo de fusión.

## Checkpoints del agente Claude (ARQ-222)

- `claude -p` recibe `--add-dir` de `logs/ejecuciones/CLAVE/<id>` (plan, hallazgos, evidencia y `estado.json`), además de la carpeta del resultado, para poder confirmar los checkpoints.
- `prompt-agente.md` pide el checkpoint justo tras cada fase; sin checkpoints completos el resultado se rechaza (no se relaja).
- Los checkpoints son fases del trabajo, no delegaciones: en XS y S, donde la talla manda trabajar sin (todos los) subagentes, el agente hace la fase y la confirma él mismo (`NORMA_CHECKPOINTS`).
- Si el worktree de un registro incompleto ya no existe (por ejemplo, un worktree antiguo de /tmp), el puntero se archiva como `huerfana-*.json` y el ticket empieza de cero.
- Si ese worktree existe fuera de la raíz actual de worktrees (p. ej. tras cambiar de carpeta de trabajo), se guarda su trabajo, incluido el que está sin commit (no los archivos ignorados), en la rama local `rescate/<rama>-wip-<sha>` de su repositorio, se retira el worktree, se archiva el registro y el ticket empieza de cero. Si la copia o la retirada fallan, se bloquea y no se borra nada. Si está dentro de la raíz actual pero en otra ruta, se sigue bloqueando.
- Antes de borrar una rama local con commits sin fusionar, se guarda en `rescate/<rama>-<sha>`.
- El comentario de bloqueo en Jira nombra las ramas `rescate/...` creadas. Si no se puede crear, el error explica cómo guardar los commits a mano.
- Si el ticket no acaba bien y hay cambios de ficheros versionados sin commit, `limpiar()` conserva el worktree aunque el registro esté en «completada»; el siguiente intento los copia a `rescate/<rama>-wip-<sha>` antes de retirarlo.
- El checkpoint «completada» se rechaza si los hallazgos guardados dicen CAMBIOS NECESARIOS.
- Si el resultado es `ok` pero el registro no está en «completada», el bloqueo indica las fases que faltan y si la rama tiene commits (causa: checkpoints sin confirmar).
- Si el agente no delegó en `planificador` o `programador` (`subagent_stats.by_type`), se registra un aviso en el log y en el comentario de Jira.
- Prueba manual pendiente: un ticket XS con motor claude debe llegar a «completada» (caso de referencia: ARQ-221, PR #153).

**Relevo a Codex (ARQ-416).** Los registros nuevos guardan su motor de origen. Cuando Codex recibe un ticket con un checkpoint incompleto de OpenCode o Claude, guarda los commits, el índice y los cambios sin commit en una rama local `rescate/`. Mueve el worktree antiguo a un directorio hermano `.rescate-CLAVE-ID` para conservar también los archivos ignorados. El puntero `incompleta.json` queda archivado como `interrumpida-cambio-motor.json` en la carpeta de la ejecución, junto al estado y sus artefactos. Codex empieza una ejecución desde `origin/main`.

Si falla el rescate, el despachador bloquea el ticket con el motivo y conserva el registro y el trabajo. Para atribuir a OpenCode un checkpoint antiguo con su configuración de roles, se comprueba el primer cierre cercano del libro de gasto. Si falta el cierre, se consulta la traza más reciente del mismo ticket iniciada antes del checkpoint. Puede bastar un evento de inicio de fase de OpenCode dentro de los 61 minutos previos al checkpoint, aunque la ejecución completa haya durado más. El historial de `consumo.jsonl` también puede identificar el motor si la duración registrada abarca el checkpoint o el fallo del motor se anotó poco después, y los intentos compatibles coinciden en el motor. Los registros de origen indeterminado y los propios de Codex conservan el tratamiento anterior.

**Tiempo agotado en OpenCode (ARQ-415).** Si un turno del equipo OpenCode alcanza los 60 minutos y el despachador confirma que no hay rama remota ni PR, devuelve el ticket a «Tareas por hacer» sin `bloqueado`. Guarda y comenta «opencode agotó los 60 minutos», sin incluir el prompt. Conserva el trabajo local para el relevo. Claude y Codex pueden seleccionar el ticket según sus reglas habituales. OpenCode lo salta y lo registra en el log mientras se conserve el intento devuelto en el historial.

**OpenCode termina sin commit (ARQ-431).** Si el programador termina sin dejar un diff confirmado, el relevo exige comprobar que no quedan rama remota, PR abiertos ni PR fusionados para la rama del ticket. Se admite reintentar tras cerrar un PR sin fusionar y borrar su rama remota. Si hay cambios locales, incluidos archivos nuevos y cambios en el índice, el despachador verifica una copia en una rama local `rescate/…` antes de retirar el worktree. El comentario de Jira identifica a OpenCode y nombra la rama si se creó. Si falla el rescate, se conserva el worktree y se bloquea el ticket con el motivo. El relevo libera la afinidad y registra `devuelto_motor` con causa `sin_commit`. Esta devolución se realiza aunque se alcance el tope de fallos consecutivos del motor y conserva la racha de intentos fallidos del ticket. Un resultado explícito de bloqueo, rechazo o aplazamiento tiene prioridad. Si el siguiente motor permitido tampoco produce cambios, se aplica el bloqueo habitual.

El tiempo agotado se registra como `causa_fallo: tiempo` con `devuelto_motor: true`. Ambos casos cuentan para el tope de devoluciones del motor del mismo ticket. Si hay una rama remota o un PR, o no se puede comprobar su ausencia, el ticket se bloquea para proteger ese trabajo. Los tiempos agotados en Jira, Git, pruebas, validación auxiliar, Claude y Codex siguen su tratamiento habitual.

### Ramas discordantes (ARQ-422)

Antes de seleccionar el ticket o preparar su reanudación o relevo, el despachador compara la rama activa del worktree registrado con la rama del checkpoint. Exige coincidencia exacta. Si difieren, aparta el intento por identidad pendiente antes de tocar las refs, el índice o los archivos, y conserva `incompleta.json`. Esto se aplica con Claude, Codex y OpenCode, también en Auto y con Nitro.

El diagnóstico indica ambas ramas y la evidencia que requiere revisión. La última evidencia queda en `logs/ejecuciones/CLAVE/ID/identidad-pendiente.json` para evitar repetir el diagnóstico en otras pasadas o con otro motor. Un cambio en las ramas, la ruta, los directorios Git o el SHA observado o registrado provoca una nueva clasificación. Si el worktree deja de ser verificable tras detectar la discordancia, se mantiene el apartamiento. Cuando vuelve a verificarse la coincidencia exacta, el despachador retira la marca y vuelve a aplicar las comprobaciones normales.

La recuperación de una discordancia queda para una segunda fase. Antes de archivar el puntero habrá que acreditar la identidad del ticket, repositorio, worktree y SHA, verificar la ausencia de un PR ajeno y de un propietario humano, y conservar una copia verificable del trabajo y del índice. El relevo de ARQ-416 y la confirmación de cambios de ARQ-408 conservan sus comprobaciones. Cualquier relanzamiento de ARQ-376 requiere revisar primero la evidencia real.

## Worktrees persistentes (ARQ-244)

En local, la ruta `~/.agentes-lab-worktrees/<repo>-<huella>/local` se mantiene entre reinicios. La huella de 12 caracteres de SHA-256 sobre la ruta resuelta del checkout distingue repositorios con el mismo nombre. Las carpetas dedicadas pertenecen al usuario y tienen permisos `0700`. El despachador rechaza raíces con contenido ajeno sin marcador válido. En GitHub Actions se mantiene `RUNNER_TEMP`, efímero al job.

La limpieza al terminar sigue retirando el worktree. Al preparar la raíz local, el despachador también intenta retirar con Git los worktrees de tickets con al menos 30 días desde la última modificación de su directorio, sin registro incompleto y con un árbol limpio, incluidos archivos ignorados. La purga conserva las ramas y commits. Se ejecuta también `git worktree prune` para retirar referencias huérfanas. La primera actualización no traslada las ejecuciones antiguas de `/tmp`. Conviene terminarlas antes de actualizar y revisar cualquier ajuste local de `DESPACHADOR_WORKTREES`.

#### Puesta en marcha (manual, antes de activar el cron)

1. Fusionar el PR a `main` (el cron solo corre desde `main`).
2. Settings, Environments: crear `despachador` con «Deployment branches: main».
3. Crear un PAT fine-grained solo para este repo: Contents RW, Pull requests RW, Actions RW, Metadata R (más Workflows RW solo si la nube debe procesar tickets que editen `.github/workflows/`). Guardarlo como secreto del environment: `DESPACHADOR_GH_TOKEN`. No debe estar en la lista de bypass de la ruleset.
4. Otros secretos del environment: `JIRA_API_TOKEN`, `JIRA_LOGIN` (correo; secreto, no variable) y `CLAUDE_CODE_OAUTH_TOKEN` (copiarlo también aquí si ya existe como secreto de repo).
5. Comprobar la ruleset de `main` (check `tests`) y «Allow auto-merge» (ver [«Puesta en marcha de la puerta»](seguridad.md)).
6. Probar a mano: Actions, «Despachador», Run workflow con `simular=true`; después un ticket pequeño con `simular=false`. Comprobar que el PR del PAT dispara `Tests` y que la fusión dispara `Publicar`; si no, pasar a una GitHub App.
7. Decidir qué hace el Mac para no duplicar: `./scripts/despachador-control.sh apagar`, o dejarlo solo con BOLO añadiendo `DESPACHADOR_PROYECTOS=BOLO` en `EnvironmentVariables` de `scripts/despachador.plist` (el plist del repo no lo trae).
8. Activar el cron con la variable de repo `DESPACHADOR_NUBE=true`. Para detenerlo, borrarla o deshabilitar el workflow.

Limitaciones: los artefactos de un repo público los puede ver cualquiera con sesión de GitHub (no pongas datos privados en los tickets de ARQ); la sesión del agente consume cuota del plan de Claude, compartida con la revisión de PRs; si un run se cancela a mitad, el ticket queda «En curso» sin `bloqueado` y hay que moverlo a mano; no hay bloqueo cruzado entre Mac y nube. El agente `claude` no recibe `JIRA_API_TOKEN` ni los tokens de GitHub y Cloudflare (ARQ-166): es el despachador quien comenta y mueve el ticket. Esa limpieza no cubre las claves SSH ni la configuración de jira-cli de la máquina. El enlace al run que se comenta en Jira deja de servir cuando caducan los logs (7 días). GitHub desactiva los workflows con cron de un repo público tras 60 días sin actividad: si pasa, reactívalo en Actions. Un lanzamiento manual con `simular=true` espera en la cola si hay un `despachar` en curso (concurrencia 1).

## Repo y proyecto nuevos: `init-proyecto` y `doctor`

```sh
python3 scripts/init-proyecto.py --sitio https://tu-sitio.atlassian.net --clave ABC --repo ../mi-repo \
  --publicacion ninguna --test "python3 -m pytest -q"   # o cloudflare | script
python3 scripts/doctor.py --clave ABC                    # qué falta y cómo arreglarlo
```

`init-proyecto.py` añade el proyecto a `config/proyecto.json` (con `--reemplazar` descarta los ya configurados), copia las plantillas sin sobrescribir nada e imprime los pasos manuales (transiciones, secretos, ruleset). `doctor.py` es de solo lectura.

## Sprint semanal

`scripts/sprint.py` genera cada viernes (desde `scripts/resumen-semanal.sh`) `notas/sprints/AAAA-Wss.md`
con lo hecho, el gasto frente al presupuesto, incidencias y delta vs la semana anterior, y lo comenta en ARQ-66.
Un solo fichero por semana (idempotente). Si Jira falla, el fichero se escribe igualmente.
El fichero se nombra por la semana ISO de la fecha de inicio del informe (p. ej. `2026-W50.md`).
A mano: `python3 scripts/sprint.py --semana-pasada [--comentar]` (sin `--comentar` solo escribe el fichero).
Los tickets se acotan a la ventana del informe (resueltos dentro de ella, más los no resueltos para bloqueados y arrastrados).
Limitación: «éxito a la primera» cuenta los tickets finalizados sin ejecuciones fallidas registradas; el informe de consumo
no da ejecuciones por ticket, así que es aproximado (se marca así en el markdown). El comparativo con el sprint anterior
solo incluye el gasto.

## Revisión semanal de arquitectura (ARQ-128)

Después del sprint, `scripts/resumen-semanal.sh` ejecuta `scripts/revision_semanal.py` (sin LLM, coste 0) sobre la semana de cuota recién cerrada y escribe `logs/revision-semanal.md`: bloqueos por causa, tickets con reintentos y coste perdido, ejecuciones M/L más caras, e2e sin ejecutar y comparación con la semana anterior. Si existe el `notas/sprints/AAAA-Wss.md` de esa semana, añade la misma sección tras su marcador de diagnóstico (el comentario de ARQ-66 no la incluye).
La causa sale de `causa_fallo` de `logs/consumo.jsonl` y, si falta, del texto de las líneas `BLOQUEADO` de `logs/despachador.log`; en la salida solo van claves, causas fijas y cifras. Un fallo solo deja un aviso y no cambia el código de salida del job.

El aviso de e2e sin ejecutar sale del campo `e2e` del resultado del agente (`ejecutados`, `sin_ejecutar` o `no_aplica`); si el resultado no lo trae, se deduce del texto del resumen. Una prueba e2e con estado `not_run` en `tests` avisa siempre.

## Definición de «listo» y spec (ARQ-93)

Un ticket con talla solo se construye si su descripción tiene criterios de aceptación (un apartado «Criterios de aceptación» con contenido, «HECHO CUANDO» o líneas Dado / Cuando / Entonces) o si lleva la etiqueta `spec-ok`.

1. Sin criterios, el despachador hace un refinado (presupuesto XS, instrucciones de `scripts/refinar-spec.md`), comenta la spec con la marca `📝 Spec propuesta` y pone `spec-propuesta`. El ticket no se mueve. Además del ticket, el refinado recibe como datos su épica padre y los tickets que lo bloquean («is blocked by», también finalizados; máximo 5): clave, resumen, estado y descripción, recortada a 4000 caracteres por ticket. Si Jira falla al leerlos, el refinado sigue, el prompt dice qué no se pudo leer y queda en el log.
2. Para aprobarla, añade `spec-ok`. Puedes corregirla antes editando ese comentario (manda el más reciente que empiece por la marca).
3. Para pedir otro refinado, quita `spec-propuesta`.

Con opencode no se refina. Un refinado fallido deja el ticket `bloqueado`. Con `spec_xs_sin_aprobacion` los XS se aprueban solos (ver [config-proyecto.md](config-proyecto.md)). Plantilla: [plantilla-spec.md](plantilla-spec.md).

## Validación de aceptación (ARQ-94)

Antes de abrir el PR, un validador independiente del motor elegido comprueba la spec sobre una copia `git archive` de la rama, sin `.git` ni `notas/`. No recibe plan, comentarios ni historial.
- De `notas/` recibe solo las rutas de los ficheros del commit (máx. 500) y el aviso de que se excluye (ARQ-350). Un escenario que solo pide que exista uno de esos ficheros se comprueba contra la lista. Si depende del contenido, el validador responde `SIN COMPROBAR:` y el escenario no pasa aunque haya marcado `pasa: true`: equivale a `comprobado: false` y espera a una persona (ARQ-237).
- Con Claude, si el repo tiene `package-lock.json`, el despachador ejecuta `npm ci --ignore-scripts` en la copia antes de validar (ARQ-232). Solo pasa las variables permitidas, sin ningún token, y la rama no ejecuta scripts de instalación. Si la instalación falla, el resultado es «error» (sin veredicto), no «fallo» del código.

- Con OpenCode el despachador sustituye la configuración de agentes de la copia temporal y ejecuta el validador local con servidor propio. Exige un JSON final de escenarios. En macOS el proceso solo puede conectar por IP a localhost, donde se ejecutan Ollama y el servidor de OpenCode. En otros sistemas se desactivan los comandos del agente de validación. Si la validación requiere una URL de preview, se detiene con error.
- Con Codex valida Codex, en su sandbox y sin red ni sockets. De la copia se quitan `.codex`, `.agents` y los `AGENTS.md`, para que la rama no dé instrucciones a quien la valida. Tope: 0,30 $. Si no da veredicto o se necesita una preview, el resultado es «error».
- Si Codex agota su cuota (`usageLimitExceeded`), el ticket vuelve a la cola sin `bloqueado` y la factoría espera a la hora que indica Codex, o 6 h si no la entiende.
- **Con OpenCode o Codex elegidos, la factoría no llama nunca a Claude**: tampoco hace la retrospectiva de fallos, que solo existe con Claude.
- Los escenarios los propone el refinado (campo `escenarios`) o, si no hay, el propio validador; se guardan en `logs/escenarios/CLAVE.json`, fuera del worktree y vetados al programador.
- Si algún escenario falla, el programador recibe solo los fallidos (máx. 2 vueltas). Un `error` (sin veredicto) no se corrige.
- **Tests en rojo tras una corrección** (ARQ-414): vuelven al programador con la salida resumida y los criterios que seguían fallando; en verde, se repite la validación antes de abrir el PR. Estas vueltas y las de validación comparten el máximo de 2 y el tope de gasto del ticket; si se agotan con los tests en rojo, se bloquea sin abrir PR.
- **Sin comprobar** (ARQ-237): un escenario que no se pudo ejecutar (falta una herramienta, un navegador o un servicio externo) no es un fallo: no pide correcciones. Si no hay ninguno fallido, el veredicto es `sin_comprobar`, el check queda en `pending` y el PR no se fusiona solo (riesgo alto): espera a una persona, con la lista y los motivos en el PR y en Jira. Si además hay fallos, el veredicto es `fallo`.
- El resultado se publica como commit status `validacion-aceptacion` en el SHA final; si no se supera, el PR queda abierto sin fusionar. Tras una vuelta de revisión se valida de nuevo. Si esa nueva validación falla, en esa pasada se bloquea con el PR abierto y el reintento llega en una posterior (ver abajo). Si el check no se puede publicar (3 intentos), el PR también queda abierto.
- **Reintentos (ARQ-311)**: al bloquear por un fallo de validación, el comentario de Jira y el PR listan los escenarios que fallan y lo observado. En una pasada posterior, si el PR sigue abierto y el ticket no tiene `manual` ni `aplazado`, se quita `bloqueado` y el programador sigue sobre la misma rama con esos escenarios, como máximo 2 veces; agotados, se queda bloqueado con el detalle. Un límite de uso o un corte de red no gasta reintento; cualquier otro fallo lo deja bloqueado. Mientras queden reintentos no actúa el corte por fallos seguidos (ARQ-259). Si el PR ya no está abierto, el estado se descarta y el ticket empieza de cero. El estado es local (`logs/reintentos-validacion/`), así que los tickets bloqueados antes de este cambio no se reintentan solos. Para impedir un reintento, añade `manual`. Un veredicto «error» del validador no se reintenta.
- Sin criterios de aceptación el check sale `success` con «sin criterios: no validado».
- **Tope agotado (ARQ-349)**: el validador escribe el fichero de resultado tras cada escenario. Si Claude agota el tope, se conservan los comprobados y se reintenta una sola vez (con el mismo tope) solo con los que faltan; cada pasada se anota como consumo aparte. Un escenario fallido sigue contando como fallo. Si el reintento tampoco acaba, la validación queda «incompleta»: el check se publica como `error`, nunca en verde; el PR queda abierto con `revision-humana`, el ticket pasa a «En revisión» sin `bloqueado` y Jira lista los escenarios sin comprobar. La vía de PR abiertos no manda al programador por ese check. Con OpenCode (coste 0) no hay tope, y con Codex no se recupera el parcial.
- Métrica: `tasa_validador` (se muestra en la tabla de consumo). Tope propio del validador Claude: 0,40 $eq por validación (calibrado con su coste real, ver [ritmo y presupuesto](ritmo-y-presupuesto.md)), independiente del presupuesto restante del ticket. Si Claude informa `error_max_budget_usd` o `budget_exhausted`, el log y Jira identifican el tope agotado. Con OpenCode el validador no invoca Claude.
- Los escenarios guardados se reutilizan entre reintentos: si editas la spec a mano, borra `logs/escenarios/CLAVE.json`.
- Límites: el aislamiento es por permisos, no un sandbox (un Bash con ruta absoluta podría leer los escenarios); en Actions `logs/` es efímero; los PRs de opencode sin presupuesto no se validan.

## Revisor interno y revision-claude (ARQ-257)

- **Misma lista**: los dos siguen [`checklist-revision.md`](checklist-revision.md) (unidades y monedas, tipos de motor, casos de borde). El interno la lee por `revisor.md`; `revision-claude`, porque su prompt le manda leer `CLAUDE.md`, que la enlaza. En los repos sin ese fichero el revisor interno la omite.
- **Discrepancias**: si `revision-claude` (o una persona) pide cambios sobre el PR que el interno aprobó, el despachador lo anota en `logs/discrepancias-revision.jsonl` (ticket, PR, SHA y hallazgos) y en su log. Vale también para el camino de opencode. Solo cuenta la primera petición: las correcciones posteriores no pasan por el interno. Los PR que esperan a una persona (`revision-humana`) se miran al empezar cada pasada (los 30 más recientes). En el despachador en la nube `logs/` se pierde al acabar el run. Cada anotación es candidata a un punto nuevo de la lista.
- **Caso dorado**: `python3 scripts/revision_dorada.py` pasa al revisor el fallo de ARQ-247 (opencode apuntado como `eq_usd` con el tope de Claude) y sale con 1 si no lo marca. Gasta cuota (tope 0,25 $eq), así que se lanza a mano tras cambiar `revisor.md` o la lista; CI comprueba el montaje del caso, no el juicio del modelo. La lista nombra ese fallo, así que el caso detecta que el revisor deje de aplicarla, no que descubra fallos nuevos.

## Fallback de revisión local (ARQ-184)

Cuando `revision-claude` detecta únicamente el HTTP 429 temprano de cuota, verifica el comentario local de OpenCode más reciente asociado al SHA actual del PR, ordenado por `created_at`. Solo acepta el comentario del propietario del repositorio si contiene exactamente una línea de veredicto `Veredicto: APROBADO`; el resto del comentario puede incluir el resumen. Un autor ajeno, SHA distinto, veredicto `CAMBIOS NECESARIOS` o comentario ausente mantiene el check en rojo. El workflow descarga el verificador desde el commit base y consulta la API de GitHub: no ejecuta código del PR. El despachador publica el comentario tras abrir el PR y activa auto-merge mediante la puerta normal, que sigue esperando todos los checks requeridos.

## Retrospectiva de fallos (ARQ-98)

Todo ticket que se bloquea (también el refinado) deja una retrospectiva en Jira: ver `docs/lecciones.md`.

**Revisión reutilizable (ARQ-255).** En los proyectos que llaman al workflow de ARQ, el check `revision-claude` es un job puerta que GitHub no crea hasta que termina `revision / revision-claude`. Mientras tanto el despachador lo da por pendiente (no por ausente, que reabriría el PR); una puerta en rojo con la revisión cancelada o en curso también es pendiente.

## Vigía de atascos (ARQ-130 y ARQ-131)

`scripts/vigia.py` es un módulo puro (sin red ni IA) sobre el grafo de bloqueos. El despachador lo ejecuta al inicio de cada pasada (ARQ-132, ver `adr/ADR-132-vigia-en-despachador.md`).

- `analizar`: auto-enlaces, ciclos, enlaces rotos y bloqueos por tickets finalizados.
- `detectar_cabezas`: tickets sin dependencias pendientes que el despachador nunca cogerá (proyecto sin despacho, épica, `bloqueado`, `manual`, `aplazado`, `talla-xl`, talla propuesta o sin talla), con cuántos tickets retiene cada uno.
- `motivo_atasco`: `vacio`, `dependencias`, `esperan_talla`, `solo_manuales`, `varios` o `None` si hay algo cogible.
- `diagnosticar`: reúne todo lo anterior.
- `validar_enlace(a, b, grafo)` (ARQ-133): antes de enlazar «`a` is blocked by `b`»; devuelve `None` si se puede o el ciclo que cerraría (un auto-enlace también).
- `proponer_enlaces(textos, grafo)` (ARQ-133): lee por regex las dependencias escritas solo en la descripción (`depende de`, `bloqueado por`, `requiere`, `blocked by`, `depends on`…) y propone los pares (ticket, bloqueador) sin crearlos. Omite lo ya enlazado, lo terminado y lo que cerraría un ciclo.

Las dos últimas son funciones de prevención: el despachador todavía no las llama.

En cada pasada (ARQ-132), sobre los tickets sin terminar de todos los proyectos (menos los añadidos en local sin marcar) y actuando solo en los despachados:

- Retira los auto-enlaces y los bloqueos por tickets finalizados (una línea de log por enlace). No toca nada más.
- Pone la etiqueta `atasco` a los tickets de un ciclo y la quita a los que ya no lo están, también si se puso a mano. Un ticket con `atasco` no se busca ni se reclama.
- Comenta una sola vez cada cabeza de cuello de botella que retiene tickets (marca `[vigia-atasco]`).
- Escribe una línea `Vigía: …` en el log si hay ciclos, cabezas o arreglos.
- Si no hay nada cogible durante más de 2 pasadas seguidas, avisa en el Mac (`notificar`), una vez por episodio (no cuenta si solo quedan tickets `manual` o `aplazado`). El estado queda en `logs/vigia.json`.
- Sin candidatos, el log solo dice `No hay tickets pendientes.` si no queda ningún ticket abierto; si no, `Nada que despachar: N abiertos (…)`.

### Aviso de cola baja (ARQ-428)

Al terminar la revisión del vigía, si quedan menos de `aviso_cola_minimo` tickets disponibles (5 por defecto), sale una notificación en el Mac con cuántos quedan y cuántas specs, tallas e ideas esperan a una persona.

- **Disponible**: pasa las reglas de admisión de la selección (estado, etiquetas, talla confirmada, criterios o `spec-ok`, dependencias, enfoque y peso de proyecto). No cuentan la cuota, los topes diarios ni `main` en rojo: frenan el ritmo, no vacían la cola.
- **Esperan a una persona**: specs `spec-propuesta` sin `spec-ok` ni criterios, tallas `talla-propuesta-*` sin confirmar e ideas, que son los tickets con la etiqueta `decision`.
- Avisa una vez por bajada y se rearma al volver a tener el mínimo o más. El estado está en `logs/vigia.json` y sobrevive a reinicios. Si en la misma pasada tocara también «Despachador atascado», solo sale este.
- Mientras la cola esté baja, la Oficina muestra el número y las claves, enlazadas a Jira, en «Necesita tu atención».
- Si Jira no responde, no avisa ni cambia el estado.

**Cambiar el umbral**: `aviso_cola_minimo` en `config/despachador.json` (entero de 0 o más; `0` desactiva el aviso). La notificación del Mac requiere además `"notificar": true`; sin ello solo se ve en la Oficina.

`scripts/despachador.py --atascos` muestra el diagnóstico sin escribir nada. `--simular` comprueba la selección sin reclamar tickets, aplicar los cambios del vigía ni reconciliar PR. Toma el cerrojo local `logs/despachador.lock` y, si llega al recuento de PR abiertos, actualiza `logs/pr-abiertos.json`. Si está definida `GITHUB_OUTPUT`, la usa para escribir `hay_ticket` y, si encuentra un candidato, su `clave`.

## Estado por ticket (ARQ-156)

`logs/<CLAVE>.estado.json` (respeta `DESPACHADOR_LOGS`) refleja la última fase de cada ticket; se conserva al terminar. Ver `docs/adr/ADR-156-estado-por-ticket.md`.

| Campo | Contenido |
|---|---|
| `fase` | `agente`, `verificacion`, `pr`, `ci`, `revision`, `fusion`, `publicacion`, `hecho` o `bloqueado` |
| `desde` | inicio de la fase (ISO 8601 con zona) |
| `detalle` | qué se hace o se espera |
| `pr` | URL del PR o `null` |
| `vuelta` | 0 en la primera ejecución; 1 o 2 en las correcciones |
| `timeout` | hora límite de la fase (ISO 8601) o `null` |
| `motivo` | razón del bloqueo o de la corrección, o `null`; sin secretos, máximo 300 caracteres |

Un ticket que espera revisión humana, se pausa por límite de uso o vuelve a la cola por la red figura como `bloqueado` con su motivo. Un fallo al escribir el fichero solo se anota en el log.

## Resolutor de atascos sin IA (ARQ-319)

Al principio de cada pasada `resolver_atascos` clasifica los tickets bloqueados o parados y aplica una receta fija (`scripts/resolutor.py`, sin modelo). Con `--simular` solo enumera las acciones.

| Causa | Cuándo | Receta |
|---|---|---|
| `red`, `jira`, `ci_no_arranca` | sin conexión; `jira` con tiempo agotado o 5xx; el CI no arrancó | quitar `bloqueado` |
| `tiempo_test:<fichero>` | un test que el diff no toca (ni él ni su módulo) agotó el tiempo | quitar `bloqueado` |
| `reinicio` | «En curso» propio, reclamado antes del arranque del Mac y sin PR | vuelve a la cola ya, con los commits en `rescate/` |

- Máximo 2 devoluciones por ticket (el reinicio no cuenta). Ante la duda, o con causa desconocida, no se toca y queda como «sin receta».
- La misma causa en 3 tickets distintos en 24 h deja de reintentarse y crea (o comenta) un ticket con `arregla-motor`, `causa-<causa>` y `manual`. Mientras ese ticket siga abierto, la causa no se reintenta aunque pasen las 24 h.
- El motivo sale del último comentario `⛔` de la cuenta del despachador; si hay después otro comentario (salvo la retrospectiva o el vigía), no se toca. Un bloqueo ya devuelto que alguien vuelve a marcar `bloqueado` tampoco.
- `tiempo_test` exige la marca de tiempo agotado en la línea del test; con aserciones fallidas u otros tests fallidos no hay receta.
- No toca tickets con `manual`, `revision-humana`, `atasco` o `arregla-motor`, ni con `aplazado` salvo por la regla de dependencias, ni con PR abierto o reintento de validación vivo, ni publicaciones fallidas. Nunca fusiona, borra ramas ni hace push.
- Registro: `logs/resolutor.jsonl` (ticket, causa, receta, intento, resultado). Es también el contador de intentos.

### Tickets que esperaban dependencias (ARQ-427)

Un ticket en «Tareas por hacer», `aplazado` o `bloqueado`, vuelve a la cola si se cumple todo:

- Su último comentario (sin contar retrospectiva, diagnóstico y vigía) empieza por la marca con la que el despachador aparta (`⏸️ Aplazado…` o `⛔ El equipo de agentes…`). La cuenta autora no basta como prueba, porque la comparte una persona.
- El motivo **empieza** por una espera de claves («Falta la dependencia X-1», «Depende de», «Bloqueado por», «Pendiente de», «Esperando a»). La primera frase es solo la espera y las claves (unidas por coma o «y»). Después solo se admiten las frases reconocidas en `resolutor._FRASES` (lista blanca tomada de motivos reales, como el de ARQ-331) u otra espera de claves; cualquier otra frase, o un motivo de 1500 caracteres o más (puede estar recortado), lo deja como está.
- **Todas** las claves citadas en el motivo están terminadas en Jira. Con una abierta, no consultable o que Jira devuelva con otra clave, no se toca. Con `seguridad`, tampoco. Son reglas de texto deliberadamente estrictas: un motivo redactado de otra forma se queda apartado.

Quita solo la etiqueta de ese apartado (si el ticket tiene `aplazado` y `bloqueado` a la vez, no toca nada) y comenta la causa. Cuenta para el máximo de 2 devoluciones, el mismo apartado no se devuelve dos veces y nunca escala a `arregla-motor`.

**Simulación**: `--simular` indica qué etiqueta quitaría y por qué dependencias, sin escribir en Jira ni en el registro.

**Medición**: cada línea de `logs/resolutor.jsonl` con `causa: "dependencias"` guarda `dependencias` y `dependencias_terminadas`. Los episodios son las huellas distintas; la espera hasta ser elegible es `fecha` menos `dependencias_terminadas`; las líneas `devolver` con `ok` son las intervenciones evitadas. La cobertura no sale solo del registro: hay que compararla con los tickets que siguen apartados. Los tests no prueban impacto real.

## Diagnóstico con modelo de los fallos sin receta (ARQ-320)

Solo cuando el resolutor deja un bloqueo como `sin_receta` (con su motivo en `logs/resolutor.jsonl`), `diagnosticar_fallos` pregunta al motor activo (`scripts/diagnostico.py`), salvo que sea Codex.

- **Cuándo**: después de la pausa manual, la franja, el freno por fallos del motor, la pausa por límite de uso y la cuota. Con `--simular` no se llama.
- **Motor** (ARQ-291/356): el veto impide llamar a Claude. En Auto se comprueba la disponibilidad y el presupuesto de cada opción de `motores_auto` salvo Codex; si Claude no cabe, se prueba el siguiente motor respetando el descanso común. Un límite de uso pausa solo ese motor.
- **Seguridad** (ARQ-242): los tickets con `seguridad` no se diagnostican.
- **Una vez por huella**: la causa normalizada (sin fechas, claves, SHA, rutas temporales ni números, salvo el código HTTP). Otro ticket con la misma huella reutiliza el resultado.
- **Topes**: `diagnostico.max_dia` (3; `0` lo apaga) y `diagnostico.tope` (0,20 $eq por llamada). La llamada se apunta antes de hacerla; agotado el día, el fallo espera. Un límite de uso pausa el despachador y no resuelve la huella. Modelo y esfuerzo de Claude: `fases.diagnostico`. El gasto va al libro con fase `diagnostico` y no cuenta como intento del ticket.
- **Solo lectura**: sin herramientas y en una carpeta vacía. Codex queda fuera: su sandbox limita escritura y red, pero no la lectura. Recibe el motivo del bloqueo y el final del último registro del ticket, sin secretos ni correos y marcados como datos.
- **Resultado** (esquema cerrado): `causa`, `confianza`, `receta` (`devolver` o `ninguna`) y `propuesta`. Ejecuta el código, no el modelo: `devolver` respeta las etiquetas intocables, el máximo de devoluciones, los PR abiertos y el bloqueo por intentos fallidos seguidos. Cualquier otra acción acaba en un único ticket por huella (`talla-propuesta-s`, `manual`, `diag-<huella>`). Una respuesta inválida queda para una persona.
- El ticket recibe un comentario «🩺 Diagnóstico» con la causa. Registro: `logs/diagnostico.jsonl`.
- **Límite**: la receta aprendida es la respuesta guardada por huella; no se escriben recetas nuevas en `resolutor.py`.

## Fusión automática con rutas reservadas (ARQ-321)

`proyectos[].fusion_automatica` en `config/proyecto.json` (por defecto `false`; encendido solo en ARQ). La regla y la lista de reservados están en [`FACTORY_RULES.md`](../FACTORY_RULES.md) y `scripts/riesgo.py`.

- El log (`Riesgo de CLAVE-N: …`) y un comentario en el PR dicen qué regla decidió (en riesgo bajo, la etiqueta del PR). Los reservados llevan la etiqueta `riesgo-reservado`.
- En riesgo medio o alto el despachador no usa auto-merge: espera los checks del proyecto más `revision-claude` (uno omitido no vale) y fusiona él mismo.
- Si un check falla, no llega o el PR entra en conflicto, el PR **queda abierto** con `revision-humana`; no se cierra.
- Si hubo una corrección después de abrir el PR (cambios pedidos o reintento de validación), el revisor interno no la ha visto: el riesgo medio o alto espera a una persona.
- El camino de opencode pasa por esta puerta solo con `fusion_automatica` o en un proyecto añadido desde la Oficina.

**Proyectos añadidos desde la Oficina (ARQ-352):** el despachador abre sus PR, pero nunca los fusiona ni activa el auto-merge, con ningún motor. Vale también para el [PR de versión](publicacion.md#el-pr-de-versión-revisión-y-esperas-arq-347).

**Autorización temporal (ARQ-433, sin activar).** Hay una [PoC en modo sombra](innovacion/poc/ARQ-433-permiso-temporal.md) de un permiso del propietario con caducidad. El despachador no la usa: las reglas de esta sección no cambian.

## Tope de talla agotado (ARQ-343)

Agotar el tope no tira el trabajo, y el motivo en Jira empieza por «Tope agotado», distinto de un fallo del código.

- **Antes de corregir la validación** (tests en verde): no se lanza al programador; se abre el PR con los hallazgos pendientes escritos, el check de validación en rojo y `revision-humana`. No se fusiona: lo retoma la vía de PR abiertos o una persona.
- **Reintento de un ticket con PR abierto** (tras quitar `bloqueado`): el tope se cuenta desde el reintento; el gasto anterior no descuenta.
- **Sin PR** (p. ej. tests en rojo o corrección cortada a medias): se guarda la rama, el commit y los hallazgos en `logs/tope/CLAVE-N.json`. Al quitar `bloqueado`, el reintento sigue desde ese commit sin relanzar al agente, con el tope contado desde el reintento.
- **Con PR abierto**: si lo pedía el revisor, los hallazgos quedan comentados en el PR; si solo había que ponerlo al día, el aviso dice gasto, tope y enlace, una sola vez.

## Tickets de seguridad (ARQ-242)

Un ticket con la etiqueta `seguridad` no sale del Mac sin una persona. Al terminar el agente, el despachador no hace push ni abre PR: los commits quedan en la rama local `CLAVE-N-…` y el ticket vuelve a «Tareas por hacer» con `manual`.

Para aprobarlo: revisa la rama, añade la etiqueta `seguridad-aprobada` y quita `manual`. El siguiente intento parte del commit guardado (`logs/tope/CLAVE-N.json`), no relanza al agente, repite verificación y validación, y publica por el camino normal.

- Los comentarios de Jira de estos tickets se sustituyen por un aviso sin detalle (también después de aprobar); solo salen el aviso de espera y el de publicado. El detalle está en `logs/`. Vale en cualquier pasada: antes de comentar se miran las etiquetas, y si Jira no deja leerlas no se comenta.
- No hay retrospectiva (sus lecciones acaban en un PR público), no se refinan (sin criterios quedan en `manual`) y opencode no los coge.
- Con un PR ya abierto y sin aprobación, el despachador no lo continúa. La puesta al día de PR abiertos (ARQ-336) no mira esta etiqueta: ese código ya es público.
- El texto del ticket en Jira no se toca, y el PR que se abre tras aprobar lleva la descripción y el resumen como cualquier otro: revísalos antes de aprobar.

## Ficha del canario (ARQ-439)

Al cerrar la pasada, bajo el cerrojo, el despachador comenta en ARQ-426 como mucho una ficha agregada por ventana de 6 h: ver [Supervisor operativo](supervisor-operativo.md#ficha-agregada-en-jira-arq-439).
