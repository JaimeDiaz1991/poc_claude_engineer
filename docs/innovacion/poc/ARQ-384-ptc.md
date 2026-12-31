# PTC 1 · Contexto de refinado Jira

| Campo | Valor |
|---|---|
| Ticket | ARQ-384 |
| Hipótesis | Medir el flujo actual permite evaluar si un plan declarativo reduce lecturas o tamaño del prompt sin perder información crítica. |
| Línea base | Commit `10b37025f31f4156c1bbe720ad8e54ddd94f8434`, blob de `scripts/despachador.py` `28989745d52e1315fe642def2e1537595f2f9893`. Diez fixtures sintéticas de ALFA y BETA. |
| Métricas | Llamadas al doble local por endpoint, comentarios incluidos, bytes UTF-8 del prompt completo y un control sin contexto, y mediana de tiempo local por caso. |
| Tope de gasto | 1,00 $eq acumulado para futuros experimentos con modelos. Esta medición offline no usó inferencia, cuota de proveedor ni servicios de pago. |
| Resultado | 45 llamadas observadas al doble local y 115.408 bytes frente a 30.404 sin contexto. El contexto añadió 85.004 bytes en estos casos. |
| Valoración | Mejora 3, coste 3, esfuerzo 4, riesgo 5, aprendizaje 4. Valoración provisional (19/25) hasta comparar alternativas. |
| Decisión | Ajustar. Usar esta caracterización para comparar una receta Python y un plan declarativo sobre la misma matriz. La adopción de PTC queda pendiente de una mejora medida. |

## Resultado por caso

| Caso | Detalle | Contexto | `/myself` | Comentarios incluidos/origen | Prompt UTF-8 | Control UTF-8 | Mediana local (µs) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Sin dependencias y con spec | 1 | 1 | 1 | 5/7 | 3307 | 3307 | 42,5 |
| Épica larga | 1 | 2 | 0 | 0/0 | 11159 | 2992 | 38,0 |
| Bloqueantes finalizados | 1 | 4 | 0 | 0/0 | 6022 | 3010 | 36,4 |
| Bloqueantes pendientes | 1 | 6 | 0 | 0/0 | 10522 | 3009 | 39,4 |
| Seis bloqueantes | 1 | 6 | 0 | 0/0 | 11541 | 3014 | 40,4 |
| Épica y bloqueante truncados | 1 | 3 | 0 | 0/0 | 19307 | 3001 | 42,7 |
| Timeout simulado | 1 | 1 | 0 | 0/0 | 3094 | 3006 | 32,1 |
| Dependencias duplicadas | 1 | 3 | 0 | 0/0 | 3261 | 3003 | 34,9 |
| Épica y cinco bloqueantes | 1 | 7 | 0 | 0/0 | 44141 | 3008 | 68,9 |
| Texto malicioso sin relaciones | 1 | 1 | 0 | 0/0 | 3054 | 3054 | 32,4 |
| **Total** | **10** | **34** | **1** | **5/7** | **115408** | **30404** | |

## Método y comprobaciones

```sh
python3 -m pytest -q -s tests/test_arq384_contexto.py tests/test_definicion_listo.py
```

El banco lee `tests/fixtures/arq384_contexto.json`, sustituye solo `api` y la salida de log, y ejecuta `_detalle_ticket()`, `contexto_jira()` y `prompt_refinado()` reales. Cuenta llamadas al doble por ruta y campos. Cada control conserva las instrucciones, plantilla, ticket, spec, comentarios y ruta de resultado. Solo se omite `contexto_jira` de la entrada. Se midieron 31 repeticiones por caso con `perf_counter_ns` en macOS arm64, Python 3.12.16. La latencia comprende la preparación de detalle y contexto y la generación del prompt completo. Los tiempos pueden variar entre ejecuciones.

- La lectura inicial de relaciones ocurre incluso cuando no hay épica ni bloqueantes. El caso malicioso hizo una lectura de contexto.
- El máximo observado fue una lectura inicial, una de épica y cinco de bloqueantes. El sexto bloqueante se informa como omitido. Las claves duplicadas se leen una vez y los estados finalizados y pendientes se conservan.
- Una descripción de contexto superior a 4.000 caracteres se corta y recibe una marca. La fixture usa caracteres acentuados para que los bytes medidos reflejen la diferencia entre UTF-8 y caracteres.
- El timeout en la lectura de relaciones produce un error degradado que llega al prompt. El texto malicioso queda en el campo JSON de descripción bajo la sección que distingue datos e instrucciones. Esta comprobación de formato no mide el comportamiento de un modelo ante ese texto.
- El caso de spec solicitó `/myself` una vez. De siete comentarios incorpora los cinco más recientes, que ocupan 212 bytes en el campo antes de serializar JSON. La spec antigua de la cuenta autorizada se reconoce fuera de esos cinco. La spec más reciente de otro autor se conserva como comentario y carece de efecto en la descripción aprobada.

Tokens, coste humano, consumo eléctrico y latencia de Jira real no medidos. Los recuentos de llamadas describen respuestas simuladas y no estiman reintentos HTTP ni rendimiento de producción.

## Fuentes de ARQ-383

- Implementaciones de Code Mode y aislamiento de ejecución. [Cloudflare Code Mode para MCP](https://blog.cloudflare.com/code-mode-mcp/) · [Ejemplo en Dynamic Workers](https://developers.cloudflare.com/dynamic-workers/examples/codemode/)
- Programmatic Tool Calling y ejecución de código para reducir el contexto que vuelve al modelo. [Anthropic Advanced Tool Use](https://www.anthropic.com/research/advanced-tool-use) · [Anthropic Code Execution con MCP](https://www.anthropic.com/research/code-execution-with-mcp) · [Guía de OpenAI sobre Programmatic Tool Calling](https://developers.openai.com/api/docs/guides/tools-programmatic-tool-calling)
