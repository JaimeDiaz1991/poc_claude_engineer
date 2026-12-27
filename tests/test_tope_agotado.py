"""ARQ-343: agotar el tope de la talla no tira el trabajo hecho. git temporal; gh, Jira y motor simulados."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atender_pr import Mundo, d, escribir, git

TOPE = "Tope de la talla S agotado antes de corregir (2.49 de 1.80 $eq gastados en ARQ-1)."
CRITERIOS = "Criterios de aceptación\n- Dado a, cuando b, entonces c."


@pytest.fixture
def m(tmp_path, monkeypatch):
    mundo = Mundo(tmp_path, monkeypatch)
    monkeypatch.setattr(d, "proyecto_de", lambda _k: d.PROYECTOS["ARQ"])
    monkeypatch.setattr(d, "leer_consumo", lambda _r: [{"clave": "ARQ-1", "inicio": "2026-01-01T10:00:00",
                                                       "coste": 2.49}])
    monkeypatch.setattr(d, "git_fetch", lambda ref, cwd, *a: git(cwd, "fetch", "origin", ref))
    return mundo


def ticket(**extra):
    return {"clave": "ARQ-1", "tipo": "Tarea", "resumen": "algo", "descripcion": CRITERIOS,
            "talla": d.TALLAS["talla-s"], **extra}


def no_lanzar(*a, **k):
    raise AssertionError("no se lanza al programador")


def test_validacion_sin_tope_no_lanza_al_programador(m, monkeypatch):
    monkeypatch.setattr(d, "_ejecutar_motor", no_lanzar)
    monkeypatch.setattr(d.validador, "texto_fallidos", lambda f: "falla el escenario 2")
    t = ticket()
    d.validar_con_correccion(t, m.repo, validar_fn=lambda *a: ("fallo", [{}]))
    assert "agotado" in t["tope_agotado"][0] and t["tope_agotado"][1] == "falla el escenario 2"


def test_publicar_abre_el_pr_con_hallazgos_y_no_fusiona(m, monkeypatch):
    llamadas = []
    monkeypatch.setattr(d, "sh", lambda *a, **k: llamadas.append(a) or
                        ("https://github.com/o/r/pull/9" if a[:3] == ("gh", "pr", "create") else "abc"))
    monkeypatch.setattr(d, "integrar_main", lambda _r: None)
    monkeypatch.setattr(d, "version_al_fusionar", lambda *a: True)
    monkeypatch.setattr(d, "fusionar_y_publicar", no_lanzar)
    estados = []
    monkeypatch.setattr(d.validador, "publicar_status", lambda *a: estados.append(a[3]))
    t = ticket(validacion="fallo", tope_agotado=(TOPE, "falla el escenario 2"))
    with pytest.raises(d.ErrorRevisionHumana, match="(?s)Tope agotado.*pull/9"):
        d.publicar(t, m.repo, "ARQ-1-algo", {"veredicto": "APROBADO", "resumen": "r"})
    crear = next(a for a in llamadas if a[:3] == ("gh", "pr", "create"))
    assert "Hallazgos pendientes" in crear[-1] and "falla el escenario 2" in crear[-1]
    assert estados == ["fallo"]
    assert not any(a[:3] == ("gh", "pr", "merge") for a in llamadas)


def test_el_reintento_continua_desde_la_rama_y_sus_hallazgos(m, monkeypatch, tmp_path):
    commits, lanzados, bloqueos = [], [], []
    for nombre in ("aplicar_enrutado_coste", "preflight_ticket_motor", "anotar_presupuesto", "continuar_pr_si_hay",
                   "_traza", "_traza_datos", "anotar_resultado", "anotar_coste_real", "retrospectiva_de_fallo",
                   "_cerrar_gasto", "_marca", "proponer_division", "comentar_info", "cerrar_en_jira",
                   "cerrar_turno_reintento"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    monkeypatch.setattr(d, "cortar_reintentos", lambda _t: False)
    monkeypatch.setattr(d, "reclamar_seguro", lambda _t: True)
    monkeypatch.setattr(d, "_traza_iniciar", lambda *a, **k: None)
    monkeypatch.setattr(d, "_traza_commits", lambda *a: [])
    monkeypatch.setattr(d, "_traza_coste", lambda _t: None)
    monkeypatch.setattr(d, "reintento_de", lambda _k: None)
    monkeypatch.setattr(d, "_reanudar_trabajo", lambda *a: None)
    monkeypatch.setattr(d, "validar_con_correccion", lambda *a: None)
    monkeypatch.setattr(d, "publicar", lambda t, ruta, rama, datos: ("1.0.1", "u"))
    monkeypatch.setattr(d, "bloquear", lambda t, motivo, *a, **k: bloqueos.append(motivo))

    def agente(t, ruta, *a):
        lanzados.append(t["clave"])
        escribir(ruta, {"app.txt": "trabajo hecho\n"}, "ARQ-1: hecho")
        commits.append(git(ruta, "rev-parse", "HEAD"))
        return {"resultado": "ok", "plan": "p", "veredicto": "APROBADO"}

    def sin_tope(t, ruta):
        t["_hallazgos_pendientes"] = "falla test_x"
        raise d.ErrorTopeSinLanzar(TOPE)

    monkeypatch.setattr(d, "lanzar_agente", agente)
    monkeypatch.setattr(d, "verificar_con_correccion", sin_tope)
    config = SimpleNamespace(modelo="m", tallas={})
    d.procesar_ticket(ticket(), config, [])
    assert bloqueos[0].startswith("Tope agotado (no es un fallo del código)")
    assert "continúa desde la rama ARQ-1-algo" in bloqueos[0]
    assert not (m.raiz / "ARQ-1").exists()

    vistos = []

    def corregir(t, ruta, hallazgos, vuelta, origen, **k):
        vistos.append((git(ruta, "rev-parse", "HEAD"), hallazgos, t["inicio_ticket"] > "2026-01-02"))

    monkeypatch.setattr(d, "corregir_con_programador", corregir)
    monkeypatch.setattr(d, "verificar_con_correccion", lambda *a: None)
    d.procesar_ticket(ticket(), config, [])
    assert lanzados == ["ARQ-1"]  # no se rehace
    assert vistos == [(commits[0], "falla test_x", True)]
    assert not d.ruta_trabajo_tope("ARQ-1").exists()


def test_fallo_del_codigo_no_se_presenta_como_tope():
    assert d.causa_de_fallo(d.ErrorTopeSinLanzar(TOPE)) == "tope"
    assert d.causa_de_fallo(RuntimeError("tests en rojo")) != "tope"


def test_poner_al_dia_sin_tope_avisa_una_vez_con_gasto_y_enlace(m):
    pr = m.pr(1, {"app.txt": "rama\n"})
    m.avanzar_main({"app.txt": "main\n"})

    def corregir(*a):
        raise d.ErrorTopeSinLanzar(TOPE)

    for _ in range(3):
        d.atender_pr.atender_prs(d, detalle=lambda k: {"clave": k, "tipo": "Tarea"},
                                 puede_modelo=lambda t: "", corregir=corregir)
    assert len(m.comentarios) == 1
    texto = m.comentarios[0][1]
    assert "tope agotado" in texto and "2.49 de 1.80 $eq" in texto and pr["url"] in texto
