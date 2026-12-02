#!/bin/zsh
# Publica la web del conversor en Cloudflare Workers (https://poc-conversor.agentes-lab.workers.dev).
# Uso: ./scripts/publicar.sh   (requiere haber hecho antes: npx wrangler login)
set -euo pipefail

cd "$(dirname "$0")/.."

# 1. Los tests deben pasar antes de publicar
python3 -m pytest -q
npm test

# 2. Montar la carpeta a publicar: la web + el mismo módulo Python testeado
rm -rf dist && mkdir dist
cp -R web/. dist/
cp src/temperatura.py dist/

# 3. Desplegar en Cloudflare Workers (la configuración está en wrangler.jsonc)
npx --yes wrangler@4 deploy
