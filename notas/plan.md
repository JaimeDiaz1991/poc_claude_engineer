# Plan CONV-8: GitHub Actions 4/4, despachador en la nube (sin depender del Mac)

## Objetivo

Que `scripts/despachador.py` pueda ejecutarse en GitHub Actions (cron + `workflow_dispatch`) y procese solo tickets de CONV, sin llavero, sin worktrees fuera del runner, con logs como artefactos y concurrencia 1, manteniendo launchd como alternativa y sin cambiar nada de su comportamiento por defecto en el Mac.

## Decisiones (cerradas aquí; dudas en «Riesgos»)

| # | Decisión | Motivo |
|---|---|---|
| D1 | **Token propio para git/gh en la nube**: secreto `DESPACHADOR_GH_TOKEN` (PAT fine-grained, solo este repo). Alternativa documentada: GitHub App con `actions/create-github-app-token`. | Con `GITHUB_TOKEN`, ni el push, ni el PR, ni la fusión (tampoco la del auto-merge) disparan workflows. Resultado: el check `tests` nunca aparecería («el CI no arrancó») y, aun fusionado, `publicar.yml` (evento `push`) no correría y `esperar_publicacion` expiraría. Un `workflow_dispatch` de `ci.yml` arreglaría el check pero no el push de `publicar.yml` (el despachador filtra `event == push`), así que no basta. |
| D2 | **Interruptor**: la variable de repo `DESPACHADOR_NUBE=true` activa el cron. Sin ella el job se salta (el `workflow_dispatch` manual sí corre). | Mergear el workflow no cambia nada hasta que el usuario lo decida. Evita que Mac y nube coincidan. |
| D3 | **Filtro de proyectos**: `DESPACHADOR_PROYECTOS` (lista separada por comas, p. ej. `CONV`). Filtra `PROYECTOS` y, por tanto, `JQL_PENDIENTES` (se construye desde las claves filtradas). Sin variable: todos (Mac igual que hoy). Clave desconocida: error claro. | BOLO no existe en el runner. |
| D4 | **Rutas por entorno**: `DESPACHADOR_LOGS` (por defecto `raíz/logs`) y `DESPACHADOR_WORKTREES` (por defecto `<repo>-worktrees`, solo CONV/primer proyecto en la nube; en Actions `$RUNNER_TEMP/worktrees`). Sin cambios si no están definidas. | El runner es efímero; así los logs están en una ruta conocida para el artefacto. |
| D5 | **Token de Jira**: `cargar_token()` usa `JIRA_API_TOKEN` si existe; si no y es macOS, el llavero; si no, `RuntimeError` claro. | Hoy ya respeta el entorno; falta el error limpio fuera de macOS. |
| D6 | **Buscar antes de montar**: job `buscar` (solo Python stdlib, ~30 s) ejecuta `despachador.py --simular` y publica `hay_ticket` en `GITHUB_OUTPUT`; el job `despachar` (instala jira-cli, claude, deps) solo corre si hay ticket. | Cada 10 min la mayoría de runs no tienen trabajo; no se instala nada en vano. |
| D7 | **Endurecimiento**: `lanzar_agente` quita del entorno del subproceso `claude` los tokens de GitHub (`GH_TOKEN`, `GITHUB_TOKEN`, `DESPACHADOR_GH_TOKEN`). Mantiene `JIRA_API_TOKEN` (el agente usa `jira`) y `CLAUDE_CODE_OAUTH_TOKEN`. | El agente lee texto de tickets (inyección de prompt); no debe poder hacer push. Los push los hace el despachador. |
| D8 | **Entorno `despachador`** (environment de GitHub limitado a `main`) con los secretos, más guarda `github.ref == 'refs/heads/main'` en el job. | Un `workflow_dispatch` desde otra rama no ve secretos. Mismo patrón que `produccion`. |
| D9 | Mensajes de `bloquear`: «Log en el Mac: ruta» pasa a «Log: ruta» en local, o el enlace al run (`GITHUB_SERVER_URL/GITHUB_REPOSITORY/actions/runs/GITHUB_RUN_ID`) en Actions. | El usuario debe poder encontrar el artefacto. |

