import importlib.util
import plistlib
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def control(tmp_path, monkeypatch):
    ruta = Path(__file__).resolve().parents[1] / "scripts/oficina-control.py"
    spec = importlib.util.spec_from_file_location("control", ruta)
    c = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c)
    c.PLIST = tmp_path / "servicio.plist"
    c.validar = lambda: None
    c.ocupante = lambda: ""
    c.activo = lambda: False
    c.llamadas = []
    c.ejecutar = lambda *args: c.llamadas.append(args)
    monkeypatch.setenv("JIRA_API_TOKEN", "no-copiar")
    return c


def test_ciclo(control):
    c = control
    c.gestionar("instalar")
    datos = plistlib.loads(c.PLIST.read_bytes())
    assert datos["RunAtLoad"] and datos["KeepAlive"] and datos["ThrottleInterval"] >= 5
    assert "no-copiar" not in str(datos)
    c.activo = lambda: True
    c.gestionar("instalar")
    c.gestionar("desinstalar")
    c.activo = lambda: False
    c.gestionar("desinstalar")
    assert [a[0] for a in c.llamadas] == ["bootstrap", "bootout"]
    assert not c.PLIST.exists()


def test_conflicto(control):
    control.ocupante = lambda: "PID 42"
    with pytest.raises(RuntimeError, match="PID 42"):
        control.gestionar("instalar")
    assert not control.PLIST.exists() and not control.llamadas


def test_arranque_fallido(control):
    def fallo(*args):
        raise subprocess.CalledProcessError(1, args)
    control.ejecutar = fallo
    with pytest.raises(subprocess.CalledProcessError):
        control.gestionar("instalar")
    assert not control.PLIST.exists()


@pytest.mark.parametrize("accion", ["instalar", "desinstalar"])
def test_servicio_ajeno(control, accion):
    control.PLIST.write_bytes(plistlib.dumps({"Label": "otro"}))
    with pytest.raises(RuntimeError):
        control.gestionar(accion)
    assert control.PLIST.exists() and not control.llamadas


@pytest.mark.parametrize("salida", ["p42\nn127.0.0.1:8765", "p41\nn*:8765", ""])
def test_estado_rechaza_puerto_ajeno_o_inseguro(control, monkeypatch, salida):
    control.gestionar("instalar")
    control.activo = lambda: "pid = 41"
    monkeypatch.setattr(control.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 0, salida))
    control.diagnostico = lambda: pytest.fail("No debe consultar HTTP")
    with pytest.raises(RuntimeError, match="8765"):
        control.gestionar("estado")


def test_estado_acepta_descriptor_macos(control, monkeypatch):
    salida = "p26420\nf3\nn127.0.0.1:8765\n"
    monkeypatch.setattr(control.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 0, salida))
    control.verificar_puerto("pid = 26420")
