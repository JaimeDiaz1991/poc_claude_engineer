# ADR-146: coste estimado de las sesiones interactivas

## Contexto
Solo el despachador anotaba costes; los tickets hechos a mano se cerraban sin ellos. Una sesión mezcla varios tickets.

## Decisión
`scripts/costes_sesion.py` reparte las transcripciones locales por turnos según las transiciones de estado de Jira, escala al total registrado por la sesión y guarda ejecuciones `sesion-<sesión>-<CLAVE>` con estado `estimado`.

## Consecuencias
- Es una estimación: el trabajo simultáneo se reparte a partes iguales.
- Depende del formato de las transcripciones, que no es un contrato público, y de que sigan en el equipo.
- Se ejecuta a mano al cerrar el ticket; repetirlo no duplica.

## Limitaciones
- Un ticket atascado «En curso» absorbe parte del consumo: la simulación muestra el reparto; revísalo con `--simular` (o con `--recuperar` sin `--aplicar`) antes de escribir.
- Si cambia el reparto, no se borran las entradas `sesion-…` antiguas.
- Los turnos de una sesión reanudada pueden contarse dos veces si se borra la transcripción original.
