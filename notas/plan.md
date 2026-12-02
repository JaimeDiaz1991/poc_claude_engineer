# Plan CONV-6: GitHub Actions 2/4, release y despliegue en Cloudflare desde Actions

Base: `notas/plan-conv5-fase2.md` (la fase 2 del plan conjunto de CONV-5), con las correcciones
del orquestador y las de este plan, que se indican con **[corrección]**.

## Objetivo

Que un push a `main` con una `VERSION` no publicada todavía pase los tests y despliegue en
Cloudflare Workers con el environment `produccion` y que **después** cree el tag y la GitHub
Release `vX.Y.Z`. Todo ello desde un workflow. El despachador deja de desplegar en los repos que
tengan ese workflow y espera a que termine. En los repos que no lo tienen (BOLO) sigue igual.

## Decisiones

| # | Decisión | Motivo |
|---|---|---|
| D1 | **Camino por repo** [corrección]. `publica_en_actions(ruta) -> bool` es True si existe `ruta/.github/workflows/publicar.yml`. Se evalúa **sobre el `origin/main` fusionado** (después de `git checkout --detach origin/main`). | BOLO no tiene `publicar.yml` y sigue con `publicar.sh`. |
| D2 | **Se mantiene `push: branches: [main]` en `ci.yml`** [corrección: el plan de CONV-5 lo quitaba]. | `publicar.yml` solo ejecuta tests cuando hay algo que publicar. Sin `push: main` en `ci.yml`, los pushes a `main` sin cambio de `VERSION` (Dependabot, fusiones manuales) se quedarían sin CI. El coste es ejecutar los tests dos veces (1 o 2 min) solo en los commits de release. Así cada workflow tiene una sola responsabilidad: `ci.yml` es el CI y `publicar.yml` es el despliegue. |
| D3 | **Despliegue con `npx --yes wrangler@<versión exacta> deploy`** y `actions/setup-node` (ya fijado por SHA en `ci.yml`). **No se usa `cloudflare/wrangler-action`** [corrección]. | Es una acción de terceros menos en un job con secretos de producción, y no hay que adivinar un SHA. La versión exacta la obtiene el programador con `npm view wrangler@4 version` y la fija en `env: WRANGLER_VERSION`. Si no hay red, se usa la `4.x.y` más reciente que conozca y se deja anotada como duda. |
| D4 | **Qué cuenta como «hay que publicar»** [corrección]: no existe la release `v$V` (`gh release view "v$V"` falla), o se ha lanzado con `workflow_dispatch` y `forzar=true`. | La condición es idempotente y resiste re-runs y squash, sin depender de un diff de `VERSION`. |
| D5 | **Release idempotente.** Si `gh release view "v$V"` existe, no se crea y se anota en el *Summary*. Si no, `gh release create "v$V" --target "$GITHUB_SHA" --title "v$V" --generate-notes`, que crea también el tag. | Un re-run, o `forzar`, no falla. |
| D6 | **Orden: tests → deploy → release.** | El tag significa «desplegado». |
| D7 | **`forzar` ya no significa «sin tag»** [corrección]: con la release idempotente, `forzar` solo obliga a desplegar aunque la release exista. | Simplifica: un único camino. |

## Archivos

| Archivo | Acción |
|---|---|
| `scripts/montar-dist.sh` | Nuevo. Bash, con permiso `+x` en git (`git update-index --chmod=+x`). |
| `scripts/publicar.sh` | Su paso 2 pasa a usar `montar-dist.sh`. Comentario: «despliegue manual / repos sin publicar.yml; lo normal es .github/workflows/publicar.yml». |
| `.github/workflows/publicar.yml` | Nuevo. |
| `.github/workflows/ci.yml` | Solo se actualiza el comentario de cabecera (la publicación ya la hace `publicar.yml`). **Se mantiene `push: main`** (D2). |
| `scripts/despachador.py` | Camino nuevo y camino antiguo, `ErrorPublicacion` y `bloquear` sin devolver el ticket. |
| `tests/test_montar_dist.py` | Nuevo. |
| `tests/test_workflow_publicar.py` | Nuevo. Validación textual del YAML, sin PyYAML. |
| `tests/test_despachador.py` | Tests nuevos; los existentes deben seguir pasando. |
| `README.md`, `CLAUDE.md` | Documentación del nuevo flujo. |

**No se tocan** `web/` (exigiría subir la `VERSION` de `web/sw.js`), el archivo `VERSION` de la raíz ni `wrangler.jsonc`.

## Pasos

