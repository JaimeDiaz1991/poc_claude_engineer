# ADR ARQ-97: señales de producción y rollback

**Contexto.** El despachador da por publicado lo que termina bien en CI, sin mirar producción. `.github/` no se puede tocar y no se admiten dependencias nuevas.

**Decisión.**
- El humo y el rollback los hace el despachador (`scripts/senales.py`) con `npx wrangler rollback`.
- La deduplicación y el tope diario se consultan en Jira mediante las etiquetas `firma-<hash>` y `senal-auto`.
- Las fuentes externas entran por el buzón `LOGS/senales.jsonl`; los tickets de texto externo nacen `bloqueado`.

**Descartado.** Paso en `publicar.yml` (fichero protegido); estado local para deduplicar (se pierde y no lo comparten otras máquinas); Tail Workers o Sentry (infraestructura o dependencia nueva).

**Consecuencias.** El Mac necesita credenciales de Cloudflare. Los despliegues fuera del despachador no tienen humo. El rollback no revierte `main`.
