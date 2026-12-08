# Plan CONV-23: calibrar costes por talla con el consumo real

**Objetivo:** que el despachador estime cada talla con la media móvil del coste real medido y enseñe esa calibración.

## Pasos (en `scripts/despachador.py` salvo que se diga otra cosa)
1. `muestras(registros, talla, n=10)`: una por `clave` (su última ejecución válida), las N más recientes por `inicio`.
   Válida = misma talla, `limite` falso o ausente y `coste` > 0. Debe tolerar registros antiguos.
2. `coste_estimado(talla, registros)`: con >=3 muestras, `min(media, talla.tope)`; si no, `talla.coste_medio`.
3. Usarlo en `cabe()` (incluido el texto del motivo) y en `t["talla"]` (copia de `Talla` con `coste_medio` calibrado)
   para que `anotar_presupuesto` y Jira usen la misma cifra. `TALLAS` no se muta; los topes no cambian.
4. En `lanzar_agente`, añadir al registro `tope`, `tokens` (de `costes.ejecucion_desde_log(log_agente)["tokens"]`,
   puede ser None) y `rondas_revisor` (`subagentes.get("revisor", 0)`). La duración ya es `minutos`.
5. `actualizar_consumo(ruta, clave, inicio, campos)`: `main` completa el registro de esta ejecución con `resultado`
   (`ok`/`fallo`/`limite`) y `verde_primera`, conservando intactas las demás líneas.
   `verde_primera` = `verificar` pasa, `rondas_revisor` <= 1 y no hay ejecución previa (sin `limite`) de la clave.
   Un fallo al anotar solo se registra en el log; si no hubo registro, no hace nada.
6. `aviso_talla(registros, talla)`: si >=2 de las últimas 3 muestras tienen `coste >= tope`, `log` de
   «posible talla mal asignada» con las claves. Se llama tras anotar el consumo (antes de un posible `raise`).
7. `tabla_consumo(registros)` y opción `--consumo`: una fila por talla con muestras, coste medio, desviación,
   estimación usada (marcando «medida» o «por defecto»), tope y % medio del tope.
   Desviación = típica muestral (`-` con menos de 2). Sin muestras, media `-`.
   Se atiende al principio de `main`, antes de la pausa y sin Jira ni red.
8. `scripts/despachador-control.sh`: subcomando `consumo` (llama a `despachador.py --consumo`) y línea de uso.
9. `README.md` (sección «Ritmo y presupuesto»): media móvil, campos nuevos, comando y aviso. Procedimiento de
   equivalencia: anotar el % semanal de Ajustes > Uso al empezar y acabar una semana, sin uso interactivo
   (o descontándolo), y dividir la diferencia entre los $eq de `consumo.jsonl` en esas fechas.
   Resultado: **«pendiente de medir»**, sin cifra nueva. Actualizar también el docstring del script.

## Tests (`tests/test_despachador.py`)
- Media: 0 o 2 muestras dan el valor por defecto; 3 dan la media; con más de N solo cuentan las últimas.
- Excluye `limite: true`, coste 0 y otras tallas; claves repetidas cuentan una vez; admite registros antiguos.
- Estimación acotada al tope; `cabe()` cambia su decisión con la media medida.
- `actualizar_consumo` solo toca su línea; `lanzar_agente`/`main` guardan los campos nuevos (con mocks).
- Aviso con 2 de 3 en el tope; sin aviso con 1.
- `tabla_consumo` con registro vacío y con datos; `--consumo` sin llamar a la API.
- Verificación final: `python3 -m pytest -q`, `npm test` y `scripts/despachador-control.sh consumo`.

## Riesgos y dudas
- La equivalencia $eq → % de cuota Pro requiere una persona: ese punto queda pendiente; decirlo en el resumen.
- «Tope usado» se interpreta como el tope de la talla más el % que consume la media.
- Los tests actuales de `cabe` con 3 o más registros de una talla podrían cambiar de resultado.
- El historial es local (`logs/consumo.jsonl`); si el despachador en la nube no lo conserva, allí valdrá el defecto.
- Un timeout del agente no deja registro (comportamiento actual, fuera de alcance).
