# ADR ARQ-94: validador de aceptación en el despachador

## Contexto
Quien construye no debe validarse. El check debe verse en el PR y poder exigirse en la ruleset.

## Decisión
- El despachador ejecuta el validador (`claude -p`) sobre una copia `git archive` sin `notas/` ni historial.
- Publica un commit status `validacion-aceptacion`.
- Los escenarios viven en `LOGS/escenarios/`, fuera del worktree.
- Valida y corrige antes de abrir el PR.

## Alternativas descartadas
- Workflow de GitHub Actions: requiere tocar `.github/`, secretos, y no tiene la spec de Jira ni los escenarios.
- Escenarios en el repo o en Jira: el programador los vería.
- Validar solo tras abrir el PR: obliga a más pushes y complica la recuperación por límite de uso.

## Consecuencias
- Contrato nuevo: nombre del check y campo `escenarios` del refinado.
- Los PRs que no pasen por el despachador no tendrán el status si se exige.
- El aislamiento no es un sandbox.
