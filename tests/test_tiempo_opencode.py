"""ARQ-415: devolución y relevo tras el timeout, con motores y Jira simulados."""
import datetime as dt
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from tests.test_rescate_checkpoints import d, git, repo  # noqa: F401
from tests.test_selector_auto import issue

CLAVE = "ARQ-9"
MOTIVO = "opencode agotó los 60 minutos"
AHORA = dt.datetime(2026, 12, 30, 18, 36)


@pytest.fixture
def pasada(monkeypatch, tmp_path):
    p = SimpleNamespace(
        ticket={"clave": CLAVE, "resumen": "algo", "talla": d.TALLAS["talla-s"]},
        config=SimpleNamespace(modelo="simulado", tallas={}),
        remoto=Mock(side_effect=lambda *a, **k: (0, "[]" if a[0] == "gh" else "", "")),
        lanzar=Mock(),
        ruta=tmp_path / CLAVE,
    )
    p.ruta.mkdir()
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "consumo.jsonl")
    monkeypatch.setattr(d, "LATIDO", tmp_path / "latido.json")
    for nombre in ("jira", "comentar_info", "comentar", "anotar_estado", "anotar_coste_real",
                   "_cerrar_gasto", "_marca", "cerrar_turno_reintento", "preflight_ticket_motor",
                   "anotar_presupuesto", "_traza", "_traza_datos", "proponer_division", "continuar_pr_si_hay",
                   "limpiar", "log"):
        monkeypatch.setattr(d, nombre, Mock())
    for nombre in ("freno_pr_abiertos", "cerrar_si_ya_fusionado", "_traza_iniciar", "_reanudar_trabajo",
                   "_traza_datos_publicados", "reintento_de", "retrospectiva_de_fallo", "aviso_rescate"):
        monkeypatch.setattr(d, nombre, Mock(return_value={}))
    monkeypatch.setattr(d, "siguiente_ticket", Mock(return_value=p.ticket))
    monkeypatch.setattr(d, "reclamar_seguro", Mock(return_value=True))
    monkeypatch.setattr(d, "preparar_worktree", Mock(return_value=(p.ruta, f"{CLAVE}-algo")))
    monkeypatch.setattr(d, "sh_resultado", p.remoto)
    monkeypatch.setattr(d, "lanzar_agente", p.lanzar)
    adaptador = Mock()
    adaptador.diagnosticar.return_value = d.contrato_motores.DiagnosticoMotor(True, "")
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, "legacy-opencode", adaptador)
    monkeypatch.setattr(d.contrato_motores, "preflight", Mock())
    return p


def agotar(ruta, log, rol="programador"):
    # ARQ-414 reprodujo TimeoutExpired a 3599 s. Se sustituye el prompt del incidente.
    argv = ["opencode", "run", "--agent", f"factory-{rol}", "PROMPT OMITIDO"]
    ejecutar = Mock(side_effect=subprocess.TimeoutExpired(argv, 3599))
    with log.open("w+") as salida:
        d.correr_opencode(ejecutar, argv, salida, rol, cwd=ruta, env={})


@pytest.mark.parametrize("via", ["auto", "fijo", "respaldo"])
def test_devuelve_y_filtra_solo_opencode(pasada, monkeypatch, via):
    p = pasada
    seleccionar = d._elegir_de_issues
    p.lanzar.side_effect = lambda t, ruta, resultado, log: agotar(ruta, log)
    if via == "respaldo":
        assert d.intentar_con_opencode(p.config, [], AHORA) == 0
    else:
        monkeypatch.setenv("DESPACHADOR_MOTOR", "opencode")
        if via == "auto":
            p.ticket.update(motor="opencode", modo_auto=True)
            monkeypatch.setattr(d, "motor_fuera", lambda *a: "")
        assert d.procesar_ticket(p.ticket, p.config, []) == (1, True)
    assert d.jira.call_args_list == [call("issue", "move", CLAVE, d.T_POR_HACER)]
    rama = f"{CLAVE}-algo"
    assert p.remoto.call_args_list == [
        call("git", "ls-remote", "--heads", "origin", f"refs/heads/{rama}", cwd=p.ruta),
        call("gh", "pr", "list", "--head", rama, "--state", "all", "--json", "url", cwd=p.ruta),
    ]
    comentario = d.comentar_info.call_args.args[1]
    assert MOTIVO in comentario and "PROMPT OMITIDO" not in comentario
    registros = d.leer_consumo(d.CONSUMO)
    fila, = registros
    assert (fila["motor"], fila["causa_fallo"], fila["devuelto_motor"], fila["detalle_motor"]) == (
        "opencode", "tiempo", True, MOTIVO)
    assert d.motor_empezado(CLAVE, registros) == ""
    assert d.racha_del_ticket(registros, CLAVE) == []
    assert not d.freno_motor(registros * d.MAX_FALLOS_MOTOR)

    monkeypatch.setattr(d, "filtrar_main_en_rojo", lambda candidatos: candidatos)
    monkeypatch.setattr(d, "enfoque_configurado", lambda: ())
    monkeypatch.setattr(d, "dependencias_textuales_pendientes", lambda *a: [])
    for motor, solo in (("opencode", False), (None, True), (None, False), ("codex", False), ("claude", False)):
        monkeypatch.setenv("DESPACHADOR_MOTOR", motor or "opencode")
        elegido = seleccionar([issue(9)], registros, d.Presupuesto(), AHORA, True, solo, {}, False,
                               True, frozenset(), motor, False, None)
        if motor in ("codex", "claude"):
            assert elegido["clave"] == CLAVE
        else:
            assert elegido is None
    assert sum("ya fue devuelto para otro motor" in c.args[0] for c in d.log.call_args_list) == 3


