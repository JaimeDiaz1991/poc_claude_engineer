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

- Confirma cada checkpoint (planificada, implementada, revisada, completada) en una llamada propia y en orden, y confirma «revisada» solo después de ejecutar la revisión del diff por separado; nunca agrupes dos checkpoints en un mismo comando. (ARQ-178)

- Antes de confirmar el checkpoint final, integra origin/main en la rama, resuelve en la propia sesión los conflictos que aparezcan y vuelve a pasar los tests, para que el bloqueo por conflicto no llegue a la fase de publicación. (ARQ-100)

- Antes de entregar, rebasa la rama sobre la base actual de main y confirma que el diff solo contiene cambios del ticket, sin revertir trabajo ajeno ni dejar el PR en conflicto, porque un PR en conflicto no lanza el CI. (ARQ-46)

- Aunque la talla sea XS y se omitan los subagentes, escribe siempre en estado.json el checkpoint de cada fase (planificador, programador, revisor) antes de terminar; sin ellos el despachador bloquea el ticket. (ARQ-124)

- Si el revisor pide cambios, tras la corrección se debe repetir la revisión una vez más antes de cerrar, y si el criterio de aceptación exige una prueba real (p. ej. matar el proceso), el ticket no se da por completo hasta ejecutarla o dejarla anotada como pendiente explícito. (ARQ-100)

- Si el criterio de «hecho» exige crear tickets u otras acciones que el agente no puede hacer, lista esos tickets en el resultado estructurado para que el orquestador los cree, y confirma todas las fases de la sesión igualmente. (ARQ-46)

- Si al empezar el trabajo ya está commiteado por una ejecución anterior, no lo repitas, pero registra igualmente cada checkpoint de fase (implementación, revisión, cierre) antes de terminar; y comprueba que el diff no borre código ni docs ajenos al ticket. (ARQ-221)
