<<<<<<< HEAD
# ARQ-185: Optimizar selectores de idioma

1. **Test (tests/test_conversor_temperaturas.py):** Escribir un test unitario para verificar el comportamiento actual de los selectores de idioma en `examples/conversor-temperaturas/index.js`. (Usar skill `python-testing`).
2. **Code (src/examples/conversor-temperaturas/index.js):** Implementar la optimización de los selectores de idioma, haciendo que sean más pequeños sin alterar la funcionalidad.
3. **Verification:** Ejecutar `python3 -m pytest -q` y `npm test` (si aplica) para verificar la cobertura y el funcionamiento.
4. **Correction Loop:** Si los tests fallan, corregir el código en `examples/conversor-temperaturas/index.js` y re-ejecutar (máx. 3 intentos).
5. **Review:** Mover el ticket a `In Review` y solicitar revisión.

Límites: El foco es la optimización del tamaño, no la funcionalidad lingüística. Se debe mantener la paridad funcional.
=======
# Plan ARQ-182: elegir el motor del despachador desde la Oficina

**Objetivo:** que la Oficina cambie con un clic el motor del despachador (claude u opencode) mediante la señal `logs/motor`, que el despachador lee al arrancar cada pasada si no hay `DESPACHADOR_MOTOR`.

Talla S. Search-first: no hace falta nada externo. Se **extiende** lo que ya hay: `motor_de`/`MOTORES`/`OLLAMA_URL` en el despachador, el patrón `/nitro` (`peticion_local_valida`, `MAX_CUERPO`, 400 si el cuerpo no es válido) y el botón Nitro (`aria-pressed`) en la web. ADR: `notas/adr-ARQ-182.md`.

