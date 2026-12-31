# Publicación

La web oficial está en Cloudflare Workers: https://poc-conversor.agentes-lab.workers.dev. La publica **GitHub Actions** con `.github/workflows/publicar.yml`: en cada push a `main` cuya `VERSION` todavía no tiene release, pasa los tests (reutiliza `ci.yml`), monta `dist/` con `examples/conversor-temperaturas/scripts/montar-dist.sh`, despliega con `wrangler` en el environment `produccion` y **después** crea el tag y la GitHub Release `vX.Y.Z` (el tag significa «desplegado»). La release es idempotente: un re-run no falla. El despachador ya no despliega este repo: espera a que termine ese run.

- **Relanzar** una publicación fallida: `gh run rerun <id>`, o `gh workflow run publicar.yml -f forzar=true` (*Actions → Publicar → Run workflow* con «forzar»), que despliega aunque la release ya exista.
- `examples/conversor-temperaturas/scripts/publicar.sh` (tests + `montar-dist.sh` + `wrangler deploy`) queda para el **despliegue manual** desde el Mac (requiere `npx wrangler login`). El Mac ya no necesita `wrangler login` para ARQ.
- **Un solo camino de despliegue** (el despachador mira el `main` fusionado): 1) si hay `publicar.yml`, espera a su run; 2) si no, pero `ci.yml` tiene un job `deploy`, crea él el tag y la release y espera a que el run de `ci.yml` termine con ese job en verde (sin ejecutar scripts); 3) si no hay ninguno, crea tag y release y ejecuta `scripts/publish.sh` (o `scripts/publicar.sh` si no existe) desde el Mac. BOLO usa el camino 3 hasta que tenga un job `deploy`.
- La versión de `wrangler` está fijada en `WRANGLER_VERSION` dentro de `publicar.yml`. Dependabot no la actualiza: es mantenimiento manual.
- `concurrency: produccion` (en el job `publicar`, no en todo el workflow) evita dos despliegues a la vez. Al estar en el job, los pushes a `main` sin release (cuyo job `publicar` se salta) no ocupan el grupo ni cancelan un despliegue pendiente. Aun así, GitHub solo guarda **un** job pendiente por grupo: con tres despliegues seguidos, el del medio se cancela. El despachador lo verá como fallo y bloqueará el ticket; se relanza con `workflow_dispatch` y `forzar`.

## La versión se asigna tras la fusión (ARQ-322)

En los proyectos con `publicar.yml`, la rama del ticket **no toca `VERSION`**: dos PR abiertos no chocan por ella. Tras fusionar, el despachador abre un PR `version/CLAVE-N-<sha>` que solo cambia `VERSION` (parche para Bug, menor el resto), lo fusiona cuando pasan los checks y espera a `publicar.yml`; el ticket queda con esa versión. También lo hace la conciliación cuando una persona fusionó el PR. Detalle: `docs/adr/ADR-322-version-tras-la-fusion.md`.

## Una versión por merge (ARQ-256)

Para los proyectos sin `publicar.yml` (su PR sigue subiendo `VERSION`), los PR abiertos con el sistema anterior y el propio PR de versión. El despachador impide repetir número así:

- **Al calcular el número**: parte de la `VERSION` más alta entre `main` y los PR abiertos contra `main` (también los que esperan a una persona; los de forks no cuentan). Si no puede leer los PR, usa la de `main` y deja un aviso en el log.
- **Antes de fusionar** (antes de activar el auto-merge y en cada sondeo de la espera): si la `VERSION` de `origin/main` es igual o mayor que la del PR, o el tag `vX.Y.Z` ya existe, desactiva el auto-merge, integra `main`, recalcula el número desde `origin/main` (saltando tags usados), hace push a la misma rama **sin `--force`** y vuelve a esperar a `tests` (máx. 3 recálculos). Si no puede, el PR queda abierto esperando a una persona.
- **Tras fusionar**: si el tag `vX.Y.Z` apunta a otro commit o el commit anterior de `main` ya llevaba ese número (se comprueba antes y después de publicar), no lo reutiliza: bloquea el ticket con aviso. Hay que subir `VERSION` en un PR nuevo, publicar y cerrar el ticket a mano. Puede pasar porque el auto-merge de GitHub no es atómico con la comprobación.

## Puesta en marcha de la publicación (antes de fusionar)

