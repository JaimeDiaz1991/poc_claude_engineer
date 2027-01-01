# Seguridad: puerta de `main`

Severidad, divulgación y respuesta ante incidentes: [política de seguridad](politica-seguridad.md).

## Integración continua: la puerta de `main`

- `.github/workflows/ci.yml` ejecuta los tests (los del motor y, aparte, los de cada `examples/*/`) en cada PR y push a `main` (se conserva el push aunque `publicar.yml` también los pase, para que los pushes sin release tengan CI), con caché de pip (`requirements-dev.txt`), timeout de 10 min y un resumen en la pestaña *Summary* del run. Su job **`tests`** (workflow `Tests`) es el **check requerido** de la ruleset de `main`: no renombrarlo (también lo buscan el despachador, en `CHECKS_REQUERIDOS` y `WORKFLOW_CI`, y `dependabot-automerge.yml`).
- **Ruleset «main protegida»**: `main` tiene (o debe tener, ver «Puesta en marcha») una ruleset por la que nadie hace push directo; todo entra por PR (solo *squash*) y con `tests` en verde. El bypass del admin es solo a través de PR.
- **Auto-merge** (debe estar permitido en el repo): el despachador comprueba con `gh api repos/<repo>/rules/branches/main` que `main` exige `tests` y solo entonces hace `gh pr merge --auto --squash --match-head-commit <sha>`; GitHub fusiona cuando `tests` pasa. **El despachador nunca fusiona a ciegas**: si `main` no exige el check (sin ruleset), si el auto-merge no está permitido o si el PR se queda sin auto-merge, espera él mismo a que `tests` pase y solo entonces fusiona con `--match-head-commit`. Si el CI falla (o no arranca en 3 min ni tras cerrar y reabrir el PR una vez, o pasan 25 min), cierra el PR, borra la rama remota y bloquea el ticket con el enlace al check (salvo que el PR ya se haya fusionado: entonces sigue).
- **Cambios pedidos por el revisor (ARQ-149)**: `esperar_fusion` lee `reviewDecision`, `headRefOid` y `reviews` del PR. Si la última review decisiva es `CHANGES_REQUESTED` **sobre el commit actual** (`commit.oid == headRefOid`; una review vieja tras un push no vuelve a disparar), lanza `ErrorCambiosPedidos` enseguida, aunque los checks estén en verde y sin esperar los 25 min, y `fusionar_con_puerta` **no** cierra el PR ni borra la rama. `publicar` hace entonces hasta 2 vueltas (`VUELTAS_REVISOR`): hallazgos (cuerpo de la review + comentarios en línea `fichero:línea`, acotados y entregados como datos) → programador en el mismo worktree (`corregir_con_programador`, origen «revisión») → `git push origin <rama>` sin `--force` → de nuevo la puerta con `--match-head-commit` del SHA nuevo. Tras 2 vueltas sin aprobación (`ErrorRevisionRechaza`), o si el programador rechaza todos los hallazgos (`ErrorSinCambios`, con su justificación comentada en el PR con `gh pr comment`), el ticket se bloquea **sin cerrar el PR ni borrar la rama remota**; el comentario de bloqueo lo dice. Para reintentar hay que cerrar el PR y borrar la rama a mano antes de quitar `bloqueado`: al arrancar, el despachador bloquea con aviso claro si ya existe la rama remota o un PR abierto del ticket. Un check `tests` en rojo (`ErrorCI`) sigue cerrando el PR (no es una puerta corregible todavía).
- **Carrera tras el push**: que el despachador no fusione el commit nuevo antes de que `revision-claude` se pronuncie depende de que la ruleset de `main` NO tenga `dismiss_stale_reviews_on_push` y de que la review `CHANGES_REQUESTED` vieja siga bloqueando. Si se activara, GitHub fusionaría con `tests` en verde sin esperar al revisor; el despachador lo avisa en el log al leer `rules/branches/main`. Si él fusiona (sin ruleset o sin auto-merge) y el merge es rechazado por esa review vigente, espera al nuevo veredicto en vez de cerrar el PR; si no llega, bloquea con `ErrorRevisionRechaza` sin cerrarlo. Con límite de uso en una vuelta el PR queda abierto y el reintento bloquea con `ErrorRamaPrevia`. Las reviews se leen con `gh api --paginate`; `revision-claude.yml` debe dispararse en `synchronize` para que tras el push llegue un veredicto nuevo.
- `.github/workflows/codeql.yml`: CodeQL para Python, JS y los propios workflows (`actions`). Resultados en *Security → Code scanning*. **Decisión (ARQ-47): sigue siendo informativo**, también con alertas altas: no hay ninguna regla que las frene y un falso positivo dejaría parada la factoría. Las altas se atienden según la [política de seguridad](politica-seguridad.md); reconsiderarlo si alguna llega a `main` sin atender.
- `.github/dependabot.yml`: actualizaciones semanales de las acciones (un PR agrupado) y de pip, con 7 días de espera (`cooldown`) desde que se publica una versión. `dependabot-automerge.yml` activa el auto-merge de las de parche y menor **solo si `main` exige `tests`** (si no, no hace nada y lo deja escrito en el *Summary*); las mayores se revisan a mano.
- Todas las acciones van fijadas por SHA completo (con la versión en un comentario); Dependabot las mantiene.

