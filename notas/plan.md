# ARQ-17: conectar las skills al flujo

1. Agentes: planificador (search-first, ADR en `notas/`), programador (python-testing, bucle de verificación), revisor (security-review, checklist general).
2. `prompt-agente.md` y CLAUDE.md: skills sin aprobaciones; campo `skills` en el JSON.
3. `despachador.py`: «Skills usadas» en el comentario final; test en `tests/test_skills_flujo.py`; sincronizar opencode.

## Decisiones
- No se vendorizan tdd-workflow, verification-loop, planner, code-reviewer, ADR ni context-budget: ARQ-15 los descartó (solape y coste). Sus pautas útiles se resumen en los agentes.

## Contexto añadido (context-budget, medición estática en bytes/4)
CLAUDE.md, prompt-agente.md y los tres agentes pasan de 16063 a 18224 bytes: unos 540 tokens más (no todos se cargan a la vez). El consumo real por ticket ya lo registra `scripts/costes.py`.

## Pendiente
- El prompt de BOLO vive en `~/bolometro` (otro repo, sin estas skills vendorizadas): no se toca desde aquí; requiere ticket BOLO.
- La prueba de extremo a extremo solo puede hacerse tras fusionar: el siguiente ticket que despache el despachador debe mostrar «Skills usadas».
