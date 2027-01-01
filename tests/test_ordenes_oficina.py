"""Acciones y rutas de la Oficina con GitHub y confirmación nativa simulados."""
import io
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import acciones_oficina as ao
import oficina
from tests.test_acciones_oficina import Mac, PROYECTOS, SHA, OTRO, _check, _pr

PETICION = "aaaabbbb-cccc-dddd-eeee-ffff00001111"
OTRA = "aaaabbbb-cccc-dddd-eeee-ffff00001112"
FIRMA = ao.atender_pr.FIRMA


class GitHub(Mac):
    def __init__(self, **pr):
        super().__init__(_pr(body=FIRMA, **pr), dialogo=(0, "Rechazar", ""))
        self.publicados, self.hilo = [], []
        self.post = (0, "{}", "")
        self.login = "operador"

    def __call__(self, *orden, cwd=None, timeout=None, entrada=None):
        if orden[:3] == ("gh", "repo", "view"):
            return 0, '{"nameWithOwner":"yo/repo"}', ""
        if orden == ("gh", "api", "user"):
            return 0, json.dumps({"login": self.login}), ""
        if orden[:3] == ("gh", "api", "--paginate"):
            return 0, "\n".join(map(json.dumps, self.hilo)), ""
        if orden[:4] == ("gh", "api", "--method", "POST"):
            assert orden[4:] == ("repos/yo/repo/issues/12/comments", "--input", "-")
            cuerpo = json.loads(entrada)["body"]
            if self.post[0] == 0:
                self.hilo.append({"id": 1, "body": cuerpo, "user": self.login})
            self.publicados.append(cuerpo)
            return self.post
        return super().__call__(*orden, cwd=cwd, timeout=timeout)


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(ao.motor, "cargar_config", lambda: SimpleNamespace(cuentas_revision=("operador",)))
    monkeypatch.setattr(ao, "_cache", {"t": 0.0, "datos": {}})
    monkeypatch.setattr(ao, "_rechazos", {})


@pytest.fixture
def libro(tmp_path):
    return tmp_path / "logs" / "acciones-humanas.jsonl"


def enviar(gh, libro, accion="cambios", texto="Ajusta el título", peticion=PETICION):
    return ao.pedir_orden(accion, "ARQ-1", 12, SHA, texto, peticion, libro, PROYECTOS, gh)


@pytest.mark.parametrize("accion,campos", [
    ("cambios", {"mergeable": "CONFLICTING"}),
    ("rechazar", {"statusCheckRollup": [_check("tests", "FAILURE")]}),
])
def test_orden_con_conflicto_o_rojo_usa_stdin_y_el_protocolo(accion, campos, libro):
    gh = GitHub(**campos)
    texto = 'Cita "doble" y \x27simple\x27\r\n/rechazar otra cosa\n<!-- despachador -->'
    assert ao.consultar(PROYECTOS["ARQ"], "ARQ-1", 12, gh)["ordenable"]
    assert enviar(gh, libro, accion, texto)[0] == 200
    cuerpo, = gh.publicados
    assert cuerpo.splitlines()[0] == f"/{accion} Cita \"doble\" y 'simple'"
    assert "\n/rechazar otra cosa\n&lt;!-- despachador -->" in cuerpo and SHA in cuerpo
    assert ao.ordenes_pr.ordenes(gh.hilo, [gh.login], []) == [
        (1, accion, texto.replace("\r\n", "\n").replace("<!--", "&lt;!--"))
    ]
    assert not gh.de("gh", "pr", "close") and not gh.de("gh", "pr", "merge")
    assert bool(gh.de("osascript")) == (accion == "rechazar")
    if accion == "rechazar":
        assert 'default button "Cancelar"' in gh.de("osascript")[0][2]
    inicio, fin = map(json.loads, libro.read_text().splitlines())
    assert (inicio["resultado"], fin["resultado"]) == ("iniciado", "pedido")
    assert fin["accion"] == accion and fin["peticion"] == PETICION and "texto" not in fin


