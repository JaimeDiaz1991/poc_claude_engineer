# ADR candidato: PTC para el contexto de refinado Jira

- **Estado:** candidato, no aceptado.
- **Fecha:** 2026-12-29.
- **Contexto:** `contexto_jira()` agrega una épica y hasta cinco bloqueantes, deduplica claves y continúa con error degradado; `prompt_refinado()` serializa los campos como JSON dentro de instrucciones que identifican los datos del ticket. `_detalle_ticket()` añade lecturas y comentarios, pero queda fuera de cualquier cambio.
- **Base:** SHA `10b37025f31f4156c1bbe720ad8e54ddd94f8434`; caracterización offline en [ficha ARQ-384](../innovacion/poc/ARQ-384-ptc.md).

## Alternativas

1. **Recetas Python**: composición explícita y determinista con APIs existentes. Es lo más próximo al flujo actual; costes son lecturas Jira y mantenimiento propio. Disponibilidad/licencia: dependencias y permisos concretos requieren inventario antes de probar.
2. **Plan declarativo**: definir fuentes, límites, deduplicación y campos críticos en un esquema y ejecutarlo con adaptadores existentes. Puede facilitar auditoría, pero añade traducción y no evita por sí solo lecturas ni pérdida de contexto. Implementación/licencia/disponibilidad local no verificadas.
3. **Cloudflare Code Mode.** La documentación describe Code Mode para MCP y un ejemplo con Dynamic Workers. Confirmar disponibilidad, condiciones, permisos y aislamiento efectivo del entorno antes de un piloto. [Code Mode para MCP](https://blog.cloudflare.com/code-mode-mcp/) · [Ejemplo con Dynamic Workers](https://developers.cloudflare.com/dynamic-workers/examples/codemode/)
4. **PTC de Anthropic u OpenAI.** Comparar cada API y su coste por separado si se autorizan credenciales y una prueba. La medición actual usa un doble local y no evalúa disponibilidad ni precios. [Anthropic Advanced Tool Use](https://www.anthropic.com/research/advanced-tool-use) · [Anthropic Code Execution con MCP](https://www.anthropic.com/research/code-execution-with-mcp) · [Guía de OpenAI sobre Programmatic Tool Calling](https://developers.openai.com/api/docs/guides/tools-programmatic-tool-calling)

No se comparan tokens, bytes, minutos, cuotas ni monedas como si fueran la misma unidad. Informar por motor: consumo local y cuota/$eq por separado, con origen y dato desconocido explícito.

## Disponibilidad, coste y permisos documentados

- El Agents SDK de Cloudflare declara licencia MIT. El ejemplo Code Mode ejecuta el código en un Dynamic Worker aislado. Ese alojamiento requiere Workers Paid y factura creaciones, solicitudes y CPU. La licencia del SDK y la tarifa del servicio alojado se evalúan por separado. [Licencia](https://github.com/cloudflare/agents/blob/main/LICENSE) · [Ejemplo](https://developers.cloudflare.com/dynamic-workers/examples/codemode/) · [Tarifas de Dynamic Workers](https://developers.cloudflare.com/dynamic-workers/pricing/)
- Anthropic ofrece PTC en la API con la herramienta de ejecución habilitada y un modelo compatible. `allowed_callers` orienta el uso de herramientas pero los permisos se verifican en el cliente. La facturación distingue tokens y condiciones de ejecución en contenedor. [Permisos y disponibilidad](https://platform.claude.com/docs/en/agents-and-tools/tool-use/programmatic-tool-calling) · [Tarifas](https://platform.claude.com/docs/en/about-claude/pricing) · [Términos del servicio](https://www.anthropic.com/legal/commercial-terms)
- OpenAI documenta PTC en Responses API y Agents API con modelos compatibles y herramientas habilitadas por petición. El programa se ejecuta en V8 aislado y usa las herramientas expuestas como frontera de acceso a sistemas. Los precios se consultan por modelo y uso de API. [Disponibilidad y permisos](https://developers.openai.com/api/docs/guides/tools-programmatic-tool-calling) · [Tarifas de API](https://developers.openai.com/api/docs/pricing) · [Términos del servicio](https://openai.com/policies/services-agreement/)

La cobertura efectiva en las cuentas de la factoría, la inclusión en las CLI y el coste por trabajo siguen sin verificar. La prueba offline se puede reproducir con Python, sin contratar ni provisionar estos servicios.

## Propuesta neutral

Mantener el ADR como candidato. La ejecución reproducible de las tres funciones reales produjo 45 llamadas al doble local (10 de detalle, 34 de contexto, una de identidad) y 115.408 bytes de prompt frente a 30.404 del control. Las medianas por caso oscilaron entre 32,1 y 68,9 µs de procesamiento local. El siguiente experimento puede comparar Python y un plan declarativo sobre la misma información crítica y el mismo control. Toda eventual integración debe mantener `ContratoMotor` y ARQ-18, las mismas reglas de permisos, límites y resultado que los motores actuales. La matriz no prueba latencia de Jira ni cobertura de errores de red real.

PTC no conviene cuando las reglas son deterministas, el prompt ya cabe, el coste/API o permisos empeoran, hay datos sensibles, se requiere reproducibilidad estricta, la fuente no puede exponerse, o la coordinación de herramientas añade más lecturas/latencia que valor.

## Decisión pendiente

Requiere medir la alternativa sobre esta matriz y verificar permisos y coste antes de una PoC con modelos. Tokens, coste humano, electricidad y latencia real de Jira siguen sin medir. Tope global de experimentos: 1,00 $eq; ficha previa obligatoria; nunca lanzar `evaluar_factoria.py --real` automáticamente. No se modifica la configuración activa.
