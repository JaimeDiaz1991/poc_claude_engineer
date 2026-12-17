# Diagnóstico de estado de la oficina

Esta guía está dirigida a usuarios de Mac que operan el motor de desarrollo agéntico. Permite distinguir entre una cola vacía y un ticket bloqueado sin modificar el servicio.

## 1. Consultar estado de tickets
Utiliza `jira` para listar tareas pendientes:
`jira issue list --plain -s "To Do"`

Si no hay salida, la cola de tareas está vacía (no hay candidatos para el despachador).

## 2. Distinguir Bloqueo de OpenCode
Un ticket está bloqueado por el revisor de OpenCode si:
1. El ticket tiene la etiqueta `bloqueado`.
2. El ticket tiene enlaces «is blocked by» a tickets sin terminar.
3. El despachador ha devuelto el ticket a «Tareas por hacer» con una etiqueta `bloqueado` y un comentario de motivo.
4. Revisa los comentarios del ticket (`jira issue view CLAVE-N --plain --comments 5`) para ver el veredicto del revisor.

## 3. Dónde consultar el log del agente
Para rastrear el proceso del despachador, utiliza el script de control:
`scripts/despachador-control.sh`

## 4. Pasos antes de reintentar
Antes de reintentar, verifica:
* **Jira:** Estado, comentarios y etiquetas.
* **GitHub:** Estado del PR (¿está abierto?), y si el CI falló.
* **Despachador:** Revisa el log con `scripts/despachador-control.sh`.
No dupliques una PR.

**Nota:** El despachador solo funciona con tareas en «Tareas por hacer» sin la etiqueta `bloqueado`.