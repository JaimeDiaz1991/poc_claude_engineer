"""ARQ-162: Jira resiliente (reintentos) y recuperación de tickets «En curso» huérfanos."""
import datetime as dt
import io
import subprocess
import sys
import urllib.error
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402


def http(codigo):
    return urllib.error.HTTPError("u", codigo, "x", {}, io.BytesIO(b""))


def test_reintenta_503_y_luego_exito():
    llamadas, dormidas = [], []

    def fn():
        llamadas.append(1)
        if len(llamadas) == 1:
            raise http(503)
        return "ok"
    assert d.con_reintentos(fn, (5, 15, 45), dormidas.append) == "ok"
    assert dormidas == [5]


def test_tres_fallos_esperas_5_15_45_y_luego_lanza():
    dormidas = []
    with pytest.raises(urllib.error.HTTPError):
        d.con_reintentos(mock.Mock(side_effect=http(503)), (5, 15, 45), dormidas.append)
    assert dormidas == [5, 15, 45]


@pytest.mark.parametrize("e", [http(500), http(429), urllib.error.URLError("dns"), TimeoutError(),
                               subprocess.TimeoutExpired("jira", 120), RuntimeError("Falló: 503 Service Unavailable")])
def test_transitorios(e):
    assert d.es_transitorio(e)


@pytest.mark.parametrize("e", [http(400), http(404), http(403), RuntimeError("Falló: 404 not found")])
def test_4xx_no_se_reintenta(e):
    dormidas = []
    fn = mock.Mock(side_effect=e)
    with pytest.raises(type(e)):
        d.con_reintentos(fn, (5, 15, 45), dormidas.append)
    assert fn.call_count == 1 and dormidas == []


def test_jira_cli_reintenta_timeout():
    with mock.patch.object(d, "sh", side_effect=[subprocess.TimeoutExpired("jira", 120), "hecho"]) as sh:
        assert d.jira("me", esperas=(0,), dormir=lambda s: None) == "hecho"
    assert sh.call_count == 2


def test_comentar_usa_la_api_rest():
    with mock.patch.object(d, "api") as api:
        d.comentar("ARQ-1", "hola\nmundo")
    metodo, ruta, cuerpo = api.call_args.args
    assert (metodo, ruta) == ("POST", "/rest/api/3/issue/ARQ-1/comment")
    assert len(cuerpo["body"]["content"]) == 2


def test_comentario_informativo_fallido_no_bloquea():
    with mock.patch.object(d, "comentar", side_effect=http(503)):
        d.comentar_info("ARQ-1", "x")  # no lanza


def _estado_jira(nombre, asignado="cuenta-factoria"):
    return {"fields": {
        "status": {"name": nombre},
        "assignee": {"accountId": asignado},
    }}


