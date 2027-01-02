"""ARQ-132: el vigía de atascos integrado en el despachador (api de Jira simulada)."""
import json
import sys

import pytest

import despachador as d
import informe_consumo
import oficina
import vigia


def enlace(ident, clave, categoria="new", tipo="Blocks", estado="Tareas por hacer"):
    return {"id": ident, "type": {"name": tipo}, "inwardIssue": {
        "key": clave, "fields": {"status": {"name": estado, "statusCategory": {"key": categoria}}}}}


def issue(clave, enlaces=(), etiquetas=(), estado="Tareas por hacer"):
    return {"key": clave, "fields": {"status": {"name": estado, "statusCategory": {"key": "new"}},
                                     "labels": list(etiquetas), "issuetype": {"name": "Tarea"},
                                     "issuelinks": list(enlaces)}}


class Jira:
    def __init__(self, issues):
        self.issues, self.llamadas, self.comentarios = issues, [], {}

    def __call__(self, metodo, ruta, cuerpo=None, params=None, **_):
        self.llamadas.append((metodo, ruta, cuerpo))
        if ruta.endswith("/search/jql"):
            return {"issues": self.issues}
        if ruta.endswith("/comment"):
            clave = ruta.split("/")[-2]
            if metodo == "POST":
                self.comentarios.setdefault(clave, []).append(cuerpo)
            return {"comments": self.comentarios.get(clave, [])}
        return None

    def escrituras(self):
        return [c for c in self.llamadas if c[0] != "GET"]


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    lineas, avisos = [], []
    monkeypatch.setattr(d, "VIGIA_ESTADO", tmp_path / "vigia.json")
    monkeypatch.setattr(d, "PROYECTOS", {"ARQ": None})
    monkeypatch.setattr(d, "TODOS_LOS_PROYECTOS", {"ARQ": None})
    monkeypatch.setattr(d, "log", lineas.append)
    monkeypatch.setattr(informe_consumo, "notificar", lambda *a, **k: avisos.append(a))

    def con(issues):
        jira = Jira(issues)
        monkeypatch.setattr(d, "api", jira)
        return jira
    return con, lineas, avisos


class Config:
    notificar = True
    aviso_cola_minimo = 0  # ARQ-428: el aviso de cola se prueba en test_aviso_cola


ATASCADOS = [
    issue("ARQ-1", [enlace("10", "ARQ-2")]),
    issue("ARQ-2", [enlace("11", "ARQ-1")]),
    issue("ARQ-3", [enlace("12", "ARQ-3"), enlace("13", "ARQ-4", "done"), enlace("14", "ARQ-9"),
                    enlace("15", "ARQ-1", tipo="Relates")]),
    issue("ARQ-5", etiquetas=["atasco"]),
    issue("ARQ-9"),
]


def test_etiqueta_excluida_del_despacho():
    assert d.ETIQUETA_ATASCO == vigia.ETIQUETA_ATASCO
    assert "atasco" in d.construir_jql(["ARQ"]).split("labels NOT IN")[1]


def test_reclamar_veta_atasco(monkeypatch):
    monkeypatch.setattr(d, "api", lambda *a, **k: {"fields": {
        "status": {"name": "Tareas por hacer"}, "labels": ["atasco"]}})
    with pytest.raises(d.TicketNoDisponible):
        d.reclamar({"clave": "ARQ-1"})


def test_arregla_etiqueta_y_comenta_una_vez(entorno):
    con, lineas, _ = entorno
    jira = con(ATASCADOS)
    d.vigilar_atascos(Config())
    borrados = [r for m, r, _ in jira.llamadas if m == "DELETE"]
    assert borrados == ["/rest/api/3/issueLink/12", "/rest/api/3/issueLink/13"]
    puestas = {r.split("/")[-1]: c["update"]["labels"][0] for m, r, c in jira.llamadas if m == "PUT"}
    assert puestas == {"ARQ-1": {"add": "atasco"}, "ARQ-2": {"add": "atasco"}, "ARQ-5": {"remove": "atasco"}}
    assert list(jira.comentarios) == ["ARQ-9"]
    assert any("1 ciclo (ARQ-1↔ARQ-2)" in x and "ARQ-9 (sin_talla) retiene 1" in x for x in lineas)
    d.VIGIA_ESTADO.unlink()  # sin caché, la marca del comentario evita repetir
    d.vigilar_atascos(Config())
    d.vigilar_atascos(Config())
    assert len(jira.comentarios["ARQ-9"]) == 1


