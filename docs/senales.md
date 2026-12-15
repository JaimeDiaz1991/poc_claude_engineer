# Señales de producción y rollback (ARQ-97)

Código en `scripts/senales.py`.

- **Tras publicar** un Worker, el despachador hace una prueba de humo sobre `web`. Si falla: rollback del Worker, un Error en Jira, comentario en el ticket original y el ticket queda «En curso» + `bloqueado`. Sin respuesta (red) no hay rollback.
- **Cada hora** como mucho se leen los errores de Cloudflare y el buzón.

- **Scraper de BOLO**: es el workflow `recomprobar-entradas.yml`; si su última ejecución falla, se abre un Error en BOLO.
- **`publicar.yml` lanzado a mano**: el despachador lo detecta en su siguiente pasada (ejecuciones de las últimas 24 h), hace la prueba de humo y, si falla, rollback y Error. Requiere `gh` autenticado y que el despachador esté activo.

## Variables

- `CLOUDFLARE_API_TOKEN` (lectura de analítica; para el rollback, permiso de Workers) y `CLOUDFLARE_ACCOUNT_ID`. El rollback también vale con la sesión iniciada de Wrangler.
- `SENALES_TOPE_DIA`: tickets automáticos al día (3).

## Buzón

`logs/senales.jsonl`, una línea JSON por señal: `{"proyecto","origen","mensaje","evidencia"}`. Sus tickets nacen `bloqueado` (texto externo): revísalos antes de quitar la etiqueta.

## Etiquetas

`senal-auto` (cuenta para el tope) y `firma-<hash>` (evita duplicados mientras el ticket no esté terminado).

## Pendientes

- El rollback no revierte `main`.
