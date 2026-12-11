# Plan ARQ-164 (talla M)

## Objetivo
El despachador corre desde un runtime aislado (`~/agentes-lab-runtime`, worktree detached en el último tag `vX.Y.Z` verificado), con logs en `~/agentes-lab/logs` y Python >= 3.11 fijado, para que editar la copia de trabajo no afecte al servicio.

## Pasos
1. `scripts/despachador.py`: `LOGS` ya existe (línea 127, `ruta_logs(os.environ)`). Cambiar `CUOTA_REAL` (l.265), `HOY_DESDE` y `SIN_TOPE_DIA` (l.303-304) a `LOGS / "cuota.json"`, `LOGS / "hoy-desde"`, `LOGS / "sin-tope-diario"`. `LIMITE_USO` (l.645) ya usa `LOGS`: solo cubrirlo con test. Comprobar con grep que no queda otro `RAIZ_DESPACHADOR / "logs"` (RAIZ_DESPACHADOR se mantiene para repos y config). Verificar: grep + tests.
2. `tests/conftest.py`: antes de cualquier `import despachador`, a nivel de módulo, `os.environ["DESPACHADOR_LOGS"] = tempfile.mkdtemp(...)`. Mantener los fixtures autouse existentes (siguen valiendo, ahora redundantes).
3. `scripts/actualizar-runtime.sh` (nuevo, zsh, `set -euo pipefail`): `git fetch --tags` en la copia; último tag `v[0-9]*` por `sort -V`; leer el tag actual del runtime (`git describe --tags --exact-match`); si es igual, salir. Si difiere: `git worktree add --detach` temporal en el tag; allí `python3 -m pytest -q` y `scripts/despachador.py --simular` con `DESPACHADOR_LOGS` temporal; limpiar con `trap`. Solo si ambos pasan, `git -C ~/agentes-lab-runtime checkout --detach <tag>` (crear el worktree si no existe). Si falla, no tocar el runtime y escribir una línea con fecha en `$DESPACHADOR_LOGS/despachador.log`. Python por `$DESPACHADOR_PYTHON`, rechazando < 3.11 y nunca `/usr/bin/python3`.
4. Plantilla de plist: pasar `scripts/despachador.plist` a placeholders (`__HOME__`, `__PYTHON__`), sin rutas personales. `ProgramArguments`: `/bin/zsh -c` que ejecuta `actualizar-runtime.sh` y luego `$PYTHON ~/agentes-lab-runtime/scripts/despachador.py`. Entorno `DESPACHADOR_LOGS=$HOME/agentes-lab/logs`, `WorkingDirectory` en el runtime. Los logs van a `~/agentes-lab/logs/despachador.log`.
5. `scripts/despachador-control.sh`: `encender` genera el plist con `sed` desde la plantilla (`$HOME`, `DESPACHADOR_PYTHON` o autodetección de python3.11+ en `/opt/homebrew/bin`, error claro si no hay). `estado` muestra la versión del runtime (`git -C ~/agentes-lab-runtime describe --tags` o "sin runtime"). Los demás subcomandos usan el mismo Python configurable.
6. README: sección «Runtime del despachador» con qué es, cómo se actualiza (tag verificado con pytest y `--simular`), cómo volver atrás (`git -C ~/agentes-lab-runtime checkout --detach vX.Y.Z` y fijar versión, o apagar la actualización) y la variable `DESPACHADOR_PYTHON`.
7. Ejecutar `python3 -m pytest -q` completo.

## Tests
- `tests/test_despachador_*.py` (donde encaje): con `DESPACHADOR_LOGS=/x` (recargar el módulo con `importlib` o subproceso), `CUOTA_REAL`, `HOY_DESDE`, `SIN_TOPE_DIA`, `LIMITE_USO` y `LOGS` cuelgan de `/x`.
- Test de aislamiento: tras la suite, `<repo>/logs` no gana ni cambia ficheros (comparar antes y después de importar y ejecutar casos clave, o comprobar que `LOGS` es un tmp).
- Tests del script con un repo git temporal y tags falsos (`bash`/`subprocess`): mismo tag, no hace nada; tag nuevo que pasa, el runtime se mueve; tag nuevo que falla, runtime intacto y línea en el log. Se necesita un modo para inyectar el comando de verificación (variable `ACTUALIZAR_VERIFICAR`) y evitar lanzar el pytest real.
- Test sobre la plantilla del plist y el control: sin `/Users/` ni `/usr/bin/python3` en `scripts/` (ya hay un test de datos personales), con placeholders presentes.

## Riesgos y dudas
- Confirmar que `--simular` existe en `despachador.py` (no se ha comprobado). Si no existe, hay que añadirlo mínimo (un ciclo sin llamadas a Jira ni cambios) o acordar otra verificación.
- `pytest` en el tag nuevo exige dependencias instaladas en el Python elegido.
- El tag no existe hasta publicar: el runtime del ticket actual arranca sin tag (bootstrap manual de `~/agentes-lab-runtime` la primera vez).
- `ruta_logs` se evalúa al importar: los tests necesitan el env antes del import (de ahí el paso 2).
- El plist usa `launchd` con PATH reducido: asegurar que `git` y `gh` están en el PATH.
- El README ya describe el plist actual: revisar que no quede contradictorio.
