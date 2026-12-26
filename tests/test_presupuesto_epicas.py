import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import costes  # noqa: E402
import informe_consumo as ic  # noqa: E402
import presupuesto_epicas as pe  # noqa: E402

F = costes.factores_desde_env({})
EPICA = {"key": "ARQ-1", "fields": {"issuetype": {"hierarchyLevel": 1}}}
TAREA = {"key": "ARQ-2", "fields": {"issuetype": {"hierarchyLevel": 0}}}


class NoExiste(Exception):
    code = 404


def api(metodo, ruta, cuerpo=None, params=None):
    assert metodo == "GET"
    if ruta.endswith("/field"):
        return [{"id": "cf", "name": costes.CAMPO_PRESUPUESTO}]
    fichas = {"ARQ-2": {"parent": EPICA, "cf": 1.0, "issuetype": {"hierarchyLevel": 0}},
              "ARQ-3": {"parent": TAREA, "issuetype": {"hierarchyLevel": -1}},  # subtarea sin presupuesto
              "ARQ-4": {"cf": 0.0}}
    clave = ruta.rsplit("/", 1)[1]
    if clave not in fichas:
        raise NoExiste()
    return {"key": clave, "fields": fichas[clave]}


def test_calculo_por_epica():
    g = pe.calcular({"ARQ-2": 2.0, "ARQ-3": 1.0, "ARQ-4": 1.0, "ARQ-9": 1.0, "?": 1.0}, F, api)
    uno = costes.a_eur(1.0, F)
    assert g["ARQ-1"]["previsto_eur"] == 1.0
    assert g["ARQ-1"]["gastado_eur"] == pytest.approx(3 * uno, abs=1e-4)
    assert g["ARQ-1"]["desviacion_eur"] == pytest.approx(2 * uno - 1.0, abs=1e-4)
    assert g["ARQ-1"]["sin_presupuesto"] == ["ARQ-3"]
    sin = g[pe.SIN_EPICA]
    assert sin["sin_presupuesto"] == ["?", "ARQ-9"] and sin["previsto_eur"] == 0.0
    assert sin["desviacion_pct"] is None


@pytest.mark.parametrize("falla", [False, True])
def test_cli_texto_y_fallo_de_jira(tmp_path, capsys, falla):
    def roto(*a, **k):
        raise OSError("sin red")

    (tmp_path / "consumo.jsonl").write_text(
        '{"clave": "ARQ-2", "coste": 2.0, "talla": "XS", "inicio": "2026-12-25T12:00:00"}\n')
    rc = ic.main(["--epicas", "--logs", str(tmp_path)], ahora=ic.dt.datetime(2026, 12, 25, 13),
                 api=roto if falla else api)
    salida = capsys.readouterr().out
    assert rc == 0 and ic.TITULO_EPICAS in salida
    assert ("no disponible" if falla else "ARQ-1 | 1.00") in salida
