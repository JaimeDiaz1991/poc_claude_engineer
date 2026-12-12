# ADR ARQ-27: configuración por talla y rol

**Contexto.** El modelo es global, no hay esfuerzo ni límite de turnos, y los subagentes no declaran modelo.

**Decisión.** Clave opcional `tallas` en `config/despachador.json` (talla, luego turnos, contexto y roles). El despachador la traduce a flags de `claude -p` y, para subagentes, a `--agents`. Los valores por defecto son `null` (comportamiento actual). Opus sigue rechazado. Pendiente de verificar las opciones de la CLI.

**Alternativas descartadas.**
- `model:` fijo en el frontmatter: no varía por talla.
- Reescribir los `.md` en el worktree: ensucia el diff del PR.
- Constantes en `TALLAS`: cambiar un valor exigiría un PR de código.

**Consecuencias.** El formato de configuración pasa a ser un contrato validado. El despachador depende del formato de los agentes y de `--agents`.
