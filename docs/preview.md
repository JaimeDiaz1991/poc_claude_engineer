# Preview por PR y E2E de recorrido

Con `"preview": true` en `config/proyecto.json` (exige `web` = `https://<worker>.<subdominio>.workers.dev`), el
despachador comenta en Jira la URL `https://<worker>-pr-<n>.<subdominio>.workers.dev` cuando el check `preview`
del PR está en verde. El motor no despliega nada: lo hace el workflow del repo del producto.

El validador de aceptación recibe esa URL: tras abrir el PR, si la validación previa pasó, el despachador espera
(hasta 10 min) al check `preview` y la repite contra la preview. Un fallo deja el PR abierto y bloquea el ticket; sin
preview o sin veredicto se mantiene el resultado anterior. Si el commit validado no tiene `.github/workflows/preview.yml`,
no se espera y el log lo dice. La repetición consume presupuesto del ticket.

## Adopción (BOLO)

1. Copiar `docs/plantillas/preview/preview.yml` a `.github/workflows/preview.yml` y ajustar `WORKER` y `URL`.
2. Copiar `playwright.preview.config.js` a la raíz y `recorridos.spec.js` a `e2e-preview/`; verificar los selectores
   contra la primera preview (no están verificados).
3. Crear el environment `preview` con `CLOUDFLARE_API_TOKEN` y `CLOUDFLARE_ACCOUNT_ID` (lo hace el usuario). No limitarlo
   a `main`: los PRs se ejecutan sobre `refs/pull/N/merge`.
4. Exigir en la ruleset los checks `build`, `preview` y `e2e` (si `build` falla, los otros dos quedan saltados y GitHub
   los da por superados). Sin exigirlos, el PR puede fusionarse antes de que termine la
   preview y la URL no llega a Jira.
5. Marcar `noindex` en los hosts `-pr-` (la preview es pública).

## Permisos del token

El token necesita editar Workers Scripts en la cuenta. Usar uno distinto del de producción para poder revocarlo por
separado; el permiso es de cuenta, así que también podría tocar el Worker de producción.

## Estado y aislamiento

- Cada preview es un Worker propio: su Durable Object (`MetricsDO`) nace vacío y no escribe en producción.
- Si el producto añade KV, D1, R2, colas o rutas, la configuración apunta a los **recursos de producción**: antes de
  usar la preview hay que darle recursos propios o quitarlos. Los cron triggers de la configuración también se
  desplegarían en la preview: desactivarlos (p. ej. con un entorno de wrangler sin `crons`). Hoy BOLO no declara
  KV, D1, R2 ni crons.
- Los secretos del Worker de producción no se copian: lo que dependa de ellos no funciona en la preview.
- La configuración de wrangler y las dependencias salen de la rama base: un PR que las cambie (o añada una
  dependencia al Worker) no se refleja en su preview o falla al desplegar.

## Riesgos

- El workflow de `pull_request` se lee del propio PR: quien puede subir ramas al repo puede modificarlo y usar los
  secretos de `preview`. Los forks y Dependabot quedan excluidos. Exigir revisores en el environment lo mitiga.
- «Capturas en el PR»: se entrega como enlace al artefacto `preview-e2e` (14 días), no como imágenes incrustadas.
- El número de Workers por cuenta está limitado por el plan (límite sin verificar aquí).

## Limpieza manual

Pueden quedar Workers huérfanos (PR cerrado con `GITHUB_TOKEN`, PR con conflictos, borrado fallido). Listarlos en el
panel de Cloudflare y borrar ahí los que tengan la forma `<worker>-pr-<n>`.
