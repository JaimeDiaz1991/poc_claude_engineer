import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

GUIA = (RAIZ / "USER_GUIDE.md").read_text(encoding="utf-8")


def test_guia_enlaza_a_la_tabla_de_tallas_generada():
    inventario = "docs/generado/inventario.md"
    assert f"]({inventario}#tallas)" in GUIA
    assert "## Tallas" in (RAIZ / inventario).read_text(encoding="utf-8").splitlines()


def test_sin_datos_personales_ni_rutas_locales():
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w+|~/|/Users/|/home/|atlassian\.net", GUIA)


def test_enlaces_relativos_existen():
    for destino in re.findall(r"\]\((?!https?://)([^)#]+)\)", GUIA):
        assert (RAIZ / destino).is_file(), destino
