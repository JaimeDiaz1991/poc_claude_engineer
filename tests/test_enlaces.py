"""ARQ-20: el despachador respeta los enlaces «is blocked by» de Jira."""
import datetime as dt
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
    def api(metodo, ruta, cuerpo=None, params=None, **_):
        if ruta.endswith("/search/jql"):
            assert "issuelinks" in params["fields"]
            return {"issues": [
                {"key": "ARQ-27", "fields": {"labels": ["talla-s"], "issuelinks": [enlace("ARQ-17", "new")]}},
                {"key": "ARQ-29", "fields": {"labels": ["talla-s"], "issuelinks": []}},
            ]}
        return {"fields": {"summary": "x", "issuetype": {"name": "Tarea"}, "comment": {"comments": []}}}

    monkeypatch.setattr(d, "api", api)
    assert d.siguiente_ticket()["clave"] == "ARQ-29"
    assert "ARQ-27←ARQ-17" in capsys.readouterr().out


def test_claves_citadas_como_dependencia():
    txt = "Depende de CONV-14.\nVer también ARQ-5 (contexto)\nbloqueado por ARQ-7 y BOLO-1"
    assert d.claves_citadas_como_dependencia(txt, "BOLO-1") == ["CONV-14", "ARQ-7"]


def test_claves_citadas_ignora_menciones_contextuales_y_epica():
    casos = [
        ("ARQ-152", "BOLO-167: borró la rama remota un minuto después de que Jaime empujara el cambio."),
        ("BOLO-145", "Épica BOLO-143. Depende de Venta 1."),
        ("BOLO-153", "Épica BOLO-143. Depende de Venta 1."),
    ]
    for ticket, descripcion in casos:
        assert d.claves_citadas_como_dependencia(descripcion) == [], ticket


def test_claves_citadas_extrae_solo_dependencias_inmediatas_y_listas():
    txt = "Depende de BOLO-144.\n"
    txt += "bloqueado por ARQ-17 y ARQ-18.\n"
    txt += "Depends on CONV-14.\n"
    txt += "Después de BOLO-20, se documentó ARQ-999.\n"
    txt += "requires CONV-15, CONV-16.\n"
    txt += "La épica BOLO-143 se cita antes: requiere CONV-15."
    assert d.claves_citadas_como_dependencia(txt) == [
        "BOLO-144", "ARQ-17", "ARQ-18", "CONV-14", "BOLO-20", "CONV-15", "CONV-16",
    ]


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
    def api(metodo, ruta, cuerpo=None, params=None, **_):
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
    assert "BOLO-157←ARQ-9" in capsys.readouterr().out


def test_siguiente_ticket_ignora_epica_padre_citada_en_descripcion(monkeypatch):
    llamadas = []

    def api(metodo, ruta, cuerpo=None, params=None, **_):
        llamadas.append(ruta)
        if ruta.endswith("/search/jql"):
            return {"issues": [{"key": "BOLO-145", "fields": {
                "parent": {"key": "BOLO-143"}, "labels": ["talla-s"],
                "description": "Épica BOLO-143. Depende de Venta 1."}}]}
        if ruta.endswith("/BOLO-143"):
            return {"fields": {"status": {"statusCategory": {"key": "new"}}}}
        return {"fields": {"summary": "x", "issuetype": {"name": "Tarea"},
                            "comment": {"comments": []}}}

    monkeypatch.setattr(d, "api", api)
    assert d.siguiente_ticket()["clave"] == "BOLO-145"
    assert not any(ruta.endswith("/BOLO-143") for ruta in llamadas)


# ARQ-142: ventanas reales de /usage
def _cuota(**kw):
    base = {"origen": "claude-code"}
    base.update(kw)
    return base


def test_ventanas_reales_usa_el_reinicio_de_claude_code():
    ahora = dt.datetime(2026, 12, 11, 16, 30)
    cuota = _cuota(reinicio_sesion_ts=dt.datetime(2026, 12, 11, 19, 0).timestamp(),
                   reinicio_semana_ts=dt.datetime(2026, 12, 18, 16, 0).timestamp())
    v = d.ventanas_reales(cuota, ahora)
    assert v["inicio_5h"] == dt.datetime(2026, 12, 11, 14, 0)
    assert v["inicio_semana"] == dt.datetime(2026, 12, 11, 16, 0)


def test_ventanas_reales_ignora_datos_manuales_caducados_o_absurdos():
    ahora = dt.datetime(2026, 12, 11, 16, 30)
    futuro = dt.datetime(2026, 12, 11, 19, 0).timestamp()
    assert d.ventanas_reales(None, ahora) == {}
    assert d.ventanas_reales({"origen": "manual", "reinicio_sesion_ts": futuro}, ahora) == {}
    assert d.ventanas_reales(_cuota(reinicio_sesion_ts=dt.datetime(2026, 12, 11, 15, 0).timestamp()), ahora) == {}  # ya pasó
    assert d.ventanas_reales(_cuota(reinicio_sesion_ts=dt.datetime(2026, 12, 12, 19, 0).timestamp()), ahora) == {}  # >5 h: no es una sesión
    assert d.ventanas_reales(_cuota(reinicio_sesion_ts="x", reinicio_semana_ts=True), ahora) == {}


def test_presupuesto_cuenta_desde_el_inicio_real_del_bloque():
    ahora = dt.datetime(2026, 12, 11, 16, 30)
    registros = [{"inicio": "2026-12-11T12:30:00", "coste": 3.0}, {"inicio": "2026-12-11T15:00:00", "coste": 0.5}]
    p = d.Presupuesto(reinicio=(0, 0))
    assert "5 h 3.50/4.00" in d.estado_presupuesto(registros, ahora, p)           # móvil: desde las 11:30
    real = d.replace(p, inicio_5h=dt.datetime(2026, 12, 11, 14, 0))
    assert "5 h 0.50/4.00" in d.estado_presupuesto(registros, ahora, real)         # bloque real: desde las 14:00
