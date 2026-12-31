# Reglas de la factoría

Límites estrictos cuando los agentes trabajan con autonomía, comunes a todos los proyectos. Mandan sobre el ticket. El contexto habitual va en `CLAUDE.md`/`AGENTS.md`.

## Ficheros que no se tocan (salvo que el ticket lo pida expresamente)
- `MISSION.md`, `docs/misiones/`, `FACTORY_RULES.md` y `config/proyecto.json`.
- `.github/`, `VERSION`, secretos y ficheros `.env*`.
- Umbrales de CI, cobertura y presupuestos de tamaño o rendimiento.

## Nunca se fusiona solo (riesgo alto)
Salvo el permiso `fusion_automatica` (ver «Puerta de revisión por riesgo»).

- Cambios en `.github/`, secretos, permisos o la propia guía de la factoría.
- Borrado o migración de datos.
- Dependencias nuevas o cambios de la puerta de CI y del despachador.

La fusión la decide el despachador, no el agente. Que un ticket pida un cambio de riesgo alto no es motivo para bloquearlo: se implementa y se avisa del riesgo en el resumen.

## Revisión
- Máximo 2 vueltas de corrección. Si sigue en CAMBIOS NECESARIOS, se bloquea el ticket.

## Ante dudas
- Ticket ambiguo, contrario a la misión o que exige romper un límite que el propio ticket no autoriza: no se implementa; se termina como `bloqueado` con el motivo.
- Duda menor y reversible: se elige la opción más conservadora y se anota en el resumen.
- Nada de acciones irreversibles ni externas no pedidas.
- Única publicación externa autorizada (ARQ-335): el Worker `redaccion` publica piezas de BOLO en su Instagram, solo con verificador determinista, juez con rúbrica, tope diario y semanal, interruptor de emergencia y aviso por Telegram.
  - Empieza en modo `aprobacion`: una persona aprueba cada pieza. Solo una persona lo cambia a `veto` (se publica si nadie veta en plazo), tras dos semanas sin errores de datos.
  - Quien ejecuta un ticket lo construye y lo prueba simulado: no publica, no usa las credenciales ni cambia el modo.

## Niveles de autonomía (`autonomia` en `config/proyecto.json`)
| Nivel | Significado |
|---|---|
| 0 | Solo propone (plan, sin PR) |
| 1 | PR para que lo fusione una persona |
| 2 | Auto-merge solo si el riesgo es bajo |
| 3 | Auto-merge salvo riesgo alto |

El nivel decide quién fusiona (ver «Puerta de revisión por riesgo»); con nivel 0 también se implementa y se abre el PR.

## Puerta de revisión por riesgo
El despachador clasifica cada PR antes de fusionar (`scripts/riesgo.py`) y lo etiqueta `riesgo-bajo|medio|alto` en el PR y en Jira.

| Riesgo | Cuándo | Quién fusiona |
|---|---|---|
| Alto | Toca `.github/`, `scripts/`, guía o configuración de la factoría, secretos, datos de usuario, dependencias o puerta de CI; más de 600 líneas; validación fallida; el revisor no aprueba; diff ilegible | Siempre una persona |
| Medio | Más de 150 líneas, binarios, talla distinta de XS/S o sin aprobación explícita del revisor | Solo autónomo con autonomía 3 y validación de aceptación superada |
| Bajo | El resto | Autónomo con autonomía 2 o 3 |

- Los E2E forman parte del check requerido `tests`, que la fusión exige siempre. `notas/` no cuenta.
- `proyectos[].rutas_riesgo_alto` en `config/proyecto.json` añade patrones; no puede quitar los fijos.
- Si espera a una persona: etiqueta `revision-humana`, PR abierto, ticket en «En revisión» con aviso. Se fusiona (o cierra) y se cierra el ticket a mano; puede haber que resolver el conflicto de `VERSION`.
- Con esto la autonomía deja de ser declarativa para la fusión: con nivel 0 o 1 nunca se fusiona solo.

### Permiso de fusión automática (`fusion_automatica`, ARQ-321)
Autorizado por una persona el 25/12/2026. Apagado por defecto; encendido solo en ARQ. Con él, y autonomía 2 o 3, el despachador fusiona también un PR de riesgo medio o alto si **no** toca nada reservado y se cumple todo: checks requeridos en verde (incluido `tests`), revisor interno APROBADO, `revision-claude` aprobada y validación de aceptación «ok». Si falta algo, el diff pasa de 600 líneas o no se puede leer, espera a una persona. En esos proyectos esta sección manda sobre «Nunca se fusiona solo».

**Reservado** (siempre una persona, sea cual sea el riesgo): `.github/`, `.claude/`, `.codex/`, `.opencode/`; reglas, misión, `config/`, `CLAUDE.md` y `AGENTS.md`; secretos y permisos; la propia puerta (`riesgo.py` y sus tests, `despachador.py`, `revision_opencode.py`, `revisar_claude.py`, `acciones_oficina.py`, `validador.py`, `config_proyecto.py`, configuración de tests y publicación); dinero (gasto, tarifas, topes); publicación en redes; dependencias; migraciones y borrado de datos (incluido quitar líneas o ficheros en `data/`, `datos/`, CSV, JSONL y bases de datos); y `rutas_riesgo_alto` del proyecto. La lista exacta está en `scripts/riesgo.py`.

