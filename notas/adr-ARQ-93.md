# ADR ARQ-93: definición de «listo» por etiquetas y spec en comentario

**Contexto.** El despachador construye cualquier ticket con talla. Hace falta una puerta de especificación con aprobación humana, sin un subagente nuevo.

**Decisión.**
- «Listo» es una comprobación textual de criterios de aceptación en la descripción, o la etiqueta `spec-ok`.
- La spec propuesta vive en un comentario marcado `📝 Spec propuesta`; el estado va en las etiquetas `spec-propuesta` y `spec-ok`. La descripción original no se modifica.
- El refinado es una ejecución XS del agente principal con la skill `refinar-spec`, inyectada por el despachador; solo el despachador escribe en Jira.
- Campo nuevo por proyecto en `proyecto.json`: `spec_xs_sin_aprobacion` (defecto `false`).

**Alternativas descartadas.**
- Reescribir la descripción: pisa el texto humano.
- Juzgar la calidad con un modelo en cada pasada: coste y resultados no deterministas.
- Estado o campo nuevo en Jira: exige configurar cada tablero.
- Subagente refinador: el ticket lo excluye.

**Consecuencias.** Los tickets vagos esperan a una persona. Las etiquetas y la marca pasan a ser un contrato que no debe renombrarse sin migrar tickets. La spec depende de un comentario editable.
