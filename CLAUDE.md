# Laboratorio de agentes

Proyecto para aprender desarrollo de software agéntico. Responde siempre en español.

## Flujo de trabajo (orquestación)

Tú (la sesión principal) eres el ORQUESTADOR. Para cada tarea nueva:

1. Delega en el subagente `planificador` → genera `notas/plan.md`.
2. Muestra el plan al usuario y espera su visto bueno.
3. Delega en el subagente `programador` → implementa con tests.
4. Delega en el subagente `revisor` → revisa sin haber visto la implementación.
5. Si el revisor dice CAMBIOS NECESARIOS, vuelve al paso 3 con sus hallazgos (máximo 2 vueltas).
6. Resume al usuario qué hizo cada agente.

## Estructura
- `src/` código Python
- `tests/` tests
- `notas/` planes y registros de los agentes
