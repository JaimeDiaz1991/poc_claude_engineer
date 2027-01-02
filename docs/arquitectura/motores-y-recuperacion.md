# Motores y recuperación

Cómo se elige el motor de IA y qué ocurre cuando algo falla.

## Un contrato, tres adaptadores

Cada motor declara en [`motores.py`](../../scripts/motores.py) sus roles, las tallas que admite y su política de coste. Antes de reclamar un ticket, un *preflight* comprueba que el motor existe, está disponible y puede acotar su gasto. Si no, el ticket ni se toca.

En Auto, un diagnóstico puede indicar que el rechazo corresponde al ajuste solicitado. El contrato lo representa con `ErrorPreflightCandidato` y el selector prueba la siguiente combinación admisible del mismo motor. Un fallo de disponibilidad excluye al motor de esa elección. El preflight de Codex consulta también `codex login status` y descarta el motor si la CLI confirma el cierre de sesión. El preflight previo al claim sigue siendo obligatorio. [Selección en Auto](../despachador.md#modo-auto-y-veto-a-claude-arq-291).

La respuesta se normaliza a una misma forma (`ResultadoMotor`). Un coste que el motor no informa queda como **desconocido, nunca como cero**; para el presupuesto se cuenta entonces el tope completo, marcado como supuesto.

En Codex, la salida completa debe incluir pruebas con estado y el comando declarado para cada una. Solo se acepta `APROBADO` si al menos una prueba figura como `passed` y cada comando declarado como pasado coincide con un `item/completed` de tipo `commandExecution` del mismo turno, con estado `completed`, salida no vacía y código de salida 0. Para comparar, se desenvuelven solo wrappers exactos `/bin/zsh -lc <comando>` y `/bin/bash -lc <comando>`. Se admiten comandos simples de pytest, unittest, npm test o node --test, sin operadores, metacaracteres u opciones de consulta como help/version, collect-only o fixtures. La salida debe confirmar la ejecución: pytest informa al menos un `passed`; unittest informa `Ran N tests` con N positivo y `OK`; Node/npm informan `tests >= 1`, `pass >= 1` y `fail = 0`. Una respuesta que declara bloqueo o falta de verificación se rechaza; los bloqueos válidos incluyen un motivo. El ticket y la revisión siguen comprobando los cambios y las pruebas observables.

| Motor | Estado | Particularidades |
|---|---|---|
| Claude | Implementado, modo explícito predeterminado | Tope de gasto en la propia CLI, subagentes y checkpoints por fase |
| opencode | Implementado | Modelo local de Ollama; tallas XS y S; no toma tickets de prioridad máxima |
| Codex | Experimental, preferente en Auto | *App-server*, sin red y con escritura limitada al worktree; tope de 0,30 $ en la escala de GPT-6 Luna aunque la talla permita más (en dólares, el `tope_usd` de cada modelo; ver [costes](../costes.md)) |

## Actualizaciones de la CLI de Codex

La factoría tolera lo nuevo que no afecta al gasto ni a la seguridad:

- Una notificación desconocida (sin `id`) se ignora y su nombre se anota en el log una vez por ejecución.
- Un contador de tokens nuevo se acepta si es un entero no negativo y los conocidos siguen cuadrando (total = entrada + salida).
- Siguen fallando cerrado: las peticiones del servidor (con `id`) no reconocidas, el uso mal formado o descuadrado, los avisos de un hilo o turno ajeno y un sandbox no aplicado.

Antes de cada ejecución (y en el *preflight*) se lee `codex --version`, sin iniciar un turno. La versión queda en el consumo (`version_cli`) y en el mensaje de error. El rango probado está solo en `VERSIONES_PROBADAS` ([`arq191_codex_guard.py`](../../scripts/poc/arq191_codex_guard.py)); fuera de él se avisa en el log una vez por proceso, sin parar.

Si una actualización **renombra** el aviso de consumo, no hay interrupción por presupuesto durante el turno y este falla al terminar por no tener uso verificable.

## Cómo se elige

La selección de modo mantiene la precedencia `DESPACHADOR_MOTOR` > `logs/motor` > Claude. Auto usa el [orden configurable de motores](../generado/inventario.md#preferencia-en-auto) y aplica los frenos de cada motor. ARQ-355 prioriza la cuota de suscripción de Codex. El [enrutado por coste y calidad](README.md) es experimental y está apagado por defecto.

```mermaid
flowchart TD
    a["Empieza la pasada"] --> b{"¿Modo auto?"}
    b -->|no| m["Motor explícito"]
    m --> p{"Preflight y frenos"}
    p -->|sí| e["Ejecuta ticket admisible"]
    p -->|no| w["Espera o alternativa local configurada"]
    b -->|sí| c["Consulta el orden configurado (Codex primero por defecto)"]
    c --> q{"¿Preflight y cuota de 5 h y semanal verificables, con margen?"}
    q -->|sí| t{"¿Ticket admisible?"}
    t -->|sí| e
    q -->|no| d["Siguiente motor de la lista"]
    t -->|no| d
    d --> f{"¿Pasa los frenos y admite ticket?"}
    f -->|sí| e
    f -->|no| w
    e --> r["Nueva selección: vuelve a comprobar cuota"]
```

Un Claude vetado queda fuera de Auto. Los tickets empezados mantienen su afinidad, con las excepciones documentadas en el [contrato de motores](../despachador.md#modo-auto-y-veto-a-claude-arq-291). Auto requiere conocer ambas ventanas de Codex, incluso con Nitro, y descarta Codex si una está al 100 %. El modo fijo usa su propia política de pausa y alternativa local. Auto se puede seleccionar con `./scripts/despachador-control.sh motor auto` o en Oficina. El canario completo con cuota real sigue pendiente (ARQ-310).

Dentro de Claude, el modelo y el esfuerzo se fijan por talla y rol en [`config/despachador.json`](../ritmo-y-presupuesto.md#modelo-esfuerzo-y-contexto-por-talla-arq-27). Opus está vetado en la ejecución automática. No hay escalado automático a un modelo superior.

Al recalcular una VERSION propia de un PR listo en Auto, si su preview puede requerir una revalidación por IA se comprueba primero la disponibilidad del motor del ticket. Una espera de cuota no modifica la rama ni convierte el PR en revisión humana; una fusión que no recalcula VERSION no requiere cuota.

## Cuando se agota la cuota

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/recuperacion-oscuro.svg">
  <img alt="Ejemplo de Claude fijo con ejecución incompleta. Si alcanza el límite, el ticket vuelve a la cola con sus checkpoints. Durante la pausa puede avanzar la alternativa local si la configuración y el ticket lo permiten." src="../assets/recuperacion-claro.svg" width="100%">
</picture>

<sub>[Versión estática](../assets/recuperacion-estatico-claro.svg)</sub>

**Un ejemplo en modo Claude explícito.** Claude responde «límite de uso» cuando el agente ya ha planificado e implementado, pero falta la revisión:

1. El ticket vuelve a «Tareas por hacer», **sin** `bloqueado`: no es culpa suya.
2. Como la ejecución quedó incompleta, el worktree no se borra. El registro conserva plan, fase (`implementada`), revisión de Git y pendientes.
3. El despachador registra la pausa de Claude hasta el reinicio de la cuota.
4. Si está habilitada la alternativa local, puede continuar con el plan un ticket con `motor-opencode`, talla admisible y una spec con `OBJETIVO`, `FICHEROS` y `HECHO CUANDO`.
5. Si no, tras el reinicio se vuelve a elegir y Claude arranca en la fase siguiente con el plan ya confirmado.

**En modo Auto (ARQ-423)**, el límite de un motor no termina necesariamente la pasada. Tras confirmar su pausa o veto y la devolución del ticket (o si era refinado sin reclamar), se excluye ese ticket hasta el siguiente ciclo y se repite la selección habitual. Otro motor puede avanzar con otro ticket admisible, sin transferir el trabajo empezado ni eludir frenos comunes. Si la identidad del motor, la devolución o los efectos de un PR son inciertos, la pasada termina.

**Si el límite llega más tarde**, la limpieza depende del registro de ejecución y del estado del worktree. Se conserva el registro incompleto o el worktree con cambios versionados sin commit tras un fallo. Con el registro completado, se puede retirar el worktree y guardar commits locales en `rescate/…`.

Si el límite corta una **corrección de Codex**, sus cambios quedan sin commit, porque Codex no puede hacerlo. El intento siguiente los confirma sin otra llamada al modelo si el árbol es exactamente el que dejó ese turno, y pasan por las puertas de siempre. Si no se pueden atribuir, el ticket se bloquea con una copia en `rescate/…` ([condiciones](../despachador.md)) (ARQ-408).

Si ya hay un PR propio del despachador, el reintento con rama esperada y spec aprobada puede retomarlo. El [reconciliador](../despachador.md#poner-al-día-los-pr-abiertos-arq-336) también revisa estos PR y comprueba la afinidad, la pausa y los frenos antes de pedir más trabajo al motor. La espera de cuota no consume ni reinicia las dos vueltas de corrección compartidas. Un worktree que todavía ocupa la rama puede aplazar el reintento. Un PR ajeno o una rama remota huérfana requieren intervención.

En la [instantánea de consumo](../costes.md#de-dónde-salen-los-datos) hay 3 ejecuciones que toparon con un límite de uso.

## Otros fallos

| Qué falla | Qué hace la factoría | Qué se conserva |
|---|---|---|
| `git fetch` o Jira, momentáneamente | Reintenta con esperas crecientes | Todo |
| Red caída durante el ticket | Lo devuelve a la cola; al tercer fallo seguido, `bloqueado` | Worktree y checkpoints si el agente no había terminado; si había terminado, los commits en `rescate/…` |
| El programador de OpenCode termina sin commit | Si confirma que no hay rama remota, PR abierto ni PR fusionado y completa el rescate, devuelve el ticket a la cola para otro motor. Se admite un PR anterior cerrado sin fusionar con su rama remota borrada | Rama local en `rescate/…` si hay cambios y registro archivado. Si el rescate falla, conserva el worktree y bloquea el ticket |
| Tests en rojo | Relanza al programador con el fallo, máx. 2 vueltas | Worktree |
| Validación o revisión del PR | Vuelve al programador con los hallazgos, máx. 2 vueltas | PR abierto |
| Se cae el despachador | Retoma según la [traza](../traza.md#reanudación) | Worktree y checkpoints |
| Se reinicia el Mac | Comprueba si el registro permite reanudar al volver a despachar | Worktree persistente y fases confirmadas que sigan siendo válidas |
| `main` en rojo | No toma tickets de ese proyecto, salvo `arregla-main` | — |
| Tres fallos seguidos | Se detiene 60 minutos | — |
| Falla la publicación tras fusionar | Ticket «En curso» y `bloqueado`: el código ya está en `main` | Se relanza a mano |

El cerrojo impide dos pasadas a la vez. Un PR propio recuperable conserva rama y revisión. Si el ticket ya está publicado, se reconcilia el cierre en Jira. El libro de gasto ignora eventos repetidos.

## Límites conocidos

- **El relevo general entre motores sigue pendiente (ARQ-206).** Auto elige entre motores disponibles para tickets nuevos y suele conservar la afinidad de los que ya han empezado. Si Codex u OpenCode devuelven un aplazamiento o un bloqueo y el despachador detecta que necesitan acceso web, registra una reserva para Claude aunque el ticket carezca de la etiqueta `web`. En la siguiente pasada, Auto puede elegir Claude si está habilitado y pasa sus controles, incluso con afinidad previa de otro motor. Claude y OpenCode comparten el registro de checkpoints y un ticket marcado puede pasar de uno a otro según las condiciones descritas arriba.
- **La vía automática de OpenCode exige los checks `tests` y `revision-claude` y limita el diff a los ficheros declarados.** La puerta de riesgo se aplica con `fusion_automatica` o en proyectos añadidos desde Oficina. Las rutas reservadas requieren aprobación humana conforme a [las reglas de la factoría](../../FACTORY_RULES.md) y a la [política de fusión](../despachador.md#fusión-automática-con-rutas-reservadas-arq-321).
- **Un checkpoint parcial de Codex exige recuperación manual**: su turno es único y solo se confirma al final.
- **En GitHub Actions no hay continuidad**: `logs/` desaparece con cada ejecución.
