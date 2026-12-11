import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import importlib.util  # noqa: E402

import oficina  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "statusline_cuota", Path(__file__).resolve().parent.parent / "scripts" / "statusline-cuota.py")
sl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sl)

AHORA = dt.datetime(2026, 12, 11, 16, 5)
PAYLOAD = {"rate_limits": {
    "five_hour": {"used_percentage": 1, "resets_at": dt.datetime(2026, 12, 11, 19, 0).timestamp()},
    "seven_day": {"used_percentage": 99.4, "resets_at": dt.datetime(2026, 12, 18, 16, 0).timestamp()}}}


def test_extraer_ambas_ventanas_con_texto_de_reinicio():
    d = sl.extraer(PAYLOAD, AHORA)
    assert d["sesion"] == 1 and d["semana"] == 99.4
    assert d["reinicio_sesion"] == "19:00" and d["reinicio_semana"] == "vie 18 dic 16:00"
    assert sl.linea(d) == "sesión 1 % · semana 99 %"


def test_extraer_no_inventa_lo_que_falta():
    solo_semana = {"rate_limits": {"seven_day": {"used_percentage": 40}}}
    assert sl.extraer(solo_semana, AHORA) == {"semana": 40, "reinicio_semana": ""}
    for basura in (None, {}, [], {"rate_limits": None}, {"rate_limits": {"five_hour": {"used_percentage": 150}}},
                   {"rate_limits": {"five_hour": {"used_percentage": "5"}}}, {"rate_limits": {"five_hour": True}}):
        assert sl.extraer(basura, AHORA) == {}


def test_guardar_escribe_con_origen_claude_code_y_no_reescribe_si_nada_cambia(tmp_path):
    f = tmp_path / "logs" / "cuota.json"
    d = sl.extraer(PAYLOAD, AHORA)
    assert sl.guardar(d, f, AHORA) is True
    c = oficina.leer_cuota(f)
    assert c["origen"] == "claude-code" and c["semana"] == 99.4 and c["anotado"] == "2026-12-11T16:05:00"
    assert sl.guardar(d, f, AHORA) is False                       # sin cambios y reciente: no escribe
    os.utime(f, (time.time() - 3600, time.time() - 3600))
    assert sl.guardar(d, f, AHORA) is True                        # fichero viejo: refresca la fecha
    assert sl.guardar({}, tmp_path / "otro.json", AHORA) is False  # sin datos no se crea nada
    assert not (tmp_path / "otro.json").exists()


def test_extraer_guarda_el_reinicio_exacto_en_epoch():
    d = sl.extraer(PAYLOAD, AHORA)
    assert d["reinicio_sesion_ts"] == PAYLOAD["rate_limits"]["five_hour"]["resets_at"]
    assert d["reinicio_semana_ts"] == PAYLOAD["rate_limits"]["seven_day"]["resets_at"]


def test_guardar_conserva_reinicio_ts(tmp_path):
    f = tmp_path / "cuota.json"
    sl.guardar(sl.extraer(PAYLOAD, AHORA), f, AHORA)
    c = oficina.leer_cuota(f)
    assert c["reinicio_semana_ts"] == int(PAYLOAD["rate_limits"]["seven_day"]["resets_at"])
