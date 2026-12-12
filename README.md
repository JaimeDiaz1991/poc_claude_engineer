# poc_claude_engineer

A quick guide to trying out autonomous, agent-based software development with Claude.

Prueba de concepto de desarrollo de software agéntico con Claude Code.

Un orquestador (la sesión principal de Claude Code, guiada por `CLAUDE.md`) coordina tres subagentes:

| Agente | Rol | Puede editar |
|---|---|---|
| `planificador` | Convierte la petición en un plan (`notas/plan.md`) | Solo notas |
| `programador` | Implementa en Python con tests primero | Sí |
| `revisor` | Revisa con contexto limpio y da veredicto | No |

¿Nuevo en el proyecto? Empieza por la [guía de usuario y contribución](USER_GUIDE.md).

Documentación visual completa (diagramas): [docs/flujo-de-trabajo.md](docs/flujo-de-trabajo.md).

Flujo: plan → aprobación humana → implementación → revisión → (corrección, máx. 2 vueltas).

## Uso

```bash
cd poc_claude_engineer
claude
```

Y pide una tarea, p. ej.: *"Crea un conversor de temperaturas Celsius/Fahrenheit/Kelvin con validación de entradas"*.

## Conversor de temperaturas

Vive en [`examples/conversor-temperaturas/`](examples/conversor-temperaturas/README.md): las rutas y comandos de esta sección son relativos a esa carpeta (salvo `.github/` y la raíz `VERSION`). La mudanza (ARQ-58) no cambia dónde se publica: mismo worker y URL, vía `cloudflare.carpeta` en `config/proyecto.json`.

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
- `scripts/publicar.sh` (tests + `montar-dist.sh` + `wrangler deploy`) queda para el **despliegue manual** desde el Mac (requiere `npx wrangler login`). El Mac ya no necesita `wrangler login` para ARQ.
- **Un solo camino de despliegue** (el despachador mira el `main` fusionado): 1) si hay `publicar.yml`, espera a su run; 2) si no, pero `ci.yml` tiene un job `deploy`, crea él el tag y la release y espera a que el run de `ci.yml` termine con ese job en verde (sin ejecutar scripts); 3) si no hay ninguno, crea tag y release y ejecuta `scripts/publish.sh` (o `scripts/publicar.sh` si no existe) desde el Mac. BOLO usa el camino 3 hasta que tenga un job `deploy`.
- La versión de `wrangler` está fijada en `WRANGLER_VERSION` dentro de `publicar.yml`. Dependabot no la actualiza: es mantenimiento manual.
- `concurrency: produccion` (en el job `publicar`, no en todo el workflow) evita dos despliegues a la vez. Al estar en el job, los pushes a `main` sin release (cuyo job `publicar` se salta) no ocupan el grupo ni cancelan un despliegue pendiente. Aun así, GitHub solo guarda **un** job pendiente por grupo: con tres despliegues seguidos, el del medio se cancela. El despachador lo verá como fallo y bloqueará el ticket; se relanza con `workflow_dispatch` y `forzar`.

#### Puesta en marcha de la publicación (antes de fusionar)

1. Crear el environment `produccion` (*Settings → Environments*) limitado a la rama `main` (*Deployment branches: Selected branches → main*) con los secretos `CLOUDFLARE_API_TOKEN` (token con permiso *Workers Scripts: Edit*) y `CLOUDFLARE_ACCOUNT_ID`, por ejemplo con `gh secret set CLOUDFLARE_API_TOKEN --env produccion` y `gh secret set CLOUDFLARE_ACCOUNT_ID --env produccion`.
2. Permitir que el `GITHUB_TOKEN` cree releases: el job `publicar` pide `contents: write`. Si algún día hay una ruleset para los tags `v*`, hay que darle bypass a GitHub Actions.
3. **Solo entonces**, fusionar. Sin el environment y sus secretos, el primer push con una `VERSION` nueva fallaría en el despliegue y el despachador bloquearía el ticket (con el código ya en `main`).
4. **Ojo con el propio ARQ-6.** El despachador que esté corriendo en el Mac es el código anterior. Si es él quien publica este ticket, se publicará dos veces a la vez: desde el Mac (tag, `gh release create` y `publicar.sh`) y desde `publicar.yml`, que se dispara al fusionar. Es una carrera de una sola vez: en el workflow la release es idempotente, pero el `gh release create` del despachador viejo puede fallar si el workflow la crea antes, y entonces bloquearía el ticket. Conviene fusionar ARQ-6 a mano (con la etiqueta `bloqueado` para que el despachador no lo coja) o vigilar esa publicación y cerrar el ticket a mano si hace falta.

