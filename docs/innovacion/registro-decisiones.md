# Registro de decisiones del laboratorio

Una fila por PoC terminada, la más reciente arriba. La ficha de cada una (hipótesis, métrica, línea base, resultado) está en `docs/innovacion/poc/` y se crea con la [plantilla](ficha-poc.md). Una decisión puede revisarse: en ese caso se añade una fila nueva que enlaza la anterior, no se edita la vieja.

## Cómo leerlo

- **Total**: suma de los cinco criterios de la ficha (mejora, coste, esfuerzo, riesgo, aprendizaje; 5–25).
- **Decisión**: `adoptar` (se incorpora con un ticket aparte), `ajustar` (otra PoC acotada) o `descartar`.
- **Gasto**: $eq reales de la PoC, frente a su tope. Sale de `consumo-agentes` en Jira o de `./scripts/resumen-semanal.sh`.

| Fecha | PoC | Hipótesis | Total | Gasto / tope ($eq) | Decisión | Ficha |
|---|---|---|---|---|---|---|
| 2027-01-02 | ARQ-433 autorización temporal de fusiones | Un permiso anticipado de 72 h como máximo evita parte de la espera de aprobación de PR no reservados | 18 (provisional) | sin medida / 1,80 | ajustar: ahorro no demostrado, no activar | [ficha](poc/ARQ-433-permiso-temporal.md) |
| 2027-01-02 | ARQ-377 conflictos con main | Resolver conflictos reproducibles de archivos generados sobre la misma rama | 17 | Sin dato / 1,00 (PoC sin modelos) | ajustar, falta medir casos reales regenerables | [ficha](poc/ARQ-377-conflictos.md) |
| 2027-01-01 | ARQ-424 supervisor operativo | Clasificar oportunidades con cobertura sin sumar motores ni confundir espera legítima | 20 (provisional) | 0,00 / 0,00 (ejecución offline; desarrollo sin medida) | ajustar: productor y canario pendientes, no activar | [ficha](poc/ARQ-424-supervisor.md) |
| 2027-01-01 | ARQ-412 reconciliación por etapas | Ceder el turno durante esperas externas reduce la cola de otro ticket independiente | 16 | 0,00 / 0,00 (simulación; construcción aparte) | ajustar: canario aislado tras ARQ-394, no activar | [ficha](poc/ARQ-412-reconciliacion.md) |
| 2026-12-30 | ARQ-410 selector Auto | Probar más candidatos y completar la prioridad recupera dos selecciones simuladas de Codex | 20 | 0,00 / 0,00 (simulación) | adoptar con Jira y revisión humana | [ficha](poc/ARQ-410-selector.md) |
| 2026-12-28 | ARQ-380 relevo por capacidades para E2E | Preflight evita reintentos por bind denegado sin declarar verde una prueba no ejecutada o fallida | 22 (simulación) | 0,00 / 0,30 (cuota real: sin dato) | ajustar: falta verificar cuota y ejecución real dentro del sandbox | [ficha](poc/ARQ-380-relevo-capacidades-e2e.md) |
| 2026-12-26 | ARQ-108 agente Controlador: revisa la fila de [ARQ-107](poc/ARQ-107-informe-desviaciones.md) | ≥80 % de los tickets del log con desviación calculable | 18 | 1,17 / 1,00 (superado) | ajustar: **solo informar, sin puerta de bloqueo**; cobertura sin medir y sin umbral probado | [ficha](poc/ARQ-107-informe-desviaciones.md#valoración-y-decisión-sobre-el-modo-arq-108-26122026) |
| 2026-12-26 | ARQ-107 informe de desviaciones previsto vs real | ≥80 % de los tickets del log con desviación calculable | 18 | ver `consumo-agentes` / 1,00 | ajustar: falta medir la cobertura con datos de Jira | [ficha](poc/ARQ-107-informe-desviaciones.md) |
| 2026-12-20 | ARQ-176 fusionar planificador y programador | Un solo bucle con pauta integrada baja coste y vueltas sin bajar el éxito a la primera | 18 (provisional) | 0,00 / 1,80 (brazos no ejecutados: ~9 $eq > tope) | ajustar: `constructor` disponible como opt-in, NO activado; pendiente de la medición A/B en ARQ-258 | [ficha](poc/ARQ-176-fusionar-planificador-programador.md) · [informe](poc/ARQ-176-informe-comparativo.md) |
| 2026-12-19 | ARQ-126 contexto reducido en tallas M/L | Plan corto y contexto recortado bajan el coste de un M sin bajar el CI verde a la primera | 18 (provisional) | 0,60 tope (ficha sin ejecutar) | ajustar | [ficha](poc/ARQ-126-contexto-reducido-tallas-m.md) |
| 2026-12-13 | ARQ-40 vigilancia de versiones | Una comprobación sin modelo cubre lo que Dependabot no ve | 21 | ver `consumo-agentes` / 0,60 | adoptar (sin modelo; sin agente dedicado) | [ficha](poc/ARQ-40-vigilancia-versiones.md) |
| 2026-12-10 | ARQ-38 radar de novedades | Un agente de solo lectura da ≤5 propuestas por <0,10 $eq | 20 | 0,14 / 0,60 | ajustar | [ficha](poc/ARQ-38-agente-radar.md) |