## Comprobaciones previas (hechas)
- launchd ejecuta `~/agentes-lab-runtime/scripts/despachador.py` (tag publicado) con `DESPACHADOR_LOGS=~/agentes-lab/logs` (`scripts/despachador.plist`). La oficina usa `RAIZ/logs` (= `~/agentes-lab/logs` si se lanza desde el repo principal). **Comparten logs/**, así que `logs/motor` funciona para ambos. El plist no define `DESPACHADOR_MOTOR`, así que el fichero manda en las pasadas de launchd y en «Despertar» (`launchctl kickstart`).
- En los tests `DESPACHADOR_LOGS` apunta a un tmp (`tests/conftest.py`), así que ningún test ve un `logs/motor` real.

## Decisión de diseño (fuente única)
`motor_de(env)` se queda **puro** (solo lee `env`; los ~26 usos en tests siguen igual). Se añade `resolver_motor(env, ruta=None) -> str` que aplica la precedencia variable > fichero > `claude` y lanza `ValueError` si el valor del fichero no está en `MOTORES`. `main()` lo llama **una vez** al principio de la pasada y exporta el resultado a `os.environ["DESPACHADOR_MOTOR"]`; así todos los `motor_de(os.environ)` existentes (siguiente_ticket, sin_limites_claude, lanzar agente, registro de consumo) ven el mismo valor sin tocar cada llamada, y los hijos (`claude -p`/opencode) lo heredan. Cada pasada de launchd es un proceso nuevo, así que el cambio vale desde la siguiente pasada. Descartado que `motor_de` lea el fichero: obligaría a aislar el fichero en todos los tests y el motor podría cambiar a mitad de pasada.

## Pasos
1. **despachador.py**: `MOTOR = LOGS / "motor"` junto a `NITRO`. Función `resolver_motor(env, ruta=None)`: si `env["DESPACHADOR_MOTOR"]` no está vacía → `motor_de(env)` (un valor inválido en la variable sigue fallando como hoy); si no, lee el fichero (`strip().lower()`); vacío o inexistente → `claude`; desconocido → `ValueError("logs/motor desconocido: …")`. Verificable con tests unitarios.
2. **despachador.py `main()`**: tras tomar el cerrojo (antes de la lógica de pausa, línea ~3270; aplica también a `--simular`) llamar a `resolver_motor(os.environ)`; si `ValueError` → `log("Motor no válido en logs/motor: …; no arranco.")`, marcar la pasada como error con el mecanismo existente (`_marca`/`_PASADA`) y `return 1`. Si va bien → `os.environ["DESPACHADOR_MOTOR"] = motor` y, solo si no es el defecto, `log(f"Motor: {motor} (logs/motor)")`. Opcional y barato: lo mismo en `--estado` para que muestre el motor efectivo.
3. **oficina.py**: `MOTOR = RAIZ / "logs" / "motor"`, `MOTORES = ("claude", "opencode")`, `OLLAMA_URL = "http://127.0.0.1:11434/api/version"` (comentario «igual que scripts/despachador.py»; la oficina no importa el despachador).
   - `leer_motor(ruta=None) -> str`: el `DESPACHADOR_MOTOR` del entorno de la oficina NO se usa (no es el del despachador); fichero válido → su valor; inexistente o vacío → `claude`; inválido → `"invalido"` (la web lo muestra como aviso).
   - `cambiar_motor(motor, ruta=None)`: `ValueError` si no está en `MOTORES`; `claude` → `unlink(missing_ok=True)`; `opencode` → escritura atómica (`ruta.with_name(ruta.name + ".tmp")` + `os.replace`), creando `logs/` si falta.
   - `ollama_responde(abrir=urllib.request.urlopen) -> bool` con timeout 1 s, cacheado 30 s en `_cache` como Jira (que el sondeo de la web no se bloquee en cada petición).
   - `estado()`: añadir en `despachador` las claves `"motor": leer_motor()` y `"ollama": bool`.
4. **oficina.py `Manejador`**: añadir `/motor` a la lista de rutas POST (pasa por `peticion_local_valida` → 403 si no es local). `_motor()` copia `_nitro`: cuerpo ≤ `MAX_CUERPO`, JSON dict con `motor` str en `MOTORES`, si no 400; llama `cambiar_motor` y responde `{"motor": m, "ollama": bool}`. Actualizar el docstring del módulo (ya no solo crea o borra `logs/nitro`).
5. **oficina/index.html**: botón `#motor` junto a Nitro, `type="button"`, `aria-pressed="true"` cuando el motor es opencode, texto «Motor: Claude» / «Motor: opencode (local)», `title` explicativo y mismos estilos de foco (`:focus-visible`) que `#nitro`. Al pulsar: POST `/motor` con `X-Oficina: 1`; si se va a opencode y `ds.ollama` es false, `confirm("Ollama no responde…")` antes. Div `#avisomotor` (patrón `#avisonitro`) visible si `motor==="opencode" && !ollama` o `motor==="invalido"`. Anunciar el cambio en `#estado` (región viva existente) como hace Nitro. El texto accesible no debe depender de emojis.
6. **docs/despachador.md**: sección corta «Motor (Claude u opencode)»: precedencia variable > `logs/motor` > claude, botón de la oficina, `echo opencode > logs/motor` / `rm logs/motor`, valor inválido = no arranca y queda en el log, aviso de Ollama, y que launchd solo lo aplica cuando el runtime se actualiza a una versión publicada que lo incluya.

## Tests
- `tests/test_opencode_motor.py`:
  - `resolver_motor({}, ruta_inexistente) == "claude"`; fichero `opencode\n` → `opencode`; fichero vacío → `claude`.
  - La variable manda: `{"DESPACHADOR_MOTOR": "claude"}` con fichero `opencode` → `claude` (y al revés).
  - Fichero `gpt` → `ValueError`.
  - `main()` con fichero inválido (monkeypatch de `despachador.MOTOR`, `delenv DESPACHADOR_MOTOR`, `sys.argv` con `--simular`): devuelve 1, el log contiene «logs/motor» y no se busca ticket (stub de `siguiente_ticket` que falla si se llama).
  - `main()` con fichero `opencode` y sin variable deja `os.environ["DESPACHADOR_MOTOR"] == "opencode"` (usar `monkeypatch.delenv/setenv` para no contaminar otros tests).
- `tests/test_oficina.py`:
  - `cambiar_motor("opencode", tmp)` escribe `opencode`; `cambiar_motor("claude", tmp)` borra; valor inválido → `ValueError` sin tocar el fichero; no queda `.tmp`.
  - `leer_motor`: inexistente → claude; inválido → `invalido`.
  - `ollama_responde` con opener falso que lanza `URLError` → False; que responde → True.
  - HTTP (patrón de los tests de `/nitro`): POST `/motor` válido → 200 y fichero; `{"motor":"x"}`, sin cuerpo o JSON roto → 400; sin `X-Oficina` o Host no local → 403; `/estado.json` incluye `despachador.motor` y `despachador.ollama` (Ollama stubbeado).
  - HTML: `index.html` contiene `id="motor"`, `type="button"`, `aria-pressed` y `fetch("/motor"` (como los tests existentes del botón Nitro, si los hay).
- Suite completa: `python3 -m pytest -q`.

## Riesgos y dudas
- **Runtime**: el cambio solo surte efecto en launchd cuando el runtime se mueva al tag publicado; hasta entonces el botón escribe el fichero pero el despachador viejo lo ignora. Documentarlo.
- **Oficina lanzada desde otra copia** (worktree o runtime): su `RAIZ/logs` no sería el del despachador. Hoy pasa igual con `nitro`; no se cambia aquí (conservador), se anota en la doc.
- Exportar a `os.environ` dentro de `main()` contamina el proceso de tests: los tests de `main` deben usar `monkeypatch` para el entorno.
- `ollama_responde` en `/estado.json`: timeout corto + caché para no ralentizar la web; si Ollama tarda más de 1 s se verá como «no responde» (es un aviso, no un bloqueo).
- Riesgo de fusión: toca el despachador → riesgo alto según `FACTORY_RULES.md` (no se fusiona solo); avisarlo en el resumen.
- Seguridad: `/motor` hereda la defensa de `/nitro` (loopback + Host + cabecera propia que fuerza preflight CORS); el valor escrito sale de una lista blanca, nunca del cuerpo tal cual.
>>>>>>> f4f851ecd2b22d45a3816dc118dd39b64e544e0a
