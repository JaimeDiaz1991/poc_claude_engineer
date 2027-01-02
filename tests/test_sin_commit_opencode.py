"""ARQ-431: OpenCode y Jira simulados, worktree y rescates reales."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import call

import pytest

from tests.test_opencode_evidencia import Motor
from tests.test_rescate_checkpoints import RAMA, repo, git  # noqa: F401
from tests.test_selector_auto import issue
from tests.test_tiempo_opencode import AHORA, CLAVE, d, pasada  # noqa: F401

LIMPIAR = d.limpiar
EJECUTAR = d.sh_resultado
RAIZ = Path(__file__).parent
# Mensaje final del programador en ARQ-377, extraído de su log del 31 de diciembre.
RESPUESTA = (RAIZ / "datos" / "opencode-arq-377.txt").read_text()


def programar(_ticket, ruta, _resultado, log, respuesta=RESPUESTA):
    return d.lanzar_opencode("P", ruta, log, correr=Motor("Plan", respuesta))


@pytest.fixture
def intento(pasada, repo, monkeypatch):
    p = pasada
    p.ruta.rmdir()
    git(repo, "worktree", "add", "-b", RAMA, str(p.ruta), "origin/main")
    p.ticket.update(motor="opencode", descripcion="")
    monkeypatch.setattr(d, "limpiar", LIMPIAR)
    monkeypatch.setattr(d, "sh_resultado",
                        lambda *a, **k: (0, "[]", "") if a[0] == "gh" else EJECUTAR(*a, **k))
    p.lanzar.side_effect = programar
    return p


@pytest.mark.parametrize("con_cambios", [True, False])
@pytest.mark.parametrize("via,pr_cerrado", [
    ("auto", False), ("fijo", False), ("respaldo", False), ("auto", True),
])
@pytest.mark.parametrize("con_fallos_previos", [False, True])
def test_sin_commit_se_devuelve_y_se_rescata_antes_de_limpiar(
    intento, repo, monkeypatch, con_cambios, via, pr_cerrado, con_fallos_previos,
):
    p = intento
    if pr_cerrado:
        # Git consulta el remoto local sin la rama del intento anterior.
        def consultar(*args, **kwargs):
            if args[0] == "gh":
                estado = args[args.index("--state") + 1]
                return 0, '[{"url":"pr-cerrado"}]' if estado == "all" else "[]", ""
            return EJECUTAR(*args, **kwargs)

        monkeypatch.setattr(d, "sh_resultado", consultar)
    if con_fallos_previos:
        # Combina muestras reales de un fallo ordinario y de una devolución de motor.
        d.CONSUMO.parent.mkdir(parents=True, exist_ok=True)
        fallo, = d.leer_consumo(RAIZ / "fixtures" / "consumo_opencode_bolo258.jsonl")
        devuelto, = d.leer_consumo(RAIZ / "datos" / "consumo-arq-415.jsonl")
        d.anotar_consumo(d.CONSUMO, dict(fallo, clave=CLAVE))
        for indice in range(1, d.MAX_REINTENTOS_MOTOR):
            d.anotar_consumo(d.CONSUMO, dict(devuelto, clave=CLAVE, inicio=f"2026-12-28T00:00:0{indice}"))
    previos = d.leer_consumo(d.CONSUMO)
    racha_previa = d.racha_del_ticket(previos, CLAVE)
    assert len(racha_previa) == int(con_fallos_previos)
    if con_cambios:
        (p.ruta / "f.txt").write_text("índice")
        git(p.ruta, "add", "f.txt")
        (p.ruta / "f.txt").write_text("worktree")
        (p.ruta / "nuevo.txt").write_text("nuevo")

    def comprobar_rescate_al_devolver(*_args):
        ramas = git(repo, "branch", "--list", "rescate/*", "--format=%(refname:short)").splitlines()
        if con_cambios:
            rama, = ramas
            assert git(repo, "show", f"{rama}^:f.txt") == "índice"
            assert git(repo, "show", f"{rama}:f.txt") == "worktree"
            assert git(repo, "show", f"{rama}:nuevo.txt") == "nuevo"
            assert git(repo, "rev-parse", RAMA) == git(repo, "rev-parse", "origin/main")
        else:
            assert ramas == []

    d.jira.side_effect = comprobar_rescate_al_devolver
    if via == "respaldo":
        assert d.intentar_con_opencode(p.config, previos, AHORA) == 0
    else:
        p.ticket["modo_auto"] = via == "auto"
        monkeypatch.setattr(d, "motor_fuera", lambda *a: "")
        assert d.procesar_ticket(p.ticket, p.config, previos) == (1, True)

    d.jira.assert_called_once_with("issue", "move", CLAVE, d.T_POR_HACER)
    comentario = d.comentar_info.call_args.args[1]
    assert "opencode terminó sin commit" in comentario
    if con_cambios:
        rescate, = p.ticket["rescates"]
        assert rescate in comentario
    else:
        assert "rescate/" not in comentario
    assert not p.ruta.exists()
    assert not list(d.LOGS.rglob("incompleta.json"))
    assert list(d.LOGS.rglob("huerfana-*.json"))
    registros = d.leer_consumo(d.CONSUMO)
    fila, = registros[len(previos):]
    assert fila["causa_fallo"] == "sin_commit" and fila["devuelto_motor"] is True
    assert "corte_reintentos" not in fila
    assert d.racha_del_ticket(registros, CLAVE) == racha_previa
    assert d.motor_empezado(CLAVE, registros) == ""
    d.cerrar_turno_reintento.assert_called_once_with(CLAVE, sin_contar=True)

    monkeypatch.setattr(d, "filtrar_main_en_rojo", lambda candidatos: candidatos)
    monkeypatch.setattr(d, "enfoque_configurado", lambda: ())
    monkeypatch.setattr(d, "dependencias_textuales_pendientes", lambda *a: [])
    # Comprueba el enrutado una vez transcurrida la pausa global por fallos.
    siguiente_pasada = datetime.fromisoformat(fila["inicio"]) + timedelta(seconds=d.PAUSA_POR_FALLOS)
    for motor, solo in (("opencode", False), (None, True), ("codex", False), ("claude", False)):
        elegido = d._elegir_de_issues([issue(9)], registros, d.Presupuesto(), siguiente_pasada,
                                      True, solo, {}, False, True, frozenset(), motor, False, None)
        if motor in ("codex", "claude"):
            assert elegido["clave"] == CLAVE
        else:
            assert elegido is None


@pytest.mark.parametrize("estado,consulta", [
    ("open", (0, '[{"url":"pr-abierto"}]', "")),
    ("merged", (0, '[{"url":"pr-fusionado"}]', "")),
    ("merged", (1, "", "error de consulta")),
])
def test_sin_commit_exige_descartar_pr_abierto_o_fusionado(intento, monkeypatch, estado, consulta):
    p = intento
    (p.ruta / "f.txt").write_text("avance sin commit")

    def consultar(*args, **kwargs):
        if args[0] == "gh":
            return consulta if args[args.index("--state") + 1] == estado else (0, "[]", "")
        return EJECUTAR(*args, **kwargs)

    monkeypatch.setattr(d, "sh_resultado", consultar)
    d.procesar_ticket(p.ticket, p.config, [])
    assert call("issue", "edit", CLAVE, "--label", d.ETIQUETA_BLOQUEO, "--no-input") in d.jira.call_args_list
    assert not p.ticket.get("devuelto_motor")
    assert not p.ticket.get("rescates")
    assert (p.ruta / "f.txt").read_text() == "avance sin commit"


def test_si_falla_el_rescate_se_bloquea_y_conserva_el_worktree(intento, repo):
    p = intento
    git(repo, "branch", "rescate", "main")
    (p.ruta / "nuevo.txt").write_text("todavía aquí")
    d.procesar_ticket(p.ticket, p.config, [])
    assert call("issue", "edit", CLAVE, "--label", d.ETIQUETA_BLOQUEO, "--no-input") in d.jira.call_args_list
    assert "No pude completar el rescate en rescate/" in d.comentar.call_args.args[1]
    d.comentar_info.assert_not_called()
    assert (p.ruta / "nuevo.txt").read_text() == "todavía aquí"
    assert list(d.LOGS.rglob("incompleta.json"))


@pytest.mark.parametrize("motor", ["codex", "claude"])
def test_si_el_motor_siguiente_no_hace_cambios_se_bloquea(intento, motor):
    p = intento
    d.procesar_ticket(p.ticket, p.config, [])
    registros = d.leer_consumo(d.CONSUMO)
    d.jira.reset_mock()
    d.comentar_info.reset_mock()
    p.lanzar.side_effect = d.ErrorSinCambios("El agente no hizo cambios")
    ticket = {"clave": CLAVE, "motor": motor, "talla": p.ticket["talla"], "resumen": "algo"}
    d.procesar_ticket(ticket, p.config, registros)
    assert call("issue", "edit", CLAVE, "--label", d.ETIQUETA_BLOQUEO, "--no-input") in d.jira.call_args_list
    d.comentar_info.assert_not_called()
    assert not ticket.get("devuelto_motor")


@pytest.mark.parametrize("decision", ["BLOQUEADO", "RECHAZADO", "APLAZADO"])
def test_decision_explicita_tiene_precedencia(intento, decision):
    p = intento
    # Motivo real de BOLO-259. Se varía el estado para comprobar su precedencia.
    motivo = json.loads((RAIZ / "fixtures" / "motivos_web_arq360.json").read_text())["BOLO-259"]
    p.lanzar.side_effect = lambda *args: programar(*args, respuesta=f"{decision}\n{motivo}")
    d.procesar_ticket(p.ticket, p.config, [])
    assert not p.ticket.get("devuelto_motor")
    if decision == "APLAZADO":
        assert call("issue", "edit", CLAVE, "--label", "aplazado", "--no-input") in d.jira.call_args_list
        assert motivo in d.comentar_info.call_args.args[1]
    else:
        assert call("issue", "edit", CLAVE, "--label", d.ETIQUETA_BLOQUEO, "--no-input") in d.jira.call_args_list
        assert decision in d.comentar.call_args.args[1]
