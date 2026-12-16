# ADR ARQ-95: preview por PR como Worker propio

## Contexto
Cada PR necesita una URL que se borre al cerrarlo. BOLO usa un Durable Object (`MetricsDO`) y, según la documentación de Cloudflare que conozco (sin reverificar), las preview URLs de versiones no se generan para Workers con Durable Objects.

## Decisión
- Un Worker efímero por PR, `<worker>-pr-<n>`, borrado al cerrar el PR.
- URL derivada de `web` y del número de PR; `preview: true|false` en `proyecto.json`.
- El motor solo publica la URL si el check `preview` del PR está en verde.
- El despliegue toma la configuración de wrangler y el lockfile de la rama base, y del PR solo el código del Worker y el `dist/` ya construido sin secretos (`npm ci --ignore-scripts` en el job con token).

## Alternativas descartadas
- `wrangler versions upload --preview-alias`: no sirve con Durable Objects y la versión no se borra.
- Un entorno de preview compartido: los PRs se pisan.
- Leer la URL del comentario del PR: texto editable, más frágil que derivarla.

## Consecuencias
- Cada preview tiene sus propios contadores, vacíos; producción no se mezcla.
- Un cambio en `wrangler.jsonc` del PR no se refleja en su preview.
- Puede haber Workers huérfanos que haya que borrar a mano.
