# Skills de terceros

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
