# Spike CONV-13: modern-web-guidance en `claude -p`

Fecha: 2026-12-09. Entorno: macOS, Node v24.23.0, Claude Code 2.1.340, modelo `sonnet` (claude-sonnet-5-5).

## Pendiente de una persona: BOLO-167

La primera prueba headless siguió el `CLAUDE.md` de bolometro y **creó un ticket real, BOLO-167**
(«Módulo mínimo de diálogo modal de confirmación»), en «Tareas por hacer» y sin etiquetas.
Es un residuo de la prueba: el despachador puede cogerlo, implementarlo y publicarlo.
La sesión que hacía el spike (no la de prueba) intentó ponerle `bloqueado` y el control de permisos lo denegó.
**Acción: cerrarlo, borrarlo o etiquetarlo `bloqueado`.**

## Decisión

**Instalar en bolometro como skill de proyecto, con la versión fijada.** El plugin queda descartado.
Este spike no instala nada: hace falta un ticket de BOLO con estos requisitos:

1. Instalar como skill de proyecto y commitear `.agents/`, `.claude/skills/` (enlace simbólico) y `skills-lock.json`.
2. Sustituir en `SKILL.md` `modern-web-guidance@latest` por `modern-web-guidance@1.0.4`. Con `@latest`,
   el agente autónomo ejecutaría cualquier versión nueva de npm sin revisarla. Una actualización de la skill
   puede deshacer este cambio, así que conviene un test que lo vigile.
3. Commitear `.mwgrc` (ver abajo).

El punto 2 y el `.mwgrc` de tres claves no se han probado en una sesión `claude -p`.

Por qué no el plugin: se configura fuera del repo (por usuario), añade otra skill (`chrome-extensions`)
y su `SKILL.md` no se puede fijar desde el repo.

## Versión y licencia

| Dato | Valor |
|---|---|
| Versión npm | `1.0.4` (paquete modificado el 2026-12-07) |
| Repo distribuido `GoogleChrome/modern-web-guidance` | último commit `583b65a`, 2026-12-07 |
| Repo fuente `GoogleChrome/modern-web-guidance-src` | último commit `992df4b`, 2026-12-08 |
| `--skill-version` | `2026_12_03-43a3eefc` |
| Licencia | Apache-2.0 (paquete y repo fuente) |
| Dependencias y scripts de npm | ninguno declarado; el código de terceros va empaquetado (`THIRD_PARTY_NOTICES`) |

**Licencia de `guides/`:** no hay un archivo de licencia propio dentro de la carpeta de la skill, y no se han
visto cabeceras de licencia en las guías (búsqueda por patrones, no lectura completa). Se entiende que les
aplica la `LICENSE` Apache-2.0 de la raíz. Como bolometro redistribuiría las guías al
commitearlas, conviene copiar esa `LICENSE` junto a ellas.

**`SKILL.md` (83 líneas):**
- Se declara obligatoria («Execute FIRST») para tareas de HTML, CSS y JS de cliente; excluye backend, CI, Python y tests.
- Flujo: `search` → `retrieve` → verificar. `legacy-scan` solo para modernizaciones amplias.
- Ejecuta todo con `npx -y modern-web-guidance@latest`; la skill instalada no incluye la CLI.
- Prevé el caso sin red: si un comando se cuelga, reintentar con `npx --offline …`. Avisa de que descargar el paquete requiere red.
- Pide permitir solo `npx -y modern-web-guidance@latest *`, nunca `npx *`.

## Configuración `.mwgrc`

```json
{
  "telemetry": false,
  "allowOriginTrials": false,
  "allowVolatileFeatures": false
}
```

- `allowOriginTrials`: **no**. Son APIs experimentales.
- `allowVolatileFeatures`: **no**. Son funciones disponibles en un solo motor de navegador.
- La telemetría viene activada (proceso hijo desacoplado que envía a Clearcut, de Google). También se apaga
  con `DISABLE_TELEMETRY=1`, que se usó en todas las pruebas.

## Comandos exactos