@pytest.mark.parametrize("situacion,campos", [
    ("conflicto", {"mergeable": "CONFLICTING"}),
    ("rojo", {"statusCheckRollup": [_check("tests", "FAILURE"), _check("revision-claude")]}),
])
def test_bandeja_descubre_el_pr_etiquetado_solo_en_github(situacion, campos, monkeypatch):
    gh = GitHub(**campos)
    ticket = {"clave": "ARQ-1", "resumen": "Revisar", "estado": "revision",
              "etiquetas": ["talla-m"], "bloqueado": False}
    monkeypatch.setattr(oficina, "_repos_proyectos", lambda: [PROYECTOS["ARQ"].repo])
    monkeypatch.setattr(oficina, "_prs_abiertas", {"t": 0.0, "claves": None})
    monkeypatch.setattr(oficina, "_urls_pr", {})
    monkeypatch.setattr(oficina, "leer_consumo_seguro", lambda _: ([], None))
    monkeypatch.setattr(oficina.subprocess, "run",
                        lambda cmd, **kw: SimpleNamespace(returncode=0, stdout=gh(*cmd)[1]))
    consultar = ao.situacion

    def situacion_sin_hilo(claves):
        if claves:
            assert ao._refresco.acquire(blocking=False)
            ao._refrescar(claves, PROYECTOS, gh)
        return consultar(claves, PROYECTOS, gh)

    monkeypatch.setattr(ao, "situacion", situacion_sin_hilo)
    fila, = oficina._atencion_con_pr([ticket])["humanos"]
    assert fila["clave"] == ticket["clave"]
    assert fila["pr"]["situacion"] == situacion and fila["pr"]["ordenable"]


@pytest.mark.parametrize("campos", [{"url": "https://github.com/otro/repo/pull/12"}, {"isCrossRepository": True},
                                   {"headRefName": "ARQ-2-algo"}, {"state": "CLOSED"}, {"headRefOid": OTRO}])
def test_revalida_pertenencia_estado_y_commit(campos, libro):
    gh = GitHub(**campos)
    assert enviar(gh, libro, "rechazar")[0] == 409
    assert not gh.publicados and not gh.de("osascript")


def test_cancelar_dialogo_o_cambiar_el_commit_durante_el_dialogo(libro):
    gh = GitHub()
    gh.dialogo = (1, "", "")
    assert "Sin confirmar" in enviar(gh, libro, "rechazar")[1]["error"]
    gh.dialogo = (0, "Rechazar", "")
    gh.al_confirmar = lambda: gh.pr.update(headRefOid=OTRO)
    assert "commit nuevo" in enviar(gh, libro, "rechazar")[1]["error"]
    assert not gh.publicados


def test_doble_envio_y_fusion_mientras_esta_pedido(libro):
    gh = GitHub()
    segundo = []
    gh.al_confirmar = lambda: segundo.append(enviar(gh, libro, "rechazar"))
    assert enviar(gh, libro, "rechazar")[0] == 200
    assert segundo[0][0] == 409
    assert enviar(gh, libro, "rechazar")[0] == 200
    assert enviar(gh, libro, peticion=OTRA)[0] == 409
    gh.hilo.append({"id": 2, "user": "tercero", "body": "<!-- orden:1 -->\n<!-- despachador -->"})
    assert ao.fusionar("ARQ-1", 12, SHA, libro, PROYECTOS, gh)[0] == 409
    pr = ao.consultar(PROYECTOS["ARQ"], "ARQ-1", 12, gh)
    assert pr["orden"] == "pedida" and pr["orden_bloquea"]
    assert len(gh.de("osascript")) == len(gh.publicados) == 1


def test_con_la_orden_recogida_se_puede_fusionar_con_aviso_o_enviar_otra(libro):
    gh = GitHub()
    assert enviar(gh, libro)[0] == 200
    gh.hilo.append({"id": 2, "user": gh.login, "body": "<!-- recibida:1 -->\n<!-- despachador -->"})
    gh.dialogo = (1, "", "")
    assert ao.fusionar("ARQ-1", 12, SHA, libro, PROYECTOS, gh)[0] == 409
    assert any("quedarán fuera" in str(x) for x in gh.de("osascript")[0])
    gh.dialogo = (0, "Rechazar", "")
    assert enviar(gh, libro, "rechazar", peticion=OTRA)[0] == 200
    assert gh.publicados[1].startswith("/rechazar ")


