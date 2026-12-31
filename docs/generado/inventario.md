<!-- GENERADO por scripts/documentacion.py: no lo edites a mano. -->

# Inventario de la factoría

Leído del código y la configuración. Si no coincide, el check `tests` falla; se regenera con `python3 scripts/documentacion.py generar`.

## Agentes

Fuente: [`.claude/agents`](../../.claude/agents)

| Agente | Para qué | Herramientas |
|---|---|---|
| [`constructor`](../../.claude/agents/constructor.md) | Planifica e implementa un ticket en un solo contexto (planificador + programador fusionados, ARQ-176). Úsalo en lugar de planificador y programador cuando el esquema fusionado esté activo; el revisor sigue separado. | Read, Write, Edit, Glob, Grep, Bash |
| [`controlador`](../../.claude/agents/controlador.md) | Estima, audita datos y revisa cálculos sobre lo que puede consultar, y devuelve sus conclusiones. Solo lectura. | Read, Glob, Grep |
| [`planificador`](../../.claude/agents/planificador.md) | Convierte una petición en un plan de trabajo concreto antes de escribir código. Úsalo al inicio de cada tarea nueva. | Read, Glob, Grep, Write |
| [`programador`](../../.claude/agents/programador.md) | Implementa el plan recibido explícitamente del orquestador, escribiendo primero los tests. Úsalo después del planificador. | Read, Write, Edit, Glob, Grep, Bash |
| [`python-reviewer`](../../.claude/agents/python-reviewer.md) | Expert Python code reviewer specializing in PEP 8 compliance, Pythonic idioms, type hints, security, and performance. Use for all Python code changes. Invócalo solo desde el revisor o el orquestador, nunca en modo autónomo sin ticket. | Read, Grep, Glob, Bash |
| [`radar`](../../.claude/agents/radar.md) | Agente friki. Revisa fuentes oficiales de novedades de IA y redacta un informe breve (máx. 5 propuestas) para el laboratorio. Solo lectura. | Read, Glob, Grep, Write |
| [`revisor`](../../.claude/agents/revisor.md) | Revisa con ojos nuevos el código del programador, buscando errores y casos no cubiertos. Úsalo después del programador. | Read, Glob, Grep, Bash |
| [`security-reviewer`](../../.claude/agents/security-reviewer.md) | Security vulnerability detection and remediation specialist. Use after writing code that handles user input, authentication, API endpoints, or sensitive data. Flags secrets, SSRF, injection, unsafe crypto, and OWASP Top 10 vulnerabilities. Invócalo solo desde el revisor o el orquestador, nunca en modo autónomo sin ticket. | Read, Grep, Glob, Bash |

## Motores

Fuente: [`scripts/motores.py`](../../scripts/motores.py)

| Motor | Tallas que admite | Política de coste | Adaptador | No atiende prioridad |
|---|---|---|---|---|
| `claude` | todas las despachables | `presupuesto` | `legacy-claude` | — |
| `opencode` | XS, S | `cero-local` | `legacy-opencode` | highest |
| `codex` | todas las despachables | `presupuesto` | `codex-app-server` | — |

## Preferencia en Auto

Fuente: [`config/despachador.json`](../../config/despachador.json)

| Configuración del repo | Orden |
|---|---|
| motores_auto | `codex` → `claude` → `opencode` |

## Límites de encadenado

Fuente: [`scripts/despachador.py`](../../scripts/despachador.py)

| Límite | Valor |
|---|---|
| Tickets por pasada | 5 |
| Tiempo para iniciar otro ticket (min) | 45 |

## Tallas

Fuente: [`scripts/despachador.py`](../../scripts/despachador.py)

| Etiqueta | Coste estimado ($eq) | Tope ($eq) | Flujo |
|---|---|---|---|
| `talla-xs` | 0,25 | 1,00 | Trabaja tú solo, SIN subagentes (ni planificador, ni programador, ni revisor). Haz el cambio mínimo, pasa los tests y revisa tú mismo el diff. |
| `talla-s` | 0,55 | 1,80 | Sin planificador: implementa tú o con `programador`, y UNA sola pasada de `revisor`. |
| `talla-m` | 0,90 | 2,70 | Flujo completo planificador → programador → revisor, con UNA vuelta de cambios como máximo. |
| `talla-l` | 1,60 | 4,50 | Flujo completo, máximo 2 vueltas de revisión. Si ves que no cabe en el tope, entrega una primera parte útil y propón el resto como tickets nuevos en el JSON (campo «pendiente»). |

