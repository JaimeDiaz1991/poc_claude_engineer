"""ARQ-406: las presentaciones de los experimentos cuentan lo mismo que el registro de decisiones."""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_oficina_navegador as base  # noqa: E402
from test_oficina_navegador import oficina_en_marcha  # noqa: E402,F401

RAIZ = Path(__file__).resolve().parents[1]
FICHAS = [ficha for nombre in ("catalogo-canal.json", "catalogo-laboratorio.json")
          for ficha in json.loads((RAIZ / "oficina/innovacion" / nombre).read_text(encoding="utf-8"))["experimentos"]]
GRAFICOS = {"pasos", "casillas", "barras", "cifras"}


def _registro() -> list[tuple[str, str, int, str]]:
    """(ticket, decisión, total, fecha) de cada fila del registro."""
    filas = []
    for linea in (RAIZ / "docs/innovacion/registro-decisiones.md").read_text(encoding="utf-8").splitlines():
        if re.match(r"\| \d{4}-", linea):
            celdas = [c.strip() for c in linea.strip("|").split(" | ")]
            filas.append((re.match(r"ARQ-\d+", celdas[1])[0], re.match(r"\w+", celdas[5])[0],
                          int(re.match(r"\d+", celdas[3])[0]), celdas[0]))
    return filas


@pytest.mark.parametrize("ticket, decision, total, fecha", _registro())
def test_cada_decision_del_registro_tiene_su_presentacion(ticket, decision, total, fecha):
    fichas = [f for f in FICHAS if ticket in (f["ticket"], *f.get("relacionados", []))]
    assert len(fichas) == 1, (f"{ticket} está en registro-decisiones.md y no en oficina/innovacion/catalogo-laboratorio.json: "
                              "añade su presentación (docs/oficina-mac.md, «Innovación»)")
    assert (fichas[0]["decision_registro"], fichas[0]["puntos"], fichas[0]["fecha"]) == (decision, total, fecha)


def test_las_que_no_estan_en_el_registro_son_conocidas():
    # ARQ-19 y ARQ-191 tienen decisión en su ficha y no en el registro; ARQ-404 está por decidir
    registrados = {fila[0] for fila in _registro()}
    assert {f["ticket"] for f in FICHAS} - registrados == {"ARQ-19", "ARQ-191", "ARQ-404"}


@pytest.mark.parametrize("ficha", FICHAS, ids=lambda f: f["id"])
def test_ficha_completa(ficha):
    assert (RAIZ / ficha["ficha"]).is_file()
    assert all(ficha[c].strip() for c in ("titulo", "fecha", "pregunta", "leccion", "siguiente"))
    assert [e["momento"] for e in ficha["historia"]] == ["Por qué", "Qué probamos", "Qué pasó", "Qué costó"]
    for escena in ficha["historia"]:
        assert escena["titulo"] and escena["texto"]
        assert len(GRAFICOS & set(escena)) <= 1
        if casillas := escena.get("casillas"):
            assert 0 <= casillas["logradas"] <= casillas["total"]


@pytest.mark.skipif(base.CHROME is None or base.os.name != "posix", reason="sin Chrome")
def test_reproducir_pausar_y_recorrer(tmp_path, oficina_en_marcha):  # noqa: F811
    navegador = base.Navegador(tmp_path / "perfil")
    boton = "document.querySelector('[data-mando={}]')"
    marcha, siguiente = boton.format("marcha"), boton.format("siguiente")
    momento = "document.querySelector('.pase-momento')?.textContent"
    try:
        navegador.orden("Page.navigate", url=oficina_en_marcha[0] + "#innovacion")
        navegador.espera(f"document.querySelectorAll('.innovacion-lista li').length === {len(FICHAS)}")
        navegador.js("document.querySelector('[aria-label*=\"ARQ-404\"]').click()")
        navegador.espera(f"{momento} === 'Por qué'")
        assert navegador.js(f"{marcha}.textContent") == "Reproducir"  # no arranca sola
        assert navegador.js("pasePresentacion.animacion.playState") == "paused"

        navegador.js(f"{marcha}.click(); pasePresentacion.animacion.finish()")
        navegador.espera(f"{momento} === 'Qué probamos'")
        assert navegador.js(f"{marcha}.textContent") == "Pausar"
        navegador.js(f"{marcha}.click()")
        assert navegador.js("pasePresentacion.animacion.playState") == "paused"

        navegador.js("document.getElementById('innovacion-perspectiva').focus()")  # como al abrirla
        for tipo in ("keyDown", "keyUp"):
            navegador.orden("Input.dispatchKeyEvent", type=tipo, key="ArrowRight", code="ArrowRight",
                            windowsVirtualKeyCode=39)
        navegador.espera(f"{momento} === 'Qué pasó'")
        navegador.js(f"{siguiente}.click(); {siguiente}.click(); {siguiente}.click()")  # el último clic sobra
        assert navegador.js(momento) == "Qué decidimos"
        assert navegador.js(f"{siguiente}.getAttribute('aria-disabled')") == "true"

        navegador.js(f"{marcha}.click(); pasePresentacion.animacion.finish()")
        navegador.espera(f"{marcha}.textContent === 'Ver otra vez'")
        navegador.js(f"{marcha}.click()")
        assert navegador.js(momento) == "Por qué"

        # al salir de la sección se para; un dato que falta nunca es un cero
        navegador.js("location.hash = '#consumo'")
        navegador.espera("pasePresentacion === null")
        navegador.js("location.hash = '#innovacion/arq-126'")
        navegador.espera(f"{momento} === 'Por qué'")
        navegador.js("document.querySelector('[data-escena=\"3\"]').click()")
        assert navegador.js("document.querySelector('.pase-barras b').textContent") == "No medido"
        assert navegador.js("document.querySelector('.pase-escena').getAnimations({subtree: true}).length") > 0
        navegador.orden("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        navegador.js("document.querySelector('[data-escena=\"2\"]').click()")
        assert navegador.js("document.querySelector('.pase-escena').getAnimations({subtree: true}).length") == 0
        # una ficha solo con perspectivas (canal de GitHub) no estropea la sección y abre en la primera que tenga
        navegador.js("""catalogoInnovacion = catalogoInnovacion.then(fichas => [...fichas,
            {...fichas.find(ficha => ficha.id === 'arq-404-canal'), id: 'suelta', historia: [],
            pregunta: undefined, leccion: undefined, ficha: undefined, decision_registro: undefined}]);
            location.hash = '#innovacion'""")
        navegador.espera(f"document.querySelectorAll('.innovacion-lista li').length === {len(FICHAS) + 1}")
        navegador.js("location.hash = '#innovacion/suelta'")
        navegador.espera("document.querySelector('.innovacion-vistas [aria-current]')?.textContent === 'Negocio'")
        assert "undefined" not in navegador.js("document.getElementById('innovacion-contenido').textContent")
        assert not navegador.errores
    finally:
        navegador.cerrar()
