# ARQ-28: skills por talla
1. `skills` / `skills_web` en `tallas` de `config/despachador.json`, validadas contra las vendorizadas.
2. El despachador las indica en el prompt y veta las demás (`--disallowedTools`), también en las correcciones.
3. Registrar las skills declaradas en el consumo y comparar coste/rondas en `--consumo`.

Decisiones: `verification-loop`, `tdd-workflow` y `code-reviewer` no se vendorizan (ARQ-15, sin PoC). Quitar skills queda para cuando haya datos.
