# Plan ARQ-165: ritmo (cuota real primero, día dinámico, sin descanso fijo, encadenar)

Objetivo: que el despachador frene según la cuota real de Claude Code y gaste el resto de la semana a ritmo repartido, encadenando tickets en una pasada.

Pasos (cada uno con su test):
1. config_despachador.py: añadir `reserva_sesion_pct` (15; 0-100) y `descanso_tras_fallo_minutos` (15) a `CLAVES`, `Config` y `cargar`. `descanso_minutos` pasa a 0. `dia` solo explícito si está en `presupuestos` o en env (hoy siempre sale del perfil): `Config.dia_explicito: bool`. Actualizar `config/despachador.json` (descanso 0, nuevos campos).
2. despachador.py, `Presupuesto`: campos `cuota_sesion_pct`, `cuota_semana_pct` (None si dato viejo), `reserva_sesion_pct`, `dia_dinamico`, `descanso_fallo`. `DESCANSO_ENTRE_TICKETS` = 0. `presupuesto_de_config` los rellena; `con_ventanas_reales` lee `CUOTA_REAL` y los pone solo si `origen == "claude-code"` y `anotado` tiene menos de 20 min (si no, None y se aplican los topes en $eq).
3. Nueva `tope_dia(registros, ahora, p)`: si `dia_dinamico`, (p.semana - gastado semana) / max(1, días hasta reinicio) (con `ventanas_desde`); si no, `p.dia`. Usarla en `cabe`, `cuando_cabe` y `estado_presupuesto` en lugar de `p.dia`. Respetar `sin_tope_dia`.
4. `cabe`: nuevo primer freno "cuota real" (tras nitro): sesion >= 100 - reserva_sesion_pct o semana >= 100 - reserva_pct, motivo con el % real. `cuando_cabe`: devolver el reinicio real (`inicio_5h+5h` / `inicio_semana+7d`) para ese freno.
5. Descanso/fallos: `fallos_seguidos(registros)` (cola de registros con resultado fallo, según lo que escribe `anotar_resultado`). Tras un fallo, `cabe` exige `descanso_fallo` desde el último inicio; con 3 seguidos, pausa de 60 min con línea de log "corte por fallos". `MOTIVO_DESCANSO` se mantiene (main lo usa para no llamar a opencode).
6. `main`: envolver la parte del ticket en un bucle (extraer a `procesar_ticket(t, ...)`): tras HECHO o BLOQUEADO, repetir `siguiente_ticket` con registros releídos (`leer_consumo`) mientras `ahora - inicio_pasada < 45 min`, haya menos de 5 tickets y `cabe`. Límite de uso, config mala o fallo de reclamar cortan. El cerrojo no cambia.
7. `informe_estado` (--estado): línea "Freno actual:" que dice cuál manda (cuota real, día, 5 h, semana, fallos seguidos o ninguno) con cifras.
8. README: tabla de frenos y valores por defecto (descanso 0, descanso tras fallo 15, reserva_sesion 15, reserva 40, 3 fallos = 60 min, 45 min y 5 tickets por pasada).

Tests (reloj y registros simulados): tests/test_ritmo.py clases nuevas TestCuotaReal (fresca/vieja/origen distinto/motivo con %), TestDiaDinamico (cálculo, mínimo 1 día, `dia` explícito), TestDescansoFallo (15 min, 3 fallos = 60 min y log), TestEncadenar (máx. 5, corte a 45 min, no cabe), TestEstadoFreno. Ajustar tests/test_liberacion.py y `test_descanso_entre_tickets`/`test_main_no_llama_a_opencode_en_descanso` al descanso 0; test de config (valores por defecto, rangos). Final: `python3 -m pytest -q` completo.

Riesgos y dudas:
- Falta confirmar cómo `anotar_resultado` marca fallo en consumo.jsonl para `fallos_seguidos` (puede requerir leer el campo `final`).
- `cuota.json` usa `anotado` (ISO) como fecha del dato; la edad se mide con él.
- Encadenar con `_marca` y latido: comprobar que `main_con_latido` no asume un ticket por pasada.
- Los `return 1`/`return 0` de main pasan a salida del bucle; mantener códigos de salida.
- Un `dia` explícito del perfil (6.0) hoy no se distingue de la ausencia: el paso 1 lo resuelve.
