# poc_claude_engineer

A quick guide to trying out autonomous, agent-based software development with Claude.

Prueba de concepto de desarrollo de software agéntico con Claude Code.

Un orquestador (la sesión principal de Claude Code, guiada por `CLAUDE.md`) coordina tres subagentes:

| Agente | Rol | Puede editar |
|---|---|---|
| `planificador` | Convierte la petición en un plan (`notas/plan.md`) | Solo notas |
| `programador` | Implementa en Python con tests primero | Sí |
| `revisor` | Revisa con contexto limpio y da veredicto | No |

Flujo: plan → aprobación humana → implementación → revisión → (corrección, máx. 2 vueltas).

## Uso

```bash
cd poc_claude_engineer
claude
```

Y pide una tarea, p. ej.: *"Crea un conversor de temperaturas Celsius/Fahrenheit/Kelvin con validación de entradas"*.
