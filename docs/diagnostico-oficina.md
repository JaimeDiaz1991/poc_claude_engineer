# Diagnóstico de Estado de la Oficina: Cola Vacía vs. Bloqueo de OpenCode

Esta guía está dirigida a usuarios que operan en macOS y necesitan distinguir si la falta de tickets pendientes se debe a una cola vacía o a un estado de bloqueo por el revisor de OpenCode.

## Comandos de Consulta Operacionales (Mac)

Para obtener una visión del estado de los tickets, utiliza los siguientes comandos del despachador:
1. **Ver pendientes:** `scripts/despachador-control.sh jira issue list --plain -s "To Do"`
2. **Revisar un ticket:** `scripts/despachador-control.sh jira issue view CLAVE-N --plain --comments 5`

*Nota: Asegúrate de que `jira-cli` está configurado y, si falla la autenticación, usa `export JIRA_API_TOKEN="$(security find-generic-password -s jira-cli -w)" && jira ...`*

## Distinción de Estados

**1. Cola Vacía (Estado Normal):**
*   El comando `jira issue list --plain -s "To Do"` no devuelve ningún ticket.
*   Esto significa que no hay tareas en estado "To Do" en ningún proyecto. La oficina está completa por ahora.
*   **Acción:** Verificar si se deben crear nuevos tickets.

**2. Bloqueo de OpenCode (Estado Anómalo):**
*   El ticket existe, pero está etiquetado con `bloqueado`.
*   El comando `jira issue list` muestra el ticket, pero la descripción incluye la etiqueta `bloqueado` y/o tiene un enlace de bloqueo (`is blocked by`).
*   **Acción:** Consultar el log del agente (`scripts/despachador.py` o el log del worktree) para entender el motivo del bloqueo.

## Pasos antes de reintentar (Prevención de Duplicación de PR)

1. **Revisar Jira:** Verificar que el ticket esté etiquetado como `bloqueado` y revisar los comentarios para entender la causa.
2. **Revisar GitHub:** Consultar la URL del PR y el estado del CI (en `.github/workflows/ci.yml`) para ver si el chequeo `tests` ha fallado.
3. **Revisar Agente:** Revisar el log del agente para confirmar la causa (ej. error de integración, rechazo del planificador).

**Importante:** Nunca reintentar sin entender la causa. Si el PR está abierto, no duplicar tareas; resolver el bloqueo existente o solicitar cambios al revisor.

Skills usadas: search-first