### Secretos, datos personales y dependencias (ARQ-47)

En cada PR, el job `tests` (ya requerido: no hay que tocar la ruleset) ejecuta dos pasos que lo ponen en rojo:

- **Secretos y datos personales**: gitleaks, con versión y SHA256 fijados en `ci.yml`, vía `scripts/escaneo_secretos.py`. Mira cada commit del PR (un dato añadido y borrado después sigue en el historial y también bloquea). Reglas en `scripts/gitleaks.toml`: las de serie más `correo-personal` y `ruta-local`. El informe solo da regla, fichero, línea y commit, **nunca el valor**, porque los logs son públicos. Complementa la *push protection* de GitHub, que no detecta datos personales.
- **Dependencias**: `actions/dependency-review-action`, falla con vulnerabilidades altas o críticas en dependencias nuevas o cambiadas.

Si bloquea: quita el dato, reescribe los commits de la rama y revoca el secreto si era real. Un falso positivo se resuelve ampliando las excepciones de `scripts/gitleaks.toml`; ni `gitleaks:allow` ni `.gitleaksignore` sirven. Límites: no mira mensajes ni autores de commit, ficheros binarios, lo que ya estaba en `main` ni los ficheros que gitleaks excluye de serie (p. ej. `*.svg`, `package-lock.json`, `poetry.lock`, `node_modules/` y `gitleaks.toml`). La revisión de dependencias necesita el grafo de dependencias activado en el repo. Dependabot no actualiza la versión de gitleaks: se sube a mano.

Para probarlo en local: `GITLEAKS_BIN=/ruta/gitleaks python3 -m pytest -q tests/test_escaneo_secretos.py`, o `python3 scripts/escaneo_secretos.py --base origin/main --head HEAD`.

Pendiente: replicar la puerta en BOLO (otro repo).

### PR que solo sube VERSION (ARQ-347)

Es una de las dos excepciones a la revisión de Claude (la otra, abajo). `revision-claude.yml` ejecuta `scripts/pr_solo_version.py` desde el commit base (y solo en PR contra la rama por defecto), antes de traer el código del PR. Decide por contenido, leído por la API: un único fichero, `VERSION` en la raíz, modificado sin cambiar de modo, de un `X.Y.Z` a otro mayor y sin nada más; además compara los árboles del ancestro común y de la cabeza. Título, rama, autor y etiquetas no cuentan. Cualquier duda o error deja la revisión como siempre. La ruleset no cambia.

### Reutilizar una revisión aprobada (ARQ-317)

Un push que solo integra `main` no se vuelve a revisar: `scripts/revision_reutilizable.py`, leído del commit base, deja el check en verde sin llamar a Claude y enlaza en el resumen la revisión reutilizada. Deben cumplirse **todas** estas condiciones:

- La última review de `github-actions[bot]` en el PR es un `APROBADO` no descartado, y su última línea (`<!-- revisado: SHA -->`, la pone el workflow) coincide con el commit de la review. El workflow solo pone la marca si la revisión se hizo contra la rama por defecto: un `APROBADO` dado contra otra base no sirve aunque luego se cambie la base del PR.
- La cabeza es exactamente lo aprobado más lo integrado de `main`: el árbol coincide con `git merge-tree` de ambos, sin conflictos.
- Las líneas añadidas y quitadas frente a `main` son las mismas que las aprobadas (sin contar posiciones ni contexto).
- Solo se ignora el `VERSION` de la raíz, y si cambia debe seguir siendo un fichero normal con un `X.Y.Z`.

