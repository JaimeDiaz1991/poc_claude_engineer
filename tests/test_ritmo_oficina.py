"""ARQ-197: ritmo del despachador desde la Oficina (launchctl, plist y logs siempre falsos)."""
import fcntl
import http.client
import json
import plistlib
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import config_despachador  # noqa: E402
import oficina  # noqa: E402

FRANJA = {"dias": ["lun"], "desde": "09:00", "hasta": "24:00"}


class Launchctl:
    def __init__(self, fallos=0, estado="waiting", cargado=True):
        self.fallos, self.estado, self.cargado, self.ordenes = fallos, estado, cargado, []

    def __call__(self, argv, **_):
        self.ordenes.append(argv[1])
        codigo = 0
        if argv[1] == "print":
            codigo = 0 if self.cargado else 113
        elif argv[1] == "bootstrap" and self.fallos:
            self.fallos, codigo = self.fallos - 1, 5
        return subprocess.CompletedProcess(argv, codigo, f"state = {self.estado}", "")


@pytest.fixture
def entorno(tmp_path):
    plist = tmp_path / "d.plist"
    plist.write_bytes(plistlib.dumps({"Label": "x", "StartInterval": 600}))
    config = tmp_path / "despachador.json"
    config.write_text(json.dumps({"descanso_minutos": 15}))
    return {"logs": tmp_path, "plist": plist, "config": config, "uid": 1, "ejecutar": Launchctl()}


def test_ritmo_tiene_precedencia_y_conserva_prohibidas(tmp_path):
    config, ritmo = tmp_path / "c.json", tmp_path / "ritmo.json"
    config.write_text(json.dumps({"descanso_minutos": 15, "franjas": {"prohibidas": [FRANJA]}}))
    ritmo.write_text(json.dumps({"descanso_minutos": 60, "franjas_permitidas": [FRANJA]}))
    cfg = config_despachador.cargar(config, {}, ritmo=ritmo)
    assert cfg.descanso_minutos == 60
    assert cfg.franjas["permitidas"] and cfg.franjas["prohibidas"]


@pytest.mark.parametrize("texto", ["{roto", '{"otra": 1}', "[]"])
def test_ritmo_invalido_es_error_de_config(tmp_path, texto):
    ritmo = tmp_path / "ritmo.json"
    ritmo.write_text(texto)
    with pytest.raises(config_despachador.ErrorConfig):
        config_despachador.cargar(None, {}, ritmo=ritmo)


@pytest.mark.parametrize("malo", [
    {}, {"presupuestos": {}}, {"intervalo_minutos": 7}, {"intervalo_minutos": True},
    {"descanso_minutos": 1}, {"permitidas": "x"}, {"permitidas": [FRANJA] * 21},
    {"permitidas": [{**FRANJA, "dias": []}]}, {"permitidas": [{**FRANJA, "hasta": "09:00"}]},
    {"permitidas": [{**FRANJA, "desde": "99:00"}]},
])
def test_rechaza_sin_escribir(entorno, malo):
    with pytest.raises(ValueError):
        oficina.guardar_ritmo(malo, **entorno)
    assert not (entorno["logs"] / "ritmo.json").exists()


def test_previa_no_escribe(entorno):
    antes = sorted(entorno["logs"].iterdir())
    r = oficina.previa_ritmo({"intervalo_minutos": 30, "permitidas": [FRANJA]},
                             logs=entorno["logs"], config=entorno["config"])
    assert r["resumen"] and r["vigencia"]
    assert sorted(entorno["logs"].iterdir()) == antes


def test_guarda_y_recarga_sin_tocar_la_config(entorno):
    original = entorno["config"].read_text()
    oficina.guardar_ritmo({"intervalo_minutos": 30, "descanso_minutos": 60}, **entorno)
    assert plistlib.loads(entorno["plist"].read_bytes()) == {"Label": "x", "StartInterval": 1800}
    assert (entorno["logs"] / "intervalo").read_text() == "30\n"
    assert json.loads((entorno["logs"] / "ritmo.json").read_text()) == {"descanso_minutos": 60}
    assert entorno["ejecutar"].ordenes == ["print", "bootout", "bootstrap"]
    assert entorno["config"].read_text() == original


def test_apagado_no_se_enciende(entorno):
    entorno["ejecutar"] = Launchctl(cargado=False)
    oficina.guardar_ritmo({"intervalo_minutos": 30}, **entorno)
    assert entorno["ejecutar"].ordenes == ["print"]


def _sin_cambios(entorno):
    assert plistlib.loads(entorno["plist"].read_bytes())["StartInterval"] == 600
    assert not (entorno["logs"] / "intervalo").exists()
    assert not (entorno["logs"] / "ritmo.json").exists()


def test_pasada_en_curso_no_guarda_nada(entorno):
    datos = {"intervalo_minutos": 30, "descanso_minutos": 60}
    with open(entorno["logs"] / "despachador.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(oficina.Ocupado):
            oficina.guardar_ritmo(datos, **entorno)
    entorno["ejecutar"] = Launchctl(estado="running")
    with pytest.raises(oficina.Ocupado):
        oficina.guardar_ritmo(datos, **entorno)
    _sin_cambios(entorno)


def test_fallo_de_bootstrap_restaura(entorno):
    entorno["ejecutar"] = Launchctl(fallos=1)
    with pytest.raises(RuntimeError):
        oficina.guardar_ritmo({"intervalo_minutos": 30}, **entorno)
    assert entorno["ejecutar"].ordenes == ["print", "bootout", "bootstrap", "bootstrap"]
    _sin_cambios(entorno)


def test_http_previa_y_claves_extra(tmp_path, monkeypatch):
    monkeypatch.setattr(oficina.motor_cola, "LOGS", tmp_path)
    monkeypatch.setattr(oficina, "PLIST", tmp_path / "no.plist")
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), oficina.Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()

    def post(ruta, datos, cabeceras={"X-Oficina": "1"}):
        conexion = http.client.HTTPConnection("127.0.0.1", servidor.server_address[1], timeout=10)
        try:
            conexion.request("POST", ruta, json.dumps(datos), cabeceras)
            r = conexion.getresponse()
            cuerpo = r.read()
            return r.status, json.loads(cuerpo) if r.status == 200 else cuerpo
        finally:
            conexion.close()

    try:
        estado, cuerpo = post("/ritmo/previa", {"descanso_minutos": 30})
        assert estado == 200 and cuerpo["resumen"] and cuerpo["vigencia"]
        assert post("/ritmo", {"presupuestos": {}})[0] == 400
        assert post("/ritmo", {"descanso_minutos": 30}, {})[0] == 403
        assert not (tmp_path / "ritmo.json").exists()
    finally:
        servidor.shutdown()
        servidor.server_close()


@pytest.mark.parametrize("fichero,contenido,anuncio", [
    ("motor", "opencode", "no se aplicará mientras siga activo el motor opencode"),
    ("nitro", "", "no se aplicará mientras siga activo el Modo Nitro"),
    ("motor", "claude", "Descansará 60 minutos"),
])
def test_previa_descanso_segun_motor_y_nitro(entorno, fichero, contenido, anuncio):
    (entorno["logs"] / fichero).write_text(contenido)
    r = oficina.previa_ritmo({"descanso_minutos": 60}, logs=entorno["logs"], config=entorno["config"])
    assert anuncio in r["resumen"][0]
