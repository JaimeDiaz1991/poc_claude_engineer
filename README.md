# poc_claude_engineer

A quick guide to trying out autonomous, agent-based software development with Claude.

Prueba de concepto de desarrollo de software agéntico con Claude Code.

Un orquestador (la sesión principal de Claude Code, guiada por `CLAUDE.md`) coordina tres subagentes:

| Agente | Rol | Puede editar |
|---|---|---|
| `planificador` | Convierte la petición en un plan (`notas/plan.md`) | Solo notas |
| `programador` | Implementa en Python con tests primero | Sí |
| `revisor` | Revisa con contexto limpio y da veredicto | No |

Flujo: plan → aprobación humana → implementación → revisión → (corrección, máx. 2 vueltas).

## Uso

```bash
cd poc_claude_engineer
claude
```

Y pide una tarea, p. ej.: *"Crea un conversor de temperaturas Celsius/Fahrenheit/Kelvin con validación de entradas"*.

## Conversor de temperaturas

- Escalas: Celsius (`C`), Fahrenheit (`F`), Kelvin (`K`) y Rankine (`R`, alias `rankine`).
- Biblioteca Python: `src/temperatura.py` (tests en `tests/`).
- PWA estática (JS sin build) en `web/`, con la misma lógica en `web/temperatura.js` (tests en `tests-js/`, incluida la paridad bit a bit con Python).

### Tests

```bash
python3 -m pytest -q                              # o: python3 -m unittest discover -s tests -t . -v
npm test                                          # = node --test 'tests-js/*.test.js' (Node >= 22)
```

### Probar la PWA en local

```bash
python3 -m http.server 8000 --directory web       # abre http://localhost:8000/
```

Los módulos ES y el service worker no funcionan con `file://`. `localhost` es contexto seguro, así que el service worker se registra; desde el móvil por `http://IP-del-mac:8000` carga, pero sin service worker (no es HTTPS). En DevTools > Application: "Update on reload" durante el desarrollo.

### Regla de VERSION del service worker

Cualquier cambio en `web/` exige subir `VERSION` en `web/sw.js` y ejecutar `npm run sellar-sw`; si no, `tests-js/pwa.test.js` falla (y los usuarios seguirían con la versión cacheada). Si añades o quitas archivos de `web/`, actualiza también la lista `PRECACHE` de `web/sw.js`.

Iconos: `npm run iconos` (regenera `web/iconos/` con `scripts/generar_iconos.py`, solo stdlib).

### Instalar en el móvil

- Android (Chrome): botón "Instalar app" en la página, o menú > "Instalar aplicación".
- iPhone (Safari): Compartir > "Añadir a pantalla de inicio".

### Publicación

La web oficial está en Cloudflare Workers: https://poc-conversor.agentes-lab.workers.dev. La publica **GitHub Actions** con `.github/workflows/publicar.yml`: en cada push a `main` cuya `VERSION` todavía no tiene release, pasa los tests (reutiliza `ci.yml`), monta `dist/` con `scripts/montar-dist.sh`, despliega con `wrangler` en el environment `produccion` y **después** crea el tag y la GitHub Release `vX.Y.Z` (el tag significa «desplegado»). La release es idempotente: un re-run no falla. El despachador ya no despliega este repo: espera a que termine ese run.

- **Relanzar** una publicación fallida: `gh run rerun <id>`, o `gh workflow run publicar.yml -f forzar=true` (*Actions → Publicar → Run workflow* con «forzar»), que despliega aunque la release ya exista.
- `scripts/publicar.sh` (tests + `montar-dist.sh` + `wrangler deploy`) queda para el **despliegue manual** desde el Mac (requiere `npx wrangler login`) y para los repos sin `publicar.yml`. El Mac ya no necesita `wrangler login` para CONV. BOLO sigue publicando con su `publicar.sh` hasta que tenga su propio `publicar.yml`.
- La versión de `wrangler` está fijada en `WRANGLER_VERSION` dentro de `publicar.yml`. Dependabot no la actualiza: es mantenimiento manual.
- `concurrency: produccion` (en el job `publicar`, no en todo el workflow) evita dos despliegues a la vez. Al estar en el job, los pushes a `main` sin release (cuyo job `publicar` se salta) no ocupan el grupo ni cancelan un despliegue pendiente. Aun así, GitHub solo guarda **un** job pendiente por grupo: con tres despliegues seguidos, el del medio se cancela. El despachador lo verá como fallo y bloqueará el ticket; se relanza con `workflow_dispatch` y `forzar`.

#### Puesta en marcha de la publicación (antes de fusionar)

1. Crear el environment `produccion` (*Settings → Environments*) limitado a la rama `main` (*Deployment branches: Selected branches → main*) con los secretos `CLOUDFLARE_API_TOKEN` (token con permiso *Workers Scripts: Edit*) y `CLOUDFLARE_ACCOUNT_ID`, por ejemplo con `gh secret set CLOUDFLARE_API_TOKEN --env produccion` y `gh secret set CLOUDFLARE_ACCOUNT_ID --env produccion`.
2. Permitir que el `GITHUB_TOKEN` cree releases: el job `publicar` pide `contents: write`. Si algún día hay una ruleset para los tags `v*`, hay que darle bypass a GitHub Actions.
3. **Solo entonces**, fusionar. Sin el environment y sus secretos, el primer push con una `VERSION` nueva fallaría en el despliegue y el despachador bloquearía el ticket (con el código ya en `main`).
4. **Ojo con el propio CONV-6.** El despachador que esté corriendo en el Mac es el código anterior. Si es él quien publica este ticket, se publicará dos veces a la vez: desde el Mac (tag, `gh release create` y `publicar.sh`) y desde `publicar.yml`, que se dispara al fusionar. Es una carrera de una sola vez: en el workflow la release es idempotente, pero el `gh release create` del despachador viejo puede fallar si el workflow la crea antes, y entonces bloquearía el ticket. Conviene fusionar CONV-6 a mano (con la etiqueta `bloqueado` para que el despachador no lo coja) o vigilar esa publicación y cerrar el ticket a mano si hace falta.

