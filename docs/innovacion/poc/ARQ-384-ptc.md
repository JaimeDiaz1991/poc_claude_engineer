# PTC 1: contexto de refinado Jira

| Campo | Valor |
|---|---|
| **Ticket** | ARQ-384 |
| **Hipótesis** | Si caracterizamos lecturas, bytes y latencia del contexto actual, podremos decidir si un plan declarativo reduce coste sin perder información crítica. |
| **Fuente** | ARQ-383: fuentes oficiales contrastadas durante la investigación de la épica; reutilización indicada por el ticket. Las URLs concretas no están disponibles en este entorno y no se vuelven a verificar. |
| **Línea base** | SHA `42c62917eb7acc26e5f216790b91e6da9b2a4f65`. Diez fixtures reproducibles en `tests/fixtures/arq384_contexto.json`, dos proyectos ficticios. El flujo hace una lectura inicial del ticket y hasta una lectura por épica y cinco bloqueantes: 36 lecturas de contexto en la matriz; las lecturas del `_detalle_ticket()` se cuentan aparte (una por caso y otra `/myself` condicional). Latencia fixture: no medida con reloj/Jira; offline. Bytes prompt/control: calcular con JSON UTF-8 compacto de la matriz; proxy, no tokens. Tokens reales por fase y cuotas/$eq: desconocidos; no hay dato verificable asociado a refinado en el libro de gasto consultado en este trabajo. Coste local: no medido. |
| **Métrica** | Lecturas de API estimadas por fixture, bytes UTF-8 serializados, latencia offline medible al reproducir y tokens/$eq por motor solo cuando el libro los atribuya verificablemente. No sumar ni comparar unidades heterogéneas. |
| **Tope de gasto** | 1,00 $eq acumulado para futuros experimentos con modelos, sin coste monetario nuevo. Esta tarea gastó 0: solo fixtures offline; no se lanzó `evaluar_factoria.py --real`. |
| **Resultado** | 10 casos; 36 lecturas de contexto estimadas por la matriz (incluye lecturas iniciales y de dependencias); proxy de bytes reproducible mediante el test, no equivalente a tokens. Coste local, latencia y tokens reales: desconocidos/no medidos. |
| **Valoración** | Pendiente de experimento: mejora 3, coste 3, esfuerzo 4, riesgo 5, aprendizaje 4 (19/25; provisional, no constituye evidencia de adopción). |
| **Decisión** | ajustar: medir el flujo real offline y consultar el libro verificable antes de cualquier invocación; no adoptar PTC con esta evidencia. |

## Casos y criterio de información

La fixture registra el origen como escenario sintético, claves ficticias y `criticos` esperados. Cubre ausencia de dependencias, épica larga, bloqueantes finalizados/pendientes, límite de cinco, truncado, fallo, duplicados, límites y prompt injection tratado como dato. No contiene extractos reales de Jira ni datos personales. La matriz estima lecturas, no simula respuestas de API ni latencias de red.

## Límites

`scripts/evaluar_factoria.py` es el arnés de tickets dorados/ejecuciones de agentes; se reutiliza solo como referencia de separación entre simulación y ejecución real. No se invoca porque sus fixtures no caracterizan contexto Jira. `_detalle_ticket()` queda intacto; su comentario requiere una lectura de issue y puede añadir `/myself` si la etiqueta de spec aprobada aplica. Tokens, coste nativo y cuota/$eq por fase solo se informarán si existe correspondencia comprobable en `logs/consumo.jsonl`; no se infieren desde bytes. Esta tarea no invocó modelos.
