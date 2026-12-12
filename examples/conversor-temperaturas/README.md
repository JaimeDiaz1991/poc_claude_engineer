# Conversor de temperaturas (ejemplo)

Producto de ejemplo del motor: biblioteca Python (`src/`), PWA estática sin build (`web/`), versión con Pyodide
(`web-pyodide/`) y sus tests (`tests/`, `tests-js/`). `proyecto.json` es un ejemplo de configuración para usarlo
como proyecto propio (formato: `docs/config-proyecto.md`).

Todos los comandos se ejecutan desde esta carpeta:

```bash
python3 -m pytest -q   # tests de Python
npm test               # tests de JavaScript (Node >= 22)
npm run sellar-sw      # tras cambiar web/ (sube antes VERSION en web/sw.js)
npm run iconos         # regenera web/iconos/
./scripts/publicar.sh  # despliegue manual (requiere npx wrangler login)
```

En este repositorio lo publica `.github/workflows/publicar.yml`, que entra en esta carpeta porque
`config/proyecto.json` la indica en `cloudflare.carpeta`. Worker y URL no cambian.

## Detalle

La mudanza (ARQ-58) no cambió dónde se publica (mismo worker y URL). Ver [publicación](../../docs/publicacion.md).

- Escalas: Celsius (`C`), Fahrenheit (`F`), Kelvin (`K`) y Rankine (`R`, alias `rankine`).
- Biblioteca Python: `src/temperatura.py` (tests en `tests/`).
- PWA estática (JS sin build) en `web/`, con la misma lógica en `web/temperatura.js` (tests en `tests-js/`, incluida la paridad bit a bit con Python).

## Tests

```bash
python3 -m pytest -q                              # o: python3 -m unittest discover -s tests -t . -v
npm test                                          # = node --test 'tests-js/*.test.js' (Node >= 22)
```

## Probar la PWA en local

```bash
python3 -m http.server 8000 --directory web       # abre http://localhost:8000/
```

Los módulos ES y el service worker no funcionan con `file://`. `localhost` es contexto seguro, así que el service worker se registra; desde el móvil por `http://IP-del-mac:8000` carga, pero sin service worker (no es HTTPS). En DevTools > Application: "Update on reload" durante el desarrollo.

## Regla de VERSION del service worker

Cualquier cambio en `web/` exige subir `VERSION` en `web/sw.js` y ejecutar `npm run sellar-sw`; si no, `tests-js/pwa.test.js` falla (y los usuarios seguirían con la versión cacheada). Si añades o quitas archivos de `web/`, actualiza también la lista `PRECACHE` de `web/sw.js`.

Iconos: `npm run iconos` (regenera `web/iconos/` con `scripts/generar_iconos.py`, solo stdlib).

## Instalar en el móvil

- Android (Chrome): botón "Instalar app" en la página, o menú > "Instalar aplicación".
- iPhone (Safari): Compartir > "Añadir a pantalla de inicio".
