"""ARQ-242: un ticket de seguridad no se publica sin una persona. git temporal; gh, Jira y motor simulados."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atender_pr import d, escribir, git
from test_tope_agotado import m, ticket  # noqa: F401

atender_pr = d.atender_pr

COMENTAR, COMENTAR_INFO = d.comentar, d.comentar_info  # Mundo los simula
SECRETO = "la puerta X se salta con Y"
RAMA = "ARQ-1-algo"


@pytest.fixture
def escena(m, monkeypatch):  # noqa: F811
    lanzados, publicados, comentarios, jira, etiquetas = [], [], [], [], ["seguridad"]
    for nombre in ("aplicar_enrutado_coste", "preflight_ticket_motor", "anotar_presupuesto", "_traza",
                   "_traza_datos", "anotar_resultado", "anotar_coste_real", "_cerrar_gasto", "_marca",
                   "proponer_division", "cerrar_turno_reintento", "_traza_iniciar"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    monkeypatch.setattr(d, "CLAVES_SENSIBLES", set())
    monkeypatch.setattr(d, "comentar", COMENTAR)
    monkeypatch.setattr(d, "comentar_info", COMENTAR_INFO)
    monkeypatch.setattr(d, "cortar_reintentos", lambda _t: False)
    monkeypatch.setattr(d, "reclamar_seguro", lambda _t: True)
    monkeypatch.setattr(d, "continuar_pr_si_hay", lambda *a: None)
    monkeypatch.setattr(d, "reintento_de", lambda _k: None)
    monkeypatch.setattr(d, "_reanudar_trabajo", lambda *a: None)
    monkeypatch.setattr(d, "_traza_commits", lambda *a: [])
    monkeypatch.setattr(d, "_traza_coste", lambda _t: None)
    monkeypatch.setattr(d, "verificar_con_correccion", lambda *a: None)
    monkeypatch.setattr(d, "validar_con_correccion", lambda *a: d.comentar("ARQ-1", f"validación: {SECRETO}"))
    monkeypatch.setattr(d, "retrospectiva_de_fallo", lambda *a: pytest.fail("la lección acabaría en público"))
    monkeypatch.setattr(d, "cerrar_en_jira", lambda *a: None)
    monkeypatch.setattr(d, "jira", lambda *a, **k: jira.append(a) or "")

    def api(metodo, ruta, cuerpo=None, params=None):
        if metodo == "GET":
            return {"fields": {"labels": list(etiquetas)}}
        comentarios.append(" ".join(c["text"] for p in cuerpo["body"]["content"] for c in p.get("content", [])))

    monkeypatch.setattr(d, "api", api)

    def agente(t, ruta, *a):
        lanzados.append(t["clave"])
        escribir(ruta, {"app.txt": "arreglo\n"}, "ARQ-1: hecho")
        d.comentar_info(t["clave"], f"Plan: {SECRETO}")
        return {"resultado": "ok", "plan": SECRETO, "resumen": SECRETO, "veredicto": "APROBADO"}

    monkeypatch.setattr(d, "lanzar_agente", agente)

    real_sh = d.sh

    def sh(*a, **k):
        if a[:2] == ("git", "push") or a[0] == "gh":
            publicados.append(a)
            return "https://github.com/o/r/pull/9"
        return real_sh(*a, **k)

    monkeypatch.setattr(d, "sh", sh)
    monkeypatch.setattr(d, "integrar_main", lambda _r: None)
    monkeypatch.setattr(d, "version_al_fusionar", lambda *a: True)
    monkeypatch.setattr(d, "fusionar_y_publicar", lambda t, ruta, rama, url, nueva: ("1.0.1", url))

    def procesar():
        d.procesar_ticket(ticket(etiquetas=list(etiquetas)), SimpleNamespace(modelo="m", tallas={}), [])

    return SimpleNamespace(procesar=procesar, lanzados=lanzados, publicados=publicados, comentarios=comentarios,
                           jira=jira, etiquetas=etiquetas, repo=m.repo, raiz=m.raiz)


def test_sin_aprobacion_no_hay_push_ni_pr_y_los_commits_quedan_en_local(escena):
    escena.procesar()
    assert escena.publicados == []
    assert git(escena.repo, "show", f"{RAMA}:app.txt") == "arreglo"
    assert ("issue", "edit", "ARQ-1", "--label", "manual", "--no-input") in escena.jira
    assert not (escena.raiz / "ARQ-1").exists()
    texto = "\n".join(escena.comentarios)
    assert SECRETO not in texto
    assert RAMA in texto and d.ETIQUETA_SEGURIDAD_OK in texto


def test_con_la_aprobacion_se_publica_sin_repetir_el_trabajo(escena, monkeypatch):
    escena.procesar()
    sha = git(escena.repo, "rev-parse", RAMA)
    real = d.publicar
    cabezas = []
    monkeypatch.setattr(d, "publicar", lambda t, ruta, *a: cabezas.append(git(ruta, "rev-parse", "HEAD")) or real(t, ruta, *a))
    escena.etiquetas.append(d.ETIQUETA_SEGURIDAD_OK)
    escena.procesar()
    assert escena.lanzados == ["ARQ-1"]
    assert ("git", "push", "-u", "origin", RAMA) in escena.publicados
    assert any(a[:3] == ("gh", "pr", "create") for a in escena.publicados)
    assert SECRETO not in "\n".join(escena.comentarios)
    assert not d.ruta_trabajo_tope("ARQ-1").exists()
    assert cabezas == [sha]  # se publica el mismo commit


def test_etiquetado_con_el_agente_en_marcha_tampoco_sale(escena, monkeypatch):
    escena.etiquetas.clear()
    agente = d.lanzar_agente

    def etiquetar(*a):
        datos = agente(*a)
        escena.comentarios.clear()
        escena.etiquetas.append("seguridad")
        return datos

    monkeypatch.setattr(d, "lanzar_agente", etiquetar)
    monkeypatch.setattr(d, "validar_con_correccion", lambda *a: None)
    escena.procesar()
    assert escena.publicados == []


def test_un_fallo_de_un_ticket_de_seguridad_no_cuenta_el_detalle(escena, monkeypatch):
    def falla(*a):
        raise RuntimeError(SECRETO)

    monkeypatch.setattr(d, "verificar_con_correccion", falla)
    escena.procesar()
    assert escena.publicados == []
    assert escena.comentarios and SECRETO not in "\n".join(escena.comentarios)


def test_un_proceso_nuevo_tampoco_cuenta_el_detalle_del_pr_agotado(escena):
    atender_pr._avisar_agotado(d, {}, {"clave": "ARQ-1", "url": "https://github.com/o/r/pull/9"}, SECRETO)
    assert escena.comentarios == [d.AVISO_SENSIBLE]


def test_sin_poder_leer_las_etiquetas_no_se_comenta(escena, monkeypatch):
    enviados = []

    def api(metodo, *a, **k):
        if metodo == "GET":
            raise RuntimeError("Jira caído")
        enviados.append(a)

    monkeypatch.setattr(d, "api", api)
    d.comentar_info("ARQ-1", SECRETO)
    assert enviados == []

