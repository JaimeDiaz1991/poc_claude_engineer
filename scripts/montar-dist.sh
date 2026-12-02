#!/usr/bin/env bash
# Monta la carpeta que se publica en Cloudflare: la web + el mismo módulo Python testeado.
# Uso: ./scripts/montar-dist.sh [DESTINO]   (por defecto «dist»; un DESTINO relativo es
# relativo a la raíz del repo). Lo usan publicar.sh y .github/workflows/publicar.yml.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd -P)"
DESTINO="${1-dist}"

if [ -z "$DESTINO" ]; then
  echo "montar-dist: el destino no puede estar vacío" >&2
  exit 1
fi
case "$DESTINO" in
  /*) ;;
  *) DESTINO="$RAIZ/$DESTINO" ;;
esac

# Ruta canónica del destino (puede no existir todavía: se resuelve su carpeta padre)
PADRE="$(dirname "$DESTINO")"
if [ ! -d "$PADRE" ]; then
  echo "montar-dist: no existe la carpeta $PADRE" >&2
  exit 1
fi
DESTINO="$(cd "$PADRE" && pwd -P)/$(basename "$DESTINO")"
if [ -d "$DESTINO" ]; then
  DESTINO="$(cd "$DESTINO" && pwd -P)"
fi

# Nunca borrar «/», la raíz del repo ni ninguna carpeta que la contenga
case "$RAIZ/" in
  "$DESTINO"/*|"$DESTINO")
    echo "montar-dist: me niego a usar $DESTINO como destino" >&2
    exit 1 ;;
esac
if [ "$DESTINO" = "/" ]; then
  echo "montar-dist: me niego a usar / como destino" >&2
  exit 1
fi
# Ni web/ ni src/ (son el origen de la copia), ni nada dentro de ellas
for ORIGEN in "$RAIZ/web" "$RAIZ/src"; do
  case "$DESTINO/" in
    "$ORIGEN"/*)
      echo "montar-dist: me niego a usar $DESTINO como destino (está dentro de $ORIGEN)" >&2
      exit 1 ;;
  esac
done

rm -rf "$DESTINO"
mkdir -p "$DESTINO"
cp -R "$RAIZ/web/." "$DESTINO/"
cp "$RAIZ/src/temperatura.py" "$DESTINO/"
echo "montar-dist: listo en $DESTINO"