@pytest.mark.parametrize(("estado", "prueba", "reintenta", "reclama", "esperas", "ids"), [
    (_estado_jira("In Progress"), True, False, True, (0,), ("12", "12")),
    (_estado_jira("En curso"), True, False, True, (), ("12", "12")),
    (_estado_jira("En curso"), False, False, False, (0,), ("12", "12")),
    (_estado_jira("To Do"), False, True, True, (0,), ("12", "12")),
    (_estado_jira("To Do"), False, False, False, (0,), ("12", "14")),
    (_estado_jira("To Do"), False, False, False, (0,), ("12", None)),
    (_estado_jira("In Review"), False, False, False, (0,), ("12", "12")),
    (_estado_jira("In Progress", "otra-cuenta"), True, False, False, (0,), ("12", "12")),
    (_estado_jira("To Do", "otra-cuenta"), False, False, False, (0,), ("12", "12")),
    (urllib.error.URLError("Jira inaccesible"), False, False, False, (0, 0, 0), ("12", "12")),
])
def test_reclamar_seguro_consulta_antes_de_repetir_transicion(
    monkeypatch, estado, prueba, reintenta, reclama, esperas, ids,
):
    clave = "ARQ-503"
    lecturas = iter([_estado_jira("Tareas por hacer"), _estado_jira("To Do"), estado])
    intentos = []
    historial = iter(ids)

    def api(metodo, ruta, cuerpo=None, **kw):
        if metodo == "POST":
            assert ruta == f"/rest/api/3/issue/{clave}/transitions"
            assert kw["esperas"] == ()
            assert cuerpo["transition"] == {"id": "42"}
            marca = cuerpo["historyMetadata"]["extraData"]["reclamo"]
            assert cuerpo["historyMetadata"]["type"] == "agentes-lab:reclamo"
            assert "update" not in cuerpo
            intentos.append(marca)
            if len(intentos) == 1:
                raise TimeoutError("respuesta de Jira perdida")
            return None
        assert metodo == "GET"
        if ruta == "/rest/api/3/myself":
            return {"accountId": "cuenta-factoria"}
        if ruta.endswith("/transitions"):
            return {"transitions": [{"name": "En curso", "id": "42", "to": {"name": "En curso"}}]}
        if ruta.endswith("/changelog"):
            return {"isLast": True, "values": [{
                "id": next(historial), "items": [{"field": "status", "toString": "To Do"}],
            }]}
        assert ruta == f"/rest/api/3/issue/{clave}"
        valor = next(lecturas)
        if isinstance(valor, Exception):
            raise valor
        return valor

    monkeypatch.setattr(d, "jira", mock.Mock(side_effect=["cuenta-factoria", ""]))
    monkeypatch.setattr(d, "api", api)
    monkeypatch.setattr(d, "_marca_en_historial", lambda k, a, m: prueba and m == intentos[0])
    monkeypatch.setattr(d, "ESPERAS_JIRA", esperas)
    assert d.reclamar_seguro({"clave": clave}) is reclama
    assert len(intentos) == (2 if reintenta else 1)
    assert len(set(intentos)) == 1
    assert d.jira.call_count == 2


def test_reclamar_seguro_no_reclama_candidata_desactualizada(monkeypatch):
    monkeypatch.setattr(d, "api", lambda *a, **kw: _estado_jira("Done"))
    jira = mock.Mock()
    monkeypatch.setattr(d, "jira", jira)
    assert not d.reclamar_seguro({"clave": "ARQ-1"})
    jira.assert_not_called()


def _comentario(horas_atras, ahora):
    f = (ahora - dt.timedelta(hours=horas_atras)).strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    cuerpo = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": "🤖 El equipo de agentes toma este ticket (x)."}]}]}
    return {"created": f, "body": cuerpo, "author": {"accountId": "cuenta-factoria"}}


def _recolectar(horas, pr):
    ahora = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
    mover, etiquetar, coment = mock.Mock(), mock.Mock(), mock.Mock()
    comentario = _comentario(horas, ahora)
    r = d.recoger_huerfanos(
        ahora, buscar=lambda: [{"key": "ARQ-9"}], comentarios=lambda k: [comentario],
        historial=lambda k, c: {"created": comentario["created"]}, cuenta="cuenta-factoria",
        pr_de=lambda k: pr, mover=mover, etiquetar=etiquetar, comentar_fn=coment, vigente=lambda *a: True,
    )
    return r, mover, etiquetar, coment


def test_huerfano_se_devuelve():
    r, mover, etiquetar, coment = _recolectar(4, None)
    assert r == ["ARQ-9"]
    mover.assert_called_once_with("ARQ-9")
    etiquetar.assert_called_once_with("ARQ-9")
    assert "Recuperado: la ejecución anterior se interrumpió" in coment.call_args.args[1]


def test_huerfano_con_pr_no_se_mueve():
    r, mover, etiquetar, coment = _recolectar(4, "https://github.com/x/pull/1")
    assert r == ["ARQ-9"]
    mover.assert_not_called()
    etiquetar.assert_called_once_with("ARQ-9")
    assert "pull/1" in coment.call_args.args[1]


