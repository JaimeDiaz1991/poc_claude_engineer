# ADR-322: la versión se asigna después de fusionar

Fecha: 2026-12-25. Estado: propuesto (lo aprueba quien fusione el PR de ARQ-322).

## Contexto

Cada PR subía `VERSION` al abrirse, así que al fusionar uno los demás quedaban en conflicto o con el número ocupado. ARQ-233 y ARQ-256 reducían el síntoma, no la causa. `main` no admite push directo, `publicar.yml` publica la `VERSION` del commit que llega a `main` y este ticket no puede tocar `.github/`.

## Opciones

1. **Calcular la versión desde el último tag al publicar.** Sin commits extra, pero exige cambiar `publicar.yml` (hoy lee `VERSION`) y dejaría `VERSION` sin valor para el actualizador de runtime. Descartada.
2. **Commit de versión tras la fusión, mediante un PR propio.** Elegida.

## Decisión

En los proyectos con `publicar.yml` la rama del ticket no toca `VERSION`. Tras fusionarla, el despachador abre `version/CLAVE-N-<sha>`, que solo cambia `VERSION`, y lo fusiona con la misma puerta de checks que cualquier PR. Ese merge dispara `publicar.yml`.

- El número parte de `VERSION` en `origin/main` y salta los tags usados.
- Es idempotente: el título (`CLAVE-N: versión de <sha>: X.Y.Z`) identifica la fusión ya numerada.
- Un PR cuyo merge sí cambia `VERSION` (sistema anterior) se publica como antes.
- Los proyectos sin `publicar.yml` no cambian.
- Compatible con `main` protegida (todo entra por PR) y con el actualizador de runtime (`VERSION` sigue en `main`).

## Consecuencias

- Cada fusión cuesta un PR y una pasada de CI más (y la de `revision-claude`).
- Entre la fusión y el PR de versión, `main` tiene código nuevo con la `VERSION` anterior. El run de `publicar.yml` de ese commit no hace nada si la release anterior existe; si no existía aún, la crea sobre ese commit.
- Una release puede incluir fusiones que aún esperan su número.
- Si falla el PR de versión, el ticket queda «En curso» con `bloqueado`, como cualquier fallo posterior a la fusión: hay que subir `VERSION` en un PR a mano.
- Si una persona fusiona el PR del ticket, la conciliación abre y fusiona el PR de versión, también con autonomía 0 o 1: esa fusión ya es la aprobación.
