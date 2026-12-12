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

El nivel es por ahora declarativo: no cambia el flujo (con nivel 0 también se implementa).