Existe además una copia pública en GitHub Pages (https://jaimediaz1991.github.io/conversor-temperaturas/, repo https://github.com/JaimeDiaz1991/conversor-temperaturas). **El despachador no la actualiza**: puede quedarse atrás.

## Integración continua: la puerta de `main`

- `.github/workflows/ci.yml` ejecuta los tests (los del motor y, aparte, los de cada `examples/*/`) en cada PR y push a `main` (se conserva el push aunque `publicar.yml` también los pase, para que los pushes sin release tengan CI), con caché de pip (`requirements-dev.txt`), timeout de 10 min y un resumen en la pestaña *Summary* del run. Su job **`tests`** (workflow `Tests`) es el **check requerido** de la ruleset de `main`: no renombrarlo (también lo buscan el despachador, en `CHECKS_REQUERIDOS` y `WORKFLOW_CI`, y `dependabot-automerge.yml`).
- **Ruleset «main protegida»**: `main` tiene (o debe tener, ver «Puesta en marcha») una ruleset por la que nadie hace push directo; todo entra por PR (solo *squash*) y con `tests` en verde. El bypass del admin es solo a través de PR.
- **Auto-merge** (debe estar permitido en el repo): el despachador comprueba con `gh api repos/<repo>/rules/branches/main` que `main` exige `tests` y solo entonces hace `gh pr merge --auto --squash --match-head-commit <sha>`; GitHub fusiona cuando `tests` pasa. **El despachador nunca fusiona a ciegas**: si `main` no exige el check (sin ruleset), si el auto-merge no está permitido o si el PR se queda sin auto-merge, espera él mismo a que `tests` pase y solo entonces fusiona con `--match-head-commit`. Si el CI falla (o no arranca en 3 min, o pasan 25 min), cierra el PR, borra la rama remota y bloquea el ticket con el enlace al check (salvo que el PR ya se haya fusionado: entonces sigue).
- **Cambios pedidos por el revisor (ARQ-149)**: `esperar_fusion` lee `reviewDecision`, `headRefOid` y `reviews` del PR. Si la última review decisiva es `CHANGES_REQUESTED` **sobre el commit actual** (`commit.oid == headRefOid`; una review vieja tras un push no vuelve a disparar), lanza `ErrorCambiosPedidos` enseguida, aunque los checks estén en verde y sin esperar los 25 min, y `fusionar_con_puerta` **no** cierra el PR ni borra la rama. `publicar` hace entonces hasta 2 vueltas (`VUELTAS_REVISOR`): hallazgos (cuerpo de la review + comentarios en línea `fichero:línea`, acotados y entregados como datos) → programador en el mismo worktree (`corregir_con_programador`, origen «revisión») → `git push origin <rama>` sin `--force` → de nuevo la puerta con `--match-head-commit` del SHA nuevo. Tras 2 vueltas sin aprobación (`ErrorRevisionRechaza`), o si el programador rechaza todos los hallazgos (`ErrorSinCambios`, con su justificación comentada en el PR con `gh pr comment`), el ticket se bloquea **sin cerrar el PR ni borrar la rama remota**; el comentario de bloqueo lo dice. Para reintentar hay que cerrar el PR y borrar la rama a mano antes de quitar `bloqueado`: al arrancar, el despachador bloquea con aviso claro si ya existe la rama remota o un PR abierto del ticket. Un check `tests` en rojo (`ErrorCI`) sigue cerrando el PR (no es una puerta corregible todavía).
- **Carrera tras el push**: que el despachador no fusione el commit nuevo antes de que `revision-claude` se pronuncie depende de que la ruleset de `main` NO tenga `dismiss_stale_reviews_on_push` y de que la review `CHANGES_REQUESTED` vieja siga bloqueando. Si se activara, GitHub fusionaría con `tests` en verde sin esperar al revisor; el despachador lo avisa en el log al leer `rules/branches/main`. Si él fusiona (sin ruleset o sin auto-merge) y el merge es rechazado por esa review vigente, espera al nuevo veredicto en vez de cerrar el PR; si no llega, bloquea con `ErrorRevisionRechaza` sin cerrarlo. Con límite de uso en una vuelta el PR queda abierto y el reintento bloquea con `ErrorRamaPrevia`. Las reviews se leen con `gh api --paginate`; `revision-claude.yml` debe dispararse en `synchronize` para que tras el push llegue un veredicto nuevo.
- `.github/workflows/codeql.yml`: CodeQL para Python y JS (informativo, no bloquea). Resultados en *Security → Code scanning*.
- `.github/dependabot.yml`: actualizaciones semanales de las acciones (un PR agrupado) y de pip, con 7 días de espera (`cooldown`) desde que se publica una versión. `dependabot-automerge.yml` activa el auto-merge de las de parche y menor **solo si `main` exige `tests`** (si no, no hace nada y lo deja escrito en el *Summary*); las mayores se revisan a mano.
- Todas las acciones van fijadas por SHA completo (con la versión en un comentario); Dependabot las mantiene.

### Puesta en marcha de la puerta (orden)

1. Ajustes del repo: solo *squash*, **Allow auto-merge** y borrar la rama al fusionar (`gh repo edit --enable-auto-merge --enable-squash-merge --enable-merge-commit=false --enable-rebase-merge=false --delete-branch-on-merge`).
2. Subir la rama que trae esta puerta y abrir su PR, para que el check `tests` se ejecute al menos una vez.
3. Crear la ruleset de `main` exigiendo todo lo que necesite el deploy (los checks de los que depende `publicar.yml`, p. ej. `tests` y `a11y`) más `revision-claude` (comando en `notas/plan.md`), y comprobarla con `gh api repos/<repo>/rules/branches/main`. El despachador espera exactamente a esos checks (`tests` más los que lea de la ruleset): un check en rojo cierra el PR, salvo `revision-claude`, que si falla sin haber revisado se relanza una vez y, si vuelve a fallar, bloquea el ticket («la revisión externa falló sin revisar») con el enlace al run.
4. **Solo después**, fusionar esa rama. Hasta que existan los ajustes y la ruleset, ni el despachador ni el workflow de Dependabot usan `--auto`: el despachador espera a los checks él mismo y Dependabot no fusiona nada.

## Skills de terceros: política y guardarraíles

Una skill es configuración ejecutable que corre dentro de un despachador desatendido. Reglas:

- **Solo fuentes oficiales**: `GoogleChrome/modern-web-guidance`, `affaan-m/ECC` y sus paquetes npm (`modern-web-guidance`, `ecc-universal`). Añadir otra es cambiar `FUENTES` en `scripts/revisar_claude.py`, en un PR revisado a mano.
- **Se copian al repo** (`.claude/skills/<nombre>/`); no se instalan como plugin ni con `npx` en tiempo de ejecución.
- **Versión fijada**: cada skill figura en `.claude/skills.lock.json` con `fuente`, `version` (SHA de 40 caracteres o `X.Y.Z`) y `sha256` del contenido revisado:
  `{"mi-skill": {"fuente": "affaan-m/ECC", "version": "<sha>", "sha256": "<huella>"}}`
- **Prohibido en `.claude/`**: `hooks`, `mcpServers`, plugins, `.mcp.json`, enlaces simbólicos, comandos `` !`...` `` y cualquier permiso concedido que no sea `Read`, `Glob`, `Grep` o `Skill(nombre)`. Es una lista blanca: una clave desconocida en los ajustes o en el frontmatter también falla.
- **Presupuesto de contexto**: máximo 5 skills por repo, 5.000 tokens por `SKILL.md` y 15.000 en total (el peor caso por ticket: todas cargadas). Se estima a 4 caracteres por token; los ficheros de referencia que la skill lea después no se cuentan y los limita el tope de gasto de la talla.

**Dónde se comprueba**: `tests/test_guardarrailes.py` (en el check `tests` del CI) para este repo, y el despachador, antes de lanzar al agente y antes de publicar su trabajo, en cualquier repo (también BOLO); si falla, bloquea el ticket. A mano: `python3 scripts/revisar_claude.py . ~/bolometro`.

**Permisos del agente**: el despachador lanza `claude -p` sin `--allowedTools`, `--settings`, `--plugin-dir` ni `--mcp-config`, y con `--strict-mcp-config` (sin servidores MCP, tampoco los de la cuenta). Quedan fuera de estos guardarraíles la configuración de usuario del Mac (`~/.claude/`) y `DESPACHADOR_PERMISOS=bypassPermissions`, que anula la protección por permisos: no usarlo en un repo con skills de terceros.

### Skills instaladas

- `modern-web-guidance` 1.0.4 (npm, Apache-2.0): solo `SKILL.md` y `LICENSE`, con `@latest` sustituido por `@1.0.4`. Las guías las sirve la CLI, que `npx` descarga con esa versión exacta: es la excepción a la regla de no usar `npx` en tiempo de ejecución. `.mwgrc` apaga la telemetría y las APIs experimentales. Al actualizar, cambiar la versión también en los agentes. Solo en repos con front-end.

### Actualizar una skill

1. Ticket con la etiqueta `bloqueado` (se hace a mano, no lo hace el agente).
2. Descargar la versión nueva de la fuente oficial en un directorio vacío, sin ejecutar nada, y revisar el diff completo contra la copia actual.
3. Copiarla a `.claude/skills/<nombre>/` y poner en el lock la `version` nueva y la huella:
   `python3 -c 'import sys; sys.path.insert(0, "scripts"); from pathlib import Path; import revisar_claude as r; print(r.huella(Path(".claude/skills/<nombre>")))'`
4. Pasar los tests y abrir un PR revisado a mano.

### Retirar una skill

Borrar `.claude/skills/<nombre>/` y su entrada del lock, quitar las menciones en prompts y agentes, y abrir un PR. Si es por un problema de seguridad, apagar antes el despachador (`./scripts/despachador-control.sh apagar`) y revisar lo que se fusionó mientras estaba activa.

## Desarrollo autónomo desde Jira

Los tickets de los proyectos Jira `ARQ` (este repo) y `BOLO` (`~/bolometro`) en «Tareas por hacer» se desarrollan solos, uno por ejecución y por orden de prioridad y antigüedad entre ambos. La tabla `PROYECTOS` de `scripts/despachador.py` asocia cada clave a su repo (worktrees en `../<repo>-worktrees`) y a su web; el prompt de los agentes es el `scripts/prompt-agente.md` de cada repo. `scripts/despachador.py` coge uno, lanza el equipo de agentes, verifica los tests, sube `VERSION`, fusiona el PR, espera a que `publicar.yml` despliegue y cree la release (o, con un job `deploy` en `ci.yml`, crea él la release y espera a ese job; en los repos sin ninguno, etiqueta y ejecuta `publish.sh`/`publicar.sh` él mismo) y cierra el ticket con su versión en Jira. Si falla, lo devuelve con la etiqueta `bloqueado`; si falla algo después de fusionar el PR (la publicación en Actions o desde el Mac, o el git posterior), el código ya está en `main`, así que el ticket se queda en «En curso» con `bloqueado` y un comentario con el motivo, el enlace al run si lo hay y cómo relanzar la publicación (después se cierra a mano: fixVersion y `Listo`).

```bash
./scripts/despachador-control.sh encender   # cada 10 min mientras el Mac esté encendido
./scripts/despachador-control.sh apagar
./scripts/despachador-control.sh log
python3 scripts/despachador.py --simular    # qué ticket cogería, sin hacer nada
python3 scripts/despachador.py --estado     # consumo de hoy, de las últimas 5 h y de la semana
```

El cuerpo del PR que abre el despachador incluye «Lo que pide el ticket»: un **extracto saneado** (unos 1500 caracteres, conservando el inicio) de la descripción de Jira, delimitado con `=====TICKET=====`, para que `revision-claude` (que no ve Jira) sepa el alcance. Como el repo es público, se sustituyen correos por `[correo]` y menciones Jira por `[mención]`, y se neutralizan las `@usuario` y `#N`.

Login de Jira: el despachador **no lleva el correo en el código** (el repo es público). Lo toma de la variable de entorno `JIRA_LOGIN` o, si no está, de la línea `login:` del config de jira-cli (`~/.config/.jira/.config.yml`, o `$JIRA_CONFIG_FILE`), así que en el Mac funciona sin tocar nada. El token sigue saliendo de `JIRA_API_TOKEN` o del llavero. Requiere `gh` >= 2.40 (`gh pr checks --json` con el campo `bucket`, y `gh run list --commit`).

### Ritmo y presupuesto (tallas)

Para no agotar la cuota semanal de Claude, el despachador solo coge tickets con **etiqueta de talla** y solo si su coste estimado cabe en el presupuesto:

| Etiqueta | Coste por defecto | Tope por ticket (`--max-budget-usd`) | Flujo del agente |
|---|---|---|---|
| `talla-xs` | 0,25 $eq | 0,60 | Solo, sin subagentes |
| `talla-s` | 0,55 $eq | 1,10 | Sin planificador, una revisión |
| `talla-m` | 0,90 $eq | 1,80 | Completo, una vuelta de cambios |
| `talla-l` | 1,60 $eq | 3,00 | Completo, máx. 2 vueltas |
| `talla-xl` | — | — | No se despacha: hay que partirlo |

- «$eq» es el `total_cost_usd` que devuelve `claude -p`: con suscripción no se paga, pero mide el consumo de cuota. Cada ejecución se anota en `logs/consumo.jsonl`.
- **Calibración:** la estimación de cada talla es la media móvil del coste real de sus últimos 10 tickets (la última ejecución de cada uno, sin las cortadas por límite), sin pasar del tope. Con menos de 3 se usa el valor de la tabla. Los topes no cambian.
- Cada registro guarda además `tope`, `tokens`, `rondas_revisor`, `resultado` (`ok`/`fallo`/`limite`) y `verde_primera`.
- `./scripts/despachador-control.sh consumo` muestra por talla muestras, media, desviación, estimación, tope y % del tope.
- Si 2 de las últimas 3 muestras de una talla llegan al tope, o un mismo ticket llega al tope 2 o más veces, el log avisa de «posible talla mal asignada».
- **Equivalencia $eq → % de cuota Pro: pendiente de medir.** Anota el % semanal de Ajustes > Uso al empezar y al acabar una semana, sin uso interactivo (o descontándolo), y divide la diferencia entre los $eq de `consumo.jsonl` en esas fechas.
- Los presupuestos, el reinicio semanal, el descanso entre tickets y el modelo salen de `config/despachador.json` (ver abajo). Si el primer ticket no cabe, prueba con uno más pequeño.
- El agente usa el modelo configurado (`sonnet` por defecto), recibe unas normas de consumo según la talla y no usa la CLI de `jira`: el despachador publica en el ticket su resumen, el veredicto y el coste.
- **Main en rojo (ARQ-167)**: antes de elegir, `siguiente_ticket` consulta con `gh run list --branch main --event push --limit 1` el último run de `publicar.yml` (o `ci.yml`) de cada proyecto. Si concluyó en `failure`, descarta sus candidatos salvo los que tengan la etiqueta `arregla-main` (ponla en el ticket que arregla main), escribe «BOLO en pausa: main en rojo (url)» y no bloquea ningún ticket. Si `gh` falla, no filtra y lo anota en el log.
- Si Claude responde `usage_limit_reached`, el ticket vuelve a «Tareas por hacer» sin `bloqueado` ni comentario y el despachador no lanza nada hasta la hora de reinicio (`logs/pausa-hasta`; para reanudar antes, pon ahí una fecha pasada).
- En el despachador de la nube (Actions) `logs/` no persiste entre runs, así que allí solo cuenta el tope por ticket.

### Despertar ya (oficina)

El botón «⏰ Despertar ya» lanza una pasada inmediata del despachador (`launchctl kickstart gui/<uid>/dev.agentes-lab.despachador`, sin `-k`). Si ya hay una pasada en curso (cerrojo `logs/despachador.lock` tomado) no hace nada; si el servicio está apagado avisa de cómo encenderlo (`./scripts/despachador-control.sh encender`); si hay pausa manual, por límite o fuera de franja, la pasada terminará sin coger ticket y lo dice.

### Modo Nitro (oficina)

Interruptor para gastar a toda máquina cuando tú lo decides. Se activa con el botón «🚀 Nitro» de la oficina (`python3 scripts/oficina.py`, pide confirmación) o a mano con `touch logs/nitro`; se desactiva con el mismo botón o `rm logs/nitro`. `python3 scripts/despachador.py --estado` indica si está activo.

- **Se ignora**: el presupuesto de ritmo (día, ventana de 5 h, semana), la reserva de cuota y el descanso entre tickets.
- **Sigue vigente**: el tope por ticket (`--max-budget-usd`), la pausa por límite real de uso de Claude, la pausa manual, las franjas, la pausa por sesión interactiva, los bloqueos y las dependencias.
- **Aviso**: no caduca y no hay tope diario, así que el gasto puede dispararse. Desactívalo al terminar. El despachador y la oficina deben usar el mismo `logs/` (se lanzan desde el mismo clon; `DESPACHADOR_LOGS` solo lo cambia en el despachador).

### Configuración y perfil de plan

`config/despachador.json` se lee en cada arranque. El repo es público: no pongas datos personales. Si está mal (JSON roto, clave desconocida, número negativo, reinicio mal escrito), el despachador no arranca y dice qué corregir. Para comprobarlo: `python3 scripts/despachador.py --estado` (sin una pausa activa ni otro despachador en marcha, que salen antes de leer la configuración).

| Clave | Qué es | Por defecto |
|---|---|---|
| `plan` | `pro`, `max5`, `max20` o `api` | `pro` |
| `presupuestos` | `dia`, `5h` y `semana` en $eq; solo lo que quieras cambiar del perfil | `{}` |
| `reinicio` | Día y hora en punto del reinicio semanal, p. ej. `vie 16` | el del perfil |
| `descanso_minutos` | Entre el inicio de dos tickets (ARQ-165: sin descanso fijo) | 0 |
| `descanso_tras_fallo_minutos` | Espera tras un ticket fallido | 15 |
| `reserva_sesion_pct` | % de la sesión de 5 h que se deja libre según la cuota real | 15 |
| `modelo` | `sonnet`, `haiku` o `claude-sonnet-*`/`claude-haiku-*` (nunca Opus) | `sonnet` |
| `tareas` | Otras tareas: `{"nombre": {"horario": "08:30", "tope": 0.5}}`. De momento solo se valida; ninguna tarea lo usa aún | `{}` |

**Frenos del ritmo (ARQ-165)**, en el orden en que se aplican (`--estado` muestra «Freno actual» con el que manda):

| Freno | Cuándo frena | Por defecto |
|---|---|---|
| Cuota real | `logs/cuota.json` (origen `claude-code`, de menos de 20 min): sesión >= 100 - `reserva_sesion_pct` o semana >= 100 - `reserva_pct`. Con el dato fresco **sustituye** a los topes en $eq (sesión → día y 5 h; semana → semana; si falta uno de los dos %, su tope en $eq sigue vigente). Con el dato viejo o ausente mandan los topes en $eq | 15 % y 40 % |
| Descanso | Entre tickets; tras un fallo, `descanso_tras_fallo_minutos` | 0 y 15 min |
| Fallos seguidos | 3 fallos seguidos: pausa con la línea «corte por fallos» | 60 min |
| Día | Tope diario dinámico = (semana - gastado en la semana) / días hasta el reinicio (mínimo 1). Con `presupuestos.dia` explícito se respeta ese valor | dinámico |
| 5 h y semana | Presupuestos en $eq (y su reserva); solo frenan si no hay cuota real fresca que los sustituya | ver perfil |

Encadenado: tras HECHO o BLOQUEADO, la misma pasada busca otro ticket mientras lleve menos de 45 min, haya hecho menos de 5 y quepa en el presupuesto. Un límite de uso o un fallo al reclamar cortan. Antes de encadenar se reevalúan pausa manual, pausa por límite, franja y sesión interactiva (si alguna frena, la pasada termina con una línea en el log).

| Perfil | Día | 5 h | Semana | Reinicio |
|---|---|---|---|---|
| `pro` | 6 | 4 | 35 | viernes 9 |
| `max5` | 30 | 20 | 175 | viernes 9 |
| `max20` | 120 | 80 | 700 | viernes 9 |
| `api` | 5 | sin ventana | 25 | no hay cuota (la semana de gasto empieza el lunes) |

**El perfil `pro`** (el de por defecto) deja al despachador gastar como mucho 6 $eq al día, 4 $eq en cualquier ventana de 5 h (≈ la mitad de lo que da una ventana) y 35 $eq por semana (≈ 30 % de la cuota semanal); el resto queda para tu uso. Las cifras de `max5` y `max20` son las de `pro` multiplicadas por 5 y por 20: son orientativas, recalíbralas con tu consumo real. En `api` solo hay topes de gasto (día y semana) y no se admite `presupuestos.5h`.

**Hora de reinicio real**: el despachador no puede consultarla. Mírala en Claude, **Ajustes > Uso** (límite semanal), y anótala a mano en `reinicio` como día y hora local en punto (si cae a y pico, redondea hacia arriba). Revísala si cambias de plan.

Las variables `DESPACHADOR_PRESUPUESTO_DIA`, `DESPACHADOR_PRESUPUESTO_5H`, `DESPACHADOR_PRESUPUESTO_SEMANA` y `DESPACHADOR_REINICIO` mandan sobre el fichero (útil en Actions), también en `api`: si defines allí la de 5 h o la de reinicio, se aplican.

### Horarios y reserva de cuota

Todo en `config/despachador.json`. Solo impiden **arrancar**: un ticket ya en marcha termina.

- `franjas`: `permitidas` y `prohibidas`, en hora de `Europe/Madrid` (`{}` = sin restricción; las prohibidas mandan). Cada franja admite `dias` (`lun`...`dom`; sin él, todos), `desde` y `hasta` (`HH:MM`, `hasta` incluso `24:00`; sin ellas, el día entero). El intervalo es `[desde, hasta)` y, si cruza medianoche, `dias` es el día en que empieza.
  - Solo noches y fines de semana: `{"permitidas": [{"desde": "00:00", "hasta": "08:00"}, {"dias": ["sab", "dom"]}]}`
  - Fuera del horario laboral: `{"prohibidas": [{"dias": ["lun", "mar", "mie", "jue", "vie"], "desde": "09:00", "hasta": "18:00"}]}`
- `reserva_pct` (40): parte de la cuota del plan que queda para ti. El tope real de 5 h y de semana es `min(presupuesto, cuota × (1 − reserva_pct/100))`. Cuotas totales estimadas en $eq (5 h / semana): `pro` 8/110, `max5` 40/550, `max20` 160/2200 (extrapoladas); `api` no tiene reserva. Con los presupuestos por defecto y 40 % no recorta nada (`pro`: 4,8 y 66 frente a 4 y 35); actúa si subes los presupuestos o la reserva. Solo cuenta el gasto del despachador, no el tuyo en web o escritorio.
- `pausa_sesion_interactiva` (`false`): no arranca si hay un `claude` abierto en una terminal (aunque esté inactivo).
- `aceptar_talla_auto` (`false`): antes de buscar trabajo, el despachador estima la talla de los tickets pendientes sin ninguna etiqueta `talla-*` (heurística sin coste: longitud, puntos de lista y palabras clave; `scripts/estimar_talla.py`), les pone `talla-propuesta-x` y comenta el motivo. Confírmala cambiándola a `talla-x`. Con `true`, XS y S se aceptan solas (salvo tickets sin descripción). XL solo se propone, con la recomendación de partirlo. `--estimar` hace únicamente este paso.
- `./scripts/despachador-control.sh pausar 3` / `reanudar`: pausa manual (admite decimales). `estado` muestra consumo, reserva, franja, pausas y sesión.

La pausa manual y la detección de sesión son locales: el despachador en la nube solo aplica franjas y reserva.

### Coste por ticket (presupuesto y real)

El despachador rellena en cada ticket de `ARQ` y `BOLO` lo presupuestado y lo gastado. La lógica está en `scripts/costes.py`.

- **Al reclamar** el ticket fija el presupuesto según su talla: previsto = coste medio y tope = tope de la tabla anterior. Se fija una sola vez, con los factores de conversión de ese momento; cambiar después la talla o los factores no lo altera, y el coste real de ese ticket usa los mismos factores.
- **Al terminar cada ejecución** (bien, con error, publicación fallida, límite de uso o tiempo agotado) anota su coste y sus tokens (la suma de `modelUsage`). El real de un ticket suma todas sus ejecuciones, así que uno reintentado puede superar el tope, que es por ejecución.
- El detalle (presupuesto, tope y cada ejecución con los cuatro tipos de tokens) va en la propiedad de incidencia `consumo-agentes`. Un fallo al anotar costes solo se registra en el log: no cambia el resultado del ticket.

| Campo numérico en Jira | Contenido |
|---|---|
| `Presupuesto (EUR)` | Previsto de la talla (si ya tiene valor, no se toca) |
| `Coste real (EUR)` | Suma de las ejecuciones, en EUR imputados |
| `Cuota real (%)` | Lo mismo como % de la cuota semanal |
| `Tokens` | Entrada + salida + lectura y creación de caché (domina la lectura de caché) |

Los campos se crean a mano (administrador de Jira) y se añaden a las pantallas de edición y vista de ambos proyectos; se localizan por nombre. En proyectos team-managed no hay pantallas: cada campo se añade a **cada tipo de ticket** (tarea, error, historia…). Si no existen, el dato queda igualmente en la propiedad.

Parámetros (variables de entorno; admiten coma decimal):

| Variable | Por defecto |
|---|---|
| `DESPACHADOR_PRO_EUR_MES` | 18 |
| `DESPACHADOR_IVA` | 21 |
| `DESPACHADOR_CAPACIDAD_SEMANAL` | 120 ($eq) |

El workflow de la nube (`despachador.yml`) no pasa estas tres variables, así que usa los valores por defecto; si se cambian en el Mac, hay que añadirlas también al workflow.

Fórmulas: EUR/semana = mes × (1 + IVA/100) / (365,25 / 84) = 5,009; EUR por $eq = EUR/semana / capacidad = 0,04174; % de cuota = $eq / capacidad × 100 (0,833 por $eq).

**Recuperar el histórico** desde los logs de ejecución (`CLAVE-N-FECHA-HORA.log`):

```bash
python3 scripts/recuperar_costes.py                              # simula: tabla por ticket, sin red
python3 scripts/recuperar_costes.py --aplicar --ticket ARQ-1    # probar antes con un ticket
python3 scripts/recuperar_costes.py --aplicar                    # escribe en Jira; se puede repetir sin duplicar
```

`--logs DIR` (repetible, incluye subcarpetas) añade, por ejemplo, artefactos de la nube descargados; si se usa, hay que indicar también la carpeta local. Los tickets antiguos quedan sin presupuesto.

Limitaciones: no cuentan la revisión de PRs en GitHub Actions ni las sesiones interactivas; las ejecuciones en la nube anteriores a este cambio solo se recuperan mientras exista el artefacto (7 días); con ejecuciones `sin-dato` (log sin resultado) el coste real es un mínimo; los EUR son imputados (reparto de la cuota fija), no un gasto adicional; y la capacidad de 120 $eq (rango 110-130) no está contrastada, así que EUR y % pueden desviarse en torno a un 10 %.

### Runtime del despachador

El despachador de launchd no corre desde esta copia de trabajo, sino desde un worktree propio, `~/agentes-lab-runtime`, detached en el último tag `vX.Y.Z` **verificado**, con Python >= 3.11 y los logs en `~/agentes-lab/logs`. Así, cambiar de rama o editar a mano aquí no afecta al despachador.

- `./scripts/despachador-control.sh encender` genera el plist desde la plantilla `scripts/despachador.plist` (sustituye `__HOME__` y `__PYTHON__`), crea el runtime y arranca. Exige Python >= 3.11 (`DESPACHADOR_PYTHON` o `python3.12`/`python3.11`/`python3`); `/usr/bin/python3` no vale. `estado` muestra la versión del runtime.
- Antes de cada pasada, el plist ejecuta `scripts/actualizar-runtime.sh`: hace `git fetch --tags`, y si hay un tag más nuevo lo prueba en un worktree temporal (`pytest -q` y `despachador.py --simular`). Solo si pasa mueve el runtime a ese tag. Si falla, no toca el runtime, anota una línea en `logs/despachador.log`, guarda el tag en `logs/runtime-fallido` (no se reintenta) y deja la salida en `logs/runtime-verificacion.txt`.
- **El Python del runtime necesita `pytest`**: `$PY -m pip install pytest`. Sin él, la verificación falla y el runtime nunca se actualiza.
- Volver atrás: `git -C ~/agentes-lab-runtime checkout --detach vX.Y.Z` y borrar ese tag de `logs/runtime-fallido` si estaba.

### Despachador en la nube

`.github/workflows/despachador.yml` ejecuta el mismo `scripts/despachador.py` en GitHub Actions (cron cada 10 min, con los retrasos habituales de GitHub, y lanzamiento manual). Solo atiende `ARQ` (BOLO vive en el Mac). launchd sigue siendo una alternativa y su comportamiento no cambia: sin las variables de abajo, el script funciona como siempre.

Cómo funciona: el job `buscar` (solo Python) ejecuta `--simular` y publica `hay_ticket`; el job `despachar` solo se monta si hay ticket (instala `claude` y `jira-cli` con versión fijada; el sha256 de jira-cli se verifica), ejecuta el despachador y sube los logs como artefacto (7 días). Concurrencia 1. Git y `gh` usan un PAT propio (`DESPACHADOR_GH_TOKEN`), no `GITHUB_TOKEN`, porque con este último ni el PR ni la fusión dispararían los tests ni `publicar.yml`. El script quita los tokens de GitHub del entorno del agente `claude`, que lee texto de tickets y no debe poder hacer push.

**Motor alternativo (opencode + Ollama, ARQ-51)**: con `DESPACHADOR_MOTOR=opencode` (por defecto `claude`) el despachador lanza tres `opencode run` seguidos (planificador → programador → revisor, máx. 2 vueltas de corrección) con el modelo `ollama/nemotron-bolt-64k:latest`; el contexto pasa por `notas/plan.md` y `notas/hallazgos.md`. Solo coge tickets talla XS/S, exige que Ollama responda en `127.0.0.1:11434` (si no, no coge ni bloquea el ticket), registra `motor` en `logs/consumo.jsonl` con coste 0 y no entra en la calibración de costes. Conmutación manual; la automática ante `usage_limit_reached` queda para otra fase. Pendiente: sincronizar `.claude/agents` con `.opencode/agent` y la configuración de permisos de opencode.

**Opencode como alternativa automática (ARQ-35)**: cuando el presupuesto o la pausa por límite de uso no dejan lanzar Claude, el despachador coge UN ticket con la etiqueta `motor-opencode` (la pone una persona), talla XS/S y descripción con OBJETIVO, FICHEROS y HECHO CUANDO, y lo hace con opencode en su worktree. Si toca ficheros fuera de FICHEROS (salvo `tests/` y `notas/`) o fallan los tests, se descarta: se quita la etiqueta y el ticket vuelve a la cola normal de Claude (sin `bloqueado`). Si sale bien, el despachador sube `VERSION`, abre el PR **sin auto-merge** y pasa el ticket a «In Review» hasta que lo revise una persona o Claude.

Variables de entorno del script (todas opcionales): `DESPACHADOR_PROYECTOS` (p. ej. `ARQ`; sin ella, todos), `DESPACHADOR_LOGS`, `DESPACHADOR_WORKTREES`, `DESPACHADOR_PERMISOS` (por defecto `auto`; alternativa `bypassPermissions` si `auto` no funciona con el token OAuth en el runner), `JIRA_API_TOKEN` (sin ella, llavero de macOS; fuera de macOS es obligatoria).

#### Puesta en marcha (manual, antes de activar el cron)

1. Fusionar el PR a `main` (el cron solo corre desde `main`).
2. Settings, Environments: crear `despachador` con «Deployment branches: main».
3. Crear un PAT fine-grained solo para este repo: Contents RW, Pull requests RW, Actions RW, Metadata R (más Workflows RW solo si la nube debe procesar tickets que editen `.github/workflows/`). Guardarlo como secreto del environment: `DESPACHADOR_GH_TOKEN`. No debe estar en la lista de bypass de la ruleset.
4. Otros secretos del environment: `JIRA_API_TOKEN`, `JIRA_LOGIN` (correo; secreto, no variable) y `CLAUDE_CODE_OAUTH_TOKEN` (copiarlo también aquí si ya existe como secreto de repo).
5. Comprobar la ruleset de `main` (check `tests`) y «Allow auto-merge» (ver «Puesta en marcha de la puerta»).
6. Probar a mano: Actions, «Despachador», Run workflow con `simular=true`; después un ticket pequeño con `simular=false`. Comprobar que el PR del PAT dispara `Tests` y que la fusión dispara `Publicar`; si no, pasar a una GitHub App.
7. Decidir qué hace el Mac para no duplicar: `./scripts/despachador-control.sh apagar`, o dejarlo solo con BOLO añadiendo `DESPACHADOR_PROYECTOS=BOLO` en `EnvironmentVariables` de `scripts/despachador.plist` (el plist del repo no lo trae).
8. Activar el cron con la variable de repo `DESPACHADOR_NUBE=true`. Para detenerlo, borrarla o deshabilitar el workflow.

Limitaciones: los artefactos de un repo público los puede ver cualquiera con sesión de GitHub (no pongas datos privados en los tickets de ARQ); la sesión del agente consume cuota del plan de Claude, compartida con la revisión de PRs; si un run se cancela a mitad, el ticket queda «En curso» sin `bloqueado` y hay que moverlo a mano; no hay bloqueo cruzado entre Mac y nube. El agente `claude` conserva `JIRA_API_TOKEN` a propósito: `scripts/prompt-agente.md` le manda comentar y mover el ticket con `jira`; es el riesgo de inyección de prompt asumido (usa un token de Jira de alcance mínimo y revócalo si sospechas). El enlace al run que se comenta en Jira deja de servir cuando caducan los logs (7 días). GitHub desactiva los workflows con cron de un repo público tras 60 días sin actividad: si pasa, reactívalo en Actions. Un lanzamiento manual con `simular=true` espera en la cola si hay un `despachar` en curso (concurrencia 1).

## Repo y proyecto nuevos: `init-proyecto` y `doctor`

```sh
python3 scripts/init-proyecto.py --sitio https://tu-sitio.atlassian.net --clave ABC --repo ../mi-repo \
  --publicacion ninguna --test "python3 -m pytest -q"   # o cloudflare | script
python3 scripts/doctor.py --clave ABC                    # qué falta y cómo arreglarlo
```

`init-proyecto.py` añade el proyecto a `config/proyecto.json` (con `--reemplazar` descarta los ya configurados), copia las plantillas sin sobrescribir nada e imprime los pasos manuales (transiciones, secretos, ruleset). `doctor.py` es de solo lectura.

## Informe de consumo y alertas

`./scripts/resumen-semanal.sh` (wrapper de `scripts/informe_consumo.py`) lee los logs locales (`logs/`) y muestra el gasto de la semana de cuota en EUR y % de cuota, por proyecto, talla y ticket, con proyección, topes superados y ejecuciones fallidas. Los tickets sin talla o sin coste salen aparte como «sin dato», nunca como 0.

- `--json`, `--semana-pasada`, `--logs DIR`, `--html [RUTA]` (por defecto `logs/informe-semanal.html`: un solo fichero con CSS y SVG inline, sin JS ni URLs externas) y `--alertas`.
- El despachador avisa en su log al 80 % y 100 % del presupuesto semanal, una vez por semana (estado en `logs/alertas-semana.json`).
- `config/despachador.json`, claves opcionales: `notificar` (true: notificación de macOS al pausarse por límite de uso; por defecto false) y `ticket_tracker` (clave de ticket, p. ej. `ARQ-30`, donde comentar las alertas; sin ella solo log).
- Solo vale en local: la ejecución en Actions no conserva `logs/`.

## Laboratorio de innovación

Cómo se proponen, prueban y deciden las mejoras (proceso, ficha de PoC, agente de radar, presupuesto y registro de decisiones): [docs/laboratorio-innovacion.md](docs/laboratorio-innovacion.md). Plantilla: [docs/innovacion/ficha-poc.md](docs/innovacion/ficha-poc.md); decisiones: [docs/innovacion/registro-decisiones.md](docs/innovacion/registro-decisiones.md). Regla: sin PoC y valoración no se incorpora nada.

## Sprint semanal

`scripts/sprint.py` genera cada viernes (desde `scripts/resumen-semanal.sh`) `notas/sprints/AAAA-Wss.md`
con lo hecho, el gasto frente al presupuesto, incidencias y delta vs la semana anterior, y lo comenta en ARQ-66.
Un solo fichero por semana (idempotente). Si Jira falla, el fichero se escribe igualmente.
El fichero se nombra por la semana ISO de la fecha de inicio del informe (p. ej. `2026-W50.md`).
A mano: `python3 scripts/sprint.py --semana-pasada [--comentar]` (sin `--comentar` solo escribe el fichero).
Los tickets se acotan a la ventana del informe (resueltos dentro de ella, más los no resueltos para bloqueados y arrastrados).
Limitación: «éxito a la primera» cuenta los tickets finalizados sin ejecuciones fallidas registradas; el informe de consumo
no da ejecuciones por ticket, así que es aproximado (se marca así en el markdown). El comparativo con el sprint anterior
solo incluye el gasto.

## Modelo, esfuerzo y contexto por talla (ARQ-27)

`config/despachador.json`, clave `tallas` (`xs`, `s`, `m`, `l`): `turnos`, `contexto` (`max_skills`, `max_tokens`) y `roles` (`principal`, `planificador`, `programador`, `revisor`) con `modelo` (sonnet o haiku, nunca Opus) y `esfuerzo`. `null` deja el comportamiento de siempre. No afecta a opencode.

**Skills por talla (ARQ-28)**: `skills` (siempre) y `skills_web` (solo si se tocan `web/` o `web-pyodide/`). El despachador las indica en el prompt y veta las demás con `--disallowedTools`. `[]` es «ninguna»; `null`, sin restricción.

| Talla | `skills` | `skills_web` |
|---|---|---|
| XS | ninguna | ninguna |
| S | `python-testing` | `modern-web-guidance`, `accessibility` |
| M y L | `python-testing`, `search-first`, `security-review` | `modern-web-guidance`, `accessibility` |

`verification-loop`, `tdd-workflow` y `code-reviewer` no están vendorizadas (ARQ-15): sus pautas ya van en los agentes. `python3 scripts/despachador.py --consumo` compara coste y rondas del revisor con y sin cada skill (las declaradas por el agente); con suficientes tickets, se quitan de la tabla las que no compensen. No es un experimento controlado: tickets distintos, tómese como indicio. Medición y límites de la CLI en `docs/innovacion/ARQ-27-medicion.md`.
