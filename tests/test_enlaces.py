"""CONV-20: el despachador respeta los enlaces «is blocked by» de Jira."""
import importlib.util
import sys
from pathlib import Path

if "despachador" in sys.modules:
    d = sys.modules["despachador"]
else:
    _spec = importlib.util.spec_from_file_location(
        "despachador", Path(__file__).resolve().parent.parent / "scripts" / "despachador.py")
    d = importlib.util.module_from_spec(_spec)
    sys.modules["despachador"] = d
    _spec.loader.exec_module(d)


def enlace(clave, categoria, tipo="Blocks", sentido="inwardIssue"):
    return {"type": {"name": tipo},
            sentido: {"key": clave, "fields": {"status": {"statusCategory": {"key": categoria}}}}}


def test_bloqueante_sin_terminar():
    enlaces = [enlace("CONV-17", "new"), enlace("CONV-23", "indeterminate")]
    assert d.bloqueantes_pendientes(enlaces) == ["CONV-17", "CONV-23"]


def test_bloqueante_terminado_no_cuenta():
    assert d.bloqueantes_pendientes([enlace("CONV-17", "done")]) == []


def test_solo_cuenta_blocks_entrante():
    enlaces = [enlace("CONV-1", "new", sentido="outwardIssue"), enlace("CONV-2", "new", tipo="Relates")]
    assert d.bloqueantes_pendientes(enlaces) == []
    assert d.bloqueantes_pendientes(None) == []


def test_siguiente_ticket_salta_el_bloqueado(monkeypatch, capsys):
    def api(metodo, ruta, cuerpo=None, params=None):
        if ruta.endswith("/search/jql"):
            assert "issuelinks" in params["fields"]
            return {"issues": [
                {"key": "CONV-27", "fields": {"labels": ["talla-s"], "issuelinks": [enlace("CONV-17", "new")]}},
                {"key": "CONV-29", "fields": {"labels": ["talla-s"], "issuelinks": []}},
            ]}
        return {"fields": {"summary": "x", "issuetype": {"name": "Tarea"}, "comment": {"comments": []}}}

    monkeypatch.setattr(d, "api", api)
    assert d.siguiente_ticket()["clave"] == "CONV-29"
    assert "Salto CONV-27: bloqueado por CONV-17" in capsys.readouterr().out
