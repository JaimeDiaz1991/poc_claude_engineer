"""ARQ-341: reintentar y relanzar desde la Oficina, con jira y gh simulados."""
import http.client
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

import acciones_oficina as ao
import oficina

PROYECTOS = {"ARQ": SimpleNamespace(clave="ARQ", repo=Path("/repos/ARQ"))}
REPO = "yo/repo"
AVISO = ("⚠️ El código ya está en main, pero falló su publicación.\n\n" + "motivo largo " * 30
         + "https://github.com/yo/repo/actions/runs/100")


def _ticket(**cambios):
    return {"clave": "ARQ-1", "estado": "por_hacer", "etiquetas": ["bloqueado", "talla-s"], "talla": "S",
            "talla_propuesta": False, "bloqueantes": [], "citadas": [], "motivo_bloqueo": "⛔ falló", **cambios}


def _en_curso(**cambios):
    return _ticket(estado="en_curso", motivo_bloqueo=AVISO[:160], **cambios)


class Jira:
    def __init__(self, ticket=None, comentarios=(AVISO,), otros=()):
        self.t, self.textos, self.otros = ticket or _ticket(), list(comentarios), list(otros)
        self.escrituras, self.falla = [], set()

    def ticket(self, clave):
        return self.t, [self.t, *self.otros]

    def comentarios(self, clave):
        return self.textos

    def comentar(self, clave, texto):
        if "comentar" in self.falla:
            raise OSError("jira")
        self.escrituras.append(("comentar", clave, texto))

    def desbloquear(self, clave):
        self.escrituras.append(("desbloquear", clave))
        self.t = {**self.t, "etiquetas": [e for e in self.t["etiquetas"] if e != "bloqueado"]}


def _run(ident=100, **cambios):
    return {"id": ident, "path": ".github/workflows/publicar.yml", "head_branch": "main", "head_sha": "a" * 40,
            "head_repository": {"full_name": REPO}, "status": "completed", "conclusion": "failure", **cambios}


class Gh:
    def __init__(self, runs=None, ultimo=100, main="a" * 40, ramas=(), prs=(), dialogo="Relanzar"):
        self.runs = runs or {100: _run()}
        self.ultimo, self.main, self.ramas, self.prs, self.dialogo = ultimo, main, ramas, prs, dialogo
        self.ordenes = []

    def __call__(self, *orden, cwd=None, timeout=None):
        self.ordenes.append(orden)
        if orden[0] == "osascript":
            return 0, self.dialogo, ""
        if orden[0] == "git":
            return 0, "\n".join(f"abc\trefs/heads/{r}" for r in self.ramas), ""
        if orden[:3] == ("gh", "pr", "list"):
            return 0, json.dumps(list(self.prs)), ""
        if orden[:3] == ("gh", "repo", "view"):
            return 0, json.dumps({"nameWithOwner": REPO}), ""
        if orden[:3] == ("gh", "run", "rerun"):
            return 0, "", ""
        ruta = orden[2]
        if "/workflows/" in ruta:
            return 0, json.dumps({"workflow_runs": [{"id": self.ultimo}]}), ""
        if ruta.endswith("/commits/main"):
            return 0, json.dumps({"sha": self.main}), ""
        return 0, json.dumps(self.runs[int(ruta.rsplit("/", 1)[1])]), ""

    def reruns(self):
        return [o for o in self.ordenes if o[:3] == ("gh", "run", "rerun")]


@pytest.fixture
def registro(tmp_path):
    return tmp_path / "logs" / "acciones-humanas.jsonl"


def _reintentar(registro, jira, gh=None, nota=""):
    return ao.reintentar("ARQ-1", nota, registro, jira, PROYECTOS, gh or Gh())


def _relanzar(registro, gh, jira=None):
    return ao.relanzar("ARQ-1", registro, jira or Jira(_en_curso()), PROYECTOS, gh)


def test_reintentar_comenta_antes_de_quitar_la_etiqueta_y_registra(registro):
    jira = Jira()
    estado, res = _reintentar(registro, jira, nota="usa\nel otro módulo")
    assert estado == 200 and "vuelve a la cola" in res["mensaje"]
    assert [e[0] for e in jira.escrituras] == ["comentar", "desbloquear"]
    assert jira.escrituras[0][2].endswith("usa el otro módulo")
    lineas = [json.loads(x) for x in registro.read_text().splitlines()]
    assert [x["resultado"] for x in lineas] == ["iniciado", "hecho"]
    assert lineas[0]["accion"] == "reintentar" and lineas[0]["clave"] == "ARQ-1"