def test_ticket_reciente_no_se_toca():
    r, mover, etiquetar, coment = _recolectar(1, None)
    assert r == [] and not mover.called and not etiquetar.called


@pytest.mark.parametrize(("modo", "asignado", "recupera"), [
    ("moderno-sin-comentario", "cuenta-factoria", True),
    ("moderno-marca-invalida", "cuenta-factoria", False),
    ("moderno-reasignado", "cuenta-factoria", False),
    ("moderno-sin-comentario", "otra-cuenta", False),
    ("legado", "cuenta-factoria", True),
    ("legado-posterior-al-comentario", "cuenta-factoria", False),
    ("legado", "otra-cuenta", False),
])
def test_recolector_exige_que_el_reclamo_siga_vigente(monkeypatch, modo, asignado, recupera):
    ahora = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
    transicion = {
        "id": "42",
        "author": {"accountId": "cuenta-factoria"},
        "created": ("2026-12-11T08:05:00.000+0000" if modo == "legado-posterior-al-comentario"
                    else "2026-12-11T07:59:59.000+0000"),
        "items": [{"field": "status", "fromString": "To Do", "toString": "In Progress"}],
    }
    if modo.startswith("moderno-"):
        transicion["historyMetadata"] = {
            "type": "agentes-lab:reclamo",
            "extraData": {"reclamo": "sin-uuid" if modo == "moderno-marca-invalida" else "a" * 32},
        }
    cambios = [transicion]
    if modo == "moderno-reasignado":
        cambios.append({"items": [{"field": "assignee"}]})

    def api(metodo, ruta, **kw):
        if ruta.endswith("/changelog"):
            return {"isLast": True, "values": cambios}
        return _estado_jira("In Progress", asignado)

    monkeypatch.setattr(d, "api", api)
    mover, etiquetar = mock.Mock(), mock.Mock()
    comentarios = mock.Mock(return_value=[_comentario(4, ahora)] if modo.startswith("legado") else [])
    result = d.recoger_huerfanos(
        ahora, buscar=lambda: [{"key": "ARQ-9"}], comentarios=comentarios,
        cuenta="cuenta-factoria", pr_de=lambda k: None, mover=mover, etiquetar=etiquetar,
        comentar_fn=mock.Mock(),
    )
    assert result == (["ARQ-9"] if recupera else [])
    assert mover.called == etiquetar.called == recupera
    if modo.startswith("moderno-"):
        comentarios.assert_not_called()


def test_clave_con_numero_5xx_en_un_404_no_se_reintenta():
    e = RuntimeError("Falló `jira issue move ARQ-503…` (código 1):\nerror 404 not found")
    assert not d.es_transitorio(e)
    assert d.es_transitorio(RuntimeError("Falló `jira issue move ARQ-404…` (código 1):\n503 Service Unavailable"))


def test_recolector_jql_usa_estado_en_ingles():
    llamadas = []

    def falso_api(metodo, ruta, **kw):
        llamadas.append(kw.get("params", {}))
        return {"issues": []}

    with mock.patch.object(d, "api", falso_api):
        d.recoger_huerfanos(dt.datetime.now(dt.timezone.utc))
    jql = llamadas[0]["jql"]
    assert 'status = "In Progress"' in jql
    assert "En curso" not in jql


def test_lee_cambio_de_titularidad_anterior_a_la_ultima_pagina(monkeypatch):
    cambio = {"id": "8", "items": [{"field": "status"}]}
    modificaciones = [{"items": [{"field": "summary"}]}] * 100
    modificaciones[7] = cambio
    inicios = []

    def api(metodo, ruta, params):
        inicio = params.get("startAt", 0)
        inicios.append(inicio)
        return {
            "total": len(modificaciones),
            "startAt": inicio,
            "isLast": inicio == 50,
            "values": modificaciones[inicio:inicio + 50],
        }

    monkeypatch.setattr(d, "api", api)
    assert d._ultimo_cambio_titularidad("ARQ-299") == cambio
    assert inicios == [0, 50, 0]