## Checkpoints de una ejecución

Fuente: [`scripts/traspasos.py`](../../scripts/traspasos.py)

| Fase | Puede pasar a |
|---|---|
| `iniciada` | `planificada` |
| `planificada` | `implementada` |
| `implementada` | `revisada` |
| `revisada` | `implementada`, `completada` |
| `completada` | — |

## Etapas de la traza

Fuente: [`scripts/traza.py`](../../scripts/traza.py)

| Orden | Etapa |
|---|---|
| 1 | `refinado` |
| 2 | `planificado` |
| 3 | `construyendo` |
| 4 | `validando` |
| 5 | `en_pr` |
| 6 | `desplegado` |

## Riesgo alto por ruta

Fuente: [`scripts/riesgo.py`](../../scripts/riesgo.py)

| Motivo | Patrones |
|---|---|
| workflows o configuración de GitHub | `.github/*` |
| despachador o motor | `scripts/*` |
| guía o configuración de la factoría | `factory_rules.md` `mission.md` `docs/misiones/*` `config/*` `claude.md` `agents.md` `.claude/*` `.opencode/*` `opencode.json` |
| secretos o permisos | `*.env` `*.env.*` `.env*` `*/.env*` `*secret*` `*secreto*` `*credential*` `*.pem` `*.key` |
| datos de usuario o migraciones | `*migra*` `*.sql` `*storage*` `*almacen*` |
| dependencias | `*package.json` `*package-lock.json` `*requirements*.txt` `*pyproject.toml` `*uv.lock` |
| puerta de CI o publicación | `*conftest.py` `*pytest.ini` `*tox.ini` `*setup.cfg` `*wrangler.*` `*publicar.sh` `*publish.sh` |

## Skills

Fuente: [`.claude/skills.lock.json`](../../.claude/skills.lock.json)

| Skill | Fuente | Versión |
|---|---|---|
| [`accessibility`](../../.claude/skills/accessibility/SKILL.md) | affaan-m/ECC | `4adeee6732a1` |
| [`modern-web-guidance`](../../.claude/skills/modern-web-guidance/SKILL.md) | npm:modern-web-guidance | `1.0.4` |
| [`python-testing`](../../.claude/skills/python-testing/SKILL.md) | affaan-m/ECC | `4adeee6732a1` |
| [`search-first`](../../.claude/skills/search-first/SKILL.md) | affaan-m/ECC | `4adeee6732a1` |
| [`security-review`](../../.claude/skills/security-review/SKILL.md) | affaan-m/ECC | `4adeee6732a1` |

## Workflows

Fuente: [`.github/workflows`](../../.github/workflows)

| Fichero | Nombre | Se dispara con |
|---|---|---|
| [`ci.yml`](../../.github/workflows/ci.yml) | Tests | `push`, `pull_request`, `workflow_dispatch`, `workflow_call` |
| [`codeql.yml`](../../.github/workflows/codeql.yml) | CodeQL | `pull_request`, `push`, `schedule` |
| [`dependabot-automerge.yml`](../../.github/workflows/dependabot-automerge.yml) | Dependabot auto-merge | `pull_request` |
| [`despachador.yml`](../../.github/workflows/despachador.yml) | Despachador | `schedule`, `workflow_dispatch` |
| [`publicar.yml`](../../.github/workflows/publicar.yml) | Publicar | `push`, `workflow_dispatch` |
| [`revision-claude.yml`](../../.github/workflows/revision-claude.yml) | Revisión Claude | `pull_request`, `workflow_call` |

## Proyectos consumidores

Fuente: [`config/proyecto.json`](../../config/proyecto.json)

| Clave | Autonomía | Publicación |
|---|---|---|
| `ARQ` | 2 | `cloudflare` |
| `BOLO` | 1 | `auto` |
