# Motores y recuperación

Cómo se elige el motor de IA y qué ocurre cuando algo falla.

## Un contrato, tres adaptadores

Cada motor declara en [`motores.py`](../../scripts/motores.py) sus roles, las tallas que admite y su política de coste. Antes de reclamar un ticket, un *preflight* comprueba que el motor existe, está disponible y puede acotar su gasto. Si no, el ticket ni se toca.

En Auto, un diagnóstico puede indicar que el rechazo corresponde al ajuste solicitado. El contrato lo representa con `ErrorPreflightCandidato` y el selector prueba la siguiente combinación admisible del mismo motor. Un fallo de disponibilidad excluye al motor de esa elección. El preflight previo al claim sigue siendo obligatorio. [Selección en Auto](../despachador.md#modo-auto-y-veto-a-claude-arq-291).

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

La selección de modo mantiene la precedencia `DESPACHADOR_MOTOR` > `logs/motor` > Claude. En modo Auto, activa el orden configurable `motores_auto`; ARQ-355 prioriza Codex para aprovechar su cuota de suscripción antes de gastar Claude. El enrutado por coste y los frenos existentes se mantienen.

```mermaid
flowchart TD
    a["Empieza la pasada"] --> b{"¿Modo auto?"}
    b -->|no| m["Motor explícito"]
    m --> p{"Preflight y frenos"}
    p -->|sí| e["Ejecuta ticket admisible"]
    p -->|no| w["Espera o alternativa local configurada"]
    b -->|sí| c["Codex primero"]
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

Auto usa `codex`, `claude`, `opencode` en ese orden por defecto; un Claude vetado nunca entra en la selección. Los tickets ya empezados mantienen su afinidad. Auto no inicia un ticket Codex si no puede leer ambas ventanas de cuota; Nitro tampoco salta esta comprobación ni permite ejecutar con una ventana al 100 %. El modo explícito no cambia. Activación: `./scripts/despachador-control.sh motor auto` o selector «Auto» de Oficina. El canario completo con cuota real sigue pendiente (ARQ-310).

Dentro de Claude, el modelo y el esfuerzo se fijan por talla y rol en [`config/despachador.json`](../ritmo-y-presupuesto.md#modelo-esfuerzo-y-contexto-por-talla-arq-27). Opus está vetado en la ejecución automática. No hay escalado automático a un modelo superior.

Al recalcular una VERSION propia de un PR listo en Auto, si su preview puede requerir una revalidación por IA se comprueba primero la disponibilidad del motor del ticket. Una espera de cuota no modifica la rama ni convierte el PR en revisión humana; una fusión que no recalcula VERSION no requiere cuota.

## Cuando se agota la cuota

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/recuperacion-oscuro.svg">
  <img alt="Con cuota el ticket va a Claude. Al llegar el límite vuelve a la cola sin bloquearse, conservando checkpoints y worktree. Durante la pausa solo avanzan en opencode local los tickets etiquetados. Tras el reinicio se retoma desde la última fase confirmada." src="../assets/recuperacion-claro.svg" width="100%">
</picture>

<sub>[Versión estática](../assets/recuperacion-estatico-claro.svg)</sub>

**Un ejemplo en modo Claude explícito.** Claude responde «límite de uso» cuando el agente ya ha planificado e implementado, pero falta la revisión:

1. El ticket vuelve a «Tareas por hacer», **sin** `bloqueado`: no es culpa suya.
2. Como la ejecución quedó incompleta, el worktree no se borra. El registro conserva plan, fase (`implementada`), revisión de Git y pendientes.
3. El despachador anota la hora de reinicio y no lanza nada más a Claude hasta entonces.
4. En la pausa solo avanzan en opencode local los tickets que una persona marcó con `motor-opencode`, de talla XS o S y con `OBJETIVO`, `FICHEROS` y `HECHO CUANDO`. Si este es uno de ellos, opencode lo continúa con el plan de Claude.
5. Si no, tras el reinicio se vuelve a elegir y Claude arranca en la fase siguiente con el plan ya confirmado.

**Si el límite llega más tarde**, durante la validación o una corrección, no hay nada que retomar: la ejecución ya consta como completada, el worktree se borra y el agente **vuelve a empezar**. Los commits quedan en una rama local `rescate/…`. Si el PR ya estaba abierto, el reintento se bloquea y lo resuelve una persona.

En la [instantánea de consumo](../costes.md#de-dónde-salen-los-datos) hay 3 ejecuciones que toparon con un límite de uso.

## Otros fallos

| Qué falla | Qué hace la factoría | Qué se conserva |
|---|---|---|
| `git fetch` o Jira, momentáneamente | Reintenta con esperas crecientes | Todo |
| Red caída durante el ticket | Lo devuelve a la cola; al tercer fallo seguido, `bloqueado` | Worktree y checkpoints si el agente no había terminado; si había terminado, los commits en `rescate/…` |
| Tests en rojo | Relanza al programador con el fallo, máx. 2 vueltas | Worktree |
| Validación o revisión del PR | Vuelve al programador con los hallazgos, máx. 2 vueltas | PR abierto |
| Se cae el despachador | Retoma según la [traza](../traza.md#reanudación) | Worktree y checkpoints |
| Se reinicia el Mac | Archiva el registro y empieza de cero | Commits locales; se pierde lo que no tuviera commit |
| `main` en rojo | No toma tickets de ese proyecto, salvo `arregla-main` | — |
| Tres fallos seguidos | Se detiene 60 minutos | — |
| Falla la publicación tras fusionar | Ticket «En curso» y `bloqueado`: el código ya está en `main` | Se relanza a mano |

**Para no hacer nada dos veces:** el cerrojo impide dos pasadas a la vez; una rama remota o un PR previo bloquean con aviso en lugar de duplicarse; un ticket ya publicado solo se cierra en Jira, y el libro de gasto ignora un evento repetido.

## Límites conocidos

- **No hay relevo general entre motores.** Claude y opencode comparten el registro de checkpoints, así que un ticket marcado puede pasar de uno a otro (lo cubre un test; no hay un caso real registrado). Codex no puede retomar un trabajo a medias, y Auto no cambia de motor a mitad de un ticket. En tickets nuevos sí elige automáticamente la alternativa disponible. Pendiente en ARQ-206.
- **La vía automática de opencode no pasa por el validador ni, salvo con `fusion_automatica` o en un proyecto añadido desde la Oficina, por la puerta de riesgo.** Exige los checks `tests` y `revision-claude`, y que solo se toquen los ficheros declarados, pero nadie comprueba los criterios de aceptación aparte ni clasifica el diff. [`FACTORY_RULES.md`](../../FACTORY_RULES.md) pide que lo de riesgo alto lo fusione una persona: hay que evitar poner `motor-opencode` en esos tickets.
- **Un checkpoint parcial de Codex exige recuperación manual**: su turno es único y solo se confirma al final.
- **En GitHub Actions no hay continuidad**: `logs/` desaparece con cada ejecución.