def test_sin_problemas_no_escribe_nada(entorno):
    con, lineas, _ = entorno
    jira = con([issue("ARQ-1", etiquetas=["talla-s"])])
    d.vigilar_atascos(Config())
    assert not jira.escrituras() and not lineas


def test_solo_lectura(entorno, capsys, monkeypatch):
    con, _, avisos = entorno
    jira = con(ATASCADOS)
    d.vigilar_atascos(Config(), escribir=False)
    monkeypatch.setattr(sys, "argv", ["despachador.py", "--atascos"])
    monkeypatch.setattr(d, "cargar_token", lambda: None)
    assert d.main() == 0
    assert "ARQ-1↔ARQ-2" in capsys.readouterr().out
    assert not jira.escrituras() and not avisos and not d.VIGIA_ESTADO.exists()


def test_fallo_de_jira_no_interrumpe(entorno, monkeypatch):
    _, lineas, _ = entorno

    def rota(*a, **k):
        raise OSError("sin red")
    monkeypatch.setattr(d, "api", rota)
    d.vigilar_atascos(Config())
    assert any(x.startswith("Vigía:") for x in lineas)
    assert d.informe_atascos() == 1


def test_fallo_de_una_accion_sigue_con_las_demas(entorno, monkeypatch):
    con, _, _ = entorno
    jira = con(ATASCADOS)

    def api(metodo, ruta, *a, **k):
        if metodo == "DELETE":
            raise OSError("no")
        return jira(metodo, ruta, *a, **k)
    monkeypatch.setattr(d, "api", api)
    d.vigilar_atascos(Config())
    assert jira.comentarios["ARQ-9"]


@pytest.mark.parametrize("issues,esperado,motivo", [
    ([], "No hay tickets pendientes.", None),
    ([issue("ARQ-1", estado="En curso")], "Nada que despachar: 1 abiertos (vacio", True),
    (None, "Búsqueda parcial", True),
])
def test_mensaje_sin_candidatos(entorno, monkeypatch, issues, esperado, motivo):
    _, lineas, _ = entorno

    def api(metodo, ruta, cuerpo=None, params=None, **_):
        if params["jql"] == d.JQL_PENDIENTES:
            return {"issues": []}
        if issues is None:
            raise OSError("sin red")
        return {"issues": issues}
    monkeypatch.setattr(d, "api", api)
    salida = {}
    assert d.siguiente_ticket(salida=salida) is None
    assert lineas[-1].startswith(esperado)
    assert bool(salida.get("motivo")) == bool(motivo)


def test_aviso_al_tercer_ciclo_una_vez_por_episodio(entorno):
    con, _, avisos = entorno
    jira = con([issue("ARQ-1")])  # sin talla: atasco global
    for esperados in (0, 0, 1, 1):
        d.vigilar_atascos(Config())
        assert len(avisos) == esperados
    jira.issues = []
    d.vigilar_atascos(Config())
    assert json.loads(d.VIGIA_ESTADO.read_text())["ciclos_atasco"] == 0
    jira.issues = [issue("ARQ-1")]
    for _ in range(3):
        d.vigilar_atascos(Config())
    assert len(avisos) == 2


def test_solo_manuales_no_avisa(entorno):
    con, _, avisos = entorno
    con([issue("ARQ-1", etiquetas=["manual"])])
    for _ in range(4):
        d.vigilar_atascos(Config())
    assert not avisos


def test_leer_grafo_pagina(entorno, monkeypatch):
    paginas = {None: {"issues": [issue("ARQ-1")], "nextPageToken": "b"}, "b": {"issues": [issue("ARQ-2")]}}
    monkeypatch.setattr(d, "api", lambda *a, params=None, **k: paginas[params.get("nextPageToken")])
    assert set(d.leer_grafo()[0]) == {"ARQ-1", "ARQ-2"}


def test_oficina_interpreta_nada_que_despachar():
    log = ("[2026-12-09 10:00:00] Nada que despachar: 2 abiertos (dependencias: dependencias 2)\n"
           "[2026-12-09 10:00:01] Vigía: 1 ciclo (ARQ-1↔ARQ-2)\n")
    res = oficina.estado_despachador(oficina.parsear_log(log))
    assert res["modo"] == "ocioso" and res["motivo"].startswith("Nada que despachar: 2")
