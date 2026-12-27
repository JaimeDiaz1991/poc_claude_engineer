"""ARQ-357: no relanzar un ticket en «Por hacer» cuyo PR ya está fusionado (gh y Jira simulados)."""
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402

comprobar = d.cerrar_si_ya_fusionado  # el conftest lo anula en cada prueba
FUSION = "2026-12-27T11:00:00Z"


@pytest.fixture(autouse=True)
def proyecto(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "PROYECTOS", {"ARQ": d.Proyecto("ARQ", tmp_path, "", autonomia=2)})
    monkeypatch.setattr(d, "version_al_fusionar", lambda *a: False)


def pr(estado="MERGED", numero=337, rama="ARQ-243-e2e"):
    return {"number": numero, "url": f"https://x/pull/{numero}", "headRefName": rama, "baseRefName": "main",
            "state": estado, "closedAt": FUSION if estado != "OPEN" else None, "isCrossRepository": False,
            "mergeCommit": {"oid": "s1"} if estado == "MERGED" else None}


def cambio(cuando, desde, hasta="Tareas por hacer"):
    return {"created": cuando, "items": [{"field": "status", "fromString": desde, "toString": hasta}]}


def issue(*historias, estado="Tareas por hacer", etiquetas=()):
    historias = list(historias)
    return {"key": "ARQ-243", "changelog": {"histories": historias},
            "fields": {"summary": "r", "status": {"name": estado}, "labels": list(etiquetas)}}


def ejecutar_con(prs, gh_falla=False):
    def ejecutar(*args, cwd=None, timeout=120):
        if args[:3] == ("gh", "pr", "list"):
            return (1, "", "sin red") if gh_falla else (0, json.dumps(prs), "")
        assert args[:2] == ("git", "show"), args
        return 0, "1.183.0", ""
    return ejecutar


def lanzar(prs, datos=None, gh_falla=False, falla_cierre=False):
    cierres, logs = [], []

    def cerrar(t, version, url):
        if falla_cierre:
            raise RuntimeError("Jira caído")
        cierres.append((t["clave"], version, url))

    with mock.patch.object(d, "log", logs.append):
        no_lanzar = comprobar({"clave": "ARQ-243"}, leer=lambda k: datos or issue(), cerrar=cerrar,
                              ejecutar=ejecutar_con(prs, gh_falla), fetch=lambda *a: None,
                              auditar=lambda t: None, comentar_fn=lambda *a: None)
    return no_lanzar, cierres, logs


@pytest.mark.parametrize("historias", [
    [],
    [cambio("2026-12-27T10:00:00.000+0000", "Finalizada")],  # reapertura anterior a la fusión
    # ARQ-320: tras la fusión, el despachador lo suelta por límite de uso
    [cambio("2026-12-27T13:25:00.000+0000", "Tareas por hacer", "En curso"),
     cambio("2026-12-27T15:00:00.000+0000", "En curso")],
])
def test_pr_fusionado_cierra_y_no_lanza(historias):
    no_lanzar, cierres, logs = lanzar([pr()], issue(*historias))
    assert no_lanzar
    assert cierres == [("ARQ-243", "1.183.0", "https://x/pull/337")]
    assert any("no lanzo" in linea for linea in logs) and any("finalizado" in linea for linea in logs)


@pytest.mark.parametrize("prs", [[], [pr(), pr("OPEN", 400)], [pr("CLOSED")], [pr(rama="ARQ-2430-otra")]])
def test_sin_fusion_o_con_pr_abierto_se_trabaja(prs):
    assert lanzar(prs)[:2] == (False, [])


@pytest.mark.parametrize("historias", [
    [cambio("2026-12-27T13:00:00.000+0100", "Finalizada")],
    # reabierto y luego soltado por el despachador: sigue siendo una reapertura
    [cambio("2026-12-27T13:00:00.000+0000", "Finalizada"), cambio("2026-12-27T15:00:00.000+0000", "En curso")],
])
def test_reapertura_posterior_a_la_fusion_se_trabaja(historias):
    assert lanzar([pr()], issue(*historias))[:2] == (False, [])


@pytest.mark.parametrize("datos", [issue(estado="Finalizada"), issue(etiquetas=["bloqueado"])])
def test_lo_que_ya_no_es_candidato_no_se_toca(datos):
    assert lanzar([pr()], datos)[:2] == (False, [])


def test_sin_github_no_se_cierra_nada():
    no_lanzar, cierres, logs = lanzar([pr()], gh_falla=True)
    assert (no_lanzar, cierres) == (False, [])
    assert any("no cierro nada" in linea for linea in logs)


def test_si_el_cierre_falla_tampoco_se_lanza():
    assert lanzar([pr()], falla_cierre=True)[:2] == (True, [])


def test_procesar_ticket_no_reclama(monkeypatch):
    monkeypatch.setattr(d, "cerrar_si_ya_fusionado", lambda t: True)
    monkeypatch.setattr(d, "reclamar_seguro", lambda t: pytest.fail("no debe reclamar"))
    monkeypatch.setattr(d, "preflight_ticket_motor", lambda *a, **k: pytest.fail("no debe usar motor"))
    monkeypatch.setattr(d, "aplicar_enrutado_coste", lambda *a: None)
    t = {"clave": "ARQ-243", "refinar": True}
    config = mock.Mock(modelo="m", tallas={})
    assert d.procesar_ticket(t, config, []) == (0, True)
    assert t["no_disponible"] and not t["refinar"]


def test_espera_de_spec_no_se_cierra():
    assert lanzar([pr()], issue(etiquetas=[d.ETIQUETA_SPEC_PROPUESTA]))[:2] == (False, [])


def test_opencode_salta_el_fusionado_sin_reclamar_ni_usar_motor(monkeypatch):
    adaptador = mock.Mock()
    adaptador.diagnosticar.return_value = mock.Mock(disponible=True)
    monkeypatch.setattr(d, "ADAPTADORES_EJECUCION", {"legacy-opencode": adaptador})
    preflights, excluidas = [], []
    monkeypatch.setattr(d.contrato_motores, "preflight", lambda *a, **k: preflights.append(k))
    monkeypatch.setattr(d, "freno_pr_abiertos", lambda c: "")

    def siguiente(registros, **k):
        excluidas.append(k["excluidos"])
        return None if "ARQ-243" in k["excluidos"] else {"clave": "ARQ-243"}

    monkeypatch.setattr(d, "siguiente_ticket", siguiente)
    monkeypatch.setattr(d, "cerrar_si_ya_fusionado", lambda t: True)
    monkeypatch.setattr(d, "reclamar_seguro", lambda t: pytest.fail("no debe reclamar"))
    salida: dict = {}
    assert d.intentar_con_opencode(mock.Mock(), [], None, salida) == 0
    assert excluidas == [frozenset(), frozenset({"ARQ-243"})]
    assert salida == {} and preflights == [{"diagnostico": adaptador.diagnosticar.return_value}]
