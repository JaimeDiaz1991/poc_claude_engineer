# Evaluar la factoría (ARQ-99)

Mide la factoría y comprueba si un cambio del arnés (modelo, skills, motor) mejora de verdad.

- **Métricas** (`scripts/metricas_factoria.py`, fuente única para el informe semanal y la Oficina): éxito a la primera,
  vueltas de revisión, tiempo de ciclo, coste por PR fusionado, tasa de rollback y % de PR fusionados sin humano.
  Se calculan de `logs/consumo.jsonl`; sin dato es `None`, nunca 0.
- **Tickets dorados**: 6 tickets fijos en `examples/conversor-temperaturas/tickets-dorados/` con resultado esperado.
- **Comando**: `python3 scripts/evaluar_factoria.py ejecutar --salida antes.jsonl`, tras el cambio otra vez a `despues.jsonl`,
  y `... comparar antes.jsonl despues.jsonl` imprime la tabla antes/después.
- **Coste**: el máximo de una ejecución completa es la suma de topes de talla (4.5 $eq con los 6 dorados; `listar` lo muestra);
  `--max-coste` (defecto 5.0) aborta antes de empezar o al pasarse. La simulación cuesta 0.
- **`--real`** lanza un agente por dorado en una rama `dorado/*` desechable, con el modelo, el entorno sin secretos y las
  herramientas vetadas del despachador. Gasta cuota. Sin `--real` es una simulación y el informe lo avisa.
- **Qué comprueba `--real`**: que haya commits y que pasen los tests de Python del conversor. No pasa por planificador ni
  revisor (las vueltas salen 0), no ejecuta los tests de JS ni comprueba el resultado esperado de cada dorado.
- **Sin dato todavía**: la tasa de rollback (nadie la registra). «Sin humano» solo cuenta tickets desde la v1.77.0.
- El tiempo de ciclo es la duración del agente, no el tiempo de spec-ok a desplegado.

## Comparación A/B de esquemas (ARQ-258)

```sh
python3 scripts/evaluar_factoria.py ejecutar --ab --brazos A B \
  --dorados dorado-1 dorado-2 --repeticiones 2 --max-coste 2 \
  --salida ab.jsonl --informe ab.md
```

El comando usa un simulacro con costes, vueltas y tiempos distintos por brazo. Usa `listar` para
ver los IDs disponibles. Si omites `--dorados` se usan todos y, si omites `--informe`, el Markdown
sale por pantalla.

Con `--real`, A usa el prompt del despachador con planificador, programador y revisor. B usa
el mismo prompt adaptado con `prompt_constructor` y los roles constructor y revisor. Cada
ejecución parte de un worktree desechable y usa un tope de talla. La suma de los topes
debe caber en `--max-coste`. Si el gasto registrado supera el límite, se conserva el JSONL
parcial, incluida la ejecución que lo superó, y se aborta con código distinto de cero.
Los costes del simulacro son ficticios y también cuentan para probar este límite.

Cada línea identifica el brazo, el dorado y la repetición. El éxito a la primera exige
delegación en los roles del brazo, aprobación, un commit, tests de Python del conversor
en verde y una sola revisión. Las vueltas cuentan las invocaciones al revisor después de
la primera. Si no se observa ninguna, el registro contiene `null` y esa ejecución no
entra en la media. El informe compara el porcentaje de éxito, las vueltas medias, el coste
total en $eq y el tiempo total en minutos. La columna B−A expresa la diferencia absoluta
en las unidades de cada fila, en puntos porcentuales para el éxito a la primera.
La ejecución real y la decisión corresponden a ARQ-260.

## Entregas por día, semana y mes (ARQ-324)

`GET /ritmo-entregas.json?desde=AAAA-MM-DD&hasta=AAAA-MM-DD&agrupacion=dia|semana|mes` en la Oficina
(por defecto, los últimos 30 días por día). La lógica está en `scripts/ritmo_entregas.py`, sin IA.
No es la cifra de «fusionados» de `metricas_factoria.py`, que incluye lo entregado a una persona.

| Dato | Definición |
|---|---|
| Entrega | Ticket en «Finalizada»; fecha del último cambio a ese estado, en Europe/Madrid. Sin épicas ni etiqueta `sustituido` |
| Factoría / producto | Todo el primer proyecto (ARQ) y los tickets con etiqueta de departamento son factoría; el resto, producto |
| Hitos | Épicas cerradas y `config/hitos.json` |
| Coste | Lo gastado en el periodo según `logs/consumo.jsonl`, sin mezclar unidades: `eq_usd` (Claude) y `usd` (Codex); opencode es local y no suma. Por entrega, dividido entre las entregas del periodo |
| Coste supuesto | Ejecuciones cuyo motor no dio el coste (`coste_verificado: false`): se anotó el tope y va aparte, fuera del coste. Una validación interrumpida sin coste consta como 0 en `consumo.jsonl` y no se distingue |
| Gasto en abiertos | Coste del periodo en tickets que hoy no están finalizados |
| Ciclo | Mediana y percentil 90, en minutos, desde la primera ejecución del ticket hasta la entrega |
| Espera del PR | Del último «PR abierto» del log a la entrega |
| Minutos parados | Según los avisos del log: cuota (límite de uso, presupuesto o tope diario), temporizador (espera a la siguiente pasada, descanso entre tickets, fallo del motor o fuera de franja), sin tickets, y pausa (manual o sesión interactiva abierta). Cada aviso cuenta 60 min como máximo. Que no haya tickets para opencode no sustituye a la causa anterior de la misma pasada |
| Intervenciones | Bloqueos, tickets apartados y avisos de revisión humana del log, o etiqueta `revision-humana` (al menos 1). La media es solo de las entregas con constancia; el resto va en `intervenciones_sin_dato` |

Sin datos se escribe «sin dato», nunca 0. Jira se consulta como mucho cada 10 minutos y solo por lo cambiado;
la caché está en `logs/entregas-cache.json` (bórrala para recargar todo, por ejemplo tras borrar tickets).
Si Jira falla no se reintenta durante un minuto y la respuesta lleva `desactualizado: true`; si además no hay caché, el código es 503.

Contrastado con Jira del 18 al 25/12/2026: 131 entregas (114 de ARQ y 17 de BOLO), 2 épicas y 20 sustituidos
que no cuentan. Los datos, sin títulos, están en `tests/datos/entregas-jira-2026-12.json`.

## Ociosidad y fiabilidad (ARQ-424 y ARQ-425, en sombra)

El [supervisor operativo](supervisor-operativo.md) clasifica cada ventana con cobertura explícita, a partir de lo que el despachador apunta [en sombra](supervisor-operativo.md#productor-en-sombra-arq-425). Distingue espera legítima, actividad y ociosidad evitable; sus candidatos por motor no se suman como minutos globales. No sustituye a `ritmo_entregas` ni a `metricas_factoria`: los datos reales, las fases de entrega (merge/publicación/cierre) y la separación de aprobación humana reservada e intervención imprevista se incorporarán tras el canario (ARQ-371).
