# ADR-261: Conciliar en el despachador las revisiones resueltas a mano

## Contexto

Con autonomía 1 el ticket queda «En revisión» y, si la persona solo fusiona el PR, se queda atascado. Además nadie etiqueta la versión en los repos cuyo despliegue lo hace `ci.yml`.

## Decisión

El despachador concilia en cada pasada los tickets «En revisión» con el estado de su PR. El cierre y la devolución valen para cualquier nivel de autonomía; la etiqueta y release solo para autonomía 1 sin `publicar.yml`, y nunca despliega. La idempotencia se apoya en el tag remoto y en que el ticket cerrado deja de estar «En revisión».

## Alternativas

- Un workflow de GitHub al fusionar: habría que repetirlo en cada repo y darle credenciales de Jira.
- Un webhook de Jira o GitHub: requiere un servicio expuesto; el ciclo de 10 minutos basta.
- Reutilizar `crear_tag_y_release`: etiqueta el `main` actual, que puede no ser la versión fusionada.