Existe además una copia pública en GitHub Pages (https://jaimediaz1991.github.io/conversor-temperaturas/, repo https://github.com/JaimeDiaz1991/conversor-temperaturas). **El despachador no la actualiza**: puede quedarse atrás.

## Integración continua: la puerta de `main`

- `.github/workflows/ci.yml` ejecuta los tests (pytest y `npm test`) en cada PR y push a `main` (se conserva el push aunque `publicar.yml` también los pase, para que los pushes sin release tengan CI), con caché de pip (`requirements-dev.txt`), timeout de 10 min y un resumen en la pestaña *Summary* del run. Su job **`tests`** (workflow `Tests`) es el **check requerido** de la ruleset de `main`: no renombrarlo (también lo buscan el despachador, en `CHECKS_REQUERIDOS` y `WORKFLOW_CI`, y `dependabot-automerge.yml`).
- **Ruleset «main protegida»**: `main` tiene (o debe tener, ver «Puesta en marcha») una ruleset por la que nadie hace push directo; todo entra por PR (solo *squash*) y con `tests` en verde. El bypass del admin es solo a través de PR.
- **Auto-merge** (debe estar permitido en el repo): el despachador comprueba con `gh api repos/<repo>/rules/branches/main` que `main` exige `tests` y solo entonces hace `gh pr merge --auto --squash --match-head-commit <sha>`; GitHub fusiona cuando `tests` pasa. **El despachador nunca fusiona a ciegas**: si `main` no exige el check (sin ruleset), si el auto-merge no está permitido o si el PR se queda sin auto-merge, espera él mismo a que `tests` pase y solo entonces fusiona con `--match-head-commit`. Si el CI falla (o no arranca en 3 min, o pasan 25 min), cierra el PR, borra la rama remota y bloquea el ticket con el enlace al check (salvo que el PR ya se haya fusionado: entonces sigue).
- `.github/workflows/codeql.yml`: CodeQL para Python y JS (informativo, no bloquea). Resultados en *Security → Code scanning*.
- `.github/dependabot.yml`: actualizaciones semanales de las acciones (un PR agrupado) y de pip, con 7 días de espera (`cooldown`) desde que se publica una versión. `dependabot-automerge.yml` activa el auto-merge de las de parche y menor **solo si `main` exige `tests`** (si no, no hace nada y lo deja escrito en el *Summary*); las mayores se revisan a mano.
- Todas las acciones van fijadas por SHA completo (con la versión en un comentario); Dependabot las mantiene.

### Puesta en marcha de la puerta (orden)

1. Ajustes del repo: solo *squash*, **Allow auto-merge** y borrar la rama al fusionar (`gh repo edit --enable-auto-merge --enable-squash-merge --enable-merge-commit=false --enable-rebase-merge=false --delete-branch-on-merge`).
2. Subir la rama que trae esta puerta y abrir su PR, para que el check `tests` se ejecute al menos una vez.
3. Crear la ruleset de `main` con `tests` como check requerido (comando en `notas/plan.md`) y comprobarla con `gh api repos/<repo>/rules/branches/main`.
4. **Solo después**, fusionar esa rama. Hasta que existan los ajustes y la ruleset, ni el despachador ni el workflow de Dependabot usan `--auto`: el despachador espera a los checks él mismo y Dependabot no fusiona nada.

## Desarrollo autónomo desde Jira

Los tickets de los proyectos Jira `CONV` (este repo) y `BOLO` (`~/bolometro`) en «Tareas por hacer» se desarrollan solos, uno por ejecución y por orden de prioridad y antigüedad entre ambos. La tabla `PROYECTOS` de `scripts/despachador.py` asocia cada clave a su repo (worktrees en `../<repo>-worktrees`) y a su web; el prompt de los agentes es el `scripts/prompt-agente.md` de cada repo. `scripts/despachador.py` coge uno, lanza el equipo de agentes, verifica los tests, sube `VERSION`, fusiona el PR, espera a que `publicar.yml` despliegue y cree la release (en los repos sin ese workflow, etiqueta y ejecuta `publicar.sh` él mismo) y cierra el ticket con su versión en Jira. Si falla, lo devuelve con la etiqueta `bloqueado`; si falla algo después de fusionar el PR (la publicación en Actions o desde el Mac, o el git posterior), el código ya está en `main`, así que el ticket se queda en «En curso» con `bloqueado` y un comentario con el motivo, el enlace al run si lo hay y cómo relanzar la publicación (después se cierra a mano: fixVersion y `Listo`).

```bash
./scripts/despachador-control.sh encender   # cada 10 min mientras el Mac esté encendido
./scripts/despachador-control.sh apagar
./scripts/despachador-control.sh log
python3 scripts/despachador.py --simular    # qué ticket cogería, sin hacer nada
```

Login de Jira: el despachador **no lleva el correo en el código** (el repo es público). Lo toma de la variable de entorno `JIRA_LOGIN` o, si no está, de la línea `login:` del config de jira-cli (`~/.config/.jira/.config.yml`, o `$JIRA_CONFIG_FILE`), así que en el Mac funciona sin tocar nada. El token sigue saliendo de `JIRA_API_TOKEN` o del llavero. Requiere `gh` >= 2.40 (`gh pr checks --json` con el campo `bucket`, y `gh run list --commit`).
