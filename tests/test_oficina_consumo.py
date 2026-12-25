"""ARQ-279: la portada solo enseña la cuota; el detalle del gasto vive en la vista #consumo."""
import json
import shutil
import subprocess

import pytest

from tests import pagina_oficina

INDEX = (pagina_oficina.OFICINA / "index.html").read_text(encoding="utf-8")


def test_la_portada_solo_tiene_la_cuota_y_el_detalle_esta_en_su_vista():
    antes, vista = INDEX.split('<section id="consumo"')
    assert 'id="saco-cuerpo"' in antes
    for nombre in ("bars", "g-categorias", "sacos-cuerpo", "g-evolucion", "cal-grid", "metricas"):
        assert f'id="{nombre}"' not in antes and f'id="{nombre}"' in vista
    assert "no es una factura" in vista and 'href="/factoria"' in vista


def test_la_region_de_avisos_no_se_oculta_con_la_vista_de_consumo():
    # La vista #consumo oculta los hijos de <main>: dentro, el lector de pantalla no oiría los avisos.
    assert 'id="estado"' in INDEX.split("</main>")[1]


@pytest.mark.skipif(not shutil.which("node"), reason="sin node")
def test_grafico_con_cifra_unidad_tabla_y_sin_dato():
    fuentes = [(pagina_oficina.OFICINA / n).read_text(encoding="utf-8") for n in ("despachador.js", "saco.js")]
    tabla = fuentes[0][fuentes[0].index("function tabla("):fuentes[0].index("function cuotaEfectiva(")]
    grafico = fuentes[1][fuentes[1].index("const NO_FACTURA"):fuentes[1].index("function nivelSaco(")]
    js = ("const esc=v=>String(v??'');" + tabla + grafico +
          "console.log(JSON.stringify(grafico('Coste','$eq',[{nombre:'A',valor:1.5},{nombre:'B',valor:null}])))")
    html = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert "<svg" in html and "<b>1.50 $eq</b>" in html and "<b>sin dato</b>" in html
    assert "<caption>Coste ($eq)</caption>" in html and "<td>1.50</td>" in html and "<td>sin dato</td>" in html
    assert "no es una factura" in html
