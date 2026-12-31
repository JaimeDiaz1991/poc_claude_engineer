## Contexto
Por qué se pide y qué hay hoy.

## Comportamiento esperado
Qué debe pasar tras el cambio.

## Criterios de aceptación
- Dado <situación inicial>
- Cuando <acción>
- Entonces <resultado observable>

## Fuera de alcance
Lo que no se hace en este ticket.

## Riesgo
Bajo, medio o alto, y por qué.

## Lecciones de la factoría

- Si el «HECHO CUANDO» exige datos reales de un servicio externo (Jira, etc.), adjunta antes de encolar el volcado anonimizado y las cifras esperadas; no cuentes con que el agente lo consulte usando credenciales. (ARQ-324)

- En «Hecho cuando», incluye solo criterios verificables en la rama del ticket antes de fusionar; lo que dependa de fusionar en main, de ejecuciones reales en GitHub o de otro ticket o repo va aparte, en «Comprobación posterior», y no genera escenarios de aceptación. (ARQ-255)

- Las mediciones o pruebas que requieran servicios externos o tickets reales van aparte de los criterios del agente, como «Verificación manual posterior»: no condicionan la entrega y quedan anotadas como pendientes en el ticket. (ARQ-295)

- El «Hecho cuando» no puede exigir acciones que el agente no puede hacer (p. ej., crear tickets en Jira): pide la lista de tickets propuestos como entregable y deja su creación y el cierre a una persona, con la etiqueta «manual». (ARQ-46)

- Si un criterio de aceptación exige una medición o eval, indica que la herramienta de medida la soporta; si no, divide el ticket en uno para construir la medición y otro para decidir con sus datos. (ARQ-176)

- Si el ticket requiere actuar sobre otro repositorio o usar herramientas denegadas en el entorno (p. ej. la CLI de GitHub), márcalo como trabajo manual y no lo asignes al equipo de agentes. (ARQ-44)

- Toda ruta de fichero de salida mencionada en la spec debe estar dentro del directorio de trabajo autorizado para escritura; si no, indica explícitamente la ruta relativa permitida. (ARQ-99)
