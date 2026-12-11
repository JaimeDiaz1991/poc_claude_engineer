# Plan ARQ-113: Oficina, Modo Nitro

## Objetivo
Un interruptor «Modo Nitro» en la oficina que, mediante el fichero `logs/nitro`, hace que el despachador ignore el presupuesto de ritmo (día, ventana 5 h, semana, reserva y descanso entre tickets) y conserve el resto de guardarraíles.

## Pasos (cada uno verificable con pytest)

1. **despachador.py: señal y `cabe()`**
   - Añadir junto a `PAUSA` (línea ~121) la constante `NITRO = LOGS / "nitro"`.
   - Añadir `nitro_activo(ruta: Path = None) -> bool`, que devuelve `ruta.exists()`. El valor por defecto debe leer `NITRO` en tiempo de llamada para que los tests puedan parchearlo.
   - Cambiar la firma de `cabe(talla, registros, ahora, p, nitro: bool = False)`. Con `nitro=True` devuelve `(True, "nitro")` antes del descanso y de los límites. Con `nitro=False` el comportamiento es idéntico al actual.
   - Propagar `nitro` por `elegir_ticket(..., nitro=False)` y `siguiente_ticket(..., nitro=False)`. Ambas lo reciben como parámetro con valor por defecto, así que los tests existentes no cambian.
   - En `main()` (~línea 1488, después de cargar la config y antes de `siguiente_ticket` en ~1509): `nitro = nitro_activo()`. Si está activo, `log("Modo Nitro: ignoro presupuesto")` y se pasa `nitro=nitro`.
   - No tocar el tope por ticket (`--max-budget-usd` / `talla.tope`), la pausa por límite real (`PAUSA`, `leer_pausa`), `pausa-manual`, las franjas, `sesion_abierta()`, los bloqueos ni `bloqueantes_pendientes`. Todas esas comprobaciones están en `main()` antes de este punto o fuera de `cabe()`, así que no se ven afectadas.
   - `informe_estado()` (~1415): añadir la línea `"Modo Nitro: " + ("NITRO (ignora el presupuesto de ritmo)" if nitro_activo() else "no")`. Si hace falta, se muestra «NITRO» también en `estado_presupuesto`.
   - Documentar en el docstring del módulo (líneas ~36-48): la señal `logs/nitro`, qué ignora y qué respeta, y que `--estado` lo muestra.

2. **oficina.py: endpoint y estado**
   - Constante `NITRO = RAIZ / "logs" / "nitro"` junto a `PAUSA` (línea 28).
   - Función pura `cambiar_nitro(activo: bool, ruta: Path = NITRO) -> None`. Crea el fichero, con `parent.mkdir(exist_ok=True)`, o lo borra con `unlink(missing_ok=True)`. Se parametriza la ruta o se parchea `oficina.NITRO` en los tests.
   - `Manejador.do_POST` (línea 206): aceptar `/reiniciar` y `/nitro`.
     - Ruta desconocida: 404, como ahora.
     - `peticion_local_valida` falla: 403, la misma protección que `/reiniciar`.
     - `/nitro`: leer `Content-Length` (con tope, p. ej. 1 KB), `json.loads` y exigir un dict con `activo` de tipo `bool` estricto. Si falla: 400.
     - Si es válido: `cambiar_nitro` y responder 200 con `{"nitro": bool}` y `Content-Type: application/json`.
     - Reorganizar sin cambiar el comportamiento de `/reiniciar`.
   - `estado()` (línea ~172): añadir `"nitro": NITRO.exists()` dentro de `despachador`.
   - El docstring (líneas 8-9) debe mencionar `POST /nitro`, y que oficina.py ahora escribe `logs/nitro`. Hoy el docstring dice que no escribe en logs.

