"""ARQ-339: aprobar y fusionar desde la Oficina, con gh y osascript simulados."""
import http.client
import json
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

import acciones_oficina as ao
import oficina

SHA, OTRO = "a" * 40, "b" * 40
PROYECTOS = {k: SimpleNamespace(clave=k, repo=Path("/repos") / k, checks=("tests",)) for k in ("ARQ", "BOLO")}
REGLAS = [{"type": "required_status_checks", "parameters": {"required_status_checks": [
    {"context": "tests"}, {"context": "revision-claude"}]}}]


def _check(nombre, fin="SUCCESS", estado="COMPLETED"):
    return {"name": nombre, "workflowName": {"tests": "Tests", "revision-claude": "Revisión Claude"}.get(nombre, ""),
            "status": estado, "conclusion": fin, "startedAt": "2026-12-25T10:00:00Z"}


def _pr(clave="ARQ-1", numero=12, **cambios):
    return {"number": numero, "url": f"https://github.com/yo/repo/pull/{numero}", "title": f"{clave}: título",
            "state": "OPEN", "isDraft": False, "headRefName": f"{clave}-algo", "headRefOid": SHA,
            "baseRefName": "main", "isCrossRepository": False, "mergeable": "MERGEABLE", "reviewDecision": "",
            "labels": [{"name": "revision-humana"}, {"name": "riesgo-alto"}], "reviews": [],
            "additions": 10, "deletions": 2, "changedFiles": 3, "mergeStateStatus": "CLEAN",
            "statusCheckRollup": [_check("tests"), _check("revision-claude")], **cambios}


class Mac:
    """gh y osascript de mentira: guarda las órdenes y contesta con `pr` y `dialogo`."""

    def __init__(self, pr=None, dialogo=(0, "Fusionar", "")):
        self.pr, self.dialogo, self.ordenes = pr or _pr(), dialogo, []
        self.fusion, self.reglas, self.al_confirmar = (0, "", ""), (0, json.dumps(REGLAS), ""), lambda: None

    def __call__(self, *orden, cwd=None, timeout=None):
        self.ordenes.append((orden, cwd))
        if orden[0] == "osascript":
            self.al_confirmar()
            if isinstance(self.dialogo, Exception):
                raise self.dialogo
            return self.dialogo
        if orden[:2] == ("gh", "api"):
            return self.reglas
        if orden[:3] == ("gh", "pr", "merge"):
            return self.fusion
        if orden[:3] == ("gh", "pr", "list"):
            return 0, json.dumps([self.pr]), ""
        assert orden[:3] == ("gh", "pr", "view"), orden
        return 0, json.dumps(self.pr), ""

    def de(self, *inicio):
        return [o for o, _ in self.ordenes if o[:len(inicio)] == inicio]


@pytest.fixture(autouse=True)
def cache_limpia(monkeypatch):
    monkeypatch.setattr(ao, "_cache", {"t": 0.0, "datos": {}})


@pytest.fixture
def libro(tmp_path):
    return tmp_path / "logs" / "acciones-humanas.jsonl"


def _lineas(libro):
    return [json.loads(x) for x in libro.read_text(encoding="utf-8").splitlines()]


def _fusionar(mac, libro, clave="ARQ-1", numero=12, commit=SHA):
    return ao.fusionar(clave, numero, commit, libro, PROYECTOS, mac)


@pytest.mark.parametrize("clave", ["ARQ-1", "BOLO-7"])
def test_fusiona_con_el_commit_visto_y_sin_saltarse_nada(libro, clave):
    mac = Mac(_pr(clave))
    estado, res = _fusionar(mac, libro, clave)
    assert estado == 200 and "próxima pasada" in res["mensaje"] and clave in res["mensaje"]
    assert mac.de("gh", "pr", "merge") == [("gh", "pr", "merge", "https://github.com/yo/repo/pull/12",
                                            "--squash", "--match-head-commit", SHA)]
    assert {cwd for o, cwd in mac.ordenes if o[0] == "gh"} == {Path("/repos") / clave.split("-")[0]}
    assert [x["resultado"] for x in _lineas(libro)] == ["iniciado", "fusionado"]
    linea = _lineas(libro)[-1]
    assert linea.pop("fecha")
    assert linea == {"accion": "fusionar", "clave": clave, "pr": 12, "commit": SHA, "resultado": "fusionado"}


