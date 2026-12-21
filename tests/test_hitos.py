"""ARQ-70: calendario de hitos de la oficina."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import hitos  # noqa: E402


def test_mes_valido():
    assert hitos.mes_valido("2026-12") and not hitos.mes_valido("2026-13") and not hitos.mes_valido("../x")


def test_calendario_junta_todo():
    ts = int(dt.datetime(2026, 12, 20, 10).timestamp())
    c = hitos.calendario(
        "2026-12", [("v1.0.0", "2026-12-03"), ("v0.9", "2026-11-30")],
        [{"ts": dt.datetime(2026, 12, 3, 1), "msg": "BLOQUEADO ARQ-1 x"}, {"ts": dt.datetime(2026, 12, 3, 2), "msg": "HECHO"}],
        [{"inicio": "2026-12-03T09:00:00", "coste": 1.5}, {"inicio": "2026-12-03T10:00:00", "coste": 4.0},
         {"inicio": "2026-12-04T10:00:00", "coste": None}],
        {"reinicio_semana_ts": ts, "reinicio_5h": "x"}, {"prohibidas": ["lun"]},
        [{"fecha": "2026-12-25", "texto": "Navidad"}])
    d = {x["fecha"]: x for x in c["dias"]}
    assert len(d) == 31 and c["primer_dia_semana"] == 1
    assert d["2026-12-03"]["versiones"] == ["v1.0.0"] and len(d["2026-12-03"]["bloqueos"]) == 1
    assert d["2026-12-03"]["gasto"] == 5.5 and d["2026-12-03"]["nivel_gasto"] == "alto"
    assert d["2026-12-04"]["nivel_gasto"] == "nada"
    assert d["2026-12-20"]["reinicio_cuota"] == ["semana"]
    assert d["2026-12-25"]["hitos"] == ["Navidad"] and c["franjas"] == {"prohibidas": ["lun"]}


def test_hitos_propios(tmp_path):
    f = tmp_path / "hitos.json"
    assert hitos.leer_hitos_propios(f) == []
    f.write_text(json.dumps([{"fecha": "2026-12-01", "texto": "a"}, {"fecha": "mal", "texto": "b"}, 3]))
    assert hitos.leer_hitos_propios(f) == [{"fecha": "2026-12-01", "texto": "a"}]
    f.write_text("{")
    assert hitos.leer_hitos_propios(f) == []
