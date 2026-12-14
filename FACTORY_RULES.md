# Reglas de la factoría

Límites estrictos cuando los agentes trabajan con autonomía, comunes a todos los proyectos. Mandan sobre el ticket. El contexto habitual va en `CLAUDE.md`/`AGENTS.md`.

## Ficheros que no se tocan (salvo que el ticket lo pida expresamente)
- `MISSION.md`, `docs/misiones/`, `FACTORY_RULES.md` y `config/proyecto.json`.
- `.github/`, `VERSION`, secretos y ficheros `.env*`.
- Umbrales de CI, cobertura y presupuestos de tamaño o rendimiento.

## Nunca se fusiona solo (riesgo alto)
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
