import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import evaluar_factoria as ev  # noqa: E402
import metricas_factoria as mf  # noqa: E402

REGS = [
    {"clave": "A-1", "resultado": "ok", "verde_primera": True, "rondas_revisor": 0, "minutos": 4, "coste": 1.0,
     "revision_humana": False, "rollback": False},
    {"clave": "A-2", "resultado": "ok", "verde_primera": False, "rondas_revisor": 2, "minutos": 8, "coste": 2.0,
     "revision_humana": True},
    {"clave": "A-3", "resultado": "bloqueado", "verde_primera": False, "coste": 0.5},
    {"clave": "A-2", "fase": "validacion", "coste": 0.5},
]


def test_calcular():
    m = mf.calcular(REGS)
    assert m["n"] == 3 and m["fusionados"] == 2
    assert m["exito_primera"] == 33.3
    assert m["vueltas_revision"] == 1.0
    assert m["tiempo_ciclo_min"] == 6.0
    assert m["coste_por_pr"] == 2.0
    assert m["tasa_rollback"] == 0.0
    assert m["pct_sin_humano"] == 50.0


def test_sin_datos_no_es_cero():
    m = mf.calcular([])
    assert all(m[k] is None for k in mf.METRICAS)


def test_campo_que_nadie_registra_es_sin_dato():
    m = mf.calcular([{"clave": "A-1", "resultado": "ok"}, {"clave": "A-2", "resultado": "ok"}])
    assert m["tasa_rollback"] is None and m["pct_sin_humano"] is None


def test_comparar_sentido():
    f = {x["metrica"]: x for x in mf.comparar({"exito_primera": 50, "coste_por_pr": 1.0},
                                              {"exito_primera": 60, "coste_por_pr": 2.0})}
    assert f["exito_primera"]["veredicto"] == "mejora"
    assert f["coste_por_pr"]["veredicto"] == "empeora"
    assert f["tasa_rollback"]["veredicto"] == "sin dato"


def test_dorados_validos():
    d = ev.cargar_dorados()
    assert 5 <= len(d) <= 10
    assert ev.coste_maximo(d) <= ev.MAX_COSTE_DEFECTO


def test_ejecutar_aborta_por_coste():
    d = ev.cargar_dorados()
    with pytest.raises(RuntimeError):
        ev.ejecutar(d, lambda x: {"resultado": "ok", "coste": 10}, 5.0)
    with pytest.raises(ValueError):
        ev.ejecutar(d, ev.simulado, 0.1)


def test_informe_antes_despues(tmp_path):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    assert ev.main(["ejecutar", "--salida", str(a)]) == 0
    b.write_text(json.dumps(REGS[0]) + "\n")
    assert "| exito_primera |" in ev.informe(mf.leer_registros(a), mf.leer_registros(b))
