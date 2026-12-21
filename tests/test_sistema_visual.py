"""ARQ-273: el sistema visual de la Oficina es legible, autónomo y coincide con su maqueta."""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
MAQUETA = (RAIZ / "docs/diseno/oficina-maqueta.html").read_text(encoding="utf-8")
DOCUMENTO = (RAIZ / "docs/sistema-visual.md").read_text(encoding="utf-8")
HEX = r"(#[0-9a-f]{6})"
TOKENS = {n: {"claro": c, "oscuro": o}
          for n, c, o in re.findall(rf"--([a-z]+):\s*light-dark\({HEX},\s*{HEX}\)", MAQUETA)}
SUPERFICIES = ("fondo", "tarjeta", "marco")
DE_TEXTO = ("tinta", "suave", "control", "agente", "motor", "persona", "puerta", "bien", "mal")
RELLENOS = ("tinta", "suave", "control", "agente", "motor", "persona", "puerta", "bien", "mal")


def _luminancia(color):
    canales = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in canales]
    return .2126 * r + .7152 * g + .0722 * b


def contraste(a, b):
    mayor, menor = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (mayor + .05) / (menor + .05)


def test_contraste_de_referencia():
    assert contraste("#000000", "#ffffff") == pytest.approx(21)


@pytest.mark.parametrize("tema", ("claro", "oscuro"))
@pytest.mark.parametrize("superficie", SUPERFICIES)
def test_texto_y_bordes_aa(tema, superficie):
    fondo = TOKENS[superficie][tema]
    for nombre in DE_TEXTO:
        assert contraste(TOKENS[nombre][tema], fondo) >= 4.5, f"{nombre} sobre {superficie}"
    assert contraste(TOKENS["borde"][tema], fondo) >= 3, f"borde sobre {superficie}"


@pytest.mark.parametrize("tema", ("claro", "oscuro"))
def test_texto_sobre_relleno_aa(tema):
    for nombre in RELLENOS:
        assert contraste(TOKENS["sobre"][tema], TOKENS[nombre][tema]) >= 4.5, nombre


def test_documento_y_maqueta_tienen_los_mismos_tokens():
    tabla = {n: {"claro": c, "oscuro": o}
             for n, c, o in re.findall(rf"^\| `--([a-z]+)` \| `{HEX}` \| `{HEX}` \|", DOCUMENTO, re.M)}
    assert tabla == TOKENS


def test_no_hay_colores_fuera_de_los_tokens():
    sin_tokens = re.sub(r"--[a-z]+:\s*light-dark\([^)]*\)", "", MAQUETA)
    assert not re.findall(r"(?<!&)#[0-9a-fA-F]{6}\b|(?<!&)#[0-9a-fA-F]{3}\b(?=[;\s,)])", sin_tokens)
    # Fuera de las variables (sombras y velo), ni funciones de color ni nombres de color
    sin_variables = re.sub(r"--[a-z0-9]+:[^;]*;", "", MAQUETA)
    assert not re.findall(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(", sin_variables)
    nombres = "white|black|red|green|blue|gr[ae]y|orange|yellow|purple|violet|pink|brown|teal|navy|silver|gold|crimson|tomato"
    propiedad = r"(?:color|background(?:-color|-image)?|fill|stroke|border(?:-[a-z]+)*|outline|box-shadow)"
    assert not re.findall(rf"""\b{propiedad}\s*[:=]\s*["']?[^;}}"'\n]*(?<![\w-])(?:{nombres})(?![\w-])""", sin_variables)


def test_escalas_documentadas_y_usadas():
    css = MAQUETA.split("</style>")[0]
    tamanos = set(re.findall(r"--t\d:\s*(\d+)px", css))
    assert tamanos == {"12", "14", "16", "20", "28", "40"}
    assert not re.findall(r"font-size:\s*\d", css), "los tamaños de letra salen de la escala"
    for prefijo, rotulo in (("e", "Espacio"), ("r", "Radio")):
        fila = re.search(rf"^\| {rotulo} \| (.+) \|$", DOCUMENTO, re.M).group(1)
        assert re.findall(rf"--{prefijo}\d:\s*(\d+)px", css) == re.findall(r"\d+", fila), rotulo
    for ms in ("120ms", "240ms", "600ms"):
        assert ms in css and ms.replace("ms", " ms") in DOCUMENTO


def test_sin_recursos_externos_ni_red():
    texto = MAQUETA.replace("http://www.w3.org/2000/svg", "")
    prohibido = r"https?://|\bsrc=|<link\b|<iframe|@import|url\(|\bfetch\(|XMLHttpRequest|WebSocket|EventSource|sendBeacon|\bimport\("
    assert not re.findall(prohibido, texto)


def test_movimiento_y_accesibilidad_basicos():
    assert "prefers-reduced-motion" in MAQUETA
    # Las animaciones de CSS solo existen dentro de «sin restricciones»; las de JS en bucle, tras preguntar a quieto()
    inicio = MAQUETA.index("@media (prefers-reduced-motion: no-preference)")
    nivel, fin = 0, inicio
    for fin in range(MAQUETA.index("{", inicio), len(MAQUETA)):
        nivel += {"{": 1, "}": -1}.get(MAQUETA[fin], 0)
        if not nivel:
            break
    assert "animation:" in MAQUETA[inicio:fin]
    assert not re.search(r"animation(?:-name|-iteration-count)?\s*:", MAQUETA[:inicio] + MAQUETA[fin:])
    bucles = [m.start() for m in re.finditer(r"iterations:\s*Infinity", MAQUETA)]
    assert bucles and all("if (quieto()) return" in MAQUETA[max(0, i - 600):i] for i in bucles)
    assert MAQUETA.count('role="status"') == 1
    assert '<html lang="es"' in MAQUETA and "aria-current" in MAQUETA and "showModal(" in MAQUETA
    assert not re.search(r"\b(?:confirm|alert|prompt)\(", MAQUETA)


def test_sin_emojis_ni_datos_personales():
    assert not re.search("[\U0001F000-\U0001FAFF\u2600-\u27BF]", MAQUETA)
    assert not re.search(r"/Users/\w+|[\w.]+@[\w-]+\.\w+", MAQUETA)


def test_los_campos_documentados_existen():
    fuentes = "".join((RAIZ / "scripts" / f"{n}.py").read_text(encoding="utf-8")
                      for n in ("oficina", "metricas_factoria", "sacos", "hitos"))
    tabla = DOCUMENTO.split("## De dónde sale cada dato")[1]
    campos = [c for celda in re.findall(r"^\| [^|]+ \| ([^|]+) \|$", tabla, re.M) if not celda.startswith("Pendiente")
              for c in re.findall(r"`([^`]+)`", celda) if c != "/estado.json"]
    assert len(campos) > 40
    for campo in campos:
        for parte in campo.replace("[]", "").split(".") if not campo.startswith("/") else [campo]:
            buscado = f'"{parte}"' if not parte.endswith("*") else f'"{parte[:-1]}'
            assert buscado in fuentes, campo