CASOS = {
    "commit cambiado": ({"headRefOid": OTRO}, "commit nuevo"),
    "cerrado": ({"state": "CLOSED"}, "ya no está abierto"),
    "otra base": ({"baseRefName": "dev"}, "contra main"),
    "otro ticket": ({"headRefName": "ARQ-12-algo"}, "rama de ARQ-1"),
    "fork": ({"isCrossRepository": True}, "propio repositorio"),
    "sin etiqueta": ({"labels": []}, "revision-humana"),
    "borrador": ({"isDraft": True}, "borrador"),
    "conflicto": ({"mergeable": "CONFLICTING"}, "conflicto"),
    "bloqueado por otra regla": ({"mergeStateStatus": "BLOCKED"}, "reglas de main"),
    "calculando": ({"mergeable": "UNKNOWN"}, "calculando"),
    "check rojo": ({"statusCheckRollup": [_check("tests", "FAILURE"), _check("revision-claude")]}, "rojo: tests"),
    "check en marcha": ({"statusCheckRollup": [_check("tests", "", "IN_PROGRESS"), _check("revision-claude")]},
                        "falta tests"),
    "check que solo exige la ruleset": ({"statusCheckRollup": [_check("tests")]}, "falta revision-claude"),
    "cambios pedidos": ({"reviewDecision": "CHANGES_REQUESTED"}, "pedido cambios"),
    "cambios pedidos sin decisión": ({"reviews": [{"state": "CHANGES_REQUESTED", "author": {"login": "bot"},
                                                   "commit": {"oid": SHA}, "submittedAt": "2026-12-25T10:00:00Z"}]},
                                     "pedido cambios"),
}


@pytest.mark.parametrize("cambios, motivo", CASOS.values(), ids=CASOS)
def test_si_no_esta_listo_responde_409_sin_preguntar_ni_fusionar(libro, cambios, motivo):
    mac = Mac(_pr(**cambios))
    estado, res = _fusionar(mac, libro)
    assert estado == 409 and motivo in res["error"]
    assert not mac.de("osascript") and not mac.de("gh", "pr", "merge")
    assert motivo in _lineas(libro)[-1]["resultado"]


@pytest.mark.parametrize("dialogo", [(1, "", "User canceled. (-128)"), (0, "caducado", ""), (0, "", ""),
                                     (124, "", "timeout")])
def test_sin_confirmar_no_fusiona(libro, dialogo):
    mac = Mac(dialogo=dialogo)
    estado, res = _fusionar(mac, libro)
    assert estado == 409 and "Sin confirmar" in res["error"] and not mac.de("gh", "pr", "merge")


def test_un_pr_que_no_esta_entre_los_abiertos_no_se_consulta(libro):
    mac = Mac(_pr(numero=13))
    estado, res = _fusionar(mac, libro, numero=12)
    assert estado == 409 and "ya no está abierto" in res["error"] and not mac.de("gh", "pr", "view")


def test_sin_osascript_no_fusiona(libro):
    mac = Mac(dialogo=FileNotFoundError("osascript"))
    assert _fusionar(mac, libro)[0] == 503 and not mac.de("gh", "pr", "merge")


def test_se_vuelve_a_comprobar_tras_confirmar(libro):
    mac = Mac()
    mac.al_confirmar = lambda: mac.pr.update(statusCheckRollup=[_check("tests", "FAILURE")])
    estado, res = _fusionar(mac, libro)
    assert estado == 409 and "tests" in res["error"] and not mac.de("gh", "pr", "merge")


def test_si_sube_el_riesgo_mientras_confirma_no_fusiona(libro):
    mac = Mac(_pr(labels=[{"name": "revision-humana"}, {"name": "riesgo-medio"}]))
    mac.al_confirmar = lambda: mac.pr.update(labels=[{"name": "revision-humana"}, {"name": "riesgo-alto"}])
    estado, res = _fusionar(mac, libro)
    assert estado == 409 and "riesgo" in res["error"] and not mac.de("gh", "pr", "merge")