No se miran mensajes de commit, título, rama ni autor. Se revisa entero, como siempre, ante cualquier otro cambio, una resolución de conflicto, `CAMBIOS_NECESARIOS`, un force-push que deje inaccesible el commit aprobado, una review anterior a la marca o cualquier error. Una revisión omitida por límite o resuelta con el fallback de OpenCode no deja review del bot, así que nunca sirve como aprobación: solo se puede reutilizar un `APROBADO` anterior si el cambio propio es idéntico a aquel. La ruleset y los permisos no cambian.

Límite: quien tenga escritura en el repo puede cambiar el propio workflow en su PR (`pull_request`), igual que antes de este cambio.

El workflow fija además el modelo (`--model sonnet`); el alias lo resuelve la versión de la acción, fijada por SHA.

### Fallback de revisión local OpenCode (ARQ-184)

Solo se usa ante el 429 temprano de cuota de Claude. El workflow ejecuta el verificador descargado del commit base y consulta comentarios por API; nunca ejecuta código del PR. Exige que el login del autor sea el propietario del repositorio, que la marca incluya la cabeza actual y que haya un único veredicto `APROBADO`. Un comentario ausente, ajeno, obsoleto o con `CAMBIOS NECESARIOS` mantiene `revision-claude` en rojo. El despachador añade la marca al PR y la auto-fusión sigue supeditada a los checks requeridos.

### Workflow reutilizable de revisión (ARQ-255)

Los proyectos llaman a `revision-claude.yml` de ARQ (`workflow_call`) en vez de copiarlo; ver [adoptar en un proyecto](adoptar-en-un-proyecto.md). Llamado desde fuera, los scripts del fallback y del gasto salen de `main` de ARQ (protegida por su ruleset), nunca del PR revisado. Quien llama con `@main` confía en esa rama con sus secretos; para fijar una versión, usa un SHA en `uses` y en `ref_motor`. El check requerido `revision-claude` lo da un job puerta del llamador que exige `success` en la revisión.

### Puesta en marcha de la puerta (orden)

1. Ajustes del repo: solo *squash*, **Allow auto-merge** y borrar la rama al fusionar (`gh repo edit --enable-auto-merge --enable-squash-merge --enable-merge-commit=false --enable-rebase-merge=false --delete-branch-on-merge`).
2. Subir la rama que trae esta puerta y abrir su PR, para que el check `tests` se ejecute al menos una vez.
3. Crear la ruleset de `main` exigiendo todo lo que necesite el deploy (los checks de los que depende `publicar.yml`, p. ej. `tests` y `a11y`) más `revision-claude` (se hace a mano, en *Settings → Rules* o con `gh api`), y comprobarla con `gh api repos/<repo>/rules/branches/main`. El despachador espera exactamente a esos checks (`tests` más los que lea de la ruleset): un check en rojo cierra el PR, salvo `revision-claude`, que si falla sin haber revisado se relanza una vez y, si vuelve a fallar, bloquea el ticket («la revisión externa falló sin revisar») con el enlace al run.
4. **Solo después**, fusionar esa rama. Hasta que existan los ajustes y la ruleset, ni el despachador ni el workflow de Dependabot usan `--auto`: el despachador espera a los checks él mismo y Dependabot no fusiona nada.

## Perfil mínimo de Codex (ARQ-308)

La factoría arranca Codex con un `CODEX_HOME` temporal y este perfil. Los valores y su motivo están en un solo sitio, `scripts/poc/arq191_codex_guard.py`; la configuración personal del Mac no se modifica. Claves comprobadas con `config/read` en `codex-cli 0.179.0`.

| Clave | Valor | Si `config/read` no lo confirma |
|---|---|---|
| `features.multi_agent`, `features.multi_agent_v2`, `agents.enabled` | `false` (sin subagentes) | No hay turno |
| `features.goals` | `false` (sin continuación automática) | No hay turno |
| `web_search` | `disabled`; `cached` solo con la etiqueta `web` del ticket | No hay turno |
| `tool_output_token_limit` | `6000` | Aviso en el log y se sigue |
| `model_auto_compact_token_limit` | `80000` | Aviso en el log y se sigue |

Las claves de seguridad se pasan por argumentos (una versión que no las conozca no arranca). Las de ahorro van en el `config.toml` temporal, donde una clave desconocida se ignora. La búsqueda web no depende de la red del sandbox, por eso se apaga aparte.

## Check de validación de aceptación (ARQ-94)

En proyectos con autonomía 2 o más, añade `validacion-aceptacion` a los checks requeridos de la ruleset de `main` (Settings → Rules), solo después de actualizar el runtime del despachador. Los PRs que no pasen por el despachador (manuales, Dependabot) quedarán bloqueados hasta que alguien publique el status. A mano, tras comprobar el cambio: (ARQ-237: con escenarios sin comprobar el status queda en `pending` y se publica igual, tras comprobar la lista del PR.)