1. Crear el environment `produccion` (*Settings → Environments*) limitado a la rama `main` (*Deployment branches: Selected branches → main*) con los secretos `CLOUDFLARE_API_TOKEN` (token con permiso *Workers Scripts: Edit*) y `CLOUDFLARE_ACCOUNT_ID`, por ejemplo con `gh secret set CLOUDFLARE_API_TOKEN --env produccion` y `gh secret set CLOUDFLARE_ACCOUNT_ID --env produccion`.
2. Permitir que el `GITHUB_TOKEN` cree releases: el job `publicar` pide `contents: write`. Si algún día hay una ruleset para los tags `v*`, hay que darle bypass a GitHub Actions.
3. **Solo entonces**, fusionar. Sin el environment y sus secretos, el primer push con una `VERSION` nueva fallaría en el despliegue y el despachador bloquearía el ticket (con el código ya en `main`).
4. **Ojo con el propio ARQ-6.** El despachador que esté corriendo en el Mac es el código anterior. Si es él quien publica este ticket, se publicará dos veces a la vez: desde el Mac (tag, `gh release create` y `publicar.sh`) y desde `publicar.yml`, que se dispara al fusionar. Es una carrera de una sola vez: en el workflow la release es idempotente, pero el `gh release create` del despachador viejo puede fallar si el workflow la crea antes, y entonces bloquearía el ticket. Conviene fusionar ARQ-6 a mano (con la etiqueta `bloqueado` para que el despachador no lo coja) o vigilar esa publicación y cerrar el ticket a mano si hace falta.

Puede existir además una copia estática del ejemplo en GitHub Pages, desde un repo aparte. **El despachador no la actualiza**: puede quedarse atrás.

## Responder a un PR en espera (ARQ-338)

Desde el propio PR: «Squash and merge» aprueba, `/cambios <texto>` pide correcciones y `/rechazar <motivo>` cierra el PR. El aviso llega cuando se puede fusionar. Detalle y cuentas autorizadas: [despachador.md](despachador.md#órdenes-en-los-pr-que-esperan-a-una-persona-arq-338).

## Releases de los PR fusionados a mano (autonomía 1, ARQ-261)

Con autonomía 1 la persona solo fusiona el PR. En la siguiente pasada el despachador lee `VERSION` en el commit de fusión y, si no existe la etiqueta `vX.Y.Z` en el remoto, ejecuta `gh release create vX.Y.Z --target <sha> --generate-notes`, con `--notes-start-tag` en la etiqueta anterior (y `--latest=false` si ya hay una superior).

- El destino es el último commit de `main` (first-parent) que lleva esa versión: varios PR con la misma versión dan una sola release.
- Si la etiqueta ya existe no hace nada; los PR cerrados sin fusionar no etiquetan.
- No despliega ni toca producción (eso lo hace `ci.yml`). No se aplica a repos con `publicar.yml` o `publicacion: actions`.
- Si falla, el ticket sigue «En revisión» y se reintenta. Después se pone la fixVersion en Jira y se cierra.

## El PR de versión: revisión y esperas (ARQ-347)

- **Sin revisión de Claude.** Si un PR solo modifica `VERSION` (mismo modo, de un `X.Y.Z` a otro mayor y nada más), `revision-claude` termina en verde sin llamar a Claude y lo explica en el resumen del run. `tests` sigue siendo obligatorio. Lo decide `scripts/pr_solo_version.py` (ver [seguridad](seguridad.md)).
- **Un solo PR por merge.** Si la fusión no sale, el PR queda abierto sin auto-merge y la siguiente pasada lo reutiliza. Si el número ya está ocupado, se recalcula en ese mismo PR, sin `--force`.
- **Sin cuota de Claude.** La pasada anota la espera y relanza la revisión pasados 30 min y sin pausa por límite de uso vigente. No cuenta como fallo.
- **Otros fallos.** A los 3 por merge no se reintenta más y se avisa en el ticket. Para reintentar, resuelve la causa y borra `logs/versiones/CLAVE-N-<sha>.json`.

En un proyecto [añadido desde la Oficina](oficina-mac.md#añadir-un-proyecto-arq-352) el PR de versión no se fusiona solo: se avisa una vez en el ticket y espera a una persona, sin contar como fallo (ARQ-352).

Mientras tanto el ticket queda «En revisión», sin `bloqueado`. Cuando la versión sale, lo cierra la conciliación, que no espera al run de `publicar.yml`: si la publicación falla, se ve en Actions y se relanza a mano. Los proyectos sin `publicar.yml` no usan PR de versión.
