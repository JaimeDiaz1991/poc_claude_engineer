# ARQ-57: publicación enchufable (talla XS, sin subagentes)

1. `proyecto.json`: modos `ninguna`, `cloudflare`, `script` (se conservan `auto`, `actions`, `deploy-ci`) y objeto `cloudflare` (worker, directorio, nombres de secretos `CLOUDFLARE_*`).
2. `publicar.yml`: lee el modo con `config_proyecto.py publicacion` y condiciona los pasos; sin `${{ }}` en `run`.
3. Despachador: espera al run si hay `publicar.yml`; `ninguna` sin él solo crea tag y release.
4. Tests y documentación.

Pendiente de comprobar: el run real de `publicar.yml` tras fusionar (no se puede probar en local).
