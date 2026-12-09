# Plan CONV-29: informe de consumo semanal y alertas de presupuesto

## Objetivo
Un módulo `scripts/informe_consumo.py` (texto, JSON y HTML local con SVG) que lea los logs locales y avise al 80 % y 100 % del presupuesto semanal, con notificación macOS opcional al pausarse el despachador.

## Hallazgos previos
- `scripts/resumen-semanal.sh` NO existe en el repo (tampoco hay ticket o concepto «tracker»). Se crea de cero: un wrapper fino `scripts/resumen-semanal.sh` que llama a `python3 scripts/informe_consumo.py "$@"`. Hay que decidir qué es el ticket «tracker» (ver dudas).
- Fuentes locales: `logs/consumo.jsonl` (`inicio, clave, talla, coste, minutos, limite, subagentes`; sin proyecto ni tope; el proyecto sale del prefijo de `clave`) y `logs/CLAVE-N-YYYYMMDD-HHMMSS.log` (para estado y tokens vía `costes.ejecucion_desde_log`). `logs/` está ignorado por git.
- Reutilizar sin duplicar: `despachador.leer_consumo`, `inicio_semana`, `gastado`, `presupuesto_de_config`, `TALLAS`, `coste_estimado`, `tabla_consumo`; `config_despachador.cargar` (presupuestos, reserva, reinicio); `costes.a_eur`, `a_cuota`, `factores_desde_env`.
- `despachador.py` no es importable limpio desde otro script: los tests lo cargan con `importlib` (ver `tests/test_ritmo.py`). El módulo nuevo debe usar el mismo patrón o recibir los datos por parámetro (preferible: funciones puras que reciben `registros`, `Presupuesto`, `Factores`, `ahora`).

## Pasos (cada uno verificable)
1. Núcleo puro `scripts/informe_consumo.py`, funciones sin E/S:
   - `agrupar(registros, desde, hasta)`: gasto por talla, proyecto y ticket (suma por `clave`).
   - `gasto_vs_presupuesto(gastado, semana, reserva_semana)`: gasto, % del presupuesto y % de la reserva (`min(presupuesto, cuota*(1-reserva))`).
   - `proyeccion(gastado, inicio_semana, ahora, reinicio)`: ritmo diario por tiempo transcurrido, extrapolado al próximo reinicio; sin datos o <1 h transcurrida devuelve `None`.
   - `topes_superados(registros)`: tickets cuyo `coste` >= tope de su talla (el tope sale de `TALLAS`; si falta talla, va a «sin dato»).
   - `semanas(registros, reinicio, n)`: gasto por semana de cuota.
   - `fallidas(registros, estados_log)`: ejecuciones con `limite` true o estado `error`/`limite` del log.
   - Regla común: ticket sin talla/presupuesto o sin coste -> lista aparte `sin_dato`, nunca 0.
2. Alertas: `umbrales(gastado, semana, previo)` devuelve los umbrales nuevos cruzados (80, 100). Estado en `logs/alertas-semana.json` (`{semana_inicio, avisados:[80,100]}`) para avisar una vez por semana; se reinicia al cambiar `inicio_semana`. Escribe en el log con `despachador.log`. Comentario en el ticket tracker: función `comentar_alerta(api, clave, texto)` que recibe el cliente Jira como parámetro (patrón de `costes.py`); la clave sale de `config/despachador.json` (`ticket_tracker`, opcional; sin él, solo log). Un fallo al comentar nunca rompe el despachador.
3. Notificación local: `notificar(titulo, texto, ejecutar=subprocess.run)` con `osascript -e 'display notification ...'`, solo si `sys.platform == "darwin"` y la clave `notificar` es true (por defecto false; añadir a `CLAVES` de `config_despachador.py` con validación booleana y tests). Escapar comillas del texto. Llamarla en `despachador.py` desde `soltar_por_limite` (pausa por límite), al detectar N fallos seguidos (contar últimos registros de `anotar_resultado`; umbral 3, definir constante) y cuando `cabe` devuelve motivo de presupuesto/reserva. Siempre dentro de try/except.
4. Salidas texto y JSON: `informe(registros, ...)` devuelve un dict; `a_texto(dict)` (tablas alineadas, EUR imputados y % de cuota primero, USD-eq y tokens secundarios) y `json.dumps` con `--json`. CLI: `--semana-pasada`, `--logs DIR`, `--json`, `--html [RUTA]`, `--alertas` (evalúa umbrales y comenta; lo que llame el despachador tras cada ticket).
5. HTML autocontenido: `a_html(dict)` genera un solo fichero con CSS y SVG inline, sin `<script src>`, `<link>`, `http://` ni `https://` salvo el `xmlns` de SVG (usar un test que lo vigile, ver abajo), en `logs/informe-semanal.html` por defecto (el path debe quedar dentro de `logs/`). Cuatro gráficas, cada una con su `<table>` de datos: (a) presupuesto vs coste real por ticket (barras); (b) gasto por semana vs 35 USD-eq (`presupuestos.semana`); (c) reparto por proyecto y por talla; (d) ejecuciones fallidas o cortadas por límite. Sección aparte «Sin presupuesto / sin dato». Escapar todo texto con `html.escape`.
6. Integración: llamar a `--alertas` desde `main()` del despachador tras `anotar_consumo`/`anotar_coste_real` (en el `finally`), y `scripts/resumen-semanal.sh` como wrapper. Documentar en README (sección nueva «Informe de consumo y alertas», clave `notificar`, `ticket_tracker`) y mencionar en el docstring de `despachador.py`.
7. Validación con datos reales: ejecutar `./scripts/resumen-semanal.sh` y `--json` sobre `/Users/jdt/agentes-lab/logs` (hay datos desde 2026-12-05). Guardar en `notas/registro-informe.md` el resultado resumido (sin datos personales) como evidencia de «una semana de datos reales».

