# PoC: vigilancia de versiones y funcionalidades nuevas

| Campo | Valor |
|---|---|
| **Ticket** | `ARQ-40` |
| **Hipótesis** | Si una comprobación sin modelo cubre lo que Dependabot no ve, se detectan todas las versiones nuevas de lo que usa el laboratorio sin necesitar un agente |
| **Fuente** | Ticket ARQ-40 |
| **Métrica** | Componentes versionados a mano que quedan vigilados, y coste por ejecución ($eq) |
| **Línea base** | Ninguno de los 3 pines manuales del repo (Claude Code en CI, wrangler, Pyodide) lo vigila Dependabot, según `.github/dependabot.yml` |
| **Tope de gasto** | 0,60 $eq |
| **Resultado** | Los 3 comparados, más el Claude Code local, con `ARQ-40-versiones.sh` en ~1 s y sin modelo. Gasto de la PoC: el de su ticket (`consumo-agentes`) |
| **Valoración** | Mejora 3, coste 5, esfuerzo 5, riesgo 5, aprendizaje 3: **21** |
| **Decisión** | `adoptar` la comprobación sin modelo (en un ticket aparte); `descartar` un agente dedicado a versiones: las funcionalidades nuevas quedan para el radar (ARQ-38) |

## Qué cubre cada cosa

| Qué usa el laboratorio | Dependabot | Comprobación sin modelo | Agente |
|---|---|---|---|
| Actions (fijadas por SHA) | Sí | No hace falta | No aporta |
| pip (`requirements-dev.txt`) | Sí | No hace falta | No aporta |
| Claude Code y wrangler (variables `*_VERSION` en workflows) | No | Sí | No aporta para el número |
| Pyodide (URL de CDN en `web-pyodide/index.html`) | No | Sí | Podría explicar la ruptura |
| Modelos (alias `sonnet`, sin versión fija) | No | No: no hay pin que comparar | Sí: anuncios y precios |
| Funcionalidades nuevas | No (solo cambios de dependencias que propone) | No | Sí |
| Vite | No se usa en el repo | No aplica | No aplica |

`package.json` del conversor no declara dependencias, así que no hay nada de npm que vigilar.

## Medición (2026-12-13)

`./docs/innovacion/poc/ARQ-40-versiones.sh` (solo lectura; necesita `npm` y `claude`):

| Componente | Fijada | Última | Estado |
|---|---|---|---|
| Claude Code (CI) | 2.1.335 | 2.1.346 | distinta |
| Claude Code (local) | 2.1.346 | 2.1.346 | al día |
| wrangler | 4.170.0 | 4.173.1 | distinta |
| Pyodide (CDN) | 0.27.2 | 314.0.8 | distinta (cambió el esquema de numeración: revisar antes de subir) |

Contraste de Actions con `git ls-remote --tags`: `claude-code-action` (1.0.292 → 1.0.298) y `codeql-action` (4.39.5 → 4.39.6) van por detrás; el resto están al día. Dependabot las cubre, con revisión semanal y 7 días de espera.

## Límites de la PoC

- El agente **no se ejecutó**: su columna es una valoración por diseño. Como referencia de coste, el radar (ARQ-38) midió 0,14 $eq por ejecución.
- No se consultaron notas de versión ni se comprobó qué PRs ha abierto Dependabot en GitHub.
- La última versión sale de npm, sin periodo de espera: una distinta no implica que convenga subir ya.

## Actualizar y fusionar

La comprobación nunca actualiza ni fusiona. Aparte de ella, ya existe `dependabot-automerge.yml`, que activa el auto-merge de parches y menores de Dependabot (Actions y pip) si `main` exige `tests`. Esta PoC no lo cambia; si se quiere que nada de versiones se fusione solo, es otra decisión.

## Incorporación propuesta

Ticket XS/S: mover el script a `scripts/`, con tests y aviso en el resumen semanal. Sin modelo y sin escritura.
