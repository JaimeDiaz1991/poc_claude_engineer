# Plan CONV-10

## Objetivo
El despachador usa un solo camino de despliegue: espera al job `deploy` de `ci.yml` si existe, y si no, ejecuta `scripts/publish.sh` (o `publicar.sh` como alternativa).

## Pasos
1. `script_publicacion(ruta) -> Path`: devuelve `scripts/publish.sh` si existe y si no `scripts/publicar.sh`. Verificable con un test unitario sobre un `tmp` dir.
2. `tiene_job_deploy(ruta) -> bool`: lee `.github/workflows/ci.yml` del main fusionado y detecta un job `deploy` con regex sobre `^  deploy:` bajo `jobs:`. No añadir dependencias; si no hay `ci.yml`, devuelve False.
3. Generalizar `esperar_publicacion` con parámetros opcionales `workflow` (por defecto `WORKFLOW_PUBLICAR`) y `job` (por defecto None):
   - Con `job`, pide `jobs` en `gh run list --json`. Si el run está `completed`, comprueba que el job `deploy` tenga `conclusion == success`. Si no, lanza `ErrorPublicacion`.
   - Con `job`, no exige la release (la crea el despachador antes de esperar). Sin `job`, el comportamiento actual no cambia.
   - Reutiliza `elegir_run`, `estado_run` y los mensajes de error. Los textos hablan del workflow y del job según el caso.
   - Hay que revisar `CAMPOS_RUN` y si `gh run list --json` admite `jobs`. Si no, usar `gh run view <id> --json jobs`.
4. `_publicar_lo_fusionado` tiene 3 ramas:
   - `publicar.yml` existe: se espera como ahora.
   - Hay job `deploy` en `ci.yml`: el despachador crea el tag y la release (parte de `publicar_desde_el_mac` extraída a `crear_tag_y_release`). Después espera el run de `ci.yml` (workflow "Tests", push de `sha_merge`, job deploy success). No ejecuta ningún script.
   - Ninguno de los dos: camino antiguo. `publicar_desde_el_mac` usa `script_publicacion(ruta)`.
5. Textos: actualizar las líneas 18-21, 85-86, 683, 688, 693 y 732, el docstring de `publica_en_actions` y los mensajes de log para mencionar `publish.sh`/`publicar.sh` y el job `deploy`.
6. Docs: actualizar `CLAUDE.md` (línea 37) y `README.md` (líneas 63, 72 y 94) con el camino único y `publish.sh`. Dejar `notas/plan-conv5-*` y `registro-*` como están (son históricos).

## Tests (`tests/test_despachador.py`)
- `script_publicacion`: prefiere `publish.sh`, usa `publicar.sh` como alternativa y devuelve `publicar.sh` si no hay ninguno.
- `tiene_job_deploy`: con job, sin job, sin `ci.yml`, y con `deploy:` solo en un comentario o en otro nivel.
- `esperar_publicacion` con job: ok, job deploy en fallo, run pendiente y luego ok, run ausente (timeout) y errores de `gh`. Usa los `ejecutar`, `dormir` y `reloj` falsos que ya existen.
- `_publicar_lo_fusionado` con job deploy: hace tag y release, espera al run y NO ejecuta `publish.sh` ni `publicar.sh`. Adaptar los tests de las líneas ~531 y ~579.
- Camino antiguo: ejecuta `publish.sh` si existe y `publicar.sh` si no.
- Camino `publicar.yml` (CONV): sin cambios; los tests existentes deben seguir pasando.
- Ejecutar toda la suite con `python -m unittest` (o el comando que use el repo).

## Riesgos y dudas
- El run de `ci.yml` puede no haber empezado, o puede terminar antes de que el despachador cree la release. Se usa el mismo plazo de aparición que `publicar.yml`.
- `deploy` se salta si `tests` falla. Eso cuenta como fallo (conclusion distinta de success) y bloquea el ticket.
- Detectar el job con regex es frágil. Se acepta, y se cubre con tests de casos límite.
- Hay que confirmar que el nombre del workflow "Tests" sirve para `gh run list --workflow`. Se puede usar el nombre de archivo `ci.yml`.
- Si BOLO borrase el job `deploy` en el futuro, se vuelve al camino antiguo sin avisar. Es lo que pide el ticket.