def test_fusion_sin_respuesta_no_se_da_por_rechazada(libro):
    mac = Mac()
    mac.fusion = (124, "", "timeout")
    estado, res = _fusionar(mac, libro)
    assert estado == 502 and "a tiempo" in res["error"]


def test_el_titulo_va_como_argumento_y_en_una_linea(libro):
    malo = 'ARQ-1: "comillas" & (do shell script "x")\nRiesgo: bajo\u202e'
    mac = Mac(_pr(title=malo))
    assert _fusionar(mac, libro)[0] == 200
    (_, opcion, guion, mensaje, _), = mac.de("osascript")
    assert opcion == "-e" and guion == ao.DIALOGO and "comillas" not in guion
    assert '"comillas" & (do shell script "x") Riesgo: bajo\nRiesgo: alto' in mensaje and "\u202e" not in mensaje
    assert mensaje.startswith("Proyecto ARQ") and "PR 12" in mensaje and SHA[:7] in mensaje


def test_el_dialogo_cancela_por_defecto_y_caduca():
    assert 'default button "Cancelar"' in ao.DIALOGO and "giving up after 60" in ao.DIALOGO


def test_segundo_clic_no_repite_la_accion(libro):
    mac, segundo = Mac(), []
    mac.al_confirmar = lambda: segundo.append(_fusionar(mac, libro))
    assert _fusionar(mac, libro)[0] == 200
    assert segundo[0][0] == 409 and "en curso" in segundo[0][1]["error"]
    assert len(mac.de("osascript")) == len(mac.de("gh", "pr", "merge")) == 1
    assert len(_lineas(libro)) == 4 and "ARQ-1, PR 12" in segundo[0][1]["error"]
    assert _fusionar(mac, libro)[0] == 200  # el cerrojo se suelta


def test_fusion_rechazada_por_github(libro):
    mac = Mac()
    mac.fusion = (1, "", "secreto ghp_xxx")
    estado, res = _fusionar(mac, libro)
    assert estado == 502 and "ghp_" not in json.dumps(res) + libro.read_text(encoding="utf-8")


def test_corte_despues_de_fusionar_cuenta_como_fusionado(libro):
    mac = Mac()
    mac.fusion = (124, "", "timeout")
    original = mac.__call__

    def ejecutar(*orden, **k):
        if orden[:3] == ("gh", "pr", "merge"):
            mac.pr["state"] = "MERGED"
        return original(*orden, **k)
    assert ao.fusionar("ARQ-1", 12, SHA, libro, PROYECTOS, ejecutar)[0] == 200


def test_sin_registro_no_se_actua(tmp_path):
    (tmp_path / "logs").write_text("no es una carpeta")
    mac = Mac()
    assert _fusionar(mac, tmp_path / "logs" / "a.jsonl")[0] == 500 and not mac.ordenes


def test_error_inesperado_queda_registrado_y_suelta_el_cerrojo(libro):
    mac = Mac(dialogo=RuntimeError("raro"))
    assert _fusionar(mac, libro)[0] == 500
    assert _lineas(libro)[-1]["resultado"] == "error"
    assert not ao._accion.locked()


def test_reglas_ilegibles_no_dan_por_bueno_el_pr(libro):
    mac = Mac()
    mac.reglas = (1, "", "gh: Bad Gateway (HTTP 502)")
    assert _fusionar(mac, libro)[0] == 502 and not mac.de("osascript")
    mac.reglas = (1, "", "gh: API rate limit exceeded (HTTP 403)")  # no es «sin ruleset»
    assert _fusionar(mac, libro)[0] == 502 and not mac.de("osascript")
    mac.reglas = (1, "", "gh: Upgrade to GitHub Pro (HTTP 403)")  # sin ruleset: los checks de la configuración
    assert _fusionar(mac, libro)[0] == 200


def _situacion(claves, mac):
    ao.situacion(claves, PROYECTOS, mac)
    limite = time.monotonic() + 5
    while ao._refresco.locked():
        assert time.monotonic() < limite
        time.sleep(0.01)
    return ao.situacion(claves, PROYECTOS, mac)


