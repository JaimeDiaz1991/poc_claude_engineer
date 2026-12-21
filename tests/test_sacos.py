import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import sacos  # noqa: E402


def test_suma_ejecuciones_y_fases_por_ticket():
    regs = [{"inicio": "2026-12-21T09:00:00", "clave": "ARQ-1", "talla": "XS", "coste": 0.7, "tope": 0.6, "resultado": "ok"},
            {"inicio": "2026-12-21T09:05:00", "clave": "ARQ-1", "fase": "validacion", "coste": 0.1},
            {"inicio": "2026-12-21T10:00:00", "clave": "BOLO-2", "talla": "S", "coste": 0.5, "resultado": "fallo"}]
    r = sacos.sacos(regs)
    t = {x["clave"]: x for x in r["tickets"]}
    assert t["ARQ-1"]["coste"] == 0.8 and len(t["ARQ-1"]["ejecuciones"]) == 2
    assert t["ARQ-1"]["ok"] and t["ARQ-1"]["supera_tope"]
    assert not t["BOLO-2"]["ok"] and t["BOLO-2"]["tope"] == 1.5 and not t["BOLO-2"]["supera_tope"]
    assert r["resumen"]["por_proyecto"] == {"ARQ": 0.8, "BOLO": 0.5}
    assert r["resumen"]["por_talla"] == {"XS": 0.8, "S": 0.5}
    assert r["resumen"]["por_tipo"] == {"sin_dato": 1.3}


def test_sin_coste_se_ignora():
    assert sacos.sacos([{"clave": "ARQ-3", "coste": None}])["tickets"] == []


def test_ejecucion_sin_resultado_no_borra_fallo():
    regs = [{"inicio": "2026-12-21T09:00:00", "clave": "ARQ-2", "coste": 0.2, "resultado": "fallo"},
            {"inicio": "2026-12-21T09:10:00", "clave": "ARQ-2", "coste": 0.1}]
    assert not sacos.sacos(regs)["tickets"][0]["ok"]
