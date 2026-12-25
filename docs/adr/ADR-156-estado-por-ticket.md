# ADR-156: Estado actual de cada ticket en un fichero JSON

## Contexto

La Oficina deducía la actividad de las líneas de `logs/despachador.log`, sin fase, vuelta ni motivo.

## Decisión

El despachador escribe `<logs>/<CLAVE>.estado.json` en cada transición (`scripts/estado_ticket.py`), con temporal y `os.replace` para que un lector concurrente nunca vea JSON a medias. Un fallo de escritura se registra y no interrumpe el ticket. Las fases `ci`, `revision` y `fusion` se deducen de los checks que ya lee la puerta de fusión, envolviendo su aviso, sin cambiar la lógica.

## Consecuencias

- Solo se guarda el último estado; no hay histórico y el fichero se conserva al terminar.
- Las fases de la puerta de fusión tienen la resolución del sondeo de checks.
