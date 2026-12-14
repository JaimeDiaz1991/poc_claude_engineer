# Plan ARQ-180: /dispatcher de opencode ejecuta el despachador real

## Objetivo
Que el comando `/dispatcher` y la skill `dispatcher-launch` de opencode se limiten a ejecutar `scripts/despachador.py` con `DESPACHADOR_MOTOR=opencode` (simular por defecto, ejecutar solo si se pide), sin repetir el ciclo a mano.

## Comprobaciones previas (hechas)
- `scripts/sincronizar-agentes.py` solo genera `.opencode/agent/*.md` (y AGENTS.md); `.opencode/command/` y `.opencode/skill/` se editan a mano. No hay que tocar el sincronizador.
- `opencode.json` permite `bash` (`"*": "allow"`), así que `curl`, `python3` y `tail` se pueden ejecutar.
- El despachador ya tiene `--simular`, ya comprueba Ollama con el motor opencode (`ollama_responde()`) y escribe en `logs/despachador.log` (`scripts/despachador-control.sh log` hace `tail -n 40`).
- Search-first: **extender**. Todo existe en el despachador; solo se reescriben dos ficheros de instrucciones, un párrafo de la documentación y un test. No hay dependencias nuevas ni ADR.
- No contradice `MISSION.md` ni `FACTORY_RULES.md`.

## Pasos
1. **Reescribir `.opencode/command/dispatcher.md`**: el frontmatter `description` debe decir «Ejecuta el despachador real con el motor opencode (simula por defecto; `ejecutar` hace una pasada)». El cuerpo debe decir «Usa la skill dispatcher-launch con el argumento: $ARGUMENTS». Hay que quitar «MODO AUTÓNOMO» y la referencia al ciclo completo.
2. **Reescribir `.opencode/skill/dispatcher-launch/SKILL.md`** (se mantiene `name: dispatcher-launch` y se cambia `description`):
   - Siempre se empieza con `curl -s -m 3 http://127.0.0.1:11434/api/version`. Si falla, se informa de que Ollama no responde y se para.
   - Sin argumento o con `simular`: `DESPACHADOR_MOTOR=opencode python3 scripts/despachador.py --simular`. Luego se informa de qué ticket cogería (o de que no hay ninguno).
   - Solo con `ejecutar`: `DESPACHADOR_MOTOR=opencode python3 scripts/despachador.py` (una pasada). Luego se informa del código de salida y de la salida, y se muestra `tail -n 40 logs/despachador.log`.
   - Con cualquier otro argumento: se trata como `simular` y se avisa.
   - Sección «Prohibido»: no hacer a mano ningún paso del despachador (Jira, worktree, VERSION, subir ramas, abrir o fusionar PRs, publicar), no lanzar otros agentes ni CLIs de modelos y no reintentar si falla; solo informar.
   - Sin las cadenas `claude -p`, `git push`, `gh pr` ni `jira issue`. La sección «Prohibido» usa palabras genéricas para que el test pueda vetar esas cadenas.
3. **`docs/despachador.md`**: en el párrafo «Motor alternativo (opencode + Ollama, ARQ-51)» (línea ~86), añadir una frase o subpárrafo «Desde opencode: `/dispatcher` (simula) y `/dispatcher ejecutar` (una pasada real)». Hay que explicar que solo invocan `DESPACHADOR_MOTOR=opencode python3 scripts/despachador.py [--simular]` tras comprobar Ollama, y que nunca hacen a mano los pasos del ciclo. De paso, quitar «Pendiente: sincronizar `.claude/agents`…», que ya está hecho (ARQ-52), solo si el programador lo confirma.
4. **Crear `tests/test_opencode_comandos.py`** (unittest, sin red), leyendo ambos ficheros desde `RAIZ`:
   - Los dos contienen `DESPACHADOR_MOTOR=opencode` y `scripts/despachador.py` (o el comando delega en la skill y la skill los contiene; mínimo: la skill).
   - La skill contiene `--simular`, `ejecutar` y `127.0.0.1:11434/api/version`.
   - Ninguno contiene `claude -p`, `git push`, `gh pr`, `jira issue` ni `MODO AUTÓNOMO`, sin distinguir mayúsculas.
   - Toda línea de la skill que contiene `despachador.py` incluye `DESPACHADOR_MOTOR=opencode` (no hay otra forma de invocarlo).
   - `docs/despachador.md` menciona `/dispatcher` y `/dispatcher ejecutar`.
5. Ejecutar `python3 -m pytest tests/test_opencode_comandos.py -q` y luego toda la suite (`python3 -m pytest -q`).

## Tests que lo demuestran
- `tests/test_opencode_comandos.py` (paso 4) más la suite completa en verde.
- Verificación manual opcional (no en CI): con Ollama arrancado, `opencode run "/dispatcher"` debe mostrar la salida de `--simular`.

## Riesgos y dudas
- Un modelo local puede ignorar las instrucciones. El test solo garantiza el texto, no el comportamiento; se mitiga con instrucciones cortas y una sección «Prohibido» explícita.
- `ejecutar` desde opencode lanza un despachador real que puede reclamar un ticket y publicar. Esto es intencionado y requiere el argumento explícito. Además, el cerrojo del despachador evita choques con la pasada de launchd.
- Los tests que buscan cadenas en el repo (por ejemplo, el de datos personales) deben seguir pasando. No se esperan conflictos.
