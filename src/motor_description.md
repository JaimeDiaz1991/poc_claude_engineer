# Descripción del Motor Agéntico (ARQ-200)

El motor de desarrollo agéntico se compone de:
1. Claude (Orquestador): Gestiona el flujo interactivo (p. ej., pasos 1-9 del flujo) en la sesión principal.
2. opencode (Subagentes): Ejecuta tareas especializadas (p. ej., planificador, revisor).

La selección de agente y el momento de aplicación no se refieren a un único punto de decisión de código, sino al flujo de trabajo interactivo del ticket. La configuración de modelos (p. ej., nemotron-bolt-64k:latest) se considera un dato de configuración externa (como `config/proyecto.json`) y no está explícitamente definida o verificable en la documentación de la factoría (CLAUDE.md, AGENTS.md).