1. **`scripts/montar-dist.sh [DESTINO]`** (por defecto `dist`)
   - `#!/usr/bin/env bash` y `set -euo pipefail`.
   - Calcula la raíz del repo con `$(cd "$(dirname "$0")/.." && pwd)`.
   - Un `DESTINO` relativo se interpreta respecto a la raíz del repo.
   - Se niega a seguir si `DESTINO` está vacío, es `/` o es la propia raíz del repo.
   - Después: `rm -rf "$DESTINO"`, `mkdir -p`, `cp -R "$RAIZ/web/." "$DESTINO/"` y `cp "$RAIZ/src/temperatura.py" "$DESTINO/"`.
   - Darle `chmod +x` y registrar el bit en git.
   - Se verifica con `./scripts/montar-dist.sh /tmp/x`: aparecen `index.html`, `sw.js` y `temperatura.py`.
2. **`scripts/publicar.sh`**: sustituir las tres líneas del paso 2 por `"$(dirname "$0")/montar-dist.sh"` (o `./scripts/montar-dist.sh`, porque el script ya hace `cd` a la raíz). Sigue siendo zsh y sigue ejecutando antes los tests.
3. **`.github/workflows/publicar.yml`** (`name: Publicar`)
   - Eventos:
     - `on: push: branches: [main]`.
     - `workflow_dispatch` con `inputs.forzar` (`type: boolean`, `default: false`).
     - **Ningún** `pull_request` ni `pull_request_target`.
   - Cabecera del workflow:
     - `permissions: contents: read` a nivel de workflow.
     - `concurrency: { group: produccion, cancel-in-progress: false }`.
   - Job **`comprobar`** (`timeout-minutes: 5`, `permissions: contents: read`):
     - `actions/checkout` (mismo SHA que en `ci.yml`) con `persist-credentials: false`.
     - Paso con `env: GH_TOKEN: ${{ github.token }}` y `FORZAR: ${{ inputs.forzar }}`:
       - lee `V=$(tr -d '[:space:]' < VERSION)`;
       - valida `^[0-9]+\.[0-9]+\.[0-9]+$` (si no cumple, falla);
       - `publicar=true` si `gh release view "v$V"` falla o si `FORZAR == true`.
     - Escribe `version` y `publicar` en `$GITHUB_OUTPUT`.
     - **No** se interpola `${{ }}` dentro de `run:`: todo pasa por `env`.
   - Job **`tests`**:
     - `needs: comprobar`, `if: needs.comprobar.outputs.publicar == 'true'`.
     - `uses: ./.github/workflows/ci.yml` y `permissions: contents: read`.
     - **Sin `secrets: inherit`**: los tests no ven los secretos.
   - Job **`publicar`**:
     - `needs: [comprobar, tests]`.
     - `if: needs.comprobar.outputs.publicar == 'true' && github.ref == 'refs/heads/main'`.
     - `runs-on: ubuntu-latest`, `timeout-minutes: 15`, `permissions: contents: write`.
     - `environment: { name: produccion, url: https://poc-conversor.agentes-lab.workers.dev }`.
     - Pasos:
       1. `actions/checkout` con `ref: ${{ github.sha }}` y `persist-credentials: false`.
       2. `actions/setup-node` (mismo SHA que en `ci.yml`), con `node-version: "24"` y `package-manager-cache: false`.
       3. `./scripts/montar-dist.sh`.
       4. Desplegar: `npx --yes "wrangler@$WRANGLER_VERSION" deploy` con `env:` `CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}` y `CLOUDFLARE_ACCOUNT_ID: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}` (secretos **del environment**).
       5. Release idempotente (D5) con `GH_TOKEN: ${{ github.token }}` y `V: ${{ needs.comprobar.outputs.version }}` en `env`.
       6. Resumen en `$GITHUB_STEP_SUMMARY`, con `if: always()`: versión, SHA, URL y si la release se creó o ya existía.
   - Todas las acciones de terceros van fijadas por SHA completo, con la versión en un comentario. Se reutilizan los SHA de `ci.yml`.
4. **`ci.yml`**: actualizar el comentario de cabecera (la línea 4 dice que la publicación la hace el despachador) y explicar por qué se conserva `push: main` (D2). No cambia nada más.
5. **Despachador: refactorización sin cambio de comportamiento**
   - Extraer de `publicar()` el bloque `tag + release + publicar.sh` a `publicar_desde_el_mac(t, ruta, nueva, url_pr)`, idéntico al actual.
   - Se verifica con que los tests existentes de `TestPublicar` pasan sin tocarlos: su tmpdir no tiene `publicar.yml`, así que van por el camino antiguo.
