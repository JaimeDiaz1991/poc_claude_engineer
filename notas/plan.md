# ARQ-62: prueba de humo de un repo y un proyecto de Jira nuevos

- `tests/test_humo_producto.py`: init → doctor en verde → `procesar_ticket` hasta publicar, en los modos
  `ninguna`, `script` y `cloudflare`. git y tests reales; Jira, GitHub, CI y agente simulados.
- Corregido en `init`: `.gitignore` de cachés, test inicial en repos sin tests (pytest sale con 5),
  instrucciones para repo vacío, ticket previo a `doctor` y etiqueta de talla. README al día.
- Pendiente: prueba con Jira y GitHub reales; decidir la versión 2.0.0 (el despachador no sube versión mayor).
- Limitación: `init` no copia `.claude/agents/`, que el prompt del agente menciona para tallas grandes.