@pytest.mark.parametrize("respuestas", [[(0, "rama", "")], [(0, "", ""), (0, '[{"url":"pr"}]', "")],
                                        [(124, "", "timeout")], [(0, "", ""), (0, "{", "")]])
def test_sin_ausencia_verificada_no_hay_relevo(pasada, respuestas):
    pasada.remoto.side_effect = respuestas
    pasada.lanzar.side_effect = lambda t, ruta, resultado, log: agotar(ruta, log)
    d.intentar_con_opencode(pasada.config, [], AHORA)
    assert call("issue", "edit", CLAVE, "--label", d.ETIQUETA_BLOQUEO, "--no-input") in d.jira.call_args_list
    assert MOTIVO in d.comentar.call_args.args[1]
    d.comentar_info.assert_not_called()


@pytest.mark.parametrize("motor,origen", [("opencode", "Jira"), ("opencode", "git"),
                                         ("opencode", "tests"), ("claude", "claude"), ("codex", "codex")])
def test_otros_timeouts_siguen_el_fallo_normal(pasada, motor, origen):
    pasada.ticket["motor"] = motor
    pasada.lanzar.side_effect = subprocess.TimeoutExpired(origen, 120)
    assert d.procesar_ticket(pasada.ticket, pasada.config, []) == (1, True)
    pasada.remoto.assert_not_called()
    assert call("issue", "edit", CLAVE, "--label", d.ETIQUETA_BLOQUEO, "--no-input") in d.jira.call_args_list
    assert "timed out" in d.comentar.call_args.args[1]


@pytest.mark.parametrize("rol", ["validador", "diagnostico"])
def test_timeout_auxiliar_opencode_conserva_su_tipo(tmp_path, rol):
    with pytest.raises(subprocess.TimeoutExpired):
        agotar(tmp_path, tmp_path / "opencode.log", rol)


def test_otro_motor_respeta_tope_de_fallos_de_motor(pasada):
    p = pasada
    p.lanzar.side_effect = lambda t, ruta, resultado, log: agotar(ruta, log)
    d.intentar_con_opencode(p.config, [], AHORA)
    for indice in range(1, d.MAX_REINTENTOS_MOTOR):
        registros = d.leer_consumo(d.CONSUMO)
        inicio = f"2026-12-30T19:00:0{indice}"
        d.anotar_consumo(d.CONSUMO, {"clave": CLAVE, "motor": "codex", "inicio": inicio, "coste": 0.0})
        ticket = {"clave": CLAVE, "motor": "codex", "inicio": inicio, "talla": p.ticket["talla"], "resumen": "algo"}
        d.preparar_worktree.side_effect = d.traspasos.ErrorRegistro("registro incompleto")
        d.procesar_ticket(ticket, p.config, registros)
    assert d.jira.call_args_list.count(call("issue", "edit", CLAVE, "--label",
                                            d.ETIQUETA_BLOQUEO, "--no-input")) == 1
    assert d.leer_consumo(d.CONSUMO)[-1]["corte_reintentos"] is True


def test_fallo_real_de_motor_opencode_no_activa_el_filtro():
    # Proyección de los campos usados de la fila de ARQ-376 del consumo local.
    filas = d.leer_consumo(Path(__file__).parent / "datos" / "consumo-arq-415.jsonl")
    assert filas[0]["devuelto_motor"] is True
    assert d.tickets_devueltos_opencode(filas) == set()


def test_codex_recibe_checkpoint_preservado(repo, monkeypatch):
    ticket = {"clave": CLAVE, "resumen": "algo", "motor": "opencode"}
    ruta, rama = d.preparar_worktree(ticket)
    almacen = d.traspasos.AlmacenEjecuciones(d.LOGS)
    estado = almacen.iniciar(CLAVE, rama, str(ruta), motor="opencode")
    (ruta / "f.txt").write_text("avance sin commit")
    monkeypatch.setattr(d, "jira", Mock())
    monkeypatch.setattr(d, "comentar_info", Mock())
    monkeypatch.setattr(d, "anotar_estado", Mock())
    monkeypatch.setattr(d, "cerrar_turno_reintento", Mock())
    ejecutar = d.sh_resultado
    monkeypatch.setattr(d, "sh_resultado", lambda *a, **k: (0, "[]", "") if a[0] == "gh" else ejecutar(*a, **k))
    with pytest.raises(d.ErrorTiempoAgenteOpencode) as fallo:
        agotar(ruta, d.LOGS / "opencode.log")
    d.resolver_relevo_opencode(ticket, fallo.value, ruta, rama, d.LOGS / "opencode.log")
    d.anotar_resultado(ticket, "fallo", False, [], "tiempo")
    d.limpiar(ticket, ruta, rama, rescatar=True)
    assert (ruta / "f.txt").read_text() == "avance sin commit"
    assert d.motor_empezado(CLAVE, d.leer_consumo(d.CONSUMO)) == ""

    codex = {"clave": CLAVE, "resumen": "algo", "motor": "codex"}
    nueva, _ = d.preparar_worktree(codex)
    assert (nueva / "f.txt").read_text() == "base"
    rescate, = codex["rescates"]
    assert git(repo, "show", f"{rescate}:f.txt") == "avance sin commit"
    carpeta = almacen.ruta(CLAVE, estado["execution_id"])
    assert (carpeta / "interrumpida-cambio-motor.json").is_file()