## Tests (`tests/test_informe_consumo.py`, unittest, sin red ni `jira` CLI; la API de Jira se simula con un `mock`)
- agrupar: suma por talla/proyecto/ticket, filtra por semana, proyecto = prefijo de clave (`BOLO`, `CONV`).
- gasto_vs_presupuesto: con y sin reserva que recorta; 0 % y >100 %.
- proyeccion: ritmo lineal, límites de la semana, `None` sin base.
- topes_superados: justo en el tope, por debajo, talla desconocida -> `sin_dato`.
- umbrales: 79,9 % -> nada; 80 % -> [80]; 100 % -> [80,100]; no repite; salta de 70 a 105 -> ambos una vez; reinicio de semana limpia el estado.
- comentario: se invoca una vez por umbral, un error de la API no propaga, sin `ticket_tracker` no llama.
- notificar: no hace nada fuera de darwin ni con `notificar` false; escapa comillas; un fallo de `osascript` no propaga.
- semanas y fallidas: cálculos de gráficas (b) y (d) con un log tipo `limite` y uno `error`.
- Cada gráfica (a)-(d): los datos de la tabla coinciden con el cálculo; ticket sin presupuesto aparece en «sin dato» y no como 0.
- HTML: sin URLs externas, sin `<script src`, escapa `<` en claves, EUR/% de cuota coinciden con `costes.a_eur`/`a_cuota`.
- JSON: serializable y con las claves esperadas.
- `config_despachador`: nuevas claves aceptadas, tipo inválido rechazado (ampliar `tests/test_config.py`).
- Regresión: `python3 -m unittest discover tests` verde, incluido el test que vigila datos personales en `scripts/`.

## Archivos a tocar
- Nuevos: `scripts/informe_consumo.py`, `scripts/resumen-semanal.sh`, `tests/test_informe_consumo.py`, `notas/registro-informe.md`.
- Modificados: `scripts/despachador.py` (llamadas a alertas y notificaciones), `scripts/config_despachador.py` (`notificar`, `ticket_tracker`), `tests/test_config.py`, `README.md`, `config/despachador.json` solo si hace falta ejemplo.

## Riesgos y dudas abiertas
- El enunciado dice que `resumen-semanal.sh` ya existe, pero no está en este worktree ni en el historial reciente. Confirmar si vive en otra rama; si es así, partir de él.
- No hay ticket «tracker» definido. Propuesta: clave configurable `ticket_tracker`; sin ella solo se alerta en el log. Necesito que el orquestador diga qué ticket usar (comentar es tarea del orquestador, no del programador: el código solo lo hace vía `api` inyectada y en tests siempre simulada).
- `consumo.jsonl` no guarda tope ni proyecto ni estado `error`; el tope se deriva de la talla actual (puede haber cambiado) y las fallidas distintas de límite solo se saben si hay log. Esos casos van a «sin dato».
- La nube (Actions) no persiste `logs/`: alertas y informe solo valen en local.
- Los EUR dependen de `Factores` (18 EUR/mes, IVA 21 %, capacidad 120): si cambian, el histórico se recalcula (el informe usa los factores actuales; los congelados por ticket están en Jira y no se leen aquí).
- Alcance grande para una talla: si no cabe en el tope, entregar primero pasos 1, 2, 4 y 5 y partir la notificación (paso 3) como ticket aparte.
