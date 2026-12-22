"""ARQ-68: subir el presupuesto de hoy desde la oficina."""

import datetime as dt
import http.client
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import despachador as d
import oficina

AHORA = dt.datetime(2026, 3, 4, 12, 0)


@pytest.fixture(autouse=True)
def rutas(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "PRESUPUESTO_EXTRA", tmp_path / "logs" / "presupuesto-extra-hoy")
    monkeypatch.setattr(d, "HOY_DESDE", tmp_path / "logs" / "hoy-desde")
    monkeypatch.setattr(d, "SIN_TOPE_DIA", tmp_path / "logs" / "sin-tope-diario")
    monkeypatch.setattr(oficina, "LOG", tmp_path / "despachador.log")


@pytest.fixture
def servidor():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), oficina.Manejador)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _post(puerto, ruta, cuerpo, cabeceras=None):
    c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
    c.request("POST", ruta, body=cuerpo, headers={"X-Oficina": "1"} if cabeceras is None else cabeceras)
    r = c.getresponse()
    return r.status, r.read()


def test_extra_sube_el_dia_y_caduca_sin_tocar_5h_ni_semana():
    base = d.Presupuesto(dia=6.0)
    assert oficina.cambiar_presupuesto({"extra": 3}, "127.0.0.1", AHORA) == {"extra": 3}
    p = d.con_ajustes_manuales(base, AHORA)
    assert d.tope_dia([], AHORA, p) == 9.0
    assert (p.ventana_5h, p.semana) == (base.ventana_5h, base.semana)
    assert d.con_ajustes_manuales(base, AHORA + dt.timedelta(days=1)) == base
    assert "+3 $eq" in oficina.LOG.read_text()


def test_quitar_extra():
    oficina.cambiar_presupuesto({"extra": 3}, "x", AHORA)
    oficina.cambiar_presupuesto({"quitar": True}, "x", AHORA)
    assert d.leer_extra(AHORA) == 0


@pytest.mark.parametrize("datos", [{"extra": v} for v in (-1, 0, float("nan"), float("inf"), "3", True, 7)]
                         + [{}, [], {"quitar": False}, {"extra": 3, "quitar": True}])
def test_importe_invalido_no_escribe(datos):
    with pytest.raises(ValueError):
        oficina.cambiar_presupuesto(datos, "x", AHORA)
    assert not d.PRESUPUESTO_EXTRA.exists() and not oficina.LOG.exists()


def test_maximo_acumulado():
    for _ in range(2):
        oficina.cambiar_presupuesto({"extra": 3}, "x", AHORA)
    with pytest.raises(ValueError):
        oficina.cambiar_presupuesto({"extra": 3}, "x", AHORA)
    assert d.leer_extra(AHORA) == 6


@pytest.mark.parametrize("contenido", ["", "{", "[]", '{"extra": 3}', '{"fecha": "2026-03-04", "extra": 99}',
                                       '{"fecha": "2026-03-04", "extra": NaN}'])
def test_senal_corrupta_se_ignora(contenido):
    d.PRESUPUESTO_EXTRA.parent.mkdir(parents=True)
    d.PRESUPUESTO_EXTRA.write_text(contenido)
    assert d.leer_extra(AHORA) == 0


def test_post_presupuesto_solo_local(servidor):
    cuerpo = json.dumps({"extra": 3})
    assert _post(servidor, "/presupuesto", cuerpo, {})[0] == 403
    assert not d.PRESUPUESTO_EXTRA.exists()
    assert _post(servidor, "/presupuesto", '{"extra": -1}')[0] == 400
    assert _post(servidor, "/presupuesto", cuerpo)[0] == 200
    estado, respuesta = _post(servidor, "/presupuesto", '{"extra": 4}')
    assert estado == 400 and "máximo de 6 $eq" in json.loads(respuesta)["error"]


def test_la_linea_de_la_oficina_no_cuenta_como_pasada():
    eventos = [{"ts": AHORA, "msg": "No hay tickets pendientes"},
               {"ts": AHORA + dt.timedelta(minutes=5), "msg": "Oficina (127.0.0.1): x"}]
    assert oficina.estado_despachador(eventos)["ultimo_ts"] == AHORA


def test_pagina_confirma_antes_de_subir():
    html = (Path(__file__).parent.parent / "oficina" / "index.html").read_text()
    assert "if(confirm(`¿Subir el tope de hoy de" in html