```
gh api repos/OWNER/REPO/statuses/SHA -f context=validacion-aceptacion -f state=success -f description="revisado a mano"
```

El token que publique el status necesita permiso `statuses: write`.

### Gasto de revisión

El paso de gasto de `revision-claude.yml` usa el código del commit base y publica métricas sin el texto de Claude. Para replicarlas en Jira necesita `JIRA_LOGIN` y `JIRA_API_TOKEN` disponibles para ese workflow. Los secretos exclusivos del environment del despachador no están disponibles en la revisión. Si faltan, se conserva el [artefacto de gasto](ritmo-y-presupuesto.md#recogida-diaria-de-actions-arq-248).

## Fusionar desde la Oficina (ARQ-339)

`POST /fusionar` da permiso para fusionar, así que lleva más controles que el resto de botones (el uso está en [Oficina en el Mac](oficina-mac.md#aprobar-y-fusionar-un-pr-en-espera-arq-339)):

- **Confirmación fuera de la página**: la cabecera `X-Oficina` frena a otras webs, no a un proceso del propio Mac, y los agentes corren en él. Por eso confirma una persona en un diálogo nativo (`osascript`) que cancela por defecto. Los textos del PR van como argumentos, en una línea y sin caracteres de control.
- **Nada que elegir desde fuera**: solo acepta clave, número y commit, y solo los compara: lo que llega a `gh` y al diálogo sale de GitHub. El PR debe estar abierto, ir contra `main` desde una rama del ticket en el propio repo, llevar `revision-humana`, no tener conflicto ni cambios pedidos y tener en verde los checks de `config/proyecto.json` más los de la ruleset.
- **Commit fijado**: `gh pr merge <url> --squash --match-head-commit <sha>`. Nunca usa `--admin`, `--auto` ni `--force`; si la ruleset lo impide, no se fusiona.
- **Límite conocido**: protege la Oficina, no la cuenta. Un proceso con las credenciales de `gh` del Mac podría fusionar sin pasar por aquí.

## Pedir cambios y rechazar desde la Oficina (ARQ-340)

`POST /cambios` y `POST /rechazar` publican texto en un PR, que en ARQ es público. Comparten con `/fusionar` la cabecera `X-Oficina`, el origen local y la comprobación del PR y del commit visto. Además:

- **Quién**: la cuenta activa de `gh` debe estar en `cuentas_revision`; los comentarios de terceros no cuentan como órdenes ni como respuestas.
- **Texto**: hasta 2.000 caracteres, enviado como JSON por la entrada estándar de `gh`, nunca por una shell. `<!--` se escapa para que no pueda imitar las marcas del despachador.
- **Confirmación**: «Rechazar» exige el diálogo nativo del Mac. «Pedir cambios» no: no cierra ni fusiona nada, pero un proceso del propio Mac podría pedirlos.

## Añadir proyectos desde la Oficina (ARQ-352)

Un proyecto nuevo es un repo donde trabajarán los agentes, así que `POST /proyectos/alta` lleva los controles de `/fusionar` (el uso, en [Oficina en el Mac](oficina-mac.md#añadir-un-proyecto-arq-352)):

- **Entrada mínima**: solo desde esta máquina, con `X-Oficina` y exactamente `clave` y `repo`; un campo de más es un 400. Autonomía y fusión automática no se pueden pedir ni escribir en `logs/proyectos-locales.json`: las fija el código.
- **Confirmación en el Mac**: el diálogo enseña clave, nombre en Jira, ruta resuelta y publicación. Después se vuelve a validar todo, y si algo cambió no se guarda.
- **Nace sin marcar**: añadir no es atender. Hace falta marcarlo aparte; borrar o romper `logs/proyectos` no lo activa. Sin marcar, la Oficina rechaza con 409 toda acción sobre sus tickets antes de preguntar, anotar o escribir en Jira.
- **Siempre fusiona una persona**: `fusionar_con_puerta` rechaza los PR de estos proyectos, sin mirar motor, riesgo ni etiquetas. No depende solo de la autonomía 1.
- **Nada fuera de `logs`**: no hace commit ni push ni toca GitHub o Jira.
- **Límite conocido**: un proceso del propio Mac puede escribir en `logs` sin pasar por aquí, y marcar un proyecto (`POST /proyectos`) no pide confirmación. Ni así obtiene más autonomía que la 1.
