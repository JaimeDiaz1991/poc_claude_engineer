# Plan ARQ-164: runtime aislado, actualización por versión verificada, Python fijado

## Objetivo
El despachador de launchd corre desde un worktree propio (`~/agentes-lab-runtime`, detached en el último tag `vX.Y.Z` verificado), con Python >=3.11 y logs en `~/agentes-lab/logs`, desacoplado de la copia de trabajo.

## Pasos (cada uno verificable)
1. `scripts/despachador.py`: `CUOTA_REAL` (l.265), `HOY_DESDE` (l.303) y `SIN_TOPE_DIA` (l.304) pasan a `LOGS / ...`. `LIMITE_USO` (l.645) ya usa `LOGS`: solo confirmarlo. `LOGS` se define en l.127 (antes de l.265), así que no hay problema de orden.
2. `tests/conftest.py`: antes de `import despachador` (nivel de módulo, tras el `sys.path.insert`) poner `os.environ["DESPACHADOR_LOGS"]` en un directorio temporal (`tempfile.mkdtemp`). Los fixtures autouse existentes se pueden mantener. Revisar `tests/test_despachador.py` l.1108, que espera `ruta_logs({}) == RAIZ_DESPACHADOR/"logs"`: usa un env explícito, así que no debería romperse.
3. `scripts/actualizar-runtime.sh` (NUEVO; `#!/usr/bin/env bash`, `set -euo pipefail`, compatible con bash 3.2: sin arrays asociativos ni `mapfile`).
   - Variables: `DESPACHADOR_RUNTIME` (por defecto `~/agentes-lab-runtime`), `DESPACHADOR_LOGS`, `DESPACHADOR_PYTHON`, y el repo de origen deducido del propio script.
   - Hace `git fetch --tags`, localiza el último `vX.Y.Z` con `sort -V` (o `sort -t. -k1,1n ...` si `sort -V` falta en bash 3.2/BSD) y lo compara con `git -C runtime describe --tags --exact-match`.
   - Si difiere y el tag no está en `logs/runtime-fallido`: crea un worktree temporal en ese tag y ejecuta allí `$PY -m pytest -q` y `scripts/despachador.py --simular` con un `DESPACHADOR_LOGS` temporal.
   - Si todo pasa: crea el runtime con `git worktree add --detach` si no existe, o `git -C runtime checkout --detach <tag>` si existe. Luego borra el worktree temporal.
   - Si algo falla: no toca el runtime, escribe una línea en `logs/despachador.log` y guarda el tag en `logs/runtime-fallido`.
   - Siempre sale con 0 para que el plist continúe con el despachador.
4. `scripts/despachador.plist` pasa a plantilla.
   - `ProgramArguments`: `/bin/bash -c 'bash "$HOME/agentes-lab/scripts/actualizar-runtime.sh"; exec "__PYTHON__" "$HOME/agentes-lab-runtime/scripts/despachador.py"'`. Mejor con `__HOME__` en lugar de `$HOME`.
   - `EnvironmentVariables`: `DESPACHADOR_LOGS=__HOME__/agentes-lab/logs`, `PATH` con `__HOME__` y `DESPACHADOR_PYTHON=__PYTHON__`.
   - `WorkingDirectory` = runtime. Logs de stdout/stderr bajo `__HOME__/agentes-lab/logs`. Sin rutas personales.
   - Actualizar `tests/test_despachador.py::TestPlistPorDefecto` (l.1218): hoy prohíbe cualquier `DESPACHADOR_`. Pasa a prohibir solo los filtros (`DESPACHADOR_PROYECTOS`, etc.) y permitir `DESPACHADOR_LOGS` y `DESPACHADOR_PYTHON`.
5. `scripts/despachador-control.sh`.
   - `encender`: resuelve Python (`DESPACHADOR_PYTHON` o `python3.12`, `python3.11`, `python3` con comprobación `sys.version_info >= (3,11)`) y falla con mensaje claro si no hay. Rechaza `/usr/bin/python3`. Genera el plist con `sed` sustituyendo `__HOME__` y `__PYTHON__`. Ejecuta `actualizar-runtime.sh` una vez para crear el runtime, y después `bootstrap`.
   - `estado`: añade la versión del runtime (`git -C ~/agentes-lab-runtime describe --tags`, o «sin runtime»). No exige Python 3.11.
   - Cuidado: el script está en `#!/bin/zsh` y es de macOS; no se toca el shebang, pero los tests solo lo comprueban con `bash -n` o por texto.
6. README: sección «Runtime del despachador». Contenido: qué es, cómo se actualiza (por tag verificado, con tests y `--simular`), cómo volver atrás (`git -C ~/agentes-lab-runtime checkout --detach vX.Y.Z` y borrar la línea en `logs/runtime-fallido`), y que requiere `pytest` instalado en ese Python (`$PY -m pip install pytest`).
7. Tests nuevos, p. ej. `tests/test_runtime.py`.

## Tests que lo demuestran
- Subproceso con `DESPACHADOR_LOGS=/x`: importar `despachador` y comprobar que `CUOTA_REAL`, `HOY_DESDE`, `SIN_TOPE_DIA` y `LIMITE_USO` cuelgan de `/x`.
- Ningún test crea ni modifica ficheros bajo `<repo>/logs`: comparar el listado y los mtimes antes y después de importar con el conftest, o comprobar que `despachador.LOGS` está bajo el tmp.
- `actualizar-runtime.sh`, con `bash` y `skipif` si faltan `bash`, `git` o `shutil.which("python3")`. Repo git temporal con origen y tags:
  - Tag nuevo OK: el runtime se mueve al tag.
  - Tag con tests rotos (un `tests/` que falla): el runtime no cambia, queda una línea en el log y el tag va a `runtime-fallido`.
  - Segunda ejecución: no reintenta el tag fallido.
  - Mismo tag: no hace nada.
  - Estos tests necesitan un `pytest` mínimo en el repo falso: usar un `tests/test_ok.py` trivial. Si el `python3` del entorno no tiene pytest, `skipif`.
- Plantilla del plist: contiene `__HOME__` y `__PYTHON__`, no contiene `/Users/` ni `/usr/bin/python3`, y tras sustituir pasa `plutil -lint` (skipif si falta) o `xml.etree`.
- `despachador-control.sh` contiene la generación desde la plantilla y la versión del runtime (comprobación por texto, `bash -n` no aplica a zsh).
- Suite completa: `python3 -m pytest -q`.

## Riesgos y dudas
- El `--simular` del despachador necesita Jira/gh: confirmar que `--simular` no hace llamadas de red ni escribe fuera de `DESPACHADOR_LOGS`. Si no es así, ajustarlo o documentarlo.
- `sort -V` no existe en bash 3.2/BSD antiguo; hay que implementar la comparación de versiones con `sort -t. -k1,1n -k2,2n -k3,3n`.
- El plist deja de ser autocontenido: `~/agentes-lab` sigue siendo necesario para `actualizar-runtime.sh` y los logs. En el primer arranque, `VERSION` y `config/` del runtime serán los del tag. Comprobar que `RUTA_CONFIG` (l.247) no depende de ficheros sin versionar.
- El worktree del runtime comparte `.git` con `~/agentes-lab`; el `git fetch` allí actualiza los tags para ambos.
- Python 3.11 puede no tener pytest: el actualizador debe fallar con una línea clara en el log, y el runtime no se actualiza.
- `oficina.py` l.41 menciona `StartInterval` del plist: sigue siendo 600.
- Bash 3.2 y `set -u` con arrays vacíos: evitarlos.