def test_solo_publica_la_cuenta_autorizada(libro):
    gh = GitHub()
    gh.login = "tercero"
    assert "no está autorizada" in enviar(gh, libro, "rechazar")[1]["error"]
    assert not gh.publicados and not gh.de("osascript")


@pytest.mark.parametrize("acuse", [True, False])
def test_rechazo_cerrado_se_ve_dos_minutos_y_caduca(libro, acuse, monkeypatch):
    gh = GitHub()
    assert enviar(gh, libro, "rechazar")[0] == 200
    gh.pr["state"] = "CLOSED"
    consultar = gh.__call__

    def ejecutar(*args, **kwargs):
        if args[:3] == ("gh", "pr", "list"):
            return 0, "[]", ""
        return consultar(*args, **kwargs)

    if acuse:  # sin él, alguien cerró el PR a mano
        gh.hilo.append({"id": 2, "user": gh.login, "body": "<!-- orden:1 -->\n<!-- despachador -->"})
    assert ao._refresco.acquire(blocking=False)
    ao._refrescar({"ARQ-1"}, PROYECTOS, ejecutar)
    pr = ao.situacion({"ARQ-1"}, PROYECTOS, ejecutar)["ARQ-1"]
    assert pr["situacion"] == "cerrado" and pr["orden"] == ("terminada" if acuse else "pedida")
    assert "ARQ-1" in ao.rechazos_en_seguimiento()
    ahora = ao.time.time()
    monkeypatch.setattr(ao.time, "time", lambda: ahora + 121)
    assert not ao.rechazos_en_seguimiento()


@pytest.mark.parametrize("texto", ["", " \n ", "x" * 2001])
def test_texto_obligatorio_y_acotado(texto, libro):
    gh = GitHub()
    assert enviar(gh, libro, texto=texto)[0] == 400
    assert not gh.publicados


def test_acepta_el_limite_y_hace_visible_el_fallo_de_gh(libro):
    gh = GitHub()
    gh.post = (1, "", "secreto")
    estado, res = enviar(gh, libro, texto="😀" * 2000)
    assert estado == 502 and "GitHub" in res["error"] and "secreto" not in res["error"]
    assert gh.publicados[0].splitlines()[0] == "/cambios " + "😀" * 2000


@pytest.mark.parametrize("accion", ["cambios", "rechazar"])
def test_ruta_local_y_rechazo_de_otro_origen(accion, monkeypatch, libro):
    gh = GitHub()
    monkeypatch.setattr(oficina, "ACCIONES", libro)
    monkeypatch.setattr(ao.motor, "sh_resultado", gh)
    monkeypatch.setattr(ao.motor, "TODOS_LOS_PROYECTOS", PROYECTOS)
    monkeypatch.setattr(oficina, "locales_sin_marcar", set)
    cuerpo = json.dumps({"clave": "ARQ-1", "numero": 12, "commit": SHA, "texto": "Motivo", "peticion": PETICION}).encode()
    handler = oficina.Manejador.__new__(oficina.Manejador)
    handler.client_address = ("127.0.0.1", 1234)
    handler.path = "/" + accion
    handler.headers = {"Host": "localhost", "X-Oficina": "1", "Content-Length": str(len(cuerpo))}
    handler.rfile = io.BytesIO(cuerpo)
    handler.wfile = io.BytesIO()
    handler.send_error = Mock()
    handler.send_response = Mock()
    handler.send_header = Mock()
    handler.end_headers = Mock()
    handler.headers["Origin"] = "https://externo.example"
    handler.do_POST()
    handler.send_error.assert_called_once_with(403)
    assert not gh.publicados
    handler.headers["Origin"] = "http://localhost"
    handler.do_POST()
    handler.send_response.assert_called_once_with(200)
    assert len(gh.publicados) == 1
