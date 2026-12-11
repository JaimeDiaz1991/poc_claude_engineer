# Privacidad en git: correos y rutas locales (ARQ-43)

Los repos `agentes-lab` y `bolometro` son públicos. Este documento recoge qué hay expuesto, qué se decidió y qué falta.

## Qué había (revisado el 2026-12-11)

- **Commits locales** (agentes, despachador, sesiones interactivas): ya salen con el correo `noreply` de GitHub (`user.email` en ambos repos y en global).
- **Squash-merges hechos en GitHub** (los PR del despachador y los fusionados a mano): el autor es el correo primario de la cuenta, porque GitHub usa el de la cuenta cuando el correo no es privado. Son 41 commits en `agentes-lab` y 124 en `bolometro`. El committer es `noreply@github.com`.
- **Archivos en `HEAD`**: ningún correo. Solo quedan rutas `/Users/<usuario>/...` en `scripts/*.plist` (launchd exige rutas absolutas; `despachador-control.sh` copia el plist tal cual) y alguna mención en notas.

## Decisión sobre el historial: no se reescribe

- Reescribir cambia los SHAs de todos los commits y rompe tags, releases (`vX.Y.Z`), enlaces de Jira y PR, y clones existentes.
- El correo ya estuvo público y puede estar copiado (forks, cachés, archivos de terceros): reescribir no lo retira de ahí.
- El riesgo restante es bajo y conocido: un correo de contacto en metadatos de commits, no un secreto. Se trata como público y se corta la fuga futura.
- Si algún día hiciera falta (por ejemplo, un dato realmente sensible), se haría con `git filter-repo` en un repo nuevo y con aviso, nunca sobre estos.

## Qué evita nuevas fugas

1. `user.email` con el correo `noreply` de GitHub (hecho).
2. En la cuenta de GitHub (Settings → Emails): marcar **Keep my email addresses private** y **Block command line pushes that expose my email**. Con la primera, los squash-merges nuevos salen con el correo `noreply`. Es un ajuste de la cuenta: ni el token de `gh` del despachador ni este repo pueden cambiarlo (haría falta el permiso `user`).
3. Un test en `scripts/` vigila que no se escriban correos personales en el repo.

## Rutas locales

Se dejan: `/Users/<usuario>` solo revela el nombre de usuario del Mac, y los `.plist` las necesitan. Si se quisiera quitarlas, habría que generar el plist al instalarlo (sustituir `$HOME`) en `despachador-control.sh` e `insomnio-control.sh`.
