"""ARQ-352: rutas y listas de la Oficina con proyectos añadidos en esta máquina."""
import datetime as dt
import http.client
import json
import subprocess
import threading
import time
from pathlib import Path

import pytest

import alta_proyecto
import config_proyecto as cp
import oficina

VERSIONADOS = list(cp.cargar().claves)
JSON = {"X-Oficina": "1", "Content-Type": "application/json"}


@pytest.fixture
def con_local(tmp_path, monkeypatch):
    """La Oficina tal como arranca tras el alta de THERMO."""
    motor = oficina.motor_cola
    cp.guardar_local(tmp_path / "logs", "THERMO", str(tmp_path / "thermo"), "ninguna")
    config, aviso = cp.cargar_con_locales(tmp_path / "logs")
    monkeypatch.setattr(motor, "CONFIG_PROYECTO", config)
    monkeypatch.setattr(motor, "AVISO_LOCALES", aviso)
    monkeypatch.setattr(motor, "TODOS_LOS_PROYECTOS", motor.construir_proyectos(config, {}))
    monkeypatch.setattr(oficina, "PROYECTOS", config.claves)
    monkeypatch.setattr(oficina, "PROYECTOS_FICHERO", tmp_path / "logs" / "proyectos")
    return tmp_path


@pytest.fixture
def puerto(tmp_path, monkeypatch):
    monkeypatch.setattr(oficina, "_entorno_jira", lambda: {})
    monkeypatch.setattr(oficina, "ACCIONES", tmp_path / "logs" / "acciones-humanas.jsonl")
    srv = oficina.Servidor(("127.0.0.1", 0), oficina.Manejador)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _pedir(puerto, metodo, ruta, cuerpo=None, cabeceras=JSON):
    c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=10)
    c.request(metodo, ruta, body=cuerpo, headers=cabeceras)
    r = c.getresponse()
    return r.status, r.read()


# --- selección ---

def test_el_local_sale_en_la_lista_sin_marcar(con_local):
    p = oficina.leer_proyectos()
    assert p["disponibles"] == [*VERSIONADOS, "THERMO"] and p["activos"] == VERSIONADOS
    assert p["locales"] == ["THERMO"] and p["aviso"] == "" and p["origen"] == "todos"
    oficina.PROYECTOS_FICHERO.write_text("ZZZ")
    p = oficina.leer_proyectos()
    assert p["activos"] == VERSIONADOS and not p["valido"]


def test_marcarlos_todos_escribe_el_fichero_y_los_versionados_lo_borran(con_local):
    f, todos = oficina.PROYECTOS_FICHERO, [*VERSIONADOS, "THERMO"]
    assert oficina.cambiar_proyectos(todos) == todos and f.read_text().split() == todos
    assert oficina.leer_proyectos()["activos"] == todos and oficina.locales_sin_marcar() == set()
    for seleccion in ([], "todos", VERSIONADOS[::-1]):
        f.write_text("THERMO")
        assert oficina.cambiar_proyectos(seleccion) == VERSIONADOS and not f.exists()
    assert oficina.cambiar_proyectos(["THERMO"]) == ["THERMO"] and f.read_text() == "THERMO\n"


def test_gh_roto_en_un_local_sin_marcar_no_afecta_al_resto(con_local, monkeypatch):
    def run(cmd, cwd=None, **k):
        if cwd.endswith("thermo"):
            return subprocess.CompletedProcess(cmd, 1, "", "sin remoto")
        return subprocess.CompletedProcess(cmd, 0, json.dumps([{"headRefName": "ARQ-7-x"}]), "")
    monkeypatch.setattr(oficina.subprocess, "run", run)
    monkeypatch.setattr(oficina, "_prs_abiertas", {"t": 0.0, "claves": None})
    assert oficina.claves_con_pr_abierta(ahora=1000.0) == {"ARQ-7"}
    oficina.cambiar_proyectos([*VERSIONADOS, "THERMO"])
    assert oficina.claves_con_pr_abierta(ahora=2000.0) is None


def test_jira_roto_en_un_local_sin_marcar_no_frena_la_prevision(con_local, monkeypatch):
    def lista(p, hechas, env):
        if p == "THERMO":
            raise ValueError("no existe")
        return []
    monkeypatch.setattr(oficina, "_entorno_jira", lambda: {})
    monkeypatch.setattr(oficina, "_lista_jira", lista)
    assert not oficina.leer_tickets().incompleto
    oficina.cambiar_proyectos(["THERMO"])
    assert oficina.leer_tickets().incompleto


def test_la_prevision_no_anuncia_tickets_de_un_local_sin_marcar():
    t = {"clave": "THERMO-1", "estado": "por_hacer", "creado": "2026-12-01", "etiquetas": ["talla-s", "spec-ok"],
         "talla": "S", "bloqueado": False, "criterios": True, "prioridad": "Highest", "apto_opencode": False}
    ahora = dt.datetime(2026, 12, 26, 12)
    assert oficina.cola_despachador([t], ahora=ahora)["siguiente"] == "THERMO-1"
    cola = oficina.cola_despachador([t], ahora=ahora, sin_marcar={"THERMO"})
    assert cola["siguiente"] is None and cola["esperando"] == [
        {"clave": "THERMO-1", "motivo": "proyecto sin marcar en Control"}]


