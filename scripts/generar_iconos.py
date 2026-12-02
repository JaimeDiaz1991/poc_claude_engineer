"""Genera los iconos de la PWA en web/iconos/ sin dependencias externas.

Uso (desde la raíz del repo):  python3 scripts/generar_iconos.py

Dibuja un termómetro blanco sobre el color de tema con funciones de distancia
con signo (antialiasing analítico) y escribe los PNG con zlib + struct.
El resultado es determinista: ejecutarlo dos veces produce los mismos bytes.
Si cambias los iconos, sube VERSION en web/sw.js y ejecuta `npm run sellar-sw`.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

COLOR_TEMA = (0xC2, 0x41, 0x0C)  # #c2410c; blanco sobre él: contraste 5,2:1
BLANCO = (0xFF, 0xFF, 0xFF)
RADIO_ESQUINA = 0.22  # esquinas del cuadrado redondeado (iconos "any")

DESTINO = Path(__file__).resolve().parent.parent / "web" / "iconos"

# --- Diseño en coordenadas unitarias (0..1, y hacia abajo) -------------------
TALLO = ((0.5, 0.22), (0.5, 0.62), 0.085)   # segmento y radio
BULBO = ((0.5, 0.71), 0.14)                 # centro y radio
TUBO = ((0.5, 0.24), (0.5, 0.45), 0.04)     # hueco vacío del tallo
MARCAS = [((0.63, y), (0.73, y), 0.0125) for y in (0.27, 0.36, 0.45)]


def _capsula(px, py, a, b, r):
    """Distancia con signo a un segmento a-b engordado con radio r."""
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - ax - t * dx, py - ay - t * dy) - r


def _termometro(px, py):
    """Distancia con signo a la figura blanca (negativa dentro)."""
    (cx, cy), r = BULBO
    d = min(_capsula(px, py, *TALLO), math.hypot(px - cx, py - cy) - r)
    for marca in MARCAS:
        d = min(d, _capsula(px, py, *marca))
    return max(d, -_capsula(px, py, *TUBO))  # resta el hueco


def _caja_redondeada(px, py, radio):
    """Distancia con signo al cuadrado unitario con esquinas redondeadas."""
    qx = abs(px - 0.5) - (0.5 - radio)
    qy = abs(py - 0.5) - (0.5 - radio)
    fuera = math.hypot(max(qx, 0.0), max(qy, 0.0))
    return fuera + min(max(qx, qy), 0.0) - radio


def _cobertura(distancia_px):
    return max(0.0, min(1.0, 0.5 - distancia_px))


def renderizar(tam, escala, esquina, opaco):
    """Devuelve las filas de píxeles RGBA (o RGB si `opaco`)."""
    filas = []
    for j in range(tam):
        fila = bytearray()
        for i in range(tam):
            x, y = (i + 0.5) / tam, (j + 0.5) / tam
            fondo = 1.0 if esquina == 0 else _cobertura(_caja_redondeada(x, y, esquina) * tam)
            # Diseño escalado alrededor del centro (para la zona segura de maskable)
            dx, dy = (x - 0.5) / escala + 0.5, (y - 0.5) / escala + 0.5
            blanco = _cobertura(_termometro(dx, dy) * escala * tam)
            rgb = [round(c * (1 - blanco) + w * blanco) for c, w in zip(COLOR_TEMA, BLANCO)]
            fila += bytes(rgb) if opaco else bytes(rgb + [round(255 * fondo)])
        filas.append(bytes(fila))
    return filas


def escribir_png(ruta, tam, filas, opaco):
    def trozo(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))

    cabecera = struct.pack(">IIBBBBB", tam, tam, 8, 2 if opaco else 6, 0, 0, 0)
    crudo = b"".join(b"\x00" + fila for fila in filas)  # filtro 0 en cada fila
    ruta.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + trozo(b"IHDR", cabecera)
        + trozo(b"IDAT", zlib.compress(crudo, 9))
        + trozo(b"IEND", b"")
    )


def svg():
    """Mismo diseño en SVG (fuente y favicon)."""
    color = "#%02x%02x%02x" % COLOR_TEMA

    def linea(a, b, r, trazo):
        return (f'<line x1="{a[0]*512:g}" y1="{a[1]*512:g}" x2="{b[0]*512:g}" y2="{b[1]*512:g}" '
                f'stroke="{trazo}" stroke-width="{2*r*512:g}" stroke-linecap="round"/>')

    (cx, cy), r = BULBO
    partes = [
        f'<rect width="512" height="512" rx="{RADIO_ESQUINA*512:g}" fill="{color}"/>',
        linea(*TALLO, "#fff"),
        f'<circle cx="{cx*512:g}" cy="{cy*512:g}" r="{r*512:g}" fill="#fff"/>',
        *(linea(*m, "#fff") for m in MARCAS),
        linea(*TUBO, color),
    ]
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
            + "".join(partes) + "</svg>\n")


ICONOS = [
    # nombre, tamaño, escala del diseño, radio de esquina, opaco
    ("icono-192.png", 192, 1.0, RADIO_ESQUINA, False),
    ("icono-512.png", 512, 1.0, RADIO_ESQUINA, False),
    # maskable: fondo a sangre y diseño dentro del círculo seguro (radio 40 %)
    ("icono-maskable-512.png", 512, 0.8, 0, False),
    # iOS redondea por su cuenta y no admite transparencia
    ("apple-touch-icon.png", 180, 0.85, 0, True),
]


def main():
    DESTINO.mkdir(parents=True, exist_ok=True)
    for nombre, tam, escala, esquina, opaco in ICONOS:
        escribir_png(DESTINO / nombre, tam, renderizar(tam, escala, esquina, opaco), opaco)
        print(f"web/iconos/{nombre} ({tam}x{tam})")
    for nombre in ("icono.svg", "favicon.svg"):
        (DESTINO / nombre).write_text(svg(), encoding="utf-8")
        print(f"web/iconos/{nombre}")


if __name__ == "__main__":
    main()
