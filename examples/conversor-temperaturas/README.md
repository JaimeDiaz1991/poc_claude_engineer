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
