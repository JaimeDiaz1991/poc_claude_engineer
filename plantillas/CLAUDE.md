# {clave}

Responde siempre en español.

## Jira: la fuente de las demandas

Todo el trabajo sale de un ticket del proyecto `{clave}` ({sitio}). Se usa `jira` (jira-cli).
Estados esperados (transiciones): `Por hacer`, `En curso`, `In Review`, `Listo`.
La etiqueta `bloqueado` impide que el despachador coja un ticket.
Nunca muestres tokens ni los escribas en archivos, comentarios o commits.

## Tests

{tests}

## Reglas

- Cambios mínimos, con tests.
- El despachador aporta roles y prompts neutrales desde la factoría. Conserva aquí solo las reglas locales del proyecto; usa `MISSION.md` para alcance de dominio. No copies agentes ni checkpoints del motor.
- Si te lanza el despachador, sigue sus instrucciones: no hagas push, merge, despliegue ni cambies `VERSION`.
