"""ARQ-428: aviso de cola baja."""

import json
from unittest import mock

import pytest

import config_despachador
import informe_consumo
from scripts import despachador as d


def issue(clave, etiquetas, descripcion="", estado="Tareas por hacer", enlaces=None):
    return {"key": clave, "fields": {"labels": etiquetas, "description": descripcion, "issuelinks": enlaces or [],
                                     "status": {"name": estado}, "issuetype": {"name": "Tarea"},
                                     "priority": {"name": "Medium"}}}


def listos(n):
    return [issue(f"ARQ-{i}", ["talla-s", "spec-ok"]) for i in range(1, n + 1)]


@pytest.fixture
def entorno(monkeypatch, tmp_path):
    cola, esperan, avisos = [], [], []
    monkeypatch.setattr(d, "VIGIA_ESTADO", tmp_path / "vigia.json")
    monkeypatch.setattr(d, "_issues_pendientes", lambda: list(cola))
    monkeypatch.setattr(d, "_issues_jira", lambda params: list(esperan))
    monkeypatch.setattr(d, "enfoque_configurado", lambda: ())
    monkeypatch.setattr(d, "leer_grafo", lambda: ({}, {}))
    monkeypatch.setattr(informe_consumo, "notificar", lambda titulo, texto, activo: avisos.append((titulo, texto)))
    config = mock.Mock(aviso_cola_minimo=5, notificar=True, pesos_proyectos={})
    return cola, esperan, avisos, config


def pasada(config):
    d.vigilar_atascos(config)
    return json.loads(d.VIGIA_ESTADO.read_text()) if d.VIGIA_ESTADO.exists() else {}


def test_avisa_una_vez_y_rearma_al_recuperar_el_umbral(entorno):
    cola, esperan, avisos, config = entorno
    cola[:] = listos(2)
    esperan[:] = [issue("ARQ-10", ["spec-propuesta"]), issue("ARQ-11", ["talla-propuesta-m"]),
                  issue("ARQ-12", ["decision", "aplazado"])]
    estado = pasada(config)
    assert estado["cola"] == {"disponibles": 2, "umbral": 5, "specs": ["ARQ-10"],
                              "tallas": ["ARQ-11"], "ideas": ["ARQ-12"]}
    assert avisos == [("Quedan pocos tickets", "2 disponibles. Esperan tu sí: 1 specs, 1 tallas, 1 ideas.")]
    pasada(config)  # el estado está en disco: como tras un reinicio
    assert len(avisos) == 1
    cola[:] = listos(5)
    assert pasada(config)["cola_avisada"] is False
    cola[:] = []
    pasada(config)
    assert len(avisos) == 2 and avisos[1][1].startswith("0 disponibles")


def test_disponible_usa_las_reglas_de_admision(entorno):
    cola, _, _, config = entorno
    bloqueo = [{"type": {"name": "Blocks"},
                "inwardIssue": {"key": "ARQ-9", "fields": {"status": {"statusCategory": {"key": "new"}}}}}]
    cola[:] = [issue("ARQ-1", ["talla-s", "spec-ok"]), issue("ARQ-2", ["talla-s"]),
               issue("ARQ-3", ["spec-ok"]), issue("ARQ-4", ["talla-s", "spec-ok"], enlaces=bloqueo)]
    assert d.tickets_disponibles(config) == ["ARQ-1"]


def test_cero_desactiva(entorno):
    cola, _, avisos, config = entorno
    config.aviso_cola_minimo = 0
    assert "cola" not in pasada(config)
    assert avisos == []


def test_fallo_de_jira_no_avisa_ni_cambia_el_estado(entorno, monkeypatch):
    _, _, avisos, config = entorno
    previo = {"cola_avisada": False, "ciclos_atasco": 0, "avisado": False, "comentadas": []}
    d.VIGIA_ESTADO.write_text(json.dumps(previo))
    monkeypatch.setattr(d, "_issues_pendientes", mock.Mock(side_effect=d.ErrorBusquedaParcial()))
    assert pasada(config) == previo
    assert avisos == []


def test_no_salen_dos_notificaciones_en_la_misma_pasada(entorno, monkeypatch):
    _, _, avisos, config = entorno
    d.VIGIA_ESTADO.write_text(json.dumps({"ciclos_atasco": d.CICLOS_AVISO - 1}))
    monkeypatch.setattr(d.vigia, "plan_acciones", lambda *a: {
        "borrar": [], "cabezas": [], "poner": [], "quitar": [], "atasco": {"codigo": "dependencias"}})
    monkeypatch.setattr(d, "_diagnostico", lambda grafo: {"ciclos": []})
    assert pasada(config)["avisado"] is True
    assert [t for t, _ in avisos] == ["Quedan pocos tickets"]


@pytest.mark.parametrize("valor", [-1, 1.5, True, "5", None])
def test_umbral_invalido(tmp_path, valor):
    ruta = tmp_path / "despachador.json"
    ruta.write_text(json.dumps({"aviso_cola_minimo": valor}))
    with pytest.raises(config_despachador.ErrorConfig, match="aviso_cola_minimo"):
        config_despachador.cargar(ruta, {})


def test_oficina_lee_lo_que_escribe_el_vigia(entorno, monkeypatch):
    import oficina
    cola, esperan, _, config = entorno
    monkeypatch.setattr(oficina.motor_cola, "VIGIA_ESTADO", d.VIGIA_ESTADO)
    monkeypatch.setattr(oficina, "_url_jira", lambda c: f"https://jira.example/browse/{c}")
    cola[:] = listos(1)
    esperan[:] = [issue("ARQ-10", ["spec-propuesta"]), issue("ARQ-11", ["talla-propuesta-m"]),
                  issue("ARQ-12", ["decision"])]
    pasada(config)
    enlace = lambda c: [{"clave": c, "jira": f"https://jira.example/browse/{c}"}]
    assert oficina.cola_baja() == {"disponibles": 1, "specs": enlace("ARQ-10"),
                                   "tallas": enlace("ARQ-11"), "ideas": enlace("ARQ-12")}
    cola[:] = listos(5)
    pasada(config)
    assert oficina.cola_baja() is None


def test_fallo_de_jira_al_listar_pendientes_de_persona(entorno, monkeypatch):
    cola, _, avisos, config = entorno
    cola[:] = listos(1)
    monkeypatch.setattr(d, "_issues_jira", mock.Mock(side_effect=d.ErrorBusquedaParcial()))
    assert "cola" not in pasada(config)
    assert avisos == []


def test_un_checkpoint_apartado_no_cuenta_como_disponible(monkeypatch):
    """ARQ-422 con ARQ-428: el recuento de la cola no pasa `salida` y aun así descarta el ticket apartado."""
    monkeypatch.setattr(d, "motivo_checkpoint_apartado", lambda clave: "pendiente" if clave == "ARQ-1" else "")
    issues = [{"key": k, "fields": {"labels": ["talla-s"]}} for k in ("ARQ-1", "ARQ-2")]
    assert [c["clave"] for c in d._sin_dependencias(issues)[0]] == ["ARQ-2"]
