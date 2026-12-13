# ARQ-98: retrospectiva de tickets fallidos

1. `scripts/retrospectiva.md` (skill, como `refinar-spec.md`: `.claude/skills/` ya está en su máximo de 5) y `scripts/retrospectiva.py`.
2. El despachador, al bloquear un ticket (ejecución o refinado), lanza `claude -p` sin herramientas y comenta en Jira.
3. Cola en `logs/lecciones.jsonl`; como mucho un PR por semana a `docs/lecciones.md` y al arnés, sin auto-merge.
4. Tests en `tests/test_retrospectiva.py`.

Límites: no hay rollback en el motor (se cubre el fallo de publicación); no cubre huérfanos ni el motor opencode;
al repo público solo van las lecciones del proyecto principal; `prompt-agente.md` no es destino (usa `.format`).