def test_si_el_comentario_falla_no_se_quita_la_etiqueta(registro):
    jira = Jira()
    jira.falla = {"comentar"}
    assert _reintentar(registro, jira, nota="algo")[0] == 502
    assert jira.escrituras == []


def test_con_pr_abierto_dice_que_se_continua(registro):
    pr = {"url": "https://github.com/yo/repo/pull/7", "headRefName": "ARQ-1-algo"}
    estado, res = _reintentar(registro, Jira(), Gh(ramas=["ARQ-1-algo"], prs=[pr]))
    assert estado == 200 and "Se continuará el PR abierto" in res["mensaje"]


def test_rama_remota_sin_pr_no_se_reintenta_ni_se_borra(registro):
    jira, gh = Jira(), Gh(ramas=["ARQ-1-algo"])
    estado, res = _reintentar(registro, jira, gh)
    assert estado == 409 and "ARQ-1-algo" in res["error"] and jira.escrituras == []
    assert not any("--delete" in o for o in gh.ordenes)


@pytest.mark.parametrize("cambios, texto", [
    ({"etiquetas": ["bloqueado", "manual", "talla-s"]}, "manual"),
    ({"etiquetas": ["bloqueado", "atasco", "talla-s"]}, "atasco"),
    ({"etiquetas": ["bloqueado", "revision-humana", "talla-s"]}, "revision-humana"),
    ({"bloqueantes": ["ARQ-9"]}, "depende de ARQ-9"),
    ({"talla": None}, "sin talla"),
    ({"estado": "en_curso"}, "Tareas por hacer"),
    ({"etiquetas": ["talla-s"]}, "ya no está bloqueado"),
    ({"motivo_bloqueo": AVISO[:160]}, "ya está en main"),
])
def test_tickets_no_reintentables(registro, cambios, texto):
    jira = Jira(_ticket(**cambios))
    estado, res = _reintentar(registro, jira)
    assert estado == 409 and texto in res["error"] and jira.escrituras == []


def test_el_segundo_envio_no_repite_nada(registro):
    jira = Jira()
    assert _reintentar(registro, jira)[0] == 200
    assert _reintentar(registro, jira)[0] == 409
    assert len(jira.escrituras) == 1


def test_con_otra_accion_en_curso_se_rechaza(registro):
    jira = Jira()
    with ao._accion:
        assert _reintentar(registro, jira)[0] == 409
    assert jira.escrituras == []


def test_relanzar_pide_confirmacion_y_no_toca_jira(registro):
    gh, jira = Gh(), Jira(_en_curso())
    assert _relanzar(registro, gh, jira)[0] == 200
    assert gh.reruns() == [("gh", "run", "rerun", "100", "--failed")]
    assert any(o[0] == "osascript" for o in gh.ordenes) and jira.escrituras == []
    assert json.loads(registro.read_text().splitlines()[-1])["run"] == "100"


@pytest.mark.parametrize("run", [
    _run(path=".github/workflows/ci.yml"), _run(head_branch="otra"), _run(status="in_progress", conclusion=None),
    _run(conclusion="success"), _run(head_repository={"full_name": "otro/repo"}),
])
def test_run_que_no_vale(registro, run):
    gh = Gh(runs={100: run})
    assert _relanzar(registro, gh)[0] == 409
    assert gh.reruns() == []


def test_run_de_otro_repo(registro):
    gh = Gh()
    jira = Jira(_en_curso(), [AVISO.replace("yo/repo", "otro/repo")])
    estado, res = _relanzar(registro, gh, jira)
    assert estado == 409 and "repositorio" in res["error"] and gh.reruns() == []


def test_si_hay_un_run_posterior_fallido_se_relanza_ese(registro):
    gh = Gh(runs={100: _run(), 200: _run(200)}, ultimo=200)
    assert _relanzar(registro, gh)[0] == 200
    assert gh.reruns() == [("gh", "run", "rerun", "200", "--failed")]
    assert "más reciente" in next(o for o in gh.ordenes if o[0] == "osascript")[3]


