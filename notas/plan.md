# Plan ARQ-181: con motor opencode no aplicar el presupuesto ni el límite de uso de Claude

> **Nota tras la revisión (vuelta 1):** no se reutiliza `nitro`; la implementación usa un parámetro propio `sin_cuota_claude` que mantiene `espera_por_fallos` (descanso tras fallo y corte por 3 fallos). Donde el plan dice lo contrario, manda esto.


## Objetivo
Con `DESPACHADOR_MOTOR=opencode`, `main()` elige y encadena tickets XS/S sin mirar presupuesto, cuota real ni pausa por límite de uso de Claude, manteniendo pausa manual, franjas, sesión interactiva, Ollama, tallas, bloqueos y dependencias; con motor `claude` nada cambia.

## Search-first
Extender: ya existe el mecanismo (`nitro=True` en `siguiente_ticket`/`cabe` y `con_limite` en `motivo_de_pausa`). Sin dependencias ni helpers complejos. Sin ADR (no hay contrato ni formato nuevo).

## Pasos (todo en `scripts/despachador.py`, en `main()` salvo el 1)
1. Helper pequeño junto a `motor_de`:
   `def sin_limites_claude(env) -> bool: return motor_de(env) == "opencode"` (docstring: ARQ-181, opencode cuesta 0).
2. En `main()`, tras cargar `config`, calcular `local = sin_limites_claude(os.environ)` (`motor_de` puede lanzar ValueError; no adelantarlo a antes de cargar la config, igual que ahora).
3. Pausa por límite (líneas ~3256-3282): si `local` y `en_pausa`, poner `en_pausa = False` y loguear «Motor opencode: ignoro la pausa por límite de uso de Claude (hasta HH:MM).». El log «En pausa por límite de uso…» de la línea 3259 queda solo para motor claude (moverlo tras conocer el motor o condicionarlo). Así no se desvía a `intentar_con_opencode` y sigue la pasada normal. `motivo_de_pausa(config, momento, ahora)` se llama sin `con_limite`: pausa manual, franja y sesión interactiva siguen aplicando (verificado: solo mira el límite con `con_limite=True`).
4. Presupuesto (línea ~3289): `nitro = nitro_activo() or local`; si `local` y no hay Nitro, loguear «Motor opencode: ignoro presupuesto y cuota de Claude». Se pasa a `siguiente_ticket(..., nitro=nitro, ...)`; el filtro XS/S (`elegibles_para_motor`), dependencias, `main` en rojo y definición de listo siguen dentro de `siguiente_ticket`, sin tocar.
5. Comprobación de Ollama (línea ~3285): sin cambios; sigue antes de elegir.
6. Encadenado ARQ-165 (líneas ~3322-3328): `motivo_de_pausa(..., con_limite=not local)` y `siguiente_ticket(..., nitro=nitro_activo() or local, ...)`. Manual, franja y sesión siguen cortando el encadenado.
7. No tocar `anotar_consumo` ni el registro de consumo, `cabe`, `intentar_con_opencode` ni la ruta `solo_opencode` (ARQ-35 con motor claude igual).
8. Opcional y barato: en `informe_estado` (`--estado`) añadir la línea «Motor: opencode (ignora presupuesto y límite de Claude)» o «Motor: claude». Solo si no rompe los tests de `--estado`; ante la duda, omitir.
9. Docs:
   - `docs/despachador.md`: en el párrafo «Motor alternativo (ARQ-51)» añadir que con opencode no se aplican presupuesto, cuota real ni pausa por límite de uso de Claude (al elegir ni al encadenar), y sí pausa manual, franjas, sesión interactiva, Ollama, tallas XS/S, bloqueos y dependencias; queda en el log. Ajustar la frase de encadenado (línea 56) con esa excepción.
   - `docs/ritmo-y-presupuesto.md`: nota breve de que presupuesto, cuota y límite de uso son de Claude y no frenan a `DESPACHADOR_MOTOR=opencode` (coste 0, se sigue anotando en `consumo.jsonl`).

## Tests (en `tests/test_opencode_motor.py`)
Patrón de `TestMainOllamaCaido` (`mock.patch.multiple` con LOGS/PAUSA/CONSUMO en tmp, `config_despachador.cargar`, `horarios`, `ollama_responde=True`, `cargar_token`, `proponer_tallas`, `recoger_huerfanos`, `publicar_lecciones`, `log`).
1. `test_opencode_ignora_presupuesto`: motor opencode, argv `--simular`, `nitro_activo=False`; `siguiente_ticket` mockeado → llamado con `nitro=True` (`escribir_salida` y `estado_presupuesto` mockeados). Mejor aún, variante con `siguiente_ticket` real, `api` falso (cola `talla-s`) y `freno_cuota` devolviendo freno → devuelve el ticket.
2. `test_claude_respeta_presupuesto`: igual con motor claude → `nitro=False` (o, con freno, no hay ticket).
3. `test_opencode_ignora_pausa_por_limite`: `PAUSA` con hora futura (formato de `leer_pausa`), sin `--simular`, motor opencode → `intentar_con_opencode` NO llamado, `siguiente_ticket` sí (devuelve None); el log menciona la pausa ignorada.
4. `test_claude_con_pausa_por_limite_va_a_alternativa`: mismo escenario con motor claude → `intentar_con_opencode` llamado y `siguiente_ticket` no.
5. `test_opencode_respeta_pausa_manual_y_franja`: `pausa_manual` con fecha o `en_franja=False` → `siguiente_ticket` no se llama.
6. Encadenado: `procesar_ticket` → `(0, True)`; mock de `motivo_de_pausa` y assert de `con_limite=False` con opencode y `True` con claude (y `nitro=True` en el segundo `siguiente_ticket` con opencode).
7. Suite completa en verde: `python3 -m pytest -q`.

Comprobación manual (HECHO CUANDO): `DESPACHADOR_MOTOR=opencode python3 scripts/despachador.py --simular` con presupuesto agotado propone un XS/S (necesita Jira; sin red lo cubre el test 1).

## Riesgos y dudas
- `nitro=True` en `cabe` también se salta el descanso entre tickets y la espera por fallos seguidos. Es lo que pide el ticket («como el modo Nitro»); anotarlo en el resumen. `TICKETS_POR_PASADA` y `PASADA_MAX` acotan una racha de fallos rápidos.
- `motor_de` lanza ValueError con un motor desconocido: no cambiar el punto en que se llama.
- Hoy `en_pausa` también evita `proponer_tallas`; con opencode ahora se proponen tallas en esa situación (estimación heurística, sin Claude). Aceptable.
- Toca el despachador: riesgo alto según FACTORY_RULES (no se fusiona solo); avisarlo en el resumen.