def test_situacion_se_cachea_y_trae_lo_que_ensena_la_pagina():
    mac = Mac()
    x = _situacion({"ARQ-1"}, mac)["ARQ-1"]
    assert x == {"numero": 12, "url": "https://github.com/yo/repo/pull/12", "titulo": "ARQ-1: título", "commit": SHA,
                 "riesgo": "alto", "mas": 10, "menos": 2, "ficheros": 3,
                 "situacion": "listo", "texto": "Listo para fusionar"}
    antes = len(mac.ordenes)
    _situacion({"ARQ-1"}, mac)
    assert len(mac.ordenes) == antes
    ao._cache["t"] -= 61
    _situacion({"ARQ-1"}, mac)
    assert len(mac.ordenes) > antes


def test_situacion_sin_github_lo_dice():
    assert _situacion({"ARQ-1"}, lambda *a, **k: (1, "", "sin red"))["ARQ-1"]["texto"] == "No se pudo consultar GitHub"
    assert ao.situacion(set()) == {}


@pytest.fixture
def servidor(monkeypatch, tmp_path):
    monkeypatch.setattr(oficina, "ACCIONES", tmp_path / "acciones.jsonl")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), oficina.Manejador)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _post(puerto, cuerpo, cabeceras=None):
    c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
    c.request("POST", "/fusionar", body=json.dumps(cuerpo), headers={"X-Oficina": "1"} if cabeceras is None else cabeceras)
    r = c.getresponse()
    return r.status, r.read()


BUENO = {"clave": "ARQ-1", "numero": 12, "commit": SHA}


def test_post_sin_cabecera_o_mal_formado_no_llega_a_la_accion(servidor, monkeypatch):
    monkeypatch.setattr(ao, "fusionar", lambda *a: pytest.fail("no debe llamarse"))
    assert _post(servidor, BUENO, {})[0] == 403
    assert _post(servidor, BUENO, {"X-Oficina": "1", "Host": "malo.example"})[0] == 403
    for malo in ({}, [], {**BUENO, "repo": "otro/repo"}, {**BUENO, "clave": "ZZZ-1"}, {**BUENO, "clave": 1},
                 {**BUENO, "numero": "12"}, {**BUENO, "numero": True}, {**BUENO, "numero": 0},
                 {**BUENO, "commit": "--admin"}, {**BUENO, "commit": None}):
        assert _post(servidor, malo)[0] == 400, malo


def test_post_devuelve_lo_que_dice_la_accion(servidor, monkeypatch):
    visto = []
    monkeypatch.setattr(ao, "fusionar", lambda *a: visto.append(a) or (409, {"error": "En conflicto con main"}))
    estado, cuerpo = _post(servidor, BUENO)
    assert estado == 409 and json.loads(cuerpo) == {"error": "En conflicto con main"}
    assert visto == [("ARQ-1", 12, SHA, oficina.ACCIONES)]
    monkeypatch.setattr(ao, "fusionar", lambda *a: (200, {"mensaje": "ok"}))
    oficina._prs_abiertas.update(t=time.time(), claves={"ARQ-1"})
    assert _post(servidor, BUENO)[0] == 200 and oficina._prs_abiertas["claves"] is None


def test_no_se_reinicia_con_una_accion_en_curso(servidor, monkeypatch):
    monkeypatch.setattr(oficina, "reiniciar", lambda: pytest.fail("no debe reiniciarse"))
    with ao._accion:
        c = http.client.HTTPConnection("127.0.0.1", servidor, timeout=5)
        monkeypatch.setattr(ao, "_en_curso", "ARQ-1, PR 12")
        c.request("POST", "/reiniciar", headers={"X-Oficina": "1"})
        assert c.getresponse().status == 409


def test_la_bandeja_lleva_la_situacion_de_cada_pr(monkeypatch):
    t = {"clave": "ARQ-1", "resumen": "x", "estado": "revision", "etiquetas": ["revision-humana"], "bloqueado": False,
         "talla": "M", "bloqueantes": [], "citadas": []}
    monkeypatch.setattr(oficina, "claves_con_pr_abierta", lambda: {"ARQ-1"})
    monkeypatch.setattr(ao, "situacion", lambda claves: {k: {"situacion": "listo"} for k in claves})
    assert oficina._atencion_con_pr([t])["humanos"][0]["pr"] == {"situacion": "listo"}