3. **oficina/index.html: botón y burbuja**
   - Añadir `<button id="nitro" type="button" aria-pressed="false">🚀 Nitro</button>` junto a `#reiniciar` (línea 61). Estilos como `#reiniciar`, con float al lado, y `#nitro[aria-pressed="true"]` con borde y fondo de acento naranja.
   - Dar contraste suficiente y no depender solo del color: el texto pasa a «🚀 Nitro activo».
   - Si se añade una animación, debe ir dentro de `@media(prefers-reduced-motion:no-preference)`. El test existente (línea ~95) lo exige.
   - Manejador `$("nitro").onclick`. Al activar, `confirm()` avisando de que se gasta sin límite de ritmo. Al desactivar no hay confirm. Hace `fetch("/nitro",{method:"POST",headers:{"X-Oficina":"1","Content-Type":"application/json"},body:JSON.stringify({activo})})` y, si la respuesta es ok, llama a `cargar()`.
   - En `pintar()`: sincronizar `aria-pressed` y el texto con `S.despachador.nitro`. En la burbuja, si `nitro`, anteponer o añadir «🚀 Modo Nitro: sin límite de ritmo» en el subtítulo `b`.
   - Añadir `S.despachador` a la huella (ya se incluye entera, así que basta con `nitro` dentro de `despachador`).
   - Anunciar el cambio en el `#estado` (`aria-live`).

4. **Tests**
   - `tests/test_oficina.py`, en el estilo de los de `reiniciar`:
     - `do_POST /nitro` válido true y false crean y borran el fichero (con `oficina.NITRO` parcheado a `tmp_path`). Se usa `ThreadingHTTPServer` real en un puerto efímero y `http.client`, o un Manejador con ficheros falsos.
     - 403 sin cabecera `X-Oficina` o con Host distinto.
     - 404 en otra ruta.
     - 400 con cuerpo inválido: JSON roto, sin `activo`, `activo` no booleano (`"si"`, `1`) y cuerpo vacío.
     - `estado()["despachador"]["nitro"]` es False y True según el fichero (monkeypatch de `leer_tickets` y `leer_consumo` o de `_cache`).
     - La página contiene `id="nitro"`, `aria-pressed`, `confirm(`, `/nitro` y `"X-Oficina":"1"`. El test de reduced-motion existente sigue pasando.
   - `tests/test_despachador.py` (o `tests/test_ritmo.py`, donde está `elegir_ticket`):
     - `cabe()` con presupuesto agotado (día, 5 h, semana y reserva) y con descanso: `False` sin nitro y `True` con `nitro=True`.
     - Sin el argumento, el resultado no cambia.
     - `elegir_ticket(..., nitro=True)` devuelve un candidato con el presupuesto agotado.
     - `informe_estado` muestra «NITRO» con el fichero presente y no con él ausente (parchear `d.NITRO`).
     - Con `main()`: con `logs/nitro` presente se loguea «Modo Nitro: ignoro presupuesto». Con `PAUSA` futura sigue sin arrancar.
   - tests-js: no procede. Solo cubre el conversor PWA.

5. **Documentación**: sección en `README.md` junto a la oficina y la pausa, con cómo activar (botón o `touch logs/nitro`), qué se ignora, qué sigue vigente y el aviso de gasto. Una mención en `CLAUDE.md` es opcional y se deja al orquestador.

6. **Verificación final**: `python3 -m pytest -q` en verde, más una prueba manual: `oficina.py` en local, activar y desactivar, y `despachador.py --estado`.

## Tests que demuestran la aceptación
- Activar → `cabe` devuelve ok con presupuesto agotado (y `main` loguea el aviso).
- Desactivar → ritmo normal.
- Sin fichero → los tests existentes de `cabe`, `elegir_ticket` y despachador pasan sin cambios.

## Riesgos o dudas abiertas
- `oficina.py` hoy es de solo lectura sobre `logs/`. Pasa a escribir `logs/nitro`, y el docstring y la protección local lo justifican. Si el despachador corre en otra máquina o usuario, la ruta `logs/` debe ser la misma.
- `cabe()` sin tope de día puede acumular gasto sin límite. Es intencionado y está avisado en el `confirm()`. El tope por ticket y la pausa por límite real de uso siguen limitando.
- El fichero queda activo hasta que se desactive. No hay caducidad automática, y el enunciado no la pide. Queda propuesto como mejora opcional (p. ej. aviso en `--estado` y en la burbuja).
- Cuerpos con `activo` no booleano: se rechazan con 400 para evitar que `"false"` active el modo por truthiness.
- Si el despachador se lanza desde otro worktree, `LOGS` se resuelve respecto al propio script. Hay que comprobar que ambos apuntan al mismo `logs/` del repo principal. Esto está sin verificar.
- `elegir_ticket` hace `break` con el motivo «descanso entre tickets». Con nitro `cabe` nunca devuelve ese motivo, así que no hay conflicto.
