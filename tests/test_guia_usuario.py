import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))

import despachador  # noqa: E402

GUIA = (RAIZ / "USER_GUIDE.md").read_text(encoding="utf-8")


def _importe(valor: float) -> str:
    return f"{valor:.2f}".replace(".", ",") + " $eq"


def test_tabla_de_tallas_coincide_con_el_despachador():
    for etiqueta, talla in despachador.TALLAS.items():
        fila = next(f for f in GUIA.splitlines() if f.startswith(f"| `{etiqueta}` |"))
        celdas = [c.strip() for c in fila.strip("|").split("|")]
        assert celdas[1:3] == [_importe(talla.coste_medio), _importe(talla.tope)]


def test_sin_datos_personales_ni_rutas_locales():
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w+|~/|/Users/|/home/|atlassian\.net", GUIA)


def test_enlaces_relativos_existen():
    for destino in re.findall(r"\]\((?!https?://)([^)#]+)\)", GUIA):
        assert (RAIZ / destino).is_file(), destino
