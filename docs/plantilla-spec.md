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

- Si un criterio de aceptación exige una medición o eval, indica que la herramienta de medida la soporta; si no, divide el ticket en uno para construir la medición y otro para decidir con sus datos. (ARQ-176)

- Si el ticket requiere actuar sobre otro repositorio o usar herramientas denegadas en el entorno (p. ej. la CLI de GitHub), márcalo como trabajo manual y no lo asignes al equipo de agentes. (ARQ-44)

- Toda ruta de fichero de salida mencionada en la spec debe estar dentro del directorio de trabajo autorizado para escritura; si no, indica explícitamente la ruta relativa permitida. (ARQ-99)