### Instalación (en un worktree temporal de bolometro, ya borrado)

```sh
export DISABLE_TELEMETRY=1
git -C ~/bolometro worktree add --detach "$TMP/wt" HEAD && cd "$TMP/wt"
printf '{\n  "telemetry": false\n}\n' > .mwgrc
npx -y modern-web-guidance@1.0.4 install </dev/null
```

Termina sin preguntar nada. Clona el repo de GitHub (necesita red) y crea `.agents/skills/modern-web-guidance`
(2,5 MB: `SKILL.md` y `guides/`), el enlace `.claude/skills/modern-web-guidance` y `skills-lock.json`.

### Sin red

Red bloqueada con `sandbox-exec -p '(version 1)(allow default)(deny network*)' <comando>`.

| Comando | Resultado |
|---|---|
| `npx -y modern-web-guidance@latest search "confirmation modal dialog"` | **Se cuelga** (cortado a los 60 s, sin salida) |
| `npx --offline -y modern-web-guidance@latest search "confirmation modal dialog"` | OK, con la caché de npm ya poblada |
| `npx --offline -y modern-web-guidance@1.0.4 retrieve light-dismiss-a-dialog,html` | OK (25 KB) |
| `npx --offline -y modern-web-guidance@1.0.4 legacy-scan .` | OK: 0 hallazgos, 38 guías con reglas |
| Con caché vacía (`NPM_CONFIG_CACHE` nuevo) y `--offline` | Falla: `ENOTCACHED` |

Es decir: sin red funcionan **solo** con `--offline` y la caché poblada. Los comandos principales de `SKILL.md`
se cuelgan; su indicación de reintentar con `--offline` solo sirve si la caché ya tiene el paquete.

**No verificado:** el uso sin red *dentro* de `claude -p`. Estas pruebas fueron comandos sueltos; las dos sesiones
headless de abajo usaron `@latest` con red, y la de la skill instalada no ejecutó `legacy-scan`.

### Headless con la skill instalada

```sh
claude -p "Añade en la web un diálogo modal de confirmación que se cierre al pulsar fuera, como módulo mínimo (no hace falta cablearlo ni escribir tests). Sé breve." \
  --permission-mode auto --permission-prompts none --model sonnet --max-budget-usd 0.35 \
  --output-format stream-json --verbose </dev/null
```

Resultado: éxito, 0 permisos denegados, 0,13 $eq. La skill se activó sola (el prompt no la nombra):
`Skill` → `search "light dismiss modal dialog"` → `retrieve "light-dismiss-a-dialog"` → escribió el módulo con
`<dialog closedby="any">` y alternativa para Safari. Entre medias creó BOLO-167 (ver arriba).

### Headless con el plugin

Paquete descargado con `npm pack modern-web-guidance@1.0.4` y cargado solo para esa sesión:

```sh
claude -p "Prueba aislada (no crees tickets ni commits): ¿cómo hago que un <dialog> se cierre al pulsar fuera? Consulta la guía que corresponda y responde en 3 líneas. Después ejecuta legacy-scan sobre este directorio." \
  --plugin-dir "$TMP/pkg/package" --disallowedTools "Bash(jira:*)" "mcp__*" \
  --permission-mode auto --permission-prompts none --model sonnet --max-budget-usd 0.25 \
  --output-format stream-json --verbose </dev/null
```

Resultado: éxito, 0 permisos denegados, 0,09 $eq. Se activó `modern-web-guidance:modern-web-guidance` y
ejecutó `search`, `retrieve` y `legacy-scan . --json` (0 hallazgos).

No se probó la instalación persistente desde el marketplace
(`/plugin marketplace add GoogleChrome/modern-web-guidance`, `/plugin install modern-web-guidance@googlechrome`)
porque cambia la configuración global del usuario.

## Lección para pruebas headless

Una sesión `claude -p` en un worktree hereda el `CLAUDE.md` del repo y puede escribir en Jira.
En pruebas hay que lanzarla con `--disallowedTools "Bash(jira:*)" "mcp__*"`.