6. **Despachador: funciones puras**
   - `publica_en_actions(ruta: Path) -> bool`.
   - `elegir_run(runs, sha) -> dict | None`: filtra `headSha == sha` y `event == "push"` y devuelve el de `createdAt` más reciente. Así se ignoran los `workflow_dispatch`.
   - `estado_run(run) -> "pendiente" | "ok" | "fallo"`: si `status != "completed"` es pendiente; si `conclusion == "success"` es ok; cualquier otra (`failure`, `cancelled`, `timed_out`, `skipped`, `startup_failure`, vacía…) es fallo.
7. **Despachador: `esperar_publicacion(sha, version, cwd, *, ejecutar=None, dormir=None, reloj=None) -> str`** (devuelve la URL del run)
   - Constantes:
     - `WORKFLOW_PUBLICAR = "publicar.yml"`;
     - `ESPERA_APARICION_PUBLICACION = 3 * 60`;
     - `TIEMPO_MAX_PUBLICACION = 30 * 60`.
   - Sondea con `gh run list --workflow publicar.yml --commit SHA --json databaseId,headSha,event,status,conclusion,createdAt,url` y lee la respuesta con `_leer_json`. Un error puntual de gh se registra y se reintenta.
   - Si el run no aparece en 3 min, o no termina en 30 min, lanza `ErrorPublicacion`.
   - Si `estado_run` da fallo, lanza `ErrorPublicacion` con la URL del run y su `conclusion`.
   - Si da ok, comprueba `gh release view v{version}`. Si no existe, `ErrorPublicacion` (cubre el caso del job `publicar` saltado sin release).
   - El ejecutor por defecto **se resuelve en cada llamada**, como en `fusionar_con_puerta`, para que los tests puedan parchear `d.sh_resultado`.
8. **Despachador: `class ErrorPublicacion(RuntimeError)`** con atributo opcional `url_run`. El docstring dice que el código ya está en `main`.
9. **Despachador: `publicar()`**
   - Igual hasta la fusión y el `git checkout --detach origin/main`.
   - Si `sha_merge` llega vacío, se usa `git rev-parse origin/main` y se deja en el log.
   - Si `publica_en_actions(ruta)`, llama a `esperar_publicacion(sha_merge, nueva, ruta)`. En este camino **no** ejecuta `git tag`, `gh release create` ni `publicar.sh`.
   - Si no, llama a `publicar_desde_el_mac(...)`.
   - En los dos caminos devuelve `(nueva, url_pr)`.
10. **Despachador: `bloquear(t, motivo, log_agente, devolver=True)`**
    - Con `devolver=False` no ejecuta `jira issue move … Por hacer`. Pone la etiqueta `bloqueado` y comenta un texto propio: el código ya está en `main` como v{nueva}, falló la publicación, enlace al run, cómo relanzarla (`gh run rerun <id>`, o *Actions → Publicar → Run workflow* con `forzar`) y que después hay que cerrar el ticket a mano (fixVersion + `Listo`).
    - En `main()`: `bloquear(t, str(e), log_agente, devolver=not isinstance(e, ErrorPublicacion))`.
11. **Despachador: textos**
    - Actualizar el docstring del módulo (paso 6) y el de `Proyecto`: el repo necesita `publicar.yml` **o** `scripts/publicar.sh`.
    - Los mensajes del log indican qué camino se ha tomado.
12. **Tests** (ver la sección siguiente). Ejecutar `python3 -m pytest -q` y `npm test`.
13. **Documentación**
    - **README**:
      - reescribir «Publicación»: `publicar.yml` despliega y etiqueta; `publicar.sh` queda para el despliegue manual y para los repos sin workflow;
      - nuevo apartado **«Puesta en marcha de la publicación (antes de fusionar)»**:
        1. crear el environment `produccion`, limitado a la rama `main` (*Deployment branches: Selected → main*), con los secretos `CLOUDFLARE_API_TOKEN` (permiso *Workers Scripts: Edit*) y `CLOUDFLARE_ACCOUNT_ID`, por ejemplo con `gh secret set CLOUDFLARE_API_TOKEN --env produccion`;
        2. permitir que el `GITHUB_TOKEN` cree releases;
        3. solo entonces, fusionar;
      - cómo relanzar: `gh workflow run publicar.yml -f forzar=true` o `gh run rerun <id>`;
      - que el Mac ya no necesita `wrangler login` para CONV;
      - que BOLO sigue con su `publicar.sh` hasta que tenga su propio `publicar.yml`;
      - el riesgo de `concurrency`.
    - **CLAUDE.md**:
      - en «Modo autónomo», la cadena pasa a ser «→ PR fusionado → `publicar.yml` (tests → Cloudflare → tag y release `vX.Y.Z`; el despachador espera al run) → fixVersion → Finalizada»;
      - en los repos sin `publicar.yml`, el despachador etiqueta y ejecuta `publicar.sh`;
      - si falla la publicación, el ticket se queda en «En curso» con `bloqueado`;
      - recordar el environment `produccion` y sus secretos.
    - En la documentación no van tokens, correos ni IDs de cuenta.

