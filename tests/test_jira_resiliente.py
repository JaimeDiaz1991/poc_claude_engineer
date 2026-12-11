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


def test_reclamar_seguro_devuelve_el_ticket():
    t = {"clave": "ARQ-1"}
    with mock.patch.object(d, "reclamar", side_effect=RuntimeError("Falló jira issue move")), \
            mock.patch.object(d, "jira") as jira:
        assert d.reclamar_seguro(t) is False
    jira.assert_called_once_with("issue", "move", "ARQ-1", d.T_POR_HACER)


def _comentario(horas_atras, ahora):
    f = (ahora - dt.timedelta(hours=horas_atras)).strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    cuerpo = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": "🤖 El equipo de agentes toma este ticket (x)."}]}]}
    return {"created": f, "body": cuerpo}


def _recolectar(horas, pr):
    ahora = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
    mover, etiquetar, coment = mock.Mock(), mock.Mock(), mock.Mock()
    r = d.recoger_huerfanos(ahora, buscar=lambda: [{"key": "ARQ-9"}],
                            comentarios=lambda k: [_comentario(horas, ahora)], pr_de=lambda k: pr,
                            mover=mover, etiquetar=etiquetar, comentar_fn=coment)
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
