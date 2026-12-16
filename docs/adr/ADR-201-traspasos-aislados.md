# ADR-201: Traspasos aislados y recuperables entre agentes

## Contexto

`notas/plan.md` y `notas/hallazgos.md` comparten el checkout entre fases y ejecuciones. Dos ejecuciones concurrentes pueden sobrescribir contexto y dejar artefactos en el diff del producto. El contrato también debe servir a Claude y opencode y permitir diagnosticar interrupciones.

## Decisión

Persistir el estado versionado fuera del checkout en `LOGS/ejecuciones/<ticket>/<execution_id>/estado.json`, actualizarlo mediante reemplazo atómico y mantener `incompleta.json` como puntero por ticket. El registro incluye versión, ejecución, ticket, rama, worktree, fase confirmada, plan, hallazgos y fecha. Antes de reanudar se valida que coincidan ticket, rama y worktree. El plan aprobado se pasa explícitamente a programador y revisor; el orquestador lo publica en Jira. Los registros incompletos se retienen para recuperación y los completados se pueden purgar tras 30 días.

## Alternativas

- Contexto conversacional: simple y sin ficheros, pero no ofrece recuperación entre procesos y depende de la retención del motor.
- Ficheros en el checkout (`notas/`): fáciles de inspeccionar, pero colisionan entre ejecuciones y pueden contaminar commits.
- Ficheros temporales por proceso: aíslan concurrencia, pero no ofrecen una ubicación estable para reanudar tras reinicios.

## Consecuencias

El registro en `LOGS` hace explícita la propiedad y permite validar recuperación independientemente del motor. Requiere validar esquema y ruta antes de usar contenido persistido, y mantener compatible la versión del contrato. El registro es local al entorno del despachador; no sustituye la trazabilidad del plan en Jira.
