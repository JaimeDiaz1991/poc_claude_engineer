# `config/proyecto.json`

Datos propios del proyecto que usan el despachador, la oficina, el informe de sprint y los workflows.
Plantilla: `config/proyecto.ejemplo.json`. Se valida al arrancar; las claves desconocidas son un error.

| Campo | Obligatorio | Descripción |
|---|---|---|
| `schema_version` | no (legado: `1`) | Versión del contrato. La versión actual es `1`; se rechazan versiones desconocidas. |
| `jira.sitio` | sí | URL `https://…` del sitio de Jira |
| `jira.board` | sí | Nombre del tablero del proyecto principal |
| `proyectos` | sí | Lista no vacía. El primero es el principal (jira-cli y `publicar.yml`) |
| `proyectos[].clave` | sí | Clave del proyecto en Jira |
| `proyectos[].repo` | sí | Ruta del repo: relativa a la raíz de este, absoluta o con `~`. `DESPACHADOR_REPO_<CLAVE>` la sustituye |
| `proyectos[].web` | no | URL `https://…` publicada |
| `proyectos[].preview` | no | `true` publica en Jira la URL de la preview por PR (ver [preview.md](preview.md)); exige `web` en `workers.dev`. Por defecto `false` |
| `proyectos[].tests` | no | Comandos locales de verificación, en orden y sin shell. Por defecto `python3 -m pytest -q` y `npm test`. Los nombres `python` y `python3` usan el intérprete del despachador, que debe poder importar `pytest`. Las rutas absolutas se conservan. Los `npm` se omiten sin `package.json` (con lock, antes va `npm ci`) |
| `proyectos[].checks` | no | Contextos de CI requeridos por el despachador. Por defecto `tests`; debe incluirlo. Puede añadir checks del repo como `a11y`. Se esperan junto con los contextos que exija la ruleset de `main`. |
| `proyectos[].bloques` | no | Bloques opcionales del prompt neutral alojado en la factoría que se incluyen (p. ej. `["web"]`). Por defecto ninguno |
| `proyectos[].publicacion` | no | `auto` (por defecto: detecta), `ninguna` (solo merge y tag/release), `cloudflare`, `script` (`scripts/publicar.sh`: en Actions si hay `publicar.yml`, si no desde el Mac), `actions` (`publicar.yml`) o `deploy-ci` (job `deploy` de `ci.yml`). `publicar.yml` usa el valor del primer proyecto; en modo `script` el script recibe el secreto opcional `PUBLICAR_SECRETO` del environment `produccion` |
| `proyectos[].cloudflare` | no | `worker`, `directorio`, `carpeta` (subcarpeta del repo desde la que se monta y despliega; `directorio` es relativo a ella), `secreto_token`, `secreto_cuenta` (nombres `CLOUDFLARE_*`). Sin `worker`/`directorio` manda `wrangler.jsonc` |
| `proyectos[].autonomia` | no | Entero 0-3 (por defecto 1): 0 solo propone, 1 PR para humano, 2 auto-merge por riesgo bajo, 3 auto-merge salvo riesgo alto. Ver [flujo-de-trabajo.md](flujo-de-trabajo.md) |
| `proyectos[].rutas_riesgo_alto` | no | Patrones extra (`fnmatch`) que hacen un PR de riesgo alto; ver `FACTORY_RULES.md` |
| `proyectos[].e2e` | no | e2e que se ejecutan antes del PR si cambia la interfaz (ARQ-243; ver `despachador.md`). `false` los apaga; sin la clave se usa el script `test:e2e` de `package.json`. Objeto opcional: `comando`, `rutas` (patrones `fnmatch` de interfaz), `tiempo_max` (segundos, por defecto 900) y `cubren` (`{patrón: [specs]}`) |
| `proyectos[].fusion_automatica` | no | `true`: el despachador fusiona también riesgo medio y alto no reservado si todo está en verde (ARQ-321). Por defecto `false` |
| `proyectos[].spec_xs_sin_aprobacion` | no | Booleano (por defecto `false`): la spec propuesta para un ticket `talla-xs` se aprueba sola (`spec-ok`) |
| `proyectos[].en_actions` | no | `true` si lo atiende el despachador en GitHub Actions (`DESPACHADOR_EN_ACTIONS=1`) |

