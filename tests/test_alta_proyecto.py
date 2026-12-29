"""ARQ-352: alta de un proyecto desde la Oficina, con git de verdad y Jira, gh y osascript simulados."""
import io
import json
import subprocess
import threading
import urllib.error

import pytest

import acciones_oficina as ao
import alta_proyecto as alta
import config_proyecto as cp
import despachador as d

ENV = {"JIRA_LOGIN": "x", "JIRA_API_TOKEN": "token-falso"}


def _git(*orden, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *orden], cwd=cwd, check=True,
                   capture_output=True)


def _repo(ruta):
    ruta.mkdir(parents=True)
    _git("init", "-q", cwd=ruta)
    return ruta


class Escena:
    def __init__(self, base):
        self.logs, self.repo = base / "logs", _repo(base / "thermo")
        self.registro = self.logs / "acciones-humanas.jsonl"
        self.dialogo, self.al_confirmar, self.mensajes = (0, "Añadir", ""), lambda: None, []
        self.jira, self.urls = {"key": "THERMO", "name": "Termostato"}, []

    def pedir(self, url, login, token):
        self.urls.append(url)
        if isinstance(self.jira, Exception):
            raise self.jira
        return self.jira

    def ejecutar(self, *orden, cwd=None, timeout=None):
        assert orden[0] == "osascript", orden
        self.mensajes.append(orden)
        self.al_confirmar()
        return self.dialogo

    def alta(self, clave="THERMO", repo=None):
        return alta.alta(clave, str(repo or self.repo), self.logs, self.registro, ejecutar=self.ejecutar,
                         pedir=self.pedir, env=ENV)

    def resultados(self):
        return [json.loads(x)["resultado"] for x in self.registro.read_text(encoding="utf-8").splitlines()]

    def guardados(self):
        return [(p.clave, p.repo, p.publicacion) for p in cp.leer_locales(self.logs)]


@pytest.fixture
def e(tmp_path):
    return Escena(tmp_path)


def _http(codigo):
    # Sin fp, Python 3.9 lanza KeyError al pedirle atributos (pytest lo hace al generar los ids)
    return urllib.error.HTTPError("https://x", codigo, "", {}, io.BytesIO())


def test_alta_correcta(e):
    estado, res = e.alta()
    assert estado == 200 and "THERMO" in res["mensaje"] and "marques" in res["mensaje"]
    assert e.guardados() == [("THERMO", str(e.repo.resolve()), "ninguna")]
    assert e.resultados() == ["iniciado", "añadido"]
    assert e.urls[0] == f"{cp.cargar().sitio}/rest/api/3/project/THERMO"
    orden = e.mensajes[0]
    assert 'buttons {"Cancelar", "Añadir"} default button "Cancelar"' in orden[2]
    for dato in ("THERMO", "Termostato", str(e.repo.resolve()), "ninguna", "no se atenderá hasta que lo marques",
                 "cancela"):
        assert dato in orden[3]
    assert "token-falso" not in str(orden) + e.registro.read_text(encoding="utf-8")
    config, _ = cp.cargar_con_locales(e.logs)
    todos = d.construir_proyectos(config, {})
    assert "THERMO" in todos and "THERMO" not in d.resolver_proyectos(todos, {}, e.logs / "proyectos")[0]


def test_no_toca_el_repo(e):
    antes = sorted(p.relative_to(e.repo) for p in e.repo.rglob("*"))
    e.alta()
    assert sorted(p.relative_to(e.repo) for p in e.repo.rglob("*")) == antes


def test_detecta_el_despliegue_y_admite_un_repo_dentro_de_otro(e):
    dentro = _repo(e.repo / "sub" / "propio")
    (dentro / "scripts").mkdir()
    (dentro / "scripts" / "publish.sh").write_text("")
    assert e.alta(repo=dentro)[0] == 200
    assert e.guardados() == [("THERMO", str(dentro.resolve()), "auto")]


def test_admite_virgulilla_y_resuelve_los_enlaces(e, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "enlace").symlink_to(e.repo)
    assert e.alta(repo="~/enlace")[0] == 200
    assert e.guardados()[0][1] == str(e.repo.resolve())


