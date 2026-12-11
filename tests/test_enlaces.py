"""ARQ-20: el despachador respeta los enlaces «is blocked by» de Jira."""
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
    enlaces = [enlace("ARQ-17", "new"), enlace("ARQ-23", "indeterminate")]
    assert d.bloqueantes_pendientes(enlaces) == ["ARQ-17", "ARQ-23"]


def test_bloqueante_terminado_no_cuenta():
    assert d.bloqueantes_pendientes([enlace("ARQ-17", "done")]) == []


def test_solo_cuenta_blocks_entrante():
    enlaces = [enlace("ARQ-1", "new", sentido="outwardIssue"), enlace("ARQ-2", "new", tipo="Relates")]
    assert d.bloqueantes_pendientes(enlaces) == []
    assert d.bloqueantes_pendientes(None) == []


def test_siguiente_ticket_salta_el_bloqueado(monkeypatch, capsys):
    def api(metodo, ruta, cuerpo=None, params=None):
        if ruta.endswith("/search/jql"):
            assert "issuelinks" in params["fields"]
            return {"issues": [
                {"key": "ARQ-27", "fields": {"labels": ["talla-s"], "issuelinks": [enlace("ARQ-17", "new")]}},
                {"key": "ARQ-29", "fields": {"labels": ["talla-s"], "issuelinks": []}},
            ]}
        return {"fields": {"summary": "x", "issuetype": {"name": "Tarea"}, "comment": {"comments": []}}}

    monkeypatch.setattr(d, "api", api)
    assert d.siguiente_ticket()["clave"] == "ARQ-29"
    assert "Salto ARQ-27: bloqueado por ARQ-17" in capsys.readouterr().out


def test_claves_citadas_como_dependencia():
    txt = "Depende de CONV-14.\nVer también ARQ-5 (contexto)\nbloqueado por ARQ-7 y BOLO-1"
    assert d.claves_citadas_como_dependencia(txt, "BOLO-1") == ["CONV-14", "ARQ-7"]


def test_claves_citadas_acepta_descripcion_adf():
    # ARQ-139: la API v3 devuelve la descripción como ADF (dict), no como texto
    adf = {"type": "doc", "version": 1, "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": "Ver también ARQ-5 (contexto)."}]},
        {"type": "paragraph", "content": [{"type": "text", "text": "Depende de CONV-14"},
                                          {"type": "hardBreak"},
                                          {"type": "text", "text": "bloqueado por ARQ-7"}]}]}
    assert d.claves_citadas_como_dependencia(adf, "ARQ-1") == ["CONV-14", "ARQ-7"]
    assert d.claves_citadas_como_dependencia({"type": "doc"}, "ARQ-1") == []
    assert d.claves_citadas_como_dependencia(None, "ARQ-1") == []


def test_siguiente_ticket_salta_dependencia_solo_en_texto(monkeypatch, capsys):
    def api(metodo, ruta, cuerpo=None, params=None):
        if ruta.endswith("/search/jql"):
            return {"issues": [
                {"key": "BOLO-157", "fields": {"labels": ["talla-s"], "description": "Depende de ARQ-9"}},
                {"key": "ARQ-29", "fields": {"labels": ["talla-s"]}},
            ]}
        if ruta.endswith("/ARQ-9"):
            return {"fields": {"status": {"statusCategory": {"key": "new"}}}}
        return {"fields": {"summary": "x", "issuetype": {"name": "Tarea"}, "comment": {"comments": []}}}

    monkeypatch.setattr(d, "api", api)
    assert d.siguiente_ticket()["clave"] == "ARQ-29"
    assert "Salto BOLO-157: bloqueado por ARQ-9" in capsys.readouterr().out