La ausencia de `schema_version` se interpreta temporalmente como versión `1`, para mantener configuraciones existentes. Las nuevas configuraciones deben declarar el campo. Los cambios incompatibles requieren una versión mayor, migración explícita y una vía de reversión antes de retirar la lectura legado.

## Proyectos añadidos en una máquina (ARQ-352)

La Oficina puede [añadir proyectos](oficina-mac.md#añadir-un-proyecto-arq-352) sin publicar una versión. Se guardan en `logs/proyectos-locales.json`, fuera de git, así que sobreviven a las actualizaciones y solo existen en ese Mac ([ADR-352](adr/ADR-352-proyectos-locales.md)):

```json
{"schema_version": 1, "proyectos": [{"clave": "ABC", "repo": "/ruta/absoluta/al/repo", "publicacion": "ninguna"}]}
```

- Los tres campos son obligatorios y no se admite ninguno más. `publicacion` es `auto` o `ninguna`; `repo`, una ruta absoluta.
- El resto toma los valores por defecto de la tabla. La autonomía 1 y `fusion_automatica: false` son fijas: para cambiarlas, o para usar otros campos, pasa el proyecto a `config/proyecto.json`.
- Si la clave está en los dos sitios, vale `config/proyecto.json`. Un fichero roto se ignora entero, con aviso en el log y en la Oficina, y no se sobrescribe.
- `config_proyecto.cargar()` (Actions, documentación generada, tests) no los ve; el despachador, la Oficina, `doctor.py` y `sprint.py` usan `cargar_con_locales()`.

Cuando una orden de pruebas configura un `python` o `python3` de ruta absoluta
con `-m pytest` o `-m unittest`, Codex usa el directorio de ese intérprete
para la implementación, la corrección y la validación. El entorno de pruebas
debe estar instalado en el equipo que ejecuta la factoría, como en THERMO.

## Prompts y propiedad

Los prompts neutrales y roles viven en el runtime de la factoría; `init-proyecto.py` no los copia al producto.
El proyecto conserva sus instrucciones de dominio en `MISSION.md` y sus reglas locales en `CLAUDE.md` o
`AGENTS.md`, además de su propio CI y pruebas. Los checkpoints y demás estado temporal se escriben fuera del
checkout del producto. El producto no importa dependencias runtime de orquestación.

Durante la transición pueden existir `scripts/prompt-agente.md` heredados en proyectos. El runtime de la
factoría no los consume y `doctor.py` no los exige; no se eliminan automáticamente. Para volver a un runtime
anterior que los exija, restaura ese archivo desde la versión previa del proyecto. La configuración sin
`schema_version` sigue leyéndose como v1 y conserva `tests` como check obligatorio.

## Prompt neutral de la factoría

Los bloques opcionales configurables en `proyectos[].bloques` pertenecen al prompt central `scripts/prompt-agente.md` del runtime de la factoría. El despachador lo rellena con `str.format`, por lo que las llaves literales van dobladas (`{{` y `}}`).

- Campos: `{clave}`, `{tipo}`, `{resumen}`, `{descripcion}`, `{comentarios}`, `{resultado}` (ruta del JSON) y `{verificacion}` (los comandos `tests` del proyecto).
- Tras el marcador `<!-- MODO:hallazgos -->` va el prompt de corrección, que además admite `{hallazgos}`, `{origen}`, `{vuelta}` y `{maximo}`.
- Bloques opcionales: lo que quede entre `<!-- BLOQUE:web -->` y `<!-- /BLOQUE:web -->` solo se envía si el proyecto declara `web` en `bloques`. Cada marcador ocupa su propia línea y los bloques no se anidan. Un marcador sin pareja detiene el ticket.