RECHAZOS = {
    "minúsculas": ("thermo", None, 400, "clave"), "con guion": ("THER-MO", None, 400, "clave"),
    "una letra": ("T", None, 400, "clave"), "larga": ("T" * 21, None, 400, "clave"),
    "salto de línea": ("THERMO\n", None, 400, "clave"),
    "repetida": ("ARQ", None, 409, "ya está"),
    "relativa": ("THERMO", "thermo", 400, "absoluta"), "vacía": ("THERMO", " ", 400, "absoluta"),
    "no imprimible": ("THERMO", "/tmp/a\nb", 400, "caracteres"), "nulo": ("THERMO", "/tmp/a\0b", 400, "caracteres"),
    "otro usuario": ("THERMO", "~no-existe-nadie/x", 400, "absoluta"),
    "no existe": ("THERMO", "{base}/nada", 409, "No existe"),
    "sin git": ("THERMO", "{base}/suelta", 409, "git"),
    "subcarpeta": ("THERMO", "{base}/thermo/sub", 409, "raíz"),
}


@pytest.mark.parametrize("clave, repo, codigo, motivo", RECHAZOS.values(), ids=RECHAZOS)
def test_cada_rechazo_se_explica_y_no_guarda_nada(e, tmp_path, monkeypatch, clave, repo, codigo, motivo):
    # Las carpetas de pytest pueden estar dentro del propio worktree.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve()))
    (tmp_path / "suelta").mkdir()
    (e.repo / "sub").mkdir()
    estado, res = e.alta(clave, repo and repo.replace("{base}", str(tmp_path)))
    assert estado == codigo and motivo in res["error"]
    assert not e.mensajes and not e.guardados() and not (e.logs / cp.FICHERO_LOCALES).exists()
    assert e.resultados()[-1].startswith("no añadido")


def test_un_nombre_de_carpeta_sin_ruta_de_worktrees_se_rechaza(e, tmp_path):
    estado, res = e.alta(repo=_repo(tmp_path / "温度計"))
    assert estado == 409 and "worktrees" in res["error"] and "carpeta" in res["error"]
    assert not e.mensajes and not e.guardados()


@pytest.mark.parametrize("roto", ["no es utf-8", "es una carpeta"])
def test_un_ci_ilegible_se_rechaza_con_su_motivo(e, roto):
    ci = e.repo / ".github" / "workflows" / "ci.yml"
    ci.parent.mkdir(parents=True)
    ci.write_bytes(b"name: \xff\xfe") if roto == "no es utf-8" else ci.mkdir()
    estado, res = e.alta()
    assert estado == 409 and "ci.yml" in res["error"] and not e.mensajes and not e.guardados()


@pytest.mark.parametrize("jira, codigo, motivo", [
    (_http(404), 409, "No existe"), (_http(401), 502, "Jira"), (OSError("sin red"), 502, "Jira"),
    ({"key": "NUEVA", "name": "x"}, 409, "NUEVA"), ({}, 502, "Jira"), ([], 502, "Jira")],
<<<<<<< HEAD
    # IDs explícitos: en Python 3.9, pytest no puede nombrar un HTTPError sin cuerpo (KeyError: 'file').
    ids=["http-404", "http-401", "sin-red", "clave-distinta", "objeto-vacio", "lista-vacia"])
def test_la_clave_tiene_que_existir_en_jira(e, jira, codigo, motivo):
    e.jira = jira
    estado, res = e.alta()
    assert estado == codigo and motivo in res["error"] and not e.mensajes and not e.guardados()


def test_sin_credenciales_de_jira_no_se_anade(e, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    estado, res = alta.alta("THERMO", str(e.repo), e.logs, e.registro, ejecutar=e.ejecutar, pedir=e.pedir,
                            env={"JIRA_LOGIN": "x"})
    assert estado == 502 and "token" in res["error"] and not e.urls and not e.guardados()


def test_un_repo_ya_usado_o_un_worktree_suyo_se_rechaza(e, tmp_path):
    assert e.alta()[0] == 200
    e.jira = {"key": "OTRO", "name": "x"}
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=e.repo)
    _git("worktree", "add", "-q", str(tmp_path / "copia"), cwd=e.repo)
    for repo in (e.repo, tmp_path / "copia"):
        estado, res = e.alta("OTRO", repo)
        assert estado == 409 and "THERMO" in res["error"]
    assert len(e.guardados()) == 1
    assert e.alta()[0] == 409  # la misma clave dos veces


