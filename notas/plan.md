# Plan CONV-24: horarios y reserva de cuota

**Objetivo:** que el despachador solo arranque tickets en las franjas permitidas, sin pausa activa y sin tocar la parte de la cuota reservada al uso interactivo.

## Pasos
1. `scripts/config_despachador.py`: claves nuevas con validación (`ErrorConfig`):
   - `franjas`: `{"permitidas": [...], "prohibidas": [...]}`; cada una `{"dias": ["lun",...], "desde": "HH:MM", "hasta": "HH:MM"}`.
     Sin `dias` = todos; sin horas = día entero; admitir `24:00`; rechazar `desde == hasta`.
   - `reserva_pct`: 0-100, por defecto 40.
   - `pausa_sesion_interactiva`: bool, por defecto `false`.
   - `PERFILES` gana la cuota total estimada en $eq: pro 8 (5 h) / 110 (semana), max5 x5, max20 x20, api sin cuota.
2. `config/despachador.json`: añadir las tres claves con `franjas: {}` (sin restricción; así los tests de `main()` no dependen de la hora).
3. Módulo nuevo `scripts/horarios.py` (funciones puras):
   - `en_franja(ahora_aware, franjas) -> bool`: convierte a `ZoneInfo("Europe/Madrid")`; permitido si (`permitidas` vacío o alguna casa) y ninguna `prohibidas` casa.
   - Intervalo `[desde, hasta)`; si cruza medianoche, `dias` se refiere al día de inicio.
   - `pausa_manual(ruta, ahora) -> Optional[datetime]`, escribir y borrar `logs/pausa-manual` (ISO con zona).
   - `hay_sesion_interactiva(salida_ps) -> bool` sobre `ps -axo pid=,tty=,command=`: ejecutable `claude`, con TTY, sin `-p`/`--print`.
4. Reserva en `despachador.py`: tope efectivo = `min(presupuesto, cuota * (1 - reserva/100))` para 5 h y semana.
   - `Presupuesto` gana `reserva_5h` y `reserva_semana` (defecto `None`); `presupuesto_de_config` solo los rellena si recortan, así `Presupuesto()` sigue igual.
   - `cabe` devuelve «reserva alcanzada (5 h|semana: g + medio > tope)» cuando el que limita es la reserva; `estado_presupuesto` muestra el tope efectivo y el % reservado.
5. `main(reloj=None)`: reloj inyectable que da hora con zona; presupuestos y consumo siguen con la hora local sin zona, como ahora.
   - Antes del cerrojo y de Jira: `--pausar H` (H > 0, admite decimales), `--reanudar`, `--estado`.
   - Antes de `cargar_token`/`siguiente_ticket`, en este orden: pausa manual («en pausa manual hasta ...»), pausa por límite (la actual), «fuera de franja», sesión interactiva (si está activada).
   - Con `--simular`, esos bloqueos (salvo la pausa por límite, que no cambia) dejan `escribir_salida(None, env)` y devuelven 0.
   - Si `ps` falla: log de aviso y se sigue (no pausar).
6. `--estado` imprime: consumo, reserva, dentro o fuera de franja, pausa manual, pausa por límite y detección de sesión (activada o no).
7. `scripts/despachador-control.sh`: `pausar <horas>`, `reanudar` (solo quita la pausa manual); `estado` añade la salida de `--estado` tras Encendido/Apagado. Actualizar la línea de uso.
8. Documentar en README y en el docstring de `despachador.py`, con los dos ejemplos del ticket:
   - Noches y findes: `permitidas: [{"desde":"00:00","hasta":"08:00"}, {"dias":["sab","dom"]}]`.
   - Horario laboral: `prohibidas: [{"dias":["lun","mar","mie","jue","vie"],"desde":"09:00","hasta":"18:00"}]`.

No tocar `VERSION`.

## Tests (`tests/test_horarios.py`, reloj inyectado, sin Jira ni `ps` reales)
- Franjas: bordes 00:00/08:00, fin de semana, laborable 09-18, cruce de medianoche, entrada en UTC convertida a Madrid (verano e invierno).
- Reserva: 40 % recorta un presupuesto alto; 0 % usa la cuota entera; 100 % no arranca nada; `api` sin reserva; mensaje «reserva alcanzada».
- Pausa manual: activa, caducada, fichero corrupto, `reanudar`, `pausar` con valor inválido.
- `main()`: fuera de franja o en pausa no llama a `cargar_token`, `siguiente_ticket` ni `reclamar`; `--simular` no publica ticket.
- Sesión: interactiva detectada; `claude -p` y procesos ajenos ignorados; opción desactivada no ejecuta `ps`.
- Config: claves mal escritas dan `ErrorConfig` claro.
- Suite completa en verde: `python3 -m unittest`.

## Riesgos y dudas
- La reserva es un tope estático: el despachador solo ve su propio gasto, no lo que consumes en web o escritorio.
- Las cuotas totales son estimaciones (comentario de `despachador.py`); las de max5/max20 están extrapoladas.
- Con los presupuestos pro actuales (4 y 35) el 40 % (4,8 y 66) no recorta nada: es intencionado. Interpretar la reserva como `presupuesto * 0,6` dejaría 2,4 $eq en 5 h y casi bloquearía las tallas L.
- La franja solo impide arrancar: un ticket ya en marcha puede seguir hasta 60 min fuera de ella.
- Pausa manual y detección de sesión son locales: el despachador en la nube (`despachador.yml`) no las ve; las franjas sí le aplican.
- La detección no cubre web ni escritorio y una sesión abierta e inactiva también pausa: por eso va desactivada.
