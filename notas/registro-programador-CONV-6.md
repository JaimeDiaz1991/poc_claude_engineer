# Registro del programador: CONV-6 (release y despliegue desde GitHub Actions)

Plan: `notas/plan.md`. Tests primero en cada paso.

1. `scripts/montar-dist.sh` (+x registrado en git) y `tests/test_montar_dist.py`. Además de lo pedido,
   se niega a usar como destino cualquier carpeta que contenga la raíz del repo (p. ej. `.` o `..`).
2. `scripts/publicar.sh` usa `montar-dist.sh`; sigue en zsh y con `wrangler@4` (despliegue manual).
3. `.github/workflows/publicar.yml` (comprobar → tests vía `ci.yml` → publicar) y
   `tests/test_workflow_publicar.py` (parser mínimo por indentación, también testeado).
   - `WRANGLER_VERSION: "4.170.0"` (obtenida con `npm view wrangler@4 version`).
   - `comprobar` distingue «release not found» de un error de gh (este último hace fallar el job
     en vez de desplegar a ciegas). Se añade `GH_REPO` al env de los pasos con gh.
   - Acciones con los mismos SHA que `ci.yml`. YAML validado con el parser de Ruby (no hay actionlint).
4. `ci.yml`: solo comentarios (se conserva `push: main`, D2).
5-11. `scripts/despachador.py`: `ErrorPublicacion`, `publica_en_actions`, `elegir_run`, `estado_run`,
   `id_de_run`, `esperar_publicacion`, `publicar_desde_el_mac`, `debe_devolver`, `bloquear(devolver=)`.
   Un error puntual de gh al ver la release también se reintenta (solo «not found» es fallo).
   `_leer_json` ahora dice «con gh» en vez de «del PR» en el log.
12. Tests nuevos en `tests/test_despachador.py`. Los helpers de `TestPublicar` pasan a un mixin
    `BasePublicar` (los tests existentes no cambian) para reutilizarlos en `TestPublicarConActions`.
13. README y CLAUDE.md actualizados.

Resultado (1.ª vuelta): `python3 -m pytest -q` 124 passed; `npm test` 63 passed.

## Mejoras tras la aprobación del revisor

1. `publicar.yml`: la `concurrency` (`produccion`, `cancel-in-progress: false`) pasa del workflow al
   job `publicar`, así los pushes sin release no ocupan el grupo. Test textual y README actualizados.
2. `TIEMPO_MAX_PUBLICACION` = 45 min.
3. `esperar_publicacion`: si el run no aparece y la última consulta de `gh run list` falló, el
   mensaje dice que falló gh (con su error), no que el run no apareció.
4. `publicar()`: todo lo posterior a la fusión va en `_publicar_lo_fusionado`; cualquier excepción
   se convierte en `ErrorPublicacion` («vX ya está en main, pero falló su publicación: <original>»,
   con `__cause__`). Docstrings, README, CLAUDE.md y el comentario de `bloquear` lo reflejan.
5. `montar-dist.sh` rechaza `web/`, `src/` y cualquier ruta dentro (lo que las contiene ya lo
   rechazaba). **Seguridad de los tests**: el primer intento de test ejecutaba el script contra
   `web/` del repo real antes de que existiera la protección (lo bloqueó el clasificador de
   permisos, con razón). Ahora todos los destinos peligrosos se prueban sobre una copia desechable
   del repo en un tmpdir y se comprueba que la copia no cambia.
6. README: aviso de la carrera de una sola vez si el despachador viejo publica el propio CONV-6.

Resultado final: `python3 -m pytest -q` 132 passed; `npm test` 63 passed. Sin cambios en `web/` ni `VERSION`.

Pendiente / dudas:
- Validar `wrangler@4.170.0` y el workflow en el primer run real (no hay actionlint en local).
- Puesta en marcha humana antes de fusionar: environment `produccion` y sus secretos.
- Carrera de una sola vez si el despachador viejo procesa este ticket (ver riesgos del plan).