## Tests

**`tests/test_montar_dist.py`** (`skipUnless(shutil.which("bash"))`, con un tmpdir como destino; nunca toca `dist/` del repo):
- crea `index.html`, `sw.js` y `temperatura.py`, con el mismo contenido byte a byte que `web/` y `src/temperatura.py`, recorriendo todo `web/`;
- un segundo montaje borra un archivo sobrante que se haya dejado a propósito;
- con un destino vacío (`""`) o `/` sale con código distinto de 0;
- el archivo tiene el bit ejecutable.

**`tests/test_workflow_publicar.py`** (lee el texto de `publicar.yml` y `ci.yml`):
- no aparecen `pull_request` ni `pull_request_target`; sí aparecen `push`, `branches: [main]` y `workflow_dispatch` con `forzar`;
- `permissions:` de primer nivel con `contents: read`; `contents: write` aparece exactamente una vez (en el job `publicar`);
- `concurrency` con `group: produccion` y `cancel-in-progress: false`;
- `environment` con `name: produccion`;
- aparecen `secrets.CLOUDFLARE_API_TOKEN` y `secrets.CLOUDFLARE_ACCOUNT_ID`, y no aparece `secrets: inherit`;
- aparecen `uses: ./.github/workflows/ci.yml` y un `needs:` del job `publicar` que incluye `tests` y `comprobar`;
- el despliegue (`wrangler`) aparece **antes** que `gh release create`;
- la release es idempotente: aparece `gh release view` antes de `gh release create`;
- todo `uses:` que no empiece por `./` va fijado con `@[0-9a-f]{40}` y lleva un comentario `# v…`;
- ninguna línea de `run:` contiene `${{` (contra la inyección de scripts);
- la versión de wrangler es exacta (`\d+\.\d+\.\d+`), sin `@latest`;
- `ci.yml` conserva `push`, `branches: [main]` y `workflow_call` (D2), y el job `name: tests`;
- **Para el programador**: hacer un parser mínimo de bloques por indentación (o usar regex sobre los bloques de cada job) para poder afirmar «dentro del job publicar». Sin dependencias nuevas.

**`tests/test_despachador.py`** (nuevas clases):
- `TestPublicaEnActions`: con `.github/workflows/publicar.yml` da True; sin él, o con solo `ci.yml`, da False.
- `TestElegirRun`:
  - sin runs devuelve None;
  - un run de otro SHA se ignora;
  - un run `workflow_dispatch` del mismo SHA se ignora;
  - con varios runs gana el más reciente.
- `TestEstadoRun`: `queued` e `in_progress` son pendiente; `completed` con `success` es ok; `failure`, `cancelled`, `timed_out`, `skipped` y vacío son fallo.
- `TestEsperarPublicacion` (con `Reloj` y un ejecutor falso para `gh run list` y `gh release view`):
  - el run aparece tarde, pasa de `in_progress` a `success`, la release existe y se devuelve la URL;
  - el run no aparece nunca: `ErrorPublicacion` pasados más de 3 min y menos de 30;
  - con `cancelled` o `failure`: `ErrorPublicacion` con la URL del run;
  - `in_progress` eterno: timeout de 30 min;
  - con `success` pero sin release: `ErrorPublicacion`;
  - un error puntual de gh (código 1) no aborta.
- `TestPublicar` (nuevos), creando `self.ruta/.github/workflows/publicar.yml`:
  - camino nuevo: no aparecen ni `git tag`, ni `gh release create`, ni nada que termine en `publicar.sh`; sí aparece `gh run list … --commit SHA_MERGE`, **después** del `gh pr view` que ve el PR fusionado; devuelve `("1.2.0", URL_PR)`;
  - camino nuevo con el run en fallo: `ErrorPublicacion` y el PR **no** se cierra (ni `gh pr close` ni `--disable-auto`);
  - camino antiguo, sin `publicar.yml`: los tests actuales siguen pasando (tag después de la fusión, y además `publicar.sh`).
