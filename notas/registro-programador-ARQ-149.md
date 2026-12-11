# Registro del programador, ARQ-149 (Fase B, pasos 9-16)

## Hecho (TDD: tests en `tests/test_revision_pr.py`, código en `scripts/despachador.py`)
- `CAMPOS_PR` ampliado con `reviewDecision`, `headRefOid` y `reviews`.
- `cambios_pedidos(datos)`: puro. Solo cuenta si `reviewDecision == CHANGES_REQUESTED` y la última review decisiva (APPROVED o CHANGES_REQUESTED; los COMMENTED no limpian) es CHANGES_REQUESTED con `commit.oid == headRefOid`.
- `ErrorCambiosPedidos(ErrorFusion)` con `url_review`, `cuerpo`, `autor`, `head`. `esperar_fusion` lo lanza tras comprobar fusionado y cerrado, y antes de checks y timeout (sin dormir).
- `fusionar_con_puerta`: `except ErrorCambiosPedidos: raise` antes del `except Exception`, así que no hay `_limpiar_pr` (ni close, ni `--disable-auto`, ni `push --delete`). El resto de errores sigue limpiando.
- `localizar_review`, `formatear_hallazgos`, `hallazgos_de_pr`: cuerpo de la review más comentarios en línea `fichero:línea — texto` (gh api). Filtro por `pull_request_review_id` si se localiza la review REST, si no por `commit_id == head`. Si gh falla se degrada al cuerpo; sin texto, `RuntimeError` con el enlace. Acotado con `acotar`.
- `fusionar_con_revision` (llamada desde `publicar`): bucle de `VUELTAS_REVISOR` vueltas con `corregir_con_programador(..., "revisión")`, `git push origin <rama>` sin `--force` y de nuevo la puerta con el SHA nuevo.
- `ErrorRevisionRechaza(RuntimeError)` tras agotar las vueltas, con URL de la revisión y del PR; no cierra el PR ni borra la rama.
- `ErrorSinCambios`: `gh pr comment` con la justificación (mejor esfuerzo) y se re-lanza; el PR queda abierto.
- `t["pr_abierto"] = (url, rama)` hace que `bloquear()` avise de que el PR sigue abierto y la rama remota existe. Se borra si el PR se fusiona o si `fusionar_con_puerta` lo limpia.
- Riesgo 5 (mitigación mínima): `exigir_sin_rama_previa(rama, ruta)` en `main()` tras `preparar_worktree` y antes de lanzar al agente. Bloquea con `ErrorRamaPrevia` si existe la rama remota (`git ls-remote`) o un PR abierto (`gh pr list --head`). Si gh o git fallan, solo se registra.
- Docs: README (cambios pedidos y pendiente del usuario) y CLAUDE.md; `AGENTS.md` regenerado con `scripts/sincronizar-agentes.py`.

## Verificación con datos reales
`gh pr view 58 --json reviews,headRefOid` (solo lectura): `reviews[].commit.oid` EXISTE. Ajuste: las reviews de `gh` NO traen `url` ni id numérico (solo `id` GraphQL), así que la URL de la revisión y el id para filtrar los comentarios en línea se sacan de `gh api repos/R/pulls/N/reviews` (`html_url`, `id`), con degradación a la URL del PR.

## Decisiones y límites
- Check `tests` en rojo (`ErrorCI`) como puerta corregible: FUERA de esta entrega (paso opcional). Sigue cerrando el PR como antes; queda para un ticket aparte. No hay código a medias.
- Comentarios generales posteriores a la review (mencionados en el plan) no se leen: solo cuerpo y comentarios en línea.
- Riesgo conocido: con el auto-merge activo y solo `tests` como regla requerida, GitHub podría fusionar el commit viejo si `tests` pasa antes del push de la corrección (no se hace `--disable-auto` por indicación expresa). `--match-head-commit` con el SHA viejo protege si el head ya cambió.
- Tests existentes tocados: `tests/test_costes.py` y `tests/test_despachador.py` (dobles de `main()`) añaden el parche de `exigir_sin_rama_previa` porque ahora `main()` lo llama; sin él ejecutarían git/gh reales.
- Pendiente del usuario: activar en `bolometro` «Allow GitHub Actions to create and approve pull requests» y comprobar que `revision-claude.yml` se dispara en `synchronize`.

## Resultados
- `python3 -m pytest -q`: ver línea final en el informe (todo en verde).
- `npm test`: 63 pass, 0 fail.
- No se tocó `VERSION`, no hay commit ni push, no se tocó Jira.

## Vuelta 1 (cambios del revisor)
- Imprescindible 1: `fusionar_yo` ya no lanza si el merge falla con una petición de cambios vigente (review vieja tras el push): registra y espera al nuevo veredicto. Si no llega (timeout) o el merge falla con esa review vigente, `fusionar_con_puerta` lanza `ErrorRevisionRechaza` SIN limpiar el PR (salvo `ErrorCI`, que sigue cerrando). `fusionar_con_revision` conserva `pr_abierto` en ese caso. Tests sin ruleset con review vieja (mutación comprobada: fallan sin el arreglo).
- 2: comentario en `fusionar_con_puerta` y README sobre `dismiss_stale_reviews_on_push`; `descarta_reviews_al_push(reglas)` lo comprueba con las reglas ya leídas y lo registra en el log.
- 3: test de comportamiento de `main()` real (sin mockear `exigir_sin_rama_previa`): bloquea, no lanza al agente, `limpiar` solo toca worktree/rama local. Sustituido el test de `inspect.getsource`.
- 4: `cambios_pedidos` usa la última review decisiva por autor. 5: `git ls-remote` con `refs/heads/<rama>`. 6: `gh api --paginate` con `_leer_paginas` (une los arrays por página; test con 100+).
- 7: `test_acotado` estricto; tests de `ErrorTope`, `ErrorLimiteUso` y fallo del push (PR abierto, `pr_abierto` conservado).
- 8: README sin línea en blanco que rompa la lista; quitada de CLAUDE.md la viñeta «Pendiente del usuario»; documentado el caso de límite de uso; AGENTS.md regenerado.
- Límite conocido: si la review vieja nunca se re-evalúa, tras 25 min se bloquea (PR abierto).
