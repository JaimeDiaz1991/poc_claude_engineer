"""ARQ-352: proyectos dados de alta en local (logs/proyectos-locales.json) y quién los atiende."""
import json

import pytest

import config_proyecto as cp
import despachador as d

REVISAR_SENALES = d.revisar_senales  # antes de que conftest la sustituya


def _fichero(logs, *proyectos, **extra):
    logs.mkdir(parents=True, exist_ok=True)
    datos = {"schema_version": 1, "proyectos": list(proyectos), **extra}
    (logs / cp.FICHERO_LOCALES).write_text(json.dumps(datos), encoding="utf-8")


def _local(clave="THERMO", **cambios):
    return {"clave": clave, "repo": "/repos/thermo", "publicacion": "ninguna", **cambios}


# --- config_proyecto ---

def test_sin_fichero_es_la_configuracion_versionada(tmp_path):
    assert cp.cargar_con_locales(tmp_path) == (cp.cargar(), "")


def test_los_locales_van_al_final_y_con_permisos_fijos(tmp_path):
    _fichero(tmp_path, _local())
    config, aviso = cp.cargar_con_locales(tmp_path)
    assert aviso == "" and config.claves == (*cp.cargar().claves, "THERMO")
    p = config.proyectos[-1]
    assert (p.local, p.repo, p.publicacion, p.autonomia, p.fusion_automatica, p.en_actions) == (
        True, "/repos/thermo", "ninguna", 1, False, False)
    assert not any(x.local for x in config.proyectos[:-1])


def test_cargar_no_ve_los_locales(tmp_path):
    _fichero(d.LOGS, _local())
    try:
        assert "THERMO" not in cp.cargar().claves
    finally:
        (d.LOGS / cp.FICHERO_LOCALES).unlink()


def test_clave_repetida_gana_la_versionada(tmp_path):
    _fichero(tmp_path, _local("ARQ"), _local())
    config, aviso = cp.cargar_con_locales(tmp_path)
    assert config.claves == (*cp.cargar().claves, "THERMO") and "ARQ" in aviso
    assert not config.proyectos[0].local


ROTOS = {
    "autonomia": _local(autonomia=3), "fusion_automatica": _local(fusion_automatica=True), "tests": _local(tests=["x"]),
    "local": _local(local=True), "repo relativo": _local(repo="../thermo"), "repo con ~": _local(repo="~/thermo"),
    "publicacion": _local(publicacion="cloudflare"), "publicacion rara": _local(publicacion=[]),
    "clave": _local("thermo"), "clave larga": _local("T" * 21), "falta repo": {"clave": "THERMO", "publicacion": "auto"},
    "no es objeto": 3,
}


@pytest.mark.parametrize("entrada", ROTOS.values(), ids=ROTOS)
def test_una_entrada_no_valida_invalida_el_fichero_entero(tmp_path, entrada):
    _fichero(tmp_path, _local("OTRO"), entrada)
    config, aviso = cp.cargar_con_locales(tmp_path)
    assert config == cp.cargar() and cp.FICHERO_LOCALES in aviso


@pytest.mark.parametrize("crudo", [b"{roto", b"\xff\xfe\x00", b"[]", b"{}", b'{"schema_version": 2, "proyectos": []}',
                                   b'{"schema_version": 1, "proyectos": {}}', b"[" * 100_000,
                                   b'{"schema_version": 1, "proyectos": [], "otra": 1}'])
def test_fichero_roto_se_ignora_con_aviso_y_no_se_pisa(tmp_path, crudo):
    ruta = tmp_path / cp.FICHERO_LOCALES
    ruta.write_bytes(crudo)
    config, aviso = cp.cargar_con_locales(tmp_path)
    assert config == cp.cargar() and aviso
    with pytest.raises(cp.ErrorProyecto):
        cp.guardar_local(tmp_path, "THERMO", "/repos/thermo", "auto")
    assert ruta.read_bytes() == crudo


def test_guardar_local_anade_sin_perder_lo_anterior(tmp_path):
    logs = tmp_path / "logs"
    cp.guardar_local(logs, "THERMO", "/repos/thermo", "ninguna")
    cp.guardar_local(logs, "OTRO", "/repos/ñ", "auto")
    assert [(p.clave, p.repo, p.publicacion) for p in cp.leer_locales(logs)] == [
        ("THERMO", "/repos/thermo", "ninguna"), ("OTRO", "/repos/ñ", "auto")]
    assert [f.name for f in logs.iterdir()] == [cp.FICHERO_LOCALES]
    with pytest.raises(cp.ErrorProyecto, match="repetidas"):
        cp.guardar_local(logs, "THERMO", "/repos/x", "auto")
    with pytest.raises(cp.ErrorProyecto):
        cp.guardar_local(logs, "MAL", "relativa", "auto")
    assert len(cp.leer_locales(logs)) == 2


