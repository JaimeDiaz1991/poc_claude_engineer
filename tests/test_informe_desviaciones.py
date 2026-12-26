import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import costes  # noqa: E402
import informe_desviaciones as d  # noqa: E402

F = costes.Factores()
NOMBRES = {"cf_1": costes.CAMPO_PRESUPUESTO}


def _reg(clave, coste, talla="XS", inicio="2026-12-01T10:00:00"):
    return {"clave": clave, "coste": coste, "talla": talla, "inicio": inicio}


def test_desviacion_por_ticket_y_talla_suma_reintentos():
    registros = [_reg("A-1", 0.5), _reg("A-1", 0.5, "S", "2026-12-02T10:00:00"), _reg("A-2", 1.0)]
    previsto = costes.a_eur(1.0, F)
    inf = d.informe(registros, {"A-1": previsto, "A-2": previsto * 2},
                    {"A-1": "talla-xs", "A-2": "talla-xs"}, F)
    t = inf["por_ticket"]["A-1"]
    assert (t["talla"], t["talla_cambiada"], t["ejecuciones"], t["desviacion_pct"]) == ("talla-xs", True, 2, 0.0)
    xs = inf["por_talla"]["talla-xs"]
    assert xs["claves"] == ["A-1", "A-2"]
    assert xs["desviacion_pct"] == pytest.approx(-33.3)


def test_casos_sin_datos_no_entran_en_agregados():
    registros = [_reg("A-1", 1.0), _reg("A-1", None), _reg("A-2", 1.0), _reg("A-3", 1.0)]
    inf = d.informe(registros, {"A-1": 1.0, "A-3": 1.0, "A-4": 1.0},
                    {"A-1": "talla-xs", "A-2": "talla-xs"}, F)
    assert inf["sin_datos"] == {"A-1": ["sin_real"], "A-2": ["sin_previsto"], "A-3": ["sin_talla"],
                                "A-4": ["sin_real", "sin_talla"]}
    assert inf["por_talla"] == {} and inf["cobertura"]["comparables"] == 0


def test_talla_propuesta_y_confirmada_salen_de_jira():
    export = {"issues": [{"key": "A-1", "fields": {"labels": ["talla-propuesta-xs"]}},
                         {"key": "A-2", "fields": {"labels": ["talla-propuesta-xs", "talla-m"]}},
                         {"key": "A-3", "fields": {"labels": ["talla-propuesta-xs"]}}]}
    tallas = d.tallas_de_jira(export)
    inf = d.informe([_reg("A-1", 1.0, "talla-xs"), _reg("A-2", 1.0, "talla-xs")],
                    {"A-1": 1.0, "A-2": 1.0, "A-3": 1.0}, tallas, F)
    assert set(inf["por_talla"]) == {"talla-propuesta-xs", "talla-m"}
    assert inf["sin_datos"]["A-3"] == ["sin_real", "talla-propuesta-xs"]


def test_cli_solo_lee_las_fuentes(tmp_path, capsys):
    log, export = tmp_path / "consumo.jsonl", tmp_path / "exportacion.json"
    log.write_text(json.dumps(_reg("A-1", 1.0)) + "\nroto\n")
    export.write_text(json.dumps([{"names": NOMBRES, "issues": [{"key": "A-1", "fields": {"cf_1": 0.5, "labels": ["talla-xs"]}}]}]))
    antes = (log.read_bytes(), export.read_bytes())
    assert d.main(["--jira", str(export), "--log", str(log), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["cobertura"]["comparables"] == 1
    assert d.main(["--jira", str(export), "--log", str(log)]) == 0
    assert "A-1 (talla-xs)" in capsys.readouterr().out
    assert (log.read_bytes(), export.read_bytes()) == antes


def test_exportacion_sin_el_campo_es_un_error(tmp_path, capsys):
    export = tmp_path / "exportacion.json"
    export.write_text(json.dumps({"issues": []}))
    assert d.main(["--jira", str(export)]) == 1
    assert costes.CAMPO_PRESUPUESTO in capsys.readouterr().err
