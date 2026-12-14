"""ARQ-97: señales de producción y rollback (sin red ni procesos reales)."""
import datetime as dt
import io
import json
import subprocess
import urllib.error
from types import SimpleNamespace

import pytest

import despachador as d
import senales as s

enganche_real = d.comprobar_produccion  # antes de que conftest lo neutralice
AHORA = dt.datetime(2026, 12, 14, 12, tzinfo=dt.timezone.utc)


class JiraFalso:
    def __init__(self, falla_busqueda=False):
        self.creados, self.falla = [], falla_busqueda

    def __call__(self, metodo, ruta, cuerpo=None, params=None):
        if metodo == "GET":
            if self.falla:
                raise OSError("sin Jira")
            etiqueta = params["jql"].split('labels = "')[1].split('"')[0]
            return {"issues": [{"key": k} for k, f in self.creados if etiqueta in f["labels"]]}
        clave = f"ARQ-{len(self.creados) + 900}"
        self.creados.append((clave, cuerpo["fields"]))
        return {"key": clave}


class Respuesta(io.BytesIO):
    def __init__(self, cuerpo=b"hola", status=200):
        super().__init__(cuerpo)
        self.status = status


def abrir_con(resultado):
    def abrir(req, timeout=None):
        if isinstance(resultado, Exception):
            raise resultado
        return Respuesta(*resultado)
    return abrir


ERROR_500 = urllib.error.HTTPError("u", 500, "x", {}, io.BytesIO())  # con fp None falla en 3.9


def senal(mensaje="fallo 1"):
    return {"proyecto": "ARQ", "origen": "scraper", "mensaje": mensaje, "evidencia": "e"}


def test_firma_estable():
    a = s.firma("ARQ", "x", "Error 500 el 2026-12-14T10:00:00Z id deadbeef12")
    assert a == s.firma("ARQ", "x", "Error 502 el 2027-01-01T09:30:11Z id 0a1b2c3d4e")
    assert a != s.firma("ARQ", "x", "otra cosa")


def test_sanear():
    secretos = ["abc123secreto", "ana@example.com", "ghp_" + "a1" * 18]
    limpio = s.sanear("token=%s %s %s " % tuple(secretos) + "z " * 3000)
    assert not any(x in limpio for x in secretos)
    assert len(limpio) <= 2000


def test_no_duplica_y_respeta_tope(monkeypatch):
    monkeypatch.setenv("SENALES_TOPE_DIA", "2")
    jira = JiraFalso()
    uno = s.abrir_ticket(senal("a"), jira, ["ARQ"])
    assert s.abrir_ticket(senal("a"), jira, ["ARQ"]) == uno
    assert s.abrir_ticket(senal("b"), jira, ["ARQ"])
    assert s.abrir_ticket(senal("c"), jira, ["ARQ"]) is None
    assert len(jira.creados) == 2


def test_busqueda_fallida_no_crea():
    jira = JiraFalso(falla_busqueda=True)
    assert s.abrir_ticket(senal(), jira, ["ARQ"]) is None
    assert jira.creados == []


@pytest.mark.parametrize("resultado,esperado", [
    ((b"hola",), "ok"), ((b"",), "fallo"), (ERROR_500, "fallo"),
    (urllib.error.URLError("sin red"), "inconcluso")])
def test_humo(resultado, esperado):
    assert s.humo("https://x", abrir=abrir_con(resultado), dormir=lambda _: None)[0] == esperado


@pytest.mark.parametrize("codigo", [0, 1])
def test_criterio_de_aceptacion(codigo, tmp_path):
    jira, comentarios, ordenes = JiraFalso(), [], []

    def ejecutar(orden, **kw):
        ordenes.append(orden)
        return SimpleNamespace(returncode=codigo, stdout="", stderr="boom")

    def tras():
        return s.tras_despliegue("ARQ-1", "https://x", tmp_path, "w", "1.2.3", api=jira,
                                 comentar=lambda k, x: comentarios.append((k, x)), proyectos=["ARQ"],
                                 abrir=abrir_con(ERROR_500), ejecutar=ejecutar, dormir=lambda _: None)

    assert tras()[0] == "fallo"
    assert len(ordenes) == 1 and "rollback" in ordenes[0] and "--name" in ordenes[0]
    assert len(jira.creados) == 1
    assert comentarios[0][0] == "ARQ-1" and "ARQ-900" in comentarios[0][1] and "main" in comentarios[0][1]
    assert ("rollback manual" in comentarios[0][1]) == bool(codigo)
    tras()
    assert len(jira.creados) == 1