## Pasos (cada uno verificable)

1. **Config por entorno en `scripts/despachador.py`** (tests primero).
   - Funciones puras: `filtrar_proyectos(todos: dict, env) -> dict`, `construir_jql(claves)`, `ruta_logs(env)`, `ruta_worktrees(proyecto, env)`.
   - `PROYECTOS`, `JQL_PENDIENTES`, `LOGS` se calculan con ellas al importar. `Proyecto.worktrees` respeta `DESPACHADOR_WORKTREES`.
   - Verificación: `pytest tests/test_despachador.py`; sin variables, los tests existentes (`test_jql_incluye_todos_los_proyectos`, `test_cada_clave_va_a_su_repo`) pasan intactos.
2. **`cargar_token`** (D5) y **mensaje de log** (D9, función `descripcion_log(log_agente, env)`).
3. **`lanzar_agente` con entorno saneado** (D7) y modo de permisos configurable `DESPACHADOR_PERMISOS` (por defecto `auto`, como hoy; en nube se podrá cambiar si `auto` no está disponible con token OAuth, ver riesgos). Función pura `entorno_agente(env)`.
4. **`--simular` escribe `hay_ticket=true|false` (y `clave=`) en `$GITHUB_OUTPUT`** si la variable existe; sin ella, igual que hoy. Además, ruta de ayuda de `main` cuando falta el cerrojo: `fcntl` ya existe en Linux, sin cambios.
5. **Workflow `.github/workflows/despachador.yml`** (nuevo):
   - `on: schedule: cron "*/10 * * * *"` + `workflow_dispatch` con input booleano `simular`. Sin `pull_request`. Comentario de cabecera: el cron solo corre desde `main`; mínimo real de GitHub, retrasos posibles.
   - `permissions: {}` a nivel de workflow (todo lo hace el PAT); `concurrency: {group: despachador, cancel-in-progress: false}` a nivel de workflow (concurrencia 1; GitHub guarda solo un run pendiente: aceptable porque el cron repite).
   - Job `buscar`: `if: github.ref == 'refs/heads/main' && (vars.DESPACHADOR_NUBE == 'true' || github.event_name == 'workflow_dispatch')`; `environment: despachador`; checkout (SHA fijado como en `ci.yml`, `persist-credentials: false`), `setup-python`, ejecuta `python scripts/despachador.py --simular` con `env`: `DESPACHADOR_PROYECTOS: CONV`, `JIRA_API_TOKEN`, `JIRA_LOGIN` (secretos). Salida `hay_ticket`.
   - Job `despachar`: `needs: buscar`, `if: needs.buscar.outputs.hay_ticket == 'true' && !inputs.simular`, `timeout-minutes: 180` (agente 60 + fusión 25 + publicación 45 + margen), `environment: despachador`. Pasos:
     a. checkout `fetch-depth: 0`, `persist-credentials: false`.
     b. `setup-python` 3.12 + `pip install -r requirements-dev.txt`; `setup-node` 24.
     c. Instalar `claude` con `npm i -g @anthropic-ai/claude-code@<versión exacta>` (versión fijada en `env` del workflow).
     d. Instalar `jira-cli` desde su release, versión fijada y **verificada con sha256** (el hash va literal en el workflow; el programador lo obtiene del `checksums` de la release). Escribir `~/.config/.jira/.config.yml` (o `jira init` no interactivo) con `login: $JIRA_LOGIN` leído del secreto, nunca del repo; `JIRA_API_TOKEN` por entorno.
     e. Identidad git: `user.name "github-actions[bot]"`, `user.email "41898282+github-actions[bot]@users.noreply.github.com"` (no es dato personal). Credenciales: `gh auth setup-git` con `GH_TOKEN` del PAT.
     f. Paso «Despachador»: `python scripts/despachador.py` con `env`: `GH_TOKEN` (secreto `DESPACHADOR_GH_TOKEN`), `JIRA_API_TOKEN`, `JIRA_LOGIN`, `CLAUDE_CODE_OAUTH_TOKEN`, `DESPACHADOR_PROYECTOS: CONV`, `DESPACHADOR_LOGS: ${{ runner.temp }}/logs`, `DESPACHADOR_WORKTREES: ${{ runner.temp }}/worktrees`. Si falta alguno de los secretos obligatorios, paso previo que sale con `::error::` claro (patrón `TIENE_TOKEN` de `revision-claude.yml`).
     g. `actions/upload-artifact` (SHA fijado) con `if: always()`, `path: ${{ runner.temp }}/logs`, `retention-days: 7`, `if-no-files-found: ignore`.
   - **Ningún `${{ }}` dentro de `run:`**: todo por `env`.
