# Plan ARQ-169: Oficina, salud, cola del despachador y panel «Necesita tu atención»

## Objetivo
Que la Oficina (`scripts/oficina.py` + `oficina/index.html`) lea Jira con contadores exactos, muestre tallas confirmadas y propuestas, avise de lo que necesita a una persona (bloqueados, tallas por confirmar, XL) y explique la cola del despachador y el freno que manda, sin ejecutar el despachador.

## Pasos (cada uno verificable)

1. Lectura de tickets (`oficina.py`).
   - Sustituir `leer_tickets` por dos consultas JQL por proyecto con `jira issue list -p P --raw -q "<jql>" --paginate`.
     - Abiertos: `statusCategory != Done ORDER BY created ASC`, paginando hasta 300 (`_PAGINA=100`, 3 bucles `desde:100`).
     - Hechos: `statusCategory = Done ORDER BY updated DESC`, `--paginate 0:4`.
   - Pedir también `issuelinks`, `comment`, `description`, `priority`.
   - Función pura `jql_proyecto(p, hechas: bool) -> str`, testeable sin red.
   - Verifica: test de `jql_proyecto` y de `leer_tickets` con `subprocess.run` simulado (monkeypatch).
   - Nota: la restricción de no usar `jira` es para la ejecución del agente. El código sí lo invoca, igual que hoy.

2. `parsear_tickets`: ampliar el dict de salida.
   - Campos nuevos: `talla` (confirmada, de `talla-xs|s|m|l|xl`), `talla_propuesta` (bool), `etiquetas`, `prioridad`, `bloqueantes` (claves de `issuelinks` «is blocked by» sin terminar, más claves citadas en la descripción con la misma regex que `RE_DEPENDENCIA`), `motivo_bloqueo` y `bloqueado_desde`.
   - `talla`: la confirmada tiene prioridad sobre la propuesta. Una propuesta devuelve `talla_propuesta=True`.
   - `motivo_bloqueo`: primera línea del último comentario que empiece por «⛔» o «⚠️», recortada a 160 caracteres. `bloqueado_desde` es la fecha ISO de ese comentario.
   - Sigue limitando las finalizadas a `max_finalizadas`.
   - Verifica: tests de parseo (ver abajo).

3. `motivo_no_elegible(t, todos) -> str` y `cola_despachador(tickets) -> dict`.
   - Funciones puras sobre los datos ya leídos, sin ejecutar el despachador ni la API.
   - Se aplican solo a tickets en estado `por_hacer`. Orden de motivos:
     1. `bloqueado`: etiqueta `bloqueado`.
     2. `depende de CLAVE`: bloqueantes pendientes.
     3. `manual`: etiqueta `motor-opencode` o `manual`. Se confirma al implementar si existe etiqueta `manual`; si no, se omite este motivo.
     4. `XL por partir`: `talla-xl`.
     5. `propuesta S?, sin confirmar`: solo `talla-propuesta-*`.
     6. `sin talla`.
     7. `""`: elegible.
   - `cola_despachador` devuelve `{"siguiente": clave|None, "esperando": [{"clave", "motivo"}]}`. El siguiente es el primer elegible, ordenado por prioridad DESC y luego por creación, igual que `construir_jql`.
   - La cola refleja la elegibilidad por Jira. El freno de presupuesto se muestra aparte (paso 4).
   - Verifica: un test por cada motivo.

4. Freno actual en el panel del despachador.
   - `leer_consumo` ya ejecuta `despachador.py --estado` y toma solo la primera línea. Ampliarlo para devolver también la línea que empieza por `Freno actual: ` (la que genera `freno_actual` en `despachador.py` ~L2757).
   - Exponer `estado()["freno"]` con el texto idéntico, sin reformularlo.
   - Con cuota real fresca, `freno_actual` ya añade `texto_cuota_real(p)`. Ejemplo: «Freno: 5 h en $eq (4,50/4,00) · cuota real sesión 64 %».
   - Cubre las variantes: cuota real, $eq día/5h/semana, fallos seguidos, pausa, ninguno.
   - Pausa: si `freno_actual` no la incluye, `estado()` ya tiene `pausa_hasta`. Se compone «pausa hasta HH:MM» en el front con el mismo formato.
   - Verifica: test con `subprocess.run` simulado que devuelve varias líneas.

