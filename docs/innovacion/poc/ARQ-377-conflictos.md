# ARQ-377 · Conflictos al integrar main

## Hipótesis y protocolo

Una lista cerrada de rutas permite resolver conflictos reproducibles de archivos regenerados, además del caso de `VERSION` que ya atienden `integrar_main` y `atender_pr.py`. Un caso solo avanza si todas las rutas están permitidas, la resolución es verificable y pasan las pruebas.

La PoC toma dos commits y prepara un remoto local desechable y una copia de trabajo sobre la rama indicada. Sin `--pruebas` solo intenta la fusión y emite diagnósticos JSON. Con `--pruebas` comprueba las tres etapas del índice. Para `VERSION` aplica el incremento menor o de parche de la rama sobre la versión de `main`, si puede inferirlo desde la base y la etiqueta local resultante está libre. Para los archivos enumerados de `docs/assets/` y `docs/generado/`, comprueba que ambos padres reproducen su contenido y calcula la salida desde las fuentes fusionadas con `documentacion.esperado()`. Una edición manual de la salida se deriva a revisión.

Antes de crear el commit, ejecuta `git diff --cached --check` contra ambos padres y el comando de pruebas. Si las pruebas fallan o cambian el índice, los archivos seguidos o las referencias de fusión, deriva el caso a revisión. Si todo pasa, comprueba los ancestros y publica por fast-forward en la misma rama del remoto desechable. El directorio temporal se elimina al salir. Los mensajes de los diagnósticos tienen claves en los locales es/en.

Desde la raíz, para reproducir el diagnóstico de un caso, usa los SHA de la muestra como argumentos de rama y principal.

```sh
python3 scripts/poc/arq377_conflictos.py 3fa099edf47d949054768527aa6023d01c8d9f2e c74d16030578cbe5de5a86570d315fab62340f30 --nombre muestra
```

Para ensayar la publicación, añade `--pruebas` seguido del comando de comprobación completo de la revisión. Para la factoría, incluye tanto pytest en la raíz como los tests Python y JS de los ejemplos que ejecuta CI. Usa revisiones y comandos de confianza, ya que el generador y las pruebas ejecutan código de las copias locales. La comprobación de ancestros y el diff estructural no demuestran por sí solos que se preserve la intención de los cambios.

Para analizar una muestra en una sola invocación, indica todas las referencias de rama seguidas de la referencia principal común. Con varias ramas la salida es una lista JSON en el mismo orden, con el campo `rama` en cada resultado. Si Git no puede leer una referencia, el caso queda como `no_medida` con la referencia que falló. Excluye ese caso del cálculo de aciertos. La PoC sigue con las demás ramas. Si Git rechaza el push, el caso queda en `revision` con el código de salida y el motivo de Git.

## Fuente y línea base

- Los comentarios de ARQ-377 sobre los diagnósticos de ARQ-362 recogen dos cortes de línea base. Primero hubo 10 de 13 PR en conflicto. Después hubo 7 de 11, con `VERSION` en 3 (2 en exclusiva) y `tests/test_alta_proyecto.py` en 3. Tiempo hasta resolución e intervenciones humanas: **sin dato**.
- Las 13 referencias locales `diagnostic/prNNN` se pudieron leer. Se repitió la detección contra `origin/main` en `c74d16030578cbe5de5a86570d315fab62340f30`. El [registro por ruta](../../../tests/datos/arq377-conflictos.json) usa identificadores anónimos R01–R13, fija los SHA y conserva las etiquetas manuales obtenidas de las rutas detectadas con Git antes de ejecutar el clasificador. Las etiquetas describen la clase de ruta. No representan una revisión independiente del contenido ni garantizan que un conflicto mecánico particular sea resoluble. La correspondencia individual con cada corte de ARQ-362 es **sin dato**. Casos reconstruidos **0**.
- La muestra sintética está en las [pruebas de la PoC](../../../tests/test_poc_arq377.py). Las expectativas se fijan por escenario e incluyen un archivo generado a partir de dos fuentes independientes, conflictos mixtos, formatos ambiguos y pruebas fallidas o que modifican el árbol.

## Resultado y métricas

| Métrica | Referencias reales | Casos sintéticos |
|---|---:|---:|
| Revisiones con conflicto | 11/13 | 10/11 |
| Clasificación correcta por ruta (objetivo ≥95 %) | 36/36 (100 %) | 12/12 (100 %) |
| Rutas mecánicas publicadas tras resolver (objetivo ≥60 %) | 0/3 (0 %) | 4/9 (44,4 %) |
| Ramas con todas las rutas permitidas publicadas | 0/0 (sin dato) | 3/7 (42,9 %) |
| Pushes forzados observados | 0 | 0/3 |
| Publicaciones que perdieron cambios de las fuentes comprobadas | 0 publicaciones | 0/3 |

Las tres rutas reales de `VERSION` estaban en conflictos mixtos. No hubo rutas generadas en conflicto ni una resolución adicional medible sobre la vía actual en esa muestra. Los denominadores sintéticos incluyen los controles negativos desde el diseño. Las tres publicaciones sintéticas pasaron la comprobación completa de su repositorio de prueba, incluida la presencia de los cambios de ambos padres. En esta ejecución se corrieron las pruebas focalizadas del ticket. La suite completa de la factoría sobre una resolución real queda **sin dato**.

## Coste, riesgos y decisión

- Tope **1 $eq**. Gasto de modelo de la PoC **0 $eq**. Gasto real del ticket **sin dato**.
- Riesgos. Las dos muestras son pequeñas y las etiquetas reales se basan en las rutas. La regeneración pierde su garantía si se amplía la lista sin verificar la procedencia de los archivos. Antes de extrapolar los resultados conviene medir el tiempo y las intervenciones desde que se detecta el conflicto hasta que se resuelve en PR reales.
- Valoración de 1 a 5. Mejora **2**, coste **5**, esfuerzo **3**, riesgo **3**, aprendizaje **4**. Total **17/25**.
- Decisión **ajustar**. Falta evidencia de mejora sobre el manejo actual de `VERSION`. Una segunda muestra necesita conflictos reales en salidas regeneradas y una ejecución con el check completo de CI. Esta PoC queda fuera del despachador y de la operación de PR reales.
