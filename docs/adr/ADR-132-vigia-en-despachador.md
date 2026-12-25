# ADR-132: el despachador ejecuta el vigía de atascos

Estado: aceptada (ARQ-132).

## Contexto

El vigía (ARQ-130 y ARQ-131) era un módulo puro sin cablear, y el despachador decía que no había tickets aunque quedara trabajo atascado.

## Decisión

Se ejecuta en cada pasada. La etiqueta `atasco` la gestiona la máquina; solo se borran auto-enlaces y bloqueos a tickets finalizados; el comentario lleva una marca fija para no repetirse; el estado del aviso vive en `logs/vigia.json`.

## Alternativas descartadas

- Reutilizar `bloqueado`: no se distinguiría lo que puede quitar la máquina.
- Deduplicar comentarios solo en local: se repiten si se pierde el fichero o corre en otra máquina.
- Solo informar: los atascos triviales seguirían esperando a una persona.

## Consecuencias

Hay búsquedas extra en cada pasada. Un enlace borrado solo se recupera a mano (el par queda en el log).