- `TestBloquear` (parcheando `d.jira` y `d.comentar`):
  - con `devolver=False` no se llama a `issue move` con `Por hacer`, pero sí se pone la etiqueta `bloqueado` y se comenta con la URL del run;
  - con `devolver=True` el comportamiento es el actual;
  - `main()` (o un helper) decide `devolver` según el tipo de excepción. Si `main()` es difícil de testear, extraer `debe_devolver(e) -> bool` y testearla.
- El test existente de correos sigue cubriendo `.github/` y `scripts/`, así que vigila automáticamente los archivos nuevos.

Criterio de cierre: `python3 -m pytest -q` y `npm test` en verde, y `git diff --stat` sin cambios en `web/` ni en `VERSION`.

## Riesgos y dudas abiertas

- **Orden de puesta en marcha.** Si se fusiona sin el environment `produccion` y sus secretos, el primer push con release fallaría en el deploy y el despachador bloquearía el ticket (que ya estaría en `main`). Además, el propio PR de CONV-6, al fusionarse con una `VERSION` nueva, disparará `publicar.yml`. **El humano debe crear el environment y los secretos antes de fusionar.** Va en el README y en el comentario del ticket.
- **Bootstrap del despachador.** Si el despachador procesa este ticket, el `origin/main` fusionado ya contiene `publicar.yml`, así que tomará el camino nuevo (correcto). Pero el despachador que se está ejecutando es el **código viejo** (cargado desde `~/agentes-lab`), que hará el tag y la release y ejecutará `publicar.sh`. Como `publicar.yml` también desplegará, la release será idempotente en el workflow (D5), pero **`gh release create` del despachador viejo fallará si el workflow la ha creado antes**. Es una carrera de una sola vez. Mitigación: fusionar CONV-6 a mano, o aceptarlo y cerrar el ticket a mano.
- **`concurrency` con `cancel-in-progress: false`.** GitHub solo conserva **un** run pendiente por grupo: con tres pushes seguidos, el del medio se cancela. Como el despachador es secuencial, es raro. Si ocurre, `estado_run` da fallo (cancelled), el ticket queda bloqueado y se relanza con `workflow_dispatch`. Documentarlo.
- **Tests duplicados** en los commits de release (D2): es un coste asumido.
- **Reusable workflow.** Al llamarlo, el check aparece como `tests / tests` en el workflow `Publicar`. `clasificar_checks` filtra por `workflow == "Tests"` y `publicar.yml` no se ejecuta en PRs, así que no interfiere con la puerta. La `concurrency` de `ci.yml` usa `github.workflow`, que dentro de una llamada vale el del llamante (`tests-Publicar-…`), distinto de `produccion`, así que no hay interbloqueo. Verificarlo en el primer run real.
- **Permisos del `GITHUB_TOKEN`.** Si el repo tiene *Workflow permissions* en solo lectura por defecto, `contents: write` a nivel de job lo eleva (está permitido). Si en el futuro hay una ruleset de tags `v*`, habrá que dar bypass a GitHub Actions.
- **Secretos del environment.** Solo los reciben los jobs que declaran `environment: produccion`, y la regla de ramas los limita a `main`. Un `workflow_dispatch` desde otra rama no despliega, gracias al `if: github.ref == 'refs/heads/main'` y a esa regla.
- **Versión de wrangler fijada en `env`.** Dependabot no la actualiza. Queda anotado en el README como mantenimiento manual. `publicar.sh` sigue con `wrangler@4`, porque es manual. Si el programador no tiene red para `npm view`, la versión elegida debe validarse en el primer run.
- **`gh run list --commit`** requiere un `gh` reciente. El README ya pide >= 2.40; comprobar que el flag existe en la versión del Mac (`gh run list --help`).
- **`sha_merge` vacío** (gh no devuelve `mergeCommit`): se usa `origin/main` tras el fetch. Si `main` ha avanzado entretanto, se esperaría al run equivocado. Es poco probable con un despachador secuencial, pero queda en el log.
- **Notas de la release.** Antes llevaban el ticket y el PR. Ahora salen de `--generate-notes`, que incluye el título del PR con `CONV-N`. Es aceptable; si se quiere más, que el despachador haga `gh release edit` después (fuera de alcance).
- **Duda**: ¿debe el despachador poner la fixVersion en Jira aunque falle la publicación? Se propone que **no**: queda para el cierre manual.
