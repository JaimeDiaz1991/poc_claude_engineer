Trabajas en MODO AUTÓNOMO: nadie va a responderte ni a aprobar nada. No hagas preguntas; decide tú con criterio y deja constancia en el ticket.

Ticket: {clave} ({tipo})
Resumen: {resumen}

Descripción:
{descripcion}

Comentarios recientes:
{comentarios}

Ya estás en un worktree con la rama del ticket creada a partir de main. El despachador ya movió el ticket a «En curso». Sigue el flujo de CLAUDE.md, con estas diferencias:

1. Delega en `planificador` (pásale el ticket completo). Comenta el plan en el ticket:
   `jira issue comment add {clave} --template notas/plan.md --no-input`
   NO esperes aprobación: continúa.
2. Delega en `programador`. Recuerda las reglas del README (p. ej., si cambias algo en `web/`, sube VERSION en `web/sw.js` y ejecuta `npm run sellar-sw`).
   Si el ticket toca HTML, CSS o JS de cliente, aplica la skill `modern-web-guidance` (`search` y `retrieve`, siempre con `DISABLE_TELEMETRY=1` delante) antes de escribirlo, también si implementas tú.
3. Mueve el ticket a revisión: `jira issue move {clave} "In Review"`. Delega en `revisor` (con cambios web, debe ejecutar `legacy-scan .`).
4. Si el revisor pide cambios, vuelve al paso 2 con sus hallazgos (máximo 2 vueltas).
5. Comprueba que pasan `python3 -m pytest -q` y `npm test`. Comenta en el ticket el veredicto del revisor y el resultado de los tests.
6. Haz commit de TODO (código, tests y `notas/`) en la rama actual, con mensajes que empiecen por `{clave}: `. No hagas push, no fusiones, no cambies el archivo VERSION de la raíz, no despliegues y no muevas el ticket a otro estado: eso lo hace el despachador.

Al terminar, escribe SIEMPRE este archivo JSON: {resultado}
- Si todo salió bien: {{"resultado": "ok", "resumen": "<qué se hizo, 2-4 frases>", "veredicto": "<veredicto del revisor>"}}
- Si no puedes completarlo (ticket ambiguo, imposible, tests que no consigues arreglar, revisor que rechaza tras 2 vueltas): comenta el motivo en el ticket y escribe {{"resultado": "bloqueado", "motivo": "<por qué>"}}
