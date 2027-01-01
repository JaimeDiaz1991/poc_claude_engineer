# ADR-412 · Reconciliación por etapas

**Estado** · PoC completada. Decisión de ajustar y validar en canario antes de adoptar.

El cerrojo del despachador protege la pasada entera. Una espera de CI o de publicación puede retenerlo aun cuando hay otro ticket independiente. La espera de una persona después de entregar el PR ya se trata aparte. [Ficha y resultados reproducibles](../innovacion/poc/ARQ-412-reconciliacion.md)

## Contratos probados

- `Ready`, `Running`, `WaitingCI`, `WaitingHuman`, `WaitingPublish`, `RetryAt`, `Blocked` y `Done` son fases internas. El checkpoint versionado contiene ticket, fase, revisión, intención de efecto y traspaso recuperable. La escritura usa la primitiva atómica de traspasos. La traza de hitos del ticket conserva su contrato.
- El puerto `WorkItemProvider` de la PoC ofrece cola, observaciones, capacidad efectiva y efectos. Tiene un proveedor simulado. Cada sondeo vuelve a leer la cola y evalúa las claves nuevas como `Ready`. La cola incluye el trabajo en curso y las reservas pendientes, y el reinicio recupera los estados persistidos por clave aunque haya cambiado la cola. La lectura del efecto se hace antes de repetir una intención persistida. Un efecto confirmado tras una caída permite retomar la fase. Una caída de agente con traspaso del mismo HEAD vuelve a verificar antes de usarlo, sin otra llamada de agente.
- La puerta de CI reutiliza el clasificador del despachador y exige que `tests` y los demás checks requeridos completen con éxito para el HEAD observado. Un PR reservado requiere aprobación y fusión por una persona, ambas para el HEAD actual.
- El checkpoint guarda el SHA y la versión esperados de publicación, que corresponden al commit de versión cuando el proveedor lo especifica y al commit de fusión en la ruta directa. Para cerrar se exige un run de push verde para ese SHA y la confirmación de la release de esa versión. Una consulta sin confirmar mantiene la espera. Un run fallido o una release ausente conservan la fusión y la reserva del repo hasta resolución humana. Los checkpoints previos son incompatibles con este contrato de cierre.
- La admisión y la recuperación de un traspaso comprueban el recuento efectivo y el hueco para el PR resultante. Un PR reservado sigue contando si tiene CI pendiente o un check informativo en rojo, según el clasificador de `atender_pr`. El proveedor aporta una decisión de presupuesto por ticket y minuto para la admisión inicial, además del cupo de tickets. Se conservan el turno único, el cerrojo, las dependencias, la exclusión por archivos y la reserva por repo.
- La simulación actualiza el latido de ejecución con señales de avance y pasa a CI cuando el proveedor confirma la finalización o al verificar un traspaso recuperado. El guardián activo observa la última fase de la pasada bajo lock y aplica el plazo del despachador durante agente, CI, revisión, fusión y publicación. Si la fase del agente vence con el host observable, avisa una vez por incidente, con cinco minutos de margen. La pausa inhibe alertas; el veto de Claude no, porque puede trabajar otro motor. La detección inicial se busca dentro de un intervalo del supervisor desde el vencimiento. El diagnóstico carece de acciones sobre procesos y worktrees.

## Qué entra en producción

Solo el diagnóstico de fase del guardián, que pide el ticket: lee ficheros y avisa. El reconciliador queda en `scripts/poc/` y nadie lo llama. Para retirar el aviso basta revertir el cambio en `scripts/guardian.py`.

## Canario propuesto

1. Confirmar el corte seguro de ARQ-394 y aislar un conjunto de tickets y repos de prueba con una cola y un escritor. Incorporar el puerto al proveedor activo y adaptar las observaciones de `atender_pr` y su registro. Tratar GitHub sin datos, HEAD cambiante entre consulta y efecto, o resultado remoto ambiguo como espera y reconciliación, con API condicional al HEAD donde corresponda.
2. Empezar con flag desactivado por defecto y diagnóstico en sombra, sin efectos. Correlacionar por ticket, fase, HEAD, identificador de efecto y ejecución con `traza_ticket` y traspasos. Entregar a ARQ-371 tiempos de fase, espera, cola y ocio, causas, lecturas, llamadas de agente, checkpoints repetidos, deduplicación y latencia del guardián. Usar en el diseño del canario Codex de ARQ-310 estos mismos campos y separar resultados simulados y observados.
3. Activar por incrementos en la misma instancia, primero CI de un repo de prueba, después varios repos y, por último, publicación con reserva por repo. Comparar contra la línea base con el mismo presupuesto, lote y política de PR. Exigir cero duplicados, falsos verdes, fusiones automáticas reservadas y pruebas omitidas. Las rutas reservadas conservan aprobación humana.
4. Si falla una invariante, cerrar la admisión del flag, drenar el turno activo y reconciliar efectos pendientes con el mismo escritor. Con el lock libre y las reservas y checkpoints conciliados, restablecer el recorrido anterior. Conservar evidencia y worktrees. Mantener el relevo por capacidades de ARQ-380 y la puerta reservada de ARQ-346 fuera del cambio.

## Alternativas y coste

Mantener el recorrido serial evita migrar checkpoints y aporta la línea base. Aumentar paralelismo de inferencia consume más cuota y no resuelve la reanudación. Instalar Temporal, Argo, Kubernetes o Symphony añade operación e infraestructura sin evidencia suficiente para este tamaño de cola.

El candidato reutiliza componentes Python y cuesta cero llamadas API en la prueba. El esfuerzo del canario es integrar y verificar de forma incremental la observación de efectos, los checkpoints y el guardián bajo las condiciones reales. El riesgo principal es repetir un efecto tras una caída o usar un permiso de otra revisión. La aprobación de adopción depende de probar esos límites con un escritor y de medir el coste y ritmo reales. No se requieren suscripciones ni un nuevo almacén.