6. **Documentación**: README (sección «Desarrollo autónomo desde Jira») con subsección «Despachador en la nube» y la puesta en marcha manual (abajo); `CLAUDE.md` (una línea en «Modo autónomo»: existe modo nube, launchd sigue como alternativa); `scripts/despachador.py` docstring («Mac» ya no es el único sitio).
7. **Coexistencia Mac/nube** (documentar, sin código nuevo): para no duplicar, o `./scripts/despachador-control.sh apagar`, o dejar el Mac solo con BOLO añadiendo `DESPACHADOR_PROYECTOS=BOLO` en `EnvironmentVariables` de `scripts/despachador.plist`. **No** se modifica el plist por defecto (el Mac sigue igual). Un test garantiza que el plist del repo no define el filtro.
8. Verificación final: `python3 -m pytest -q` y `npm test`; `python3 scripts/despachador.py --simular` en el Mac sigue mostrando el ticket sin cambios.

## Tests

`tests/test_despachador.py` (añadir):
- `TestFiltroProyectos`: sin env, ambos proyectos; `DESPACHADOR_PROYECTOS=CONV` solo CONV; con espacios y minúsculas; clave desconocida lanza error; `construir_jql(["CONV"])` contiene `project IN (CONV)` y `bloqueado`, y no `BOLO`.
- `TestRutasPorEntorno`: `DESPACHADOR_LOGS` y `DESPACHADOR_WORKTREES` cambian rutas; sin ellas, las de siempre.
- `TestCargarToken`: con `JIRA_API_TOKEN` no llama a `security`; sin él y en macOS llama a `security` (mock de `sh`); sin él y en Linux lanza `RuntimeError` con mensaje sobre `JIRA_API_TOKEN`.
- `TestEntornoAgente`: `entorno_agente` elimina `GH_TOKEN`, `GITHUB_TOKEN`, `DESPACHADOR_GH_TOKEN` y conserva `JIRA_API_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`; `lanzar_agente` pasa ese `env` (mock de `subprocess.run`).
- `TestSimularGithubOutput`: con `GITHUB_OUTPUT` a un temporal escribe `hay_ticket=true`/`false`; sin la variable no escribe nada.
- `TestDescripcionLog`: en Actions devuelve la URL del run; en local, la ruta.
- Regresión: `test_plist_no_define_filtro` (el Mac por defecto no cambia).

`tests/test_workflow_despachador.py` (nuevo, reutiliza `bloques_jobs`, `bloques_run`, `_sin_comentarios` de `tests/test_workflow_publicar.py`):
- Eventos: `schedule` con cron y `workflow_dispatch`; no hay `pull_request` ni `pull_request_target`.
- `concurrency` con grupo `despachador` y `cancel-in-progress: false`.
- `permissions` de primer nivel restringidos (sin `contents: write`).
- Todos los `uses:` fijados por SHA de 40 hex con comentario `# vX`; los SHA que coincidan con otros workflows son los mismos.
- Ningún `run:` interpola `${{`.
- Los secretos solo aparecen bajo `env:` (nunca en `run:`) y `DESPACHADOR_PROYECTOS: CONV` está presente.
- Guarda `refs/heads/main`, `environment: despachador`, interruptor `vars.DESPACHADOR_NUBE`, `timeout-minutes` en ambos jobs.
- `upload-artifact` con `if: always()` y `retention-days`.
- No hay correos (`@`) en el workflow salvo el `users.noreply.github.com` del bot.
- `checkout` siempre con `persist-credentials: false`.

