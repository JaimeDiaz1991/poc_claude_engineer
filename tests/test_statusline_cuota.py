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


# ARQ-236: tras el reinicio de la sesión no cuenta el gasto de la anterior
REINICIO = dt.datetime(2026, 12, 19, 7, 20)


def _inicio_5h(ruta, ahora, limite=None, monkeypatch=None):
    import despachador as d
    monkeypatch.setattr(d, "LIMITE_USO", ruta.parent / "limite.json")
    if limite:
        d.LIMITE_USO.write_text(json.dumps(limite))
    p = d.con_ventanas_reales(d.presupuesto_desde_env({}), ahora, ruta)
    return d.ventanas_desde(ahora, p)["5h"]


def _cuota_con_sesion(ruta):
    oficina.guardar_cuota({"sesion": 90, "reinicio_sesion_ts": REINICIO.timestamp()}, ruta,
                          REINICIO - dt.timedelta(hours=1), origen="claude-code")


def test_reinicio_pasado_recorta_la_ventana_de_5h(tmp_path, monkeypatch):
    f = tmp_path / "cuota.json"
    _cuota_con_sesion(f)
    ahora = REINICIO + dt.timedelta(minutes=9)
    assert _inicio_5h(f, ahora, monkeypatch=monkeypatch) == REINICIO
    tarde = REINICIO + dt.timedelta(hours=5)                          # hace 5 h o más: ventana móvil
    assert _inicio_5h(f, tarde, monkeypatch=monkeypatch) == tarde - dt.timedelta(hours=5)


def test_se_libera_cuando_el_gasto_sale_de_la_ventana_movil(tmp_path, monkeypatch):
    import despachador as d
    f = tmp_path / "cuota.json"
    _cuota_con_sesion(f)
    monkeypatch.setattr(d, "LIMITE_USO", tmp_path / "limite.json")
    ahora = REINICIO + dt.timedelta(hours=1)
    gasto = REINICIO + dt.timedelta(minutes=40)
    p = d.con_ventanas_reales(d.presupuesto_desde_env({}), ahora, f)
    registros = [{"inicio": gasto.isoformat(), "coste": 3.9, "resultado": "ok"}]
    assert d.cuando_cabe(d.TALLAS["talla-s"], registros, ahora, p) == gasto + dt.timedelta(hours=5)


def test_reinicio_se_conserva_al_reescribir_sin_sesion(tmp_path, monkeypatch):
    f = tmp_path / "cuota.json"
    _cuota_con_sesion(f)
    ahora = REINICIO + dt.timedelta(minutes=9)
    for origen in ("claude-code", "manual", "claude-code"):
        oficina.guardar_cuota({"semana": 30}, f, ahora, origen=origen)
        assert oficina.leer_cuota(f)["ultimo_reinicio_sesion_ts"] == int(REINICIO.timestamp())
        assert _inicio_5h(f, ahora, monkeypatch=monkeypatch) == REINICIO


def test_sin_reinicio_conocido_se_mantiene_la_ventana_movil(tmp_path, monkeypatch):
    f = tmp_path / "cuota.json"
    ahora = REINICIO + dt.timedelta(minutes=9)
    movil = ahora - dt.timedelta(hours=5)
    assert _inicio_5h(f, ahora, monkeypatch=monkeypatch) == movil      # sin fichero
    oficina.guardar_cuota({"semana": 30}, f, ahora, origen="claude-code")
    assert "ultimo_reinicio_sesion_ts" not in oficina.leer_cuota(f)
    assert _inicio_5h(f, ahora, monkeypatch=monkeypatch) == movil


def test_un_limite_de_uso_vigente_manda_sobre_el_reinicio_anterior(tmp_path, monkeypatch):
    f = tmp_path / "cuota.json"
    _cuota_con_sesion(f)
    ahora = REINICIO + dt.timedelta(minutes=9)
    fin = REINICIO + dt.timedelta(hours=3)
    limite = {"tipo": "5h", "reinicio": fin.isoformat()}
    assert _inicio_5h(f, ahora, limite, monkeypatch) == fin - dt.timedelta(hours=5)