def test_el_semaforo_mira_tambien_los_locales(con_local):
    vistos = []
    ejecutar = lambda *a, cwd=None: vistos.append(cwd) or (0, "[]", "")
    assert oficina.semaforo_pr("THERMO-1", ejecutar)["estado"] == "sin_pr"
    assert vistos == [con_local / "thermo"]


# --- POST /proyectos/alta ---

BUENO = json.dumps({"clave": "THERMO", "repo": "/repos/thermo"})


@pytest.fixture
def alta(monkeypatch):
    escena = {"respuesta": (200, {"mensaje": "hecho"}), "altas": [], "reinicios": threading.Event()}

    def falsa(clave, repo, logs, registro, env):
        escena["altas"].append((clave, repo, logs))
        return escena["respuesta"]
    monkeypatch.setattr(alta_proyecto, "alta", falsa)
    monkeypatch.setattr(oficina, "reiniciar", escena["reinicios"].set)
    return escena


def test_alta_responde_y_despues_reinicia(puerto, alta):
    estado, cuerpo = _pedir(puerto, "POST", "/proyectos/alta", BUENO)
    assert estado == 200 and json.loads(cuerpo) == {"mensaje": "hecho"} and not alta["reinicios"].is_set()
    assert alta["altas"] == [("THERMO", "/repos/thermo", oficina.motor_cola.LOGS)]
    assert alta["reinicios"].wait(5)


def test_el_reinicio_espera_a_la_accion_en_curso_y_no_deja_entrar_otra(alta, monkeypatch, tmp_path):
    ao, visto, libro = oficina.acciones_oficina, [], tmp_path / "acciones.jsonl"
    abierta, seguir = threading.Event(), threading.Event()

    def accion(clave, hacer):
        return ao._registrada(libro, {"clave": clave}, clave, hacer, "hecho", "ok", "no hecho", "falló")

    def reiniciar():  # con el cerrojo tomado: otra acción se rechaza, y la anterior ya anotó su resultado
        visto.append(accion("ARQ-2", lambda: pytest.fail("no debe ejecutarse"))[0])
        visto.append([json.loads(x)["resultado"] for x in libro.read_text().splitlines()][:2])
    monkeypatch.setattr(oficina, "reiniciar", reiniciar)
    primera = threading.Thread(target=accion, args=("ARQ-1", lambda: (abierta.set(), seguir.wait(10))))
    primera.start()
    assert abierta.wait(5)
    hilo = threading.Thread(target=oficina.reiniciar_al_acabar)
    hilo.start()
    time.sleep(0.2)
    assert not visto
    seguir.set()
    hilo.join(10)
    primera.join(10)
    assert visto == [409, ["iniciado", "hecho"]] and not ao._accion.locked()


def test_si_el_reinicio_falla_se_suelta_el_cerrojo(monkeypatch):
    def falla():
        raise OSError("no hay python")
    monkeypatch.setattr(oficina, "reiniciar", falla)
    with pytest.raises(OSError):
        oficina.reiniciar_al_acabar()
    assert not oficina.acciones_oficina._accion.locked()


@pytest.mark.parametrize("nombre", ["_registrada", "_accion_de_ticket"])
def test_el_resultado_se_anota_antes_de_soltar_el_cerrojo(tmp_path, monkeypatch, nombre):
    ao, tomado, dumps = oficina.acciones_oficina, [], json.dumps
    monkeypatch.setattr(ao.json, "dumps", lambda *a, **k: tomado.append(ao._accion.locked()) or dumps(*a, **k))
    libro = tmp_path / "a.jsonl"
    if nombre == "_registrada":
        ao._registrada(libro, {}, "x", lambda: None, "hecho", "ok", "no", "falló")
    else:
        ao._accion_de_ticket("relanzar", "ARQ-1", libro, {}, lambda: "ok")
    assert tomado == [False, True] and not ao._accion.locked()


def test_un_rechazo_llega_con_su_motivo_y_no_reinicia(puerto, alta):
    alta["respuesta"] = (409, {"error": "ARQ ya está en la factoría"})
    estado, cuerpo = _pedir(puerto, "POST", "/proyectos/alta", BUENO)
    assert estado == 409 and json.loads(cuerpo)["error"].startswith("ARQ ya está")
    time.sleep(0.6)
    assert not alta["reinicios"].is_set()


@pytest.mark.parametrize("cuerpo", ["{roto", "", "[]", "{}", '{"clave": "THERMO"}', '{"clave": 1, "repo": "/x"}',
                                    '{"clave": "THERMO", "repo": "/x", "autonomia": 3}',
                                    '{"clave": "THERMO", "repo": "/x", "publicacion": "auto"}',
                                    json.dumps({"clave": "THERMO", "repo": "/" + "x" * 9000})])
def test_alta_mal_formada_es_400(puerto, alta, cuerpo):
    assert _pedir(puerto, "POST", "/proyectos/alta", cuerpo)[0] == 400 and not alta["altas"]


