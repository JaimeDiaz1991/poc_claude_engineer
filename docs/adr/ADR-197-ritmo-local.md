# ADR-197: ritmo del despachador como ajuste local en `logs/`

## Contexto
El despachador de launchd se ejecuta desde el runtime (último tag) y lee el `config/despachador.json` de ese checkout.
Lo que la Oficina escriba en el `config/despachador.json` del checkout principal no llega al despachador (le pasa a las
franjas actuales) y además ensucia un fichero versionado.

## Decisión
- `logs/ritmo.json` (no versionado, escritura atómica) con dos claves opcionales: `descanso_minutos` y
  `franjas_permitidas`. Tiene precedencia sobre `config/despachador.json`; `franjas.prohibidas` sigue saliendo de la configuración.
- El intervalo de sondeo sigue en `logs/intervalo` y en el `StartInterval` del plist instalado. Solo se recarga
  launchd si no hay una pasada en curso; si la hay, no se guarda nada.
- Un `ritmo.json` inválido es un error de configuración (no se ignora: las franjas son una restricción).

## Alternativas descartadas
- Escribir en `config/despachador.json`: no llega al runtime hasta publicar una versión.
- Escribir en el checkout del runtime: rompe el `checkout` del siguiente tag.
- Aplazar la recarga del intervalo: exige estado pendiente y un proceso que lo aplique.

## Consecuencias
Los ajustes son de cada máquina y sobreviven a las actualizaciones. Para volver a la configuración versionada se borra
`logs/ritmo.json`. El runtime solo los respeta desde la versión que incluya este cambio.