## Lecciones de la factoría

- Si un test falla igual en origin/main, no gastes en él las vueltas de corrección del ticket: anótalo como fallo previo, con la evidencia, para tratarlo en un ticket aparte. (ARQ-241)

- En la validación de aceptación, un escenario que requiera un modelo o servicio real no permitido y no muestre defectos se marca «no verificable» (pendiente de revisión humana y visible en el PR), no «fallo», y por sí solo no lanza reintentos ni bloquea el ticket. (ARQ-102)

- En la validación de aceptación, un escenario que no pueda ejecutarse sin un modelo o servicio real no permitido, y sin defecto observado, se marca «no verificable» (pendiente de una persona, visible en el PR), no «fallo», y no dispara por sí solo correcciones ni bloqueo. (ARQ-102)

- Si todos los escenarios de aceptación fallidos son «No comprobable» por requerir fusión, un PR real u otro repo, no se relanza al programador: se anotan como comprobación posterior y el PR pasa a una persona. (ARQ-255)

- Al retomar una rama conservada, integra main antes de revisar y juzga solo los cambios desde el ancestro común; no declares «corregido» sin un commit nuevo: si no hay nada que cambiar, dilo y explica por qué. (ARQ-237)

- Validación de aceptación: lo listado en «Fuera de alcance» no genera escenarios; un «No comprobado» por esa exclusión nunca cuenta como fallo ni lanza reintentos del programador. (ARQ-295)

- Validación de aceptación: crea escenarios solo a partir de los criterios de aceptación vigentes; nada listado en «Fuera de alcance» es un escenario ni puede dar fallo, bloqueo o reintento, y «no comprobable» por estar excluido se anota solo como pendiente. (ARQ-295)

- Antes de gastar en corregir un fallo de validación, comprueba que el escenario corresponde a un criterio de aceptación vigente; si está fuera de alcance o es posterior a la fusión, no lances la corrección y déjalo como pendiente para una persona. (ARQ-295)

- Validación de aceptación: genera los escenarios desde la descripción vigente del ticket; lo declarado fuera de alcance o posterior a la fusión se anota como pendiente y nunca cuenta como escenario fallido. (ARQ-295)

- Al bloquear un ticket por validación de aceptación, adjunta por cada escenario fallido su nombre, resultado esperado, resultado obtenido y el commit validado, sin secretos ni datos del producto. (ARQ-102)

- Antes de reintentar un ticket bloqueado, comprueba que su registro de ejecución incompleta corresponde al worktree actual; si no, archívalo (sin borrarlo) y anota el motivo del fallo original. (ARQ-236)

- Antes de reintentar un ticket desbloqueado, si su registro de ejecución incompleta no corresponde al worktree actual, archívalo (sin borrarlo) e inicia una ejecución limpia en vez de volver a bloquear. (ARQ-131)

- Si la validación de aceptación falla, el motivo del bloqueo debe incluir el nombre de cada escenario fallido, el resultado esperado y el obtenido, sin datos sensibles, para que pueda corregirse y analizarse. (ARQ-250)

- Si el ticket trocea o mueve un fichero existente, antes de dar el trabajo por terminado haz `git fetch`, integra origin/main, traslada a los ficheros nuevos lo que main haya cambiado en el original y repite las pruebas. (ARQ-274)

- Confirma cada checkpoint (planificada, implementada, revisada, completada) en una llamada propia y en orden, y confirma «revisada» solo después de ejecutar la revisión del diff por separado; nunca agrupes dos checkpoints en un mismo comando. (ARQ-178)

- Antes de confirmar el checkpoint final, integra origin/main en la rama, resuelve en la propia sesión los conflictos que aparezcan y vuelve a pasar los tests, para que el bloqueo por conflicto no llegue a la fase de publicación. (ARQ-100)

- Antes de entregar, rebasa la rama sobre la base actual de main y confirma que el diff solo contiene cambios del ticket, sin revertir trabajo ajeno ni dejar el PR en conflicto, porque un PR en conflicto no lanza el CI. (ARQ-46)

- Aunque la talla sea XS y se omitan los subagentes, escribe siempre en estado.json el checkpoint de cada fase (planificador, programador, revisor) antes de terminar; sin ellos el despachador bloquea el ticket. (ARQ-124)

- Si el revisor pide cambios, tras la corrección se debe repetir la revisión una vez más antes de cerrar, y si el criterio de aceptación exige una prueba real (p. ej. matar el proceso), el ticket no se da por completo hasta ejecutarla o dejarla anotada como pendiente explícito. (ARQ-100)

- Si el criterio de «hecho» exige crear tickets u otras acciones que el agente no puede hacer, lista esos tickets en el resultado estructurado para que el orquestador los cree, y confirma todas las fases de la sesión igualmente. (ARQ-46)

- Si al empezar el trabajo ya está commiteado por una ejecución anterior, no lo repitas, pero registra igualmente cada checkpoint de fase (implementación, revisión, cierre) antes de terminar; y comprueba que el diff no borre código ni docs ajenos al ticket. (ARQ-221)
