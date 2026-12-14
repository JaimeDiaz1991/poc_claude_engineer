# ARQ-97: circuito cerrado con producción

**Objetivo:** que un fallo de producción abra un único Error en Jira y, si falla la prueba de humo tras desplegar, haga rollback del Worker y deje el ticket reabierto y avisado.

**search-first:** extender `despachador.py` (`api`, `comentar`, `ErrorPublicacion`) y adoptar `wrangler rollback` por `npx`; construir solo `scripts/senales.py` con stdlib. Ver `notas/adr-ARQ-97.md`.

## Pasos
1. `scripts/senales.py` (no importa el despachador; `api`, `abrir`, `ejecutar`, `dormir` y `ahora` se inyectan):
   - `sanear(texto)`: quita tokens y correos, acota a 2000 caracteres.
   - `firma(proyecto, origen, mensaje)`: hash corto, normalizando números, fechas, UUID y hex.
2. `abrir_ticket(senal, api)`:
   - Si hay un ticket del proyecto con etiqueta `firma-<hash>` y `statusCategory != Done`, devuelve su clave y no crea nada.
   - Tope diario: `SENALES_TOPE_DIA` (3), contando en Jira `labels = senal-auto AND created >= startOfDay()` en todos los proyectos configurados. Al llegar, solo log.
   - Si la búsqueda falla, no crea nada.
   - Crea un `Error` (`POST /rest/api/3/issue`, búsqueda en `/rest/api/3/search/jql`) con etiquetas `senal-auto` y `firma-<hash>`, y la evidencia saneada y marcada como dato no fiable.
3. `humo(url)`: 3 intentos con pausa. `ok` si 2xx con cuerpo; `fallo` si 4xx/5xx o cuerpo vacío; `inconcluso` si no hay respuesta (red del Mac), y en ese caso no hay rollback.
4. `rollback(carpeta, worker, motivo)`: `npx --yes wrangler@4.170.0 rollback [--name W] --message M --yes`, con `cwd=carpeta` y timeout. Devuelve éxito o el error saneado; no se reintenta.
5. `tras_despliegue(...)`: humo; si es `fallo`, rollback, ticket único y comentario en el ticket original (evidencia, resultado del rollback, clave del Error y aviso de que `main` sigue con el código malo). Un fallo de Jira no impide el rollback.
6. Enganche en `despachador.py`, al final de `_publicar_lo_fusionado`:
   - Solo si hay `web` y la publicación es de Worker (no `ninguna` ni `script`).
   - Worker y carpeta salen de `CONFIG_PROYECTO.proyectos[].cloudflare`; sin ellos, decide el `wrangler.jsonc` del repo.
   - Si el humo falla, lanza `ErrorPublicacion`: el manejo actual deja el ticket en «En curso» + `bloqueado`, sin fixVersion ni «Finalizada». Eso es el «reabrir».
   - `inconcluso`: comentario de aviso y se sigue.
7. Lectura periódica `revisar(...)`, llamada desde `main` junto a `recoger_huerfanos` (no en `--simular`), como mucho una vez por hora (marca en `LOGS`) y dentro de `try`:
   - Cloudflare GraphQL (`workersInvocationsAdaptive`, errores de la última hora por Worker). La firma es por Worker y estado, no por recuento. Sin `CLOUDFLARE_API_TOKEN`/`CLOUDFLARE_ACCOUNT_ID` se omite con log.
   - Buzón `LOGS/senales.jsonl` (`{"proyecto","origen","mensaje","evidencia"}`) para el scraper de BOLO y Soporte/Seguridad. Estos tickets nacen además con `bloqueado` (texto externo, riesgo de inyección de instrucciones). Las líneas que no se atiendan (tope o error) se conservan.
8. `docs/senales.md` breve: variables, formato del buzón, etiquetas y pendientes.

## Tests (`tests/test_senales.py`, sin red ni procesos reales)
- Firma estable ante números y fechas distintos; el saneado quita secretos.
- El mismo fallo dos veces crea un solo ticket; el tope diario se respeta; búsqueda fallida no crea.
- Humo `ok`, `fallo` e `inconcluso`.
- **Criterio de aceptación:** fallo simulado → un rollback, un ticket y comentario en el original; repetido, no duplica. Rollback fallido → queda escrito «rollback manual».
- Enganche: humo fallido lanza `ErrorPublicacion`; `ninguna` no comprueba nada.
- Buzón y analytics con respuestas simuladas.
- Los tests existentes de `publicar` no deben tocar red: fixture `autouse` en `tests/conftest.py` (crear o ampliar) que neutralice el enganche.

## Riesgos y pendientes (para el resumen)
- **Riesgo alto:** cambia el despachador.
- El Mac necesita `wrangler login` o un token para el rollback, y token con lectura de analytics. Sin comprobar.
- El scraper de BOLO (otro repo) aún no escribe en el buzón: pendiente.
- La publicación desde `publicar.yml` lanzada a mano no pasa por el humo (`.github/` no se toca).
- `wrangler rollback` vuelve a la versión anterior; el siguiente despliegue reintroduce el fallo si no se corrige `main`.
- Comprobar que `scripts/actualizar-runtime.sh` incluye el módulo nuevo.
- Que exista el tipo de incidencia `Error` en ARQ y BOLO no está comprobado; si la creación falla, log y comentario en el original.