def test_si_el_posterior_fue_bien_no_se_publica_lo_viejo(registro):
    gh = Gh(runs={100: _run(), 200: _run(200, conclusion="success")}, ultimo=200)
    assert _relanzar(registro, gh)[0] == 409
    assert gh.reruns() == []


def test_main_con_commits_posteriores_se_avisa(registro):
    gh = Gh(main="b" * 40)
    assert _relanzar(registro, gh)[0] == 200
    assert "commits posteriores" in next(o for o in gh.ordenes if o[0] == "osascript")[3]


def test_dialogo_cancelado(registro):
    gh = Gh(dialogo="Cancelar")
    estado, res = _relanzar(registro, gh)
    assert estado == 409 and "Sin confirmar" in res["error"] and gh.reruns() == []


def test_la_bandeja_dice_que_boton_lleva_cada_bloqueo():
    base = {"resumen": "x", "bloqueado": True}
    tickets = [_ticket(**base), _ticket(**base, clave="ARQ-2", bloqueantes=["ARQ-9"]),
               _en_curso(**base, clave="ARQ-3")]
    uno, dos, tres = oficina.atencion(tickets, {"ARQ-1"})["bloqueados"]
    assert uno["accion"] == "reintentar" and uno["pr_abierta"]
    assert "accion" not in dos and "ARQ-9" in dos["sin_reintento"]
    assert tres["accion"] == "relanzar"


@pytest.mark.parametrize("ruta, cuerpo, esperado", [
    ("/reintentar", {"clave": "ARQ-1", "indicacion": "ñ" * 1000}, 200),
    ("/reintentar", {"clave": ["ARQ-1", "ARQ-2"]}, 400),
    ("/reintentar", {"claves": ["ARQ-1"]}, 400),
    ("/relanzar", {"clave": "ARQ-1", "run": "5"}, 400),
    ("/relanzar", {"clave": "ARQ-1"}, 200),
])
def test_rutas_un_ticket_y_nada_mas(monkeypatch, ruta, cuerpo, esperado):
    monkeypatch.setattr(ao, "reintentar", lambda *a, **k: (200, {"mensaje": "ok"}))
    monkeypatch.setattr(ao, "relanzar", lambda *a, **k: (200, {"mensaje": "ok"}))
    monkeypatch.setattr(oficina.motor_cola, "TODOS_LOS_PROYECTOS", PROYECTOS)
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), oficina.Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        conexion = http.client.HTTPConnection("127.0.0.1", servidor.server_port, timeout=5)
        conexion.request("POST", ruta, json.dumps(cuerpo), {"X-Oficina": "1"})
        assert conexion.getresponse().status == esperado
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_la_bandeja_cuenta_los_intentos_de_consumo(monkeypatch):
    monkeypatch.setattr(oficina, "claves_con_pr_abierta", lambda: set())
    monkeypatch.setattr(oficina, "leer_consumo_seguro",
                        lambda ruta: ([{"clave": "ARQ-1"}, {"clave": "ARQ-2"}, {"clave": "ARQ-1"}], True))
    monkeypatch.setattr(ao, "situacion", lambda claves: {})
    assert oficina._atencion_con_pr([_ticket(resumen="x", bloqueado=True)])["bloqueados"][0]["intentos"] == 2


@pytest.mark.parametrize("evento,estado", [("push", 200), ("pull_request", 409)])
def test_relanzar_en_repo_con_job_deploy_en_ci(registro, tmp_path, evento, estado):
    flujos = tmp_path / ".github" / "workflows"
    flujos.mkdir(parents=True)
    (flujos / "ci.yml").write_text("jobs:\n  tests:\n  deploy:\n")
    gh = Gh(runs={100: _run(path=".github/workflows/ci.yml", event=evento)})
    proyectos = {"ARQ": SimpleNamespace(clave="ARQ", repo=tmp_path)}
    assert ao.relanzar("ARQ-1", registro, Jira(_en_curso()), proyectos, gh)[0] == estado
    assert gh.reruns() == ([("gh", "run", "rerun", "100", "--failed")] if estado == 200 else [])
    if estado == 200:
        assert any("/workflows/ci.yml/runs?branch=main&event=push" in o[-1] for o in gh.ordenes)