def test_fichero_local_roto_se_dice_antes_de_preguntar(e):
    e.logs.mkdir()
    (e.logs / cp.FICHERO_LOCALES).write_text("{roto")
    estado, res = e.alta()
    assert estado == 409 and cp.FICHERO_LOCALES in res["error"] and not e.mensajes
    assert (e.logs / cp.FICHERO_LOCALES).read_text() == "{roto"


@pytest.mark.parametrize("dialogo", [(1, "", "User canceled. (-128)"), (0, "caducado", ""), (0, "", ""),
                                     (124, "", "timeout"), (0, "Fusionar", "")])
def test_sin_confirmar_no_guarda(e, dialogo):
    e.dialogo = dialogo
    estado, res = e.alta()
    assert estado == 409 and "Sin confirmar" in res["error"] and not e.guardados()


def test_el_boton_se_reconoce_aunque_llegue_descompuesto(e):
    e.dialogo = (0, "An\u0303adir", "")
    assert e.alta()[0] == 200


@pytest.mark.parametrize("cambio", ["publicacion", "nombre", "repo", "clave"])
def test_si_algo_cambia_con_el_dialogo_abierto_no_guarda(e, cambio):
    def cambiar():
        if cambio == "publicacion":
            (e.repo / "scripts").mkdir()
            (e.repo / "scripts" / "publish.sh").write_text("")
        elif cambio == "nombre":
            e.jira = {"key": "THERMO", "name": "Otro"}
        elif cambio == "repo":
            e.repo.rename(e.repo.with_name("movido"))
        else:
            cp.guardar_local(e.logs, "THERMO", "/otro", "auto")
    e.al_confirmar = cambiar
    assert e.alta()[0] == 409
    assert e.guardados() == ([("THERMO", "/otro", "auto")] if cambio == "clave" else [])


def test_una_segunda_accion_a_la_vez_es_409(e):
    abierto, seguir, res = threading.Event(), threading.Event(), []
    e.al_confirmar = lambda: (abierto.set(), seguir.wait(10))
    hilo = threading.Thread(target=lambda: res.append(e.alta()))
    hilo.start()
    assert abierto.wait(10) and "THERMO" in ao.ocupada()
    estado, otra = e.alta()
    seguir.set()
    hilo.join(10)
    assert estado == 409 and "en curso" in otra["error"] and res[0][0] == 200 and len(e.guardados()) == 1


def test_sin_registro_no_se_hace(e):
    e.logs.write_text("no es una carpeta")
    assert e.alta()[0] == 500 and not e.mensajes


# --- qué falta ---

@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(alta, "_pendientes", {})
    return cp.DatosProyecto("THERMO", str(tmp_path / "no-existe"), publicacion="ninguna", local=True)


def test_pendiente_dice_que_falta_y_vale_un_minuto(local):
    llamadas = []
    pedir = lambda *a: llamadas.append(a) or {"issues": []}
    r = alta.pendiente(local, "https://x", pedir=pedir, env=ENV, ahora=1000)
    assert r["clave"] == "THERMO" and r["comprobado"]
    assert [(c["nombre"], c["ok"]) for c in r["comprobaciones"]] == [("transiciones de Jira", False), ("repo", False)]
    assert all(c["arreglo"] for c in r["comprobaciones"])
    assert alta.pendiente(local, "https://x", pedir=pedir, env=ENV, ahora=1059) == r and len(llamadas) == 1
    alta.pendiente(local, "https://x", pedir=pedir, env=ENV, ahora=1061)
    assert len(llamadas) == 2


def test_pendiente_que_falla_es_un_502_y_no_se_guarda(local, monkeypatch):
    def falla(*a, **k):
        raise UnicodeDecodeError("utf-8", b"", 0, 1, "x")
    monkeypatch.setattr(alta.doctor, "comprobar_proyecto", falla)
    with pytest.raises(ao.Rechazo) as r:
        alta.pendiente(local, "https://x", env=ENV)
    assert r.value.estado == 502 and not alta._pendientes