5. `POST /talla` (solo local).
   - Añadir `"/talla"` a la lista de rutas de `do_POST`, con el mismo guardia `peticion_local_valida`. Sin cabecera o IP válidas devuelve 403.
   - Cuerpo `{"clave": "ARQ-12", "talla": "s"}`.
     - La clave debe cumplir `^[A-Z]+-\d+$` y su proyecto estar en `PROYECTOS`.
     - La talla debe ser `xs|s|m|l`. Cualquier otro valor, incluido `xl`, devuelve 400.
   - `confirmar_talla(clave, talla)`:
     - Ejecuta `jira issue edit CLAVE --no-input --label -talla-propuesta-X --label +talla-X`, con argumentos en lista y sin shell.
     - Calcula el `-talla-propuesta-X` quitando solo la propuesta que tenga el ticket en la caché.
     - Invalida `_cache["t"] = 0` para repintar.
     - Si `jira` falla, devuelve 502 con mensaje corto y sin token.
   - Verifica: tests del servidor con `confirmar_talla` simulado.

6. Front (`oficina/index.html`).
   - Notas: `talla S` si es confirmada. Si es propuesta, `S?` con clase `propuesta` (borde discontinuo y cursiva; no depende solo del color).
   - Panel `<section aria-labelledby>` «Necesita tu atención» encima del tablero, con tres `<h3>` y `<ul>`:
     - Bloqueados: clave, motivo y antigüedad («hace 3 d»).
     - Tallas por confirmar: botón con texto propio «Confirmar S ARQ-12», que hace POST `/talla` con `X-Oficina:1` y repinta.
     - XL por partir.
     - Una lista vacía muestra «Nada pendiente».
   - Panel «Cola del despachador»: `<h2>`, el siguiente y la lista «clave: motivo». Encima, el freno («Freno: …»).
   - `document.title = n ? "(n) ⚠ Oficina" : "Oficina"`, con n = bloqueados + tallas por confirmar + XL.
   - Todo dato externo pasa por `esc()` (hay un test que lo vigila).
   - Incluir `S.freno` y la cola en la huella de `cargar()`.
   - El cálculo de la cola y de la atención se hace en Python y llega en `estado()` (`"atencion"`, `"cola"`). El front solo pinta.
   - Contadores del tablero: `ts.length` sobre los datos exactos.

7. Verificación final: `pytest -q` y `npm test`. No tocar `VERSION`.

## Tests (`tests/test_oficina.py`)
- `parsear_tickets`: talla confirmada (`talla-s` da `S`, no propuesta), propuesta (`talla-propuesta-m` da `M`, propuesta), ambas a la vez (gana la confirmada), ninguna, y el tope de finalizadas.
- `parsear_tickets` extrae el motivo y la antigüedad de «⛔…» y «⚠️…» (último comentario, primera línea).
- `jql_proyecto` y `leer_tickets`: paginación hasta 300 y 4 hechas.
- `motivo_no_elegible`: un test por caso (bloqueado, depende de CLAVE, manual, XL, propuesta, sin talla, elegible).
- `cola_despachador`: orden por prioridad y siguiente correcto.
- `estado()["freno"]` copia la línea `Freno actual:` del `--estado`.
- `/talla`: 403 sin cabecera o no local, 400 con talla `xl`, `foo` o vacía, 400 con clave inválida o proyecto desconocido, 200 con `s` y `confirmar_talla` llamada con los argumentos correctos.
- `confirmar_talla` construye los argumentos de `jira` sin shell.
- Página: contiene «Necesita tu atención», «Cola del despachador», encabezados y `<ul>`, botón con texto, `document.title` con `⚠`, y `esc(` en los campos nuevos.

## Riesgos y dudas
- Paginar con `jira-cli --paginate` puede ser lento (timeout actual 40 s). Subir el timeout y confiar en la caché de 30 s. Si hay más de 300 abiertos, mostrar «300+».
- `--raw` de jira-cli puede no traer `comment` ni `issuelinks` según la versión. Si faltan, hay que usar `--paginate` con campos explícitos o pasar a `jira api`. Comprobar al implementar con una consulta de solo lectura.
- No se confirmó la etiqueta exacta de «manual». El despachador solo usa `motor-opencode`. Hay que confirmarla antes de codificarla.
- La cola solo ve Jira. No refleja `main en rojo` ni la espera por presupuesto, que se cubren con el texto de freno. Se avisa en el panel.
- Las dependencias textuales (ARQ-118) del despachador consultan la API. Aquí solo se usan `issuelinks` y claves citadas de los datos ya leídos, así que puede haber falsos positivos si la clave citada ya está Done. Se filtra con los tickets leídos y, si no consta, se ignora.
- `confirmar_talla` escribe en Jira: nunca desde peticiones no locales, y los tests no deben llamar a `jira` real (monkeypatch).
