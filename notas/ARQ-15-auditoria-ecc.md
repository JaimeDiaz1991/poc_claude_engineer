# ARQ-15: auditoría de ECC (affaan-m/ECC, MIT)

Clonado con `git clone --depth 1` desde la fuente oficial en `/tmp/ecc-audit` (fuera del repo, aislado), commit `4adeee6`.
No se ejecutó `install.sh`, `npx` ni ningún script del repo: solo lectura (`grep`, `wc`, `sed`).
Catálogo completo: 328 skills, 72 agentes, `commands/` aparte. Tokens = bytes/4 (estimación).

## Auditoría de los candidatos

| Elemento | Qué hace | Comandos / hooks | Herramientas | ~Tokens | Solape con actuales |
|---|---|---|---|---|---|
| skill `tdd-workflow` | TDD rojo-verde-refactor, 80 % cobertura, unit/integ/E2E | Ejemplos bash/npm; exige revisión humana de comandos; sin hooks | Bash (en ejemplos) | 5800 | programador (ya hace tests primero) |
| agente `tdd-guide` | Impone tests primero | Ninguno | Read, Write, Edit, Bash, Grep | 970 | programador |
| skill `security-review` (+ `cloud-infrastructure-security.md`) | Checklist de secretos, entradas, CSP, API | Solo ejemplos de código | Ninguna propia | 3200 (+ anexo) | revisor (sin checklist de seguridad) |
| agente `security-reviewer` | Revisión OWASP, secretos, SSRF | Ninguno | Read, Grep, Glob, Bash | 1360 | revisor, parcial |
| skill `verification-loop` | 6 fases: build, tipos, lint, tests, grep de secretos, diff | Bash (npm, pyright, ruff, grep, git diff); no instala hooks, solo los menciona | Bash | 990 | despachador ya verifica tests; solape alto |
| agente `code-reviewer` | Revisión general con severidades | Ninguno | Read, Grep, Glob, Bash | 3470 | revisor (solape total, 3x más largo) |
| agente `python-reviewer` | PEP 8, tipos, idiomas, seguridad en Python | Ninguno | Read, Grep, Glob, Bash | 1100 | revisor, complementa |
| skill `python-testing` | pytest: fixtures, mocks, parametrize, cobertura | Ejemplos pytest | Ninguna propia | 4900 | programador (poca guía pytest) |
| skill `e2e-testing` | Playwright, Page Object, flaky | npx playwright (ejemplos) | Bash en ejemplos | 2040 | no existe; el PWA solo usa `npm test` |
| skill `search-first` | Buscar antes de programar (adoptar/extender/construir) | Ninguno; menciona agente `researcher` (no incluido) | Web/gh/MCP si existen | 2050 | planificador, parcial |
| skill `context-budget` | Redirige a `/context`; auditoría estática solo bajo petición | Ninguno (por defecto no usa herramientas) | Ninguna | 1560 | nada; el valor es bajo (ya existe `/context`) |
| skill `coding-standards` | Convenciones genéricas (sesgo TS/React) | Ninguno | Ninguna | 3200 | revisor; poco útil en Python |
| skill `architecture-decision-records` | ADRs en `docs/adr/`, pide confirmación antes de escribir | Ninguno | Write | 1800 | ya hay `docs/innovacion/registro-decisiones.md` |
| agente `planner` | Planes por fases con archivos y riesgos | Ninguno | Read, Grep, Glob (modelo opus) | 2010 | planificador (solape total) |

Ninguno de los 14 lanza hooks por sí mismo ni envía datos fuera. Los ejemplos con `npx`/`pip` son texto, no se ejecutan al instalar.

## Resto del catálogo (Python / Workers / PWA)

No hay nada específico de Cloudflare Workers ni PWA/service workers (solo menciones sueltas en `vite-patterns`, `typescript-patterns` y el anexo cloud de `security-review`).
Útiles: `python-patterns` (4200 tok), `security-scan` (usa `npx ecc-agentshield`: descargaría un paquete externo, requiere PoC y valoración), `accessibility` (1800 tok, WCAG 2.2 para la PWA),
`click-path-audit` (2000 tok, bugs de estado en UI), `browser-qa` (necesita MCP de navegador), `safety-guard` (630 tok, pero se solapa con permisos de Claude Code).
Descartada por tamaño y riesgo: `gateguard` (~10900 tok, PreToolUse que bloquea herramientas; incompatible con modo autónomo).

## Shortlist (7 elementos)

| # | Elemento | Motivo | Riesgo | Cómo incorporarlo |
|---|---|---|---|---|
| 1 | agente `python-reviewer` | Checklist Python específico que el revisor no tiene; corto | Bajo (solo lectura + Bash) | Copiar a `.claude/agents` quitando "MUST BE USED"; que el revisor lo invoque en cambios `.py` |
| 2 | agente `security-reviewer` | Cubre OWASP/secretos/SSRF; el despachador publica y toca Cloudflare | Bajo-medio (Bash) | Pasada opcional en tickets que toquen `web/`, workflows o secretos |
| 3 | skill `security-review` (solo SKILL.md + anexo cloud) | Checklist reutilizable por el revisor | Bajo | Leer bajo demanda, no cargar siempre |
| 4 | skill `python-testing` | Mejora de la guía de pytest del programador | Bajo | Extraer ~30 líneas útiles al `programador.md`, no cargar entera (4900 tok) |
| 5 | skill `accessibility` | La PWA no tiene guía de WCAG | Bajo | Usar con `modern-web-guidance` en tickets de UI |
| 6 | skill `search-first` | Evita reinventar utilidades | Bajo (sin researcher incluido) | Extraer la matriz adoptar/extender/construir al planificador |
| 7 | skill `e2e-testing` | Hoy no hay E2E de la PWA | Medio (Playwright añade dependencia y tiempo de CI) | Solo tras una PoC; ver `docs/laboratorio-innovacion.md` |

Todo elemento adoptado pasa por PoC y valoración (ticket con etiqueta `innovacion`) antes de incorporarlo; este ticket solo elige.

## Descartes y motivo

| Elemento | Motivo |
|---|---|
| `continuous-learning`, `continuous-learning-v2` | Descartados por el ticket: hooks que observan sesiones y escriben memoria; riesgo de privacidad |
| `/astra-review` | Descartado por el ticket: envía el diff a OpenAI (confirmado, `commands/astra-review.md` cita OpenAI) |
| `/multi-backend`, `/multi-execute`, `/multi-frontend`, `/multi-plan`, `/multi-workflow` | Descartados por el ticket: orquestación multimodelo externa; choca con el despachador |
| `tdd-workflow`, `tdd-guide` | Solape total con `programador`; 5800 tok |
| `code-reviewer` | Solape total con `revisor`; 3470 tok |
| `planner` | Solape total con `planificador`; modelo opus (coste) |
| `verification-loop` | El despachador ya verifica; sesgo npm/TS; solape alto |
| `context-budget` | Solo redirige a `/context`; sin valor |
| `coding-standards` | Genérico y con sesgo TS/React; poco útil en Python |
| `architecture-decision-records` | Ya existe un registro de decisiones; añadiría `docs/adr/` duplicado |
| `gateguard` | ~10900 tok y PreToolUse bloqueante, incompatible con modo autónomo |
| `security-scan` | `npx` descarga un paquete externo; solo si una PoC lo justifica |