def _preparar_enganche(monkeypatch, estado):
    llamadas, avisos = [], []
    monkeypatch.setattr(s, "tras_despliegue", lambda *a, **k: llamadas.append(a) or (estado, "d"))
    monkeypatch.setattr(d, "comentar_info", lambda *a: avisos.append(a))
    monkeypatch.setitem(d.TODOS_LOS_PROYECTOS, "ARQ", d.Proyecto("ARQ", d.RAIZ_DESPACHADOR, "https://x"))
    return llamadas, avisos


def test_enganche(monkeypatch, tmp_path):
    llamadas, avisos = _preparar_enganche(monkeypatch, "fallo")
    with pytest.raises(d.ErrorPublicacion):
        enganche_real({"clave": "ARQ-1"}, tmp_path, "1.0.0", "cloudflare")
    for modo in ("ninguna", "script"):
        enganche_real({"clave": "ARQ-1"}, tmp_path, "1.0.0", modo)
    assert len(llamadas) == 1 and not avisos


def test_enganche_inconcluso_avisa(monkeypatch, tmp_path):
    _, avisos = _preparar_enganche(monkeypatch, "inconcluso")
    enganche_real({"clave": "ARQ-1"}, tmp_path, "1.0.0", "auto")
    assert avisos[0][0] == "ARQ-1"


def test_buzon_bloqueado_y_conserva_lo_no_atendido(monkeypatch, tmp_path):
    monkeypatch.setenv("SENALES_TOPE_DIA", "1")
    buzon = tmp_path / "senales.jsonl"
    buzon.write_text("\n".join([json.dumps(senal("a")), json.dumps(senal("b")), "basura"]) + "\n")
    jira = JiraFalso()
    s.revisar(["ARQ"], {}, tmp_path, api=jira, env={}, ahora=AHORA)
    assert len(jira.creados) == 1 and "bloqueado" in jira.creados[0][1]["labels"]
    assert [json.loads(x)["mensaje"] for x in buzon.read_text().splitlines()] == ["b"]
    monkeypatch.setenv("SENALES_TOPE_DIA", "5")
    s.revisar(["ARQ"], {}, tmp_path, api=jira, env={}, ahora=AHORA + dt.timedelta(minutes=10))
    assert len(jira.creados) == 1  # como mucho una vez por hora


def test_analytics(tmp_path):
    filas = [{"dimensions": {"scriptName": w, "status": "scriptThrewException"}, "sum": {"errors": n}}
             for w, n in (("web", 4), ("ajeno", 2), ("web", 0))]
    cuerpo = json.dumps({"data": {"viewer": {"accounts": [{"workersInvocationsAdaptive": filas}]}}}).encode()
    jira = JiraFalso()
    env = {"CLOUDFLARE_API_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "c"}
    s.revisar(["ARQ"], {"web": "ARQ"}, tmp_path, api=jira, env=env, ahora=AHORA, abrir=abrir_con((cuerpo,)))
    assert len(jira.creados) == 1 and "bloqueado" not in jira.creados[0][1]["labels"]


def test_humo_429_es_inconcluso_y_firma_admite_surrogates():
    import urllib.error

    import senales

    def limitado(*a, **k):
        raise urllib.error.HTTPError("https://x", 429, "limit", {}, None)

    assert senales.humo("https://x", abrir=limitado, dormir=lambda _: None)[0] == "inconcluso"
    assert senales.firma("ARQ", "scraper", "\ud800")


def gh_falso(conclusion, ordenes):
    def ejecutar(orden, **kw):
        ordenes.append(orden)
        salida = json.dumps([{"databaseId": 7, "conclusion": conclusion, "url": "u",
                              "updatedAt": "2026-12-14T10:00:00Z"}])
        return subprocess.CompletedProcess(orden, 0, salida, "")
    return ejecutar


def test_fallo_del_scraper_genera_senal(tmp_path):
    repos = {"BOLO": tmp_path}
    [senal_] = s.fallos_scraper(repos, ejecutar=gh_falso("failure", []))
    assert (senal_["proyecto"], senal_["origen"]) == ("BOLO", "scraper")
    assert s.fallos_scraper(repos, ejecutar=gh_falso("success", [])) == []


def test_humo_tras_publicar_a_mano_una_sola_vez(tmp_path):
    ordenes, jira = [], JiraFalso()
    for _ in range(2):
        s.humo_manual("ARQ", "https://x", tmp_path, tmp_path, "w", tmp_path, api=jira,
                            proyectos=["ARQ"], ahora=dt.datetime(2026, 12, 14, 11, tzinfo=dt.timezone.utc),
                            abrir=abrir_con(ERROR_500), ejecutar=gh_falso("success", ordenes),
                            dormir=lambda _: None)
    assert sum("rollback" in o for o in ordenes) == 1