def test_local_no_se_admite_en_el_fichero_versionado():
    with pytest.raises(cp.ErrorProyecto, match="desconocida"):
        cp.validar({"jira": {"sitio": "https://x.atlassian.net", "board": "B"},
                    "proyectos": [{"clave": "ABC", "repo": ".", "local": True}]})


# --- despachador ---

@pytest.fixture
def todos(tmp_path):
    _fichero(tmp_path, _local())
    return d.construir_proyectos(cp.cargar_con_locales(tmp_path)[0], {})


VERSIONADOS = list(cp.cargar().claves)


@pytest.mark.parametrize("contenido", [None, b"", b"  \n", b"\xff\xfe\x00", b"ZZZ", b"THERMO,ZZZ"])
def test_todos_son_solo_los_versionados(tmp_path, todos, contenido):
    f = tmp_path / "proyectos"
    if contenido is not None:
        f.write_bytes(contenido)
    p, origen, aviso = d.resolver_proyectos(todos, {}, f)
    assert list(p) == VERSIONADOS and origen == "todos"
    assert bool(aviso) == (contenido not in (None, b"", b"  \n"))


def test_el_local_solo_se_atiende_si_se_nombra(tmp_path, todos):
    f = tmp_path / "proyectos"
    f.write_text("THERMO\n")
    assert list(d.resolver_proyectos(todos, {}, f)[0]) == ["THERMO"]
    f.write_text("ARQ\nTHERMO\n")
    p, origen, aviso = d.resolver_proyectos(todos, {}, f)
    assert (list(p), origen, aviso) == (["ARQ", "THERMO"], "logs/proyectos", "")
    f.write_text("ARQ")
    assert list(d.resolver_proyectos(todos, {}, f)[0]) == ["ARQ"]


def test_por_entorno_tambien_hay_que_nombrarlo(todos):
    assert list(d.filtrar_proyectos(todos, {})) == VERSIONADOS
    assert list(d.filtrar_proyectos(todos, {"DESPACHADOR_PROYECTOS": " , "})) == VERSIONADOS
    assert list(d.filtrar_proyectos(todos, {"DESPACHADOR_PROYECTOS": "THERMO"})) == ["THERMO"]
    with pytest.raises(ValueError):  # en Actions no hay locales
        d.filtrar_proyectos(todos, {"DESPACHADOR_PROYECTOS": "THERMO", "DESPACHADOR_EN_ACTIONS": "1"})


def test_un_local_sin_marcar_no_se_vigila(monkeypatch, todos):
    """Vigía, señales y discrepancias recorren todos los proyectos: el local solo entra al marcarlo."""
    consultas, revisados, repos = [], [], []
    monkeypatch.setattr(d, "TODOS_LOS_PROYECTOS", todos)
    monkeypatch.setattr(d, "PROYECTOS", {k: todos[k] for k in VERSIONADOS})
    monkeypatch.setattr(d, "api", lambda m, r, params=None, **_: consultas.append(params["jql"]) or {"issues": []})
    monkeypatch.setattr(d, "sh_resultado", lambda *a, cwd=None, **k: repos.append(cwd) or (0, "[]", ""))
    assert list(d.proyectos_vigilados()) == VERSIONADOS
    d.leer_grafo()
    d.revisar_discrepancias()
    assert "THERMO" not in consultas[0] and todos["THERMO"].repo not in repos and len(repos) == len(VERSIONADOS)
    with pytest.raises(ValueError):
        d.proyecto_de("THERMO-1")
    monkeypatch.setattr(d, "PROYECTOS", {"THERMO": todos["THERMO"]})
    assert list(d.proyectos_vigilados()) == [*VERSIONADOS, "THERMO"]
    d.leer_grafo()
    assert "THERMO" in consultas[1]


def test_las_senales_no_abren_tickets_en_un_local_sin_marcar(monkeypatch, todos):
    vistos = []
    monkeypatch.setattr(d, "TODOS_LOS_PROYECTOS", todos)
    monkeypatch.setattr(d, "PROYECTOS", {k: todos[k] for k in VERSIONADOS})
    monkeypatch.setattr(d.senales, "revisar", lambda proyectos, *a, repos, **k: vistos.append((proyectos, list(repos))))
    monkeypatch.setattr(d.senales, "humo_manual", lambda *a, **k: None)
    monkeypatch.setattr(d, "revisar_discrepancias", lambda: None)
    REVISAR_SENALES()
    assert vistos == [(VERSIONADOS, VERSIONADOS)]


def test_main_registra_el_aviso_de_los_locales(monkeypatch):
    class Fin(Exception):
        pass

    def parar(*_a):
        raise Fin
    lineas = []
    monkeypatch.setattr(d.sys, "argv", ["despachador.py", "--simular"])
    monkeypatch.setattr(d, "AVISO_LOCALES", "fichero roto")
    monkeypatch.setattr(d, "log", lineas.append)
    monkeypatch.setattr(d, "leer_pausa", parar)
    with pytest.raises(Fin):
        d.main()
    assert "Aviso: fichero roto" in lineas