## Puesta en marcha manual (usuario; antes de poner `DESPACHADOR_NUBE=true`)

1. Fusionar este PR a `main` (el cron solo corre desde `main`).
2. Settings → Environments → crear `despachador`, con «Deployment branches: main».
3. Crear el PAT fine-grained (solo este repo): Contents RW, Pull requests RW, Actions RW (para releer runs), Metadata R. **Workflows RW solo si quieres que la nube procese tickets que editen `.github/workflows/`** (si no, el push se rechaza y el ticket se bloquea). Guardarlo como secreto del environment: `DESPACHADOR_GH_TOKEN`.
4. Secretos del environment `despachador`: `JIRA_API_TOKEN` (el mismo token de Jira), `JIRA_LOGIN` (correo; es dato personal, por eso secreto y no variable), `CLAUDE_CODE_OAUTH_TOKEN` (de `claude setup-token`, ya existe como secreto de repo para la revisión; hay que copiarlo también al environment).
5. Comprobar que la ruleset de `main` exige `tests` y que «Allow auto-merge» está activo (ver «Puesta en marcha de la puerta»); el PAT no debe estar en la lista de bypass.
6. Lanzar a mano: Actions → «Despachador» → Run workflow con `simular=true` (valida Jira, jira-cli y secretos sin tocar nada). Luego un ticket de prueba pequeño con `simular=false`.
7. Decidir qué hace el Mac: `./scripts/despachador-control.sh apagar`, o filtro `DESPACHADOR_PROYECTOS=BOLO` en el plist.
8. Poner la variable de repo `DESPACHADOR_NUBE=true`. Para detener la nube: borrarla (o deshabilitar el workflow).

## Riesgos y dudas abiertas

- **Merge e inicio de CI con PAT**: confirmar en la primera prueba real que el PR creado con el PAT dispara `Tests` y que la fusión dispara `publicar.yml`. Si el repo sigue sin reaccionar, pasar a GitHub App.
- **Repo público**: los artefactos y logs de Actions de un repo público son visibles para cualquiera con sesión de GitHub (contenido de tickets, salida del agente). Mitigación: retención 7 días, el despachador no imprime tokens; los tickets de CONV no deben llevar datos privados. Decisión del usuario si lo acepta.
- **`claude -p --permission-mode auto --permission-prompts none` con token OAuth en un runner**: puede no estar disponible; por eso `DESPACHADOR_PERMISOS` configurable (alternativa: `bypassPermissions`, aceptable en un runner efímero con tokens saneados). Verificar con la prueba `simular=false`.
- **Uso del plan Pro**: una sesión de agente de hasta 60 min consume cuota del `CLAUDE_CODE_OAUTH_TOKEN`; se comparte con la revisión de PRs.
- **jira-cli no interactivo**: el formato exacto del config y los flags de `jira init` hay que probarlos; se prefiere escribir el YAML (login desde el secreto). El hash sha256 de la release hay que fijarlo a mano.
- **Cron**: GitHub puede retrasar o saltarse ejecuciones; con jobs largos, solo se encola un run pendiente. Se corre cada 10 min aunque no haya trabajo (job `buscar` barato; en repo público no gasta minutos facturables).
- **Run cancelado a mitad** (cancelación manual, caída del runner): el ticket queda «En curso» sin `bloqueado`; hay que moverlo a mano. No se resuelve en esta fase; se documenta.
- **Doble despachador** si Mac y nube están activos con CONV: documentado el modo de evitarlo (paso 7); no hay bloqueo cruzado.
- **Alcance de `CLAUDE.md`**: modificar sus instrucciones requiere visto bueno del usuario; es un cambio de una línea y el orquestador debe confirmarlo.

## Archivos a tocar

- `scripts/despachador.py` (pasos 1-4)
- `.github/workflows/despachador.yml` (nuevo)
- `tests/test_despachador.py`, `tests/test_workflow_despachador.py` (nuevo)
- `README.md`, `CLAUDE.md` (documentación)
- `scripts/despachador.plist`, `scripts/despachador-control.sh`: sin cambios.
