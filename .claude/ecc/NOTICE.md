# Aviso de terceros: ECC

Skills (`.claude/skills/{security-review,accessibility,python-testing,search-first}`) y agentes
(`.claude/agents/{python-reviewer,security-reviewer}.md`) vendorizados de https://github.com/affaan-m/ECC
(licencia MIT, © 2026 Affaan Mustafa; texto en `LICENSE`) en el commit fijado
`4adeee6732a12d1540f49a4d50a38ce8c97f9a53`.

Reglas: sin hooks, sin MCP, sin `rules/` globales, plugin de ECC no instalado en `~/.claude`.
Cambios respecto al original: cabecera de atribución, `description` sin «MUST BE USED/PROACTIVELY»,
respuestas en español, `tools` mínimos. No se vendoriza `e2e-testing` (requiere PoC, ver `notas/ARQ-15-auditoria-ecc.md`).
Para actualizar: elegir otro commit, diff contra esta copia, anotar el SHA aquí y en `skills.lock.json`.