@pytest.mark.parametrize("cabeceras", [{}, {"X-Oficina": "1", "Host": "malo.example:80"}])
def test_alta_no_local_es_403(puerto, alta, cabeceras):
    assert _pedir(puerto, "POST", "/proyectos/alta", BUENO, cabeceras)[0] == 403 and not alta["altas"]


def test_un_rechazo_real_no_guarda_nada(puerto, monkeypatch, tmp_path):
    monkeypatch.setattr(oficina.motor_cola, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(oficina, "reiniciar", lambda: pytest.fail("no debe reiniciar"))
    estado, cuerpo = _pedir(puerto, "POST", "/proyectos/alta", json.dumps({"clave": "ARQ", "repo": str(tmp_path)}))
    assert estado == 409 and "ARQ" in json.loads(cuerpo)["error"]
    assert not (tmp_path / "logs" / cp.FICHERO_LOCALES).exists()
    estado, _ = _pedir(puerto, "POST", "/proyectos/alta", json.dumps({"clave": "mal", "repo": "/x"}))
    assert estado == 400


# --- tickets de un local sin marcar ---

ACCIONES_DE_TICKET = [
    ("/fusionar", {"clave": "THERMO-1", "numero": 12, "commit": "a" * 40}, "fusionar"),
    ("/reintentar", {"clave": "THERMO-1"}, "reintentar"),
    ("/relanzar", {"clave": "THERMO-1"}, "relanzar"),
    ("/talla", {"clave": "THERMO-1", "talla": "s"}, None),
    ("/spec", {"clave": "THERMO-1", "comentario": "2", "huella": "a" * 64}, "aprobar_spec"),
    ("/decidir", {"clave": "THERMO-1", "opcion": 0, "huella": "a" * 64, "nota": ""}, "decidir")]


@pytest.mark.parametrize("ruta, cuerpo, funcion", ACCIONES_DE_TICKET, ids=[a[0] for a in ACCIONES_DE_TICKET])
def test_un_local_sin_marcar_no_admite_acciones_y_marcado_si(con_local, puerto, monkeypatch, ruta, cuerpo, funcion):
    hechas = []
    if funcion:
        monkeypatch.setattr(oficina.acciones_oficina, funcion, lambda *a: hechas.append(a) or (200, {"mensaje": "ok"}))
    else:
        monkeypatch.setattr(oficina, "confirmar_talla", lambda *a: hechas.append(a))
    estado, res = _pedir(puerto, "POST", ruta, json.dumps(cuerpo))
    assert estado == 409 and json.loads(res)["error"] == "THERMO no está marcado: márcalo antes en Control"
    assert not hechas and not oficina.ACCIONES.exists()
    oficina.cambiar_proyectos([*VERSIONADOS, "THERMO"])  # se lee en el momento, sin reiniciar
    assert _pedir(puerto, "POST", ruta, json.dumps(cuerpo))[0] == 200 and len(hechas) == 1
    oficina.PROYECTOS_FICHERO.write_text("THERMO\n")  # un versionado sin marcar sigue como siempre
    assert _pedir(puerto, "POST", ruta, json.dumps({**cuerpo, "clave": "ARQ-1"}))[0] == 200


# --- GET /proyectos/CLAVE/pendiente.json ---

def test_pendiente_solo_para_los_locales(con_local, puerto, monkeypatch):
    monkeypatch.setattr(alta_proyecto, "_pendientes", {})
    # ARQ-353: sin credenciales, como en CI. Con las del Mac preguntaba a Jira y el runtime descartaba la versión
    monkeypatch.setattr(alta_proyecto.doctor, "credenciales", lambda *a, **k: ("", ""))
    estado, cuerpo = _pedir(puerto, "GET", "/proyectos/THERMO/pendiente.json")
    faltan = {c["nombre"]: c["arreglo"] for c in json.loads(cuerpo)["comprobaciones"] if not c["ok"]}
    assert estado == 200 and set(faltan) == {"transiciones de Jira", "repo"}
    for ruta in ("/proyectos/ARQ/pendiente.json", "/proyectos/NOESTA/pendiente.json", "/proyectos/../pendiente.json"):
        assert _pedir(puerto, "GET", ruta)[0] == 404
    assert _pedir(puerto, "GET", "/proyectos/THERMO/pendiente.json", cabeceras={"Host": "malo.example"})[0] == 403


def test_pendiente_que_falla_se_explica(con_local, puerto, monkeypatch):
    def falla(*a, **k):
        raise oficina.acciones_oficina.Rechazo("No se pudo comprobar", 502)
    monkeypatch.setattr(alta_proyecto, "pendiente", falla)
    estado, cuerpo = _pedir(puerto, "GET", "/proyectos/THERMO/pendiente.json")
    assert estado == 502 and json.loads(cuerpo) == {"error": "No se pudo comprobar"}


def test_la_oficina_no_nombra_proyectos_fijos():
    pagina = Path(oficina.PAGINA)
    for f in (pagina, pagina.with_name("historico.js")):
        assert "BOLO" not in f.read_text(encoding="utf-8")
