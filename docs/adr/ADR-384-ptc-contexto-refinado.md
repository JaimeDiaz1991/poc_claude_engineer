# ADR candidato: PTC para el contexto de refinado Jira

- **Estado:** candidato, no aceptado.
- **Fecha:** 2026-12-29.
- **Contexto:** `contexto_jira()` agrega una épica y hasta cinco bloqueantes, deduplica claves y continúa con error degradado; `prompt_refinado()` serializa los campos como JSON dentro de instrucciones que identifican los datos del ticket. `_detalle_ticket()` añade lecturas y comentarios, pero queda fuera de cualquier cambio.
- **Base:** SHA `42c62917eb7acc26e5f216790b91e6da9b2a4f65`; caracterización offline en [ficha ARQ-384](../innovacion/poc/ARQ-384-ptc.md).

## Alternativas

1. **Recetas Python**: composición explícita y determinista con APIs existentes. Es lo más próximo al flujo actual; costes son lecturas Jira y mantenimiento propio. Disponibilidad/licencia: dependencias y permisos concretos requieren inventario antes de probar.
2. **Plan declarativo**: definir fuentes, límites, deduplicación y campos críticos en un esquema y ejecutarlo con adaptadores existentes. Puede facilitar auditoría, pero añade traducción y no evita por sí solo lecturas ni pérdida de contexto. Implementación/licencia/disponibilidad local no verificadas.
3. **Cloudflare Code Mode**: SDK y Dynamic Workers. Requiere confirmar documentación oficial, disponibilidad de producto, licencia, precios, permisos y si el entorno soporta ejecución dinámica. No verificado desde este entorno; no se presume acceso.
4. **PTC de Anthropic u OpenAI**: probar APIs separadas de sus CLI y medir cada proveedor por separado. Requiere credenciales, permisos y coste; ninguno se habilita aquí. APIs, disponibilidad, licencia/condiciones y precios vigentes no se verificaron en este entorno. La épica ARQ-383 tiene la evidencia oficial contrastada, pero sus enlaces no están presentes en el ticket recibido.

No se comparan tokens, bytes, minutos, cuotas ni monedas como si fueran la misma unidad. Informar por motor: consumo local y cuota/$eq por separado, con origen y dato desconocido explícito.

## Propuesta neutral

No seleccionar ni desplegar tecnología con esta línea base. Primero medir el flujo actual en fixtures y registros verificables; luego comparar alternativas bajo el mismo conjunto de información crítica. Toda eventual integración debe mantener `ContratoMotor` y ARQ-18, las mismas reglas de permisos, límites y resultado que los motores actuales. La matriz no prueba latencia de Jira ni cobertura de errores de red real.

PTC no conviene cuando las reglas son deterministas, el prompt ya cabe, el coste/API o permisos empeoran, hay datos sensibles, se requiere reproducibilidad estricta, la fuente no puede exponerse, o la coordinación de herramientas añade más lecturas/latencia que valor.

## Decisión pendiente

Requiere mediciones verificables y revisión de fuentes oficiales enlazadas desde ARQ-383 antes de una PoC con modelos. Tope global de experimentos: 1,00 $eq; ficha previa obligatoria; nunca lanzar `evaluar_factoria.py --real` automáticamente. No se modifica la configuración activa.
