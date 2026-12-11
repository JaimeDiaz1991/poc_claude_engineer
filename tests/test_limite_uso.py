"""ARQ-144: detectar y registrar el límite de uso (5 h o semanal)."""
import datetime as dt
import json

import despachador as d

AHORA = dt.datetime(2026, 12, 11, 16, 30)
TEXTO_5H = "You've hit your 5-hour limit · resets 7:00pm (Europe/Madrid)"
TEXTO_SEMANA = "You've hit your weekly limit · resets Dec 18, 4pm (Europe/Madrid)"


def test_clasificar_limite():
    assert d.clasificar_limite(TEXTO_5H) == "5h"
    assert d.clasificar_limite(TEXTO_SEMANA) == "semana"
    assert d.clasificar_limite("You've hit your limit") == "desconocido"     # no se adivina
    assert d.clasificar_limite("") == d.clasificar_limite(None) == "desconocido"


def test_reinicio_exacto_hora_y_fecha():
    assert d.reinicio_exacto(TEXTO_5H, AHORA) == dt.datetime(2026, 12, 11, 19, 0)
    assert d.reinicio_exacto(TEXTO_SEMANA, AHORA) == dt.datetime(2026, 12, 18, 16, 0)
    assert d.reinicio_exacto("resets Dec 18 at 4:30pm", AHORA) == dt.datetime(2026, 12, 18, 16, 30)
    assert d.reinicio_exacto("resets Jan 2, 9am", AHORA) == dt.datetime(2027, 1, 2, 9, 0)   # ya pasó este año: el siguiente
    for ilegible in ("", "???", "resets Xyz 18, 4pm", "resets Feb 31, 4pm"):
        assert d.reinicio_exacto(ilegible, AHORA) is None


def test_pausa_semanal_dura_hasta_el_reinicio_y_no_6_h():
    assert d.hora_de_reinicio(TEXTO_SEMANA, AHORA) == dt.datetime(2026, 12, 18, 16, 5)
    assert d.hora_de_reinicio("???", AHORA) == AHORA + dt.timedelta(hours=6)


def test_anotar_limite_guarda_tipo_reinicio_y_texto(tmp_path):
    e = d.ErrorLimiteUso(TEXTO_5H, dt.datetime(2026, 12, 11, 19, 5), "5h", dt.datetime(2026, 12, 11, 19, 0))
    f = tmp_path / "limite.json"
    d.anotar_limite(e, "ARQ-9", AHORA, f)
    c = json.loads(f.read_text())
    assert c["tipo"] == "5h" and c["reinicio"] == "2026-12-11T19:00:00" and c["hasta"] == "2026-12-11T19:05:00"
    assert c["detectado"] == "2026-12-11T16:30:00" and c["ticket"] == "ARQ-9" and c["origen"] == "despachador"
    assert "5-hour limit" in c["texto"]


def test_ventanas_de_limite_alinea_sin_dato_de_usage():
    lim5 = {"tipo": "5h", "reinicio": "2026-12-11T19:00:00"}
    assert d.ventanas_de_limite(lim5, AHORA) == {"inicio_5h": dt.datetime(2026, 12, 11, 14, 0)}
    limw = {"tipo": "semana", "reinicio": "2026-12-18T16:00:00"}
    assert d.ventanas_de_limite(limw, AHORA) == {"inicio_semana": dt.datetime(2026, 12, 11, 16, 0)}
    assert d.ventanas_de_limite(lim5, dt.datetime(2026, 12, 11, 19, 1)) == {}                 # reinicio pasado
    for nada in (None, {}, {"tipo": "desconocido", "reinicio": "2026-12-18T16:00:00"}, {"tipo": "5h", "reinicio": None},
                 {"tipo": "5h", "reinicio": "basura"}):
        assert d.ventanas_de_limite(nada, AHORA) == {}


def test_con_ventanas_reales_usa_el_limite_si_no_hay_cuota_y_usage_manda(tmp_path, monkeypatch):
    limite = tmp_path / "limite.json"
    monkeypatch.setattr(d, "LIMITE_USO", limite)
    limite.write_text(json.dumps({"tipo": "5h", "reinicio": "2026-12-11T19:00:00"}))
    p = d.Presupuesto()
    q = d.con_ventanas_reales(p, AHORA, tmp_path / "no-hay-cuota.json")
    assert q.inicio_5h == dt.datetime(2026, 12, 11, 14, 0)
    cuota = tmp_path / "cuota.json"
    cuota.write_text(json.dumps({"origen": "claude-code",
                                 "reinicio_sesion_ts": dt.datetime(2026, 12, 11, 18, 0).timestamp()}))
    assert d.con_ventanas_reales(p, AHORA, cuota).inicio_5h == dt.datetime(2026, 12, 11, 13, 0)  # /usage manda
