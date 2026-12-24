"""Contrato común y preflight de motores; todo offline."""

import pytest
from unittest import mock

import motores


def test_despachador_y_registro_comparten_catalogo():
    import despachador
    import oficina

    assert despachador.MOTORES is motores.MOTORES
    assert oficina.MOTORES is motores.MOTORES
    assert oficina.MOTORES == ("claude", "opencode", "codex")
    assert despachador.ADAPTADORES_EJECUCION["legacy-claude"].contrato is motores.CONTRATOS["claude"]


def test_prioridades_excluidas_vienen_del_contrato():
    import despachador

    assert despachador.es_prioridad_maxima({"prioridad": "Highest"})
    assert not despachador.es_prioridad_maxima({"prioridad": "High"})


def test_preflight_valida_roles_talla_y_presupuesto():
    contrato = motores.preflight("claude", talla="M", presupuesto_usd=1.5)

    assert contrato.roles == motores.ROLES_FACTORÍA
    assert contrato.version == 1
    with pytest.raises(motores.ErrorPreflightMotor, match="talla"):
        motores.preflight("opencode", talla="M")


def test_preflight_rechaza_motor_no_registrado_y_motor_no_disponible():
    contrato = motores.preflight("codex", presupuesto_usd=0.3)
    assert contrato.adaptador == "codex-app-server"
    assert "codex" in motores.MOTORES_DESPACHADOR
    assert "codex" in motores.MOTORES
    with pytest.raises(motores.ErrorPreflightMotor, match="offline"):
        motores.preflight("claude", diagnostico=motores.DiagnosticoMotor(False, "offline"))


def test_codex_preflight_ajusta_talla_por_encima_de_su_cap(monkeypatch, tmp_path):
    import despachador
    from motor_codex import CodexAppServerAdapter

    diagnostico = mock.Mock(return_value=motores.DiagnosticoMotor(True))
    monkeypatch.setitem(despachador.ADAPTADORES_EJECUCION, "codex-app-server",
                        CodexAppServerAdapter(binary_exists=lambda: True, version_reader=lambda: "0.179.0", cwd=tmp_path,
                                              process_factory=lambda: None))
    monkeypatch.setattr(despachador.ADAPTADORES_EJECUCION["codex-app-server"], "diagnosticar", diagnostico)

    xs = despachador.TALLAS["talla-xs"]
    contrato = despachador.preflight_ticket_motor("codex", talla=xs.nombre,
                                                  presupuesto_usd=xs.tope)

    assert contrato.adaptador == "codex-app-server"
    assert despachador.presupuesto_efectivo_motor("codex", xs.tope) == 0.3
    diagnostico.assert_called_once()


def test_codex_preflight_rechaza_presupuesto_inferior_al_minimo_antes_de_claim(monkeypatch, tmp_path):
    import despachador
    from motor_codex import CodexAppServerAdapter, GuardError

    diagnostico = mock.Mock(return_value=motores.DiagnosticoMotor(True))
    monkeypatch.setitem(despachador.ADAPTADORES_EJECUCION, "codex-app-server",
                        CodexAppServerAdapter(binary_exists=lambda: True, version_reader=lambda: "0.179.0", cwd=tmp_path,
                                              process_factory=lambda: None))
    monkeypatch.setattr(despachador.ADAPTADORES_EJECUCION["codex-app-server"], "diagnosticar", diagnostico)

    with pytest.raises(GuardError, match="reserva de salida"):
        despachador.preflight_ticket_motor("codex", talla="M", presupuesto_usd=0.001)
    diagnostico.assert_not_called()


def test_codex_dispatch_uses_worktree_and_normalizes_usage(monkeypatch, tmp_path):
    import despachador
    from motor_codex import CodexAppServerAdapter
    from motores import ResultadoMotor

    observado = {}

    class Adaptador:
        contrato = motores.CONTRATOS["codex"]

        def ejecutar(self, *, roles, prompt, presupuesto_usd, contexto):
            observado.update(roles=roles, prompt=prompt, presupuesto_usd=presupuesto_usd,
                             contexto=contexto)
            return ResultadoMotor(1, "ok", 0.002, {"contadores": {"total": 123}},
                                  {"total_cost_usd": 0.002, "api_error": None, "result": "hecho",
                                   "subagent_stats": {"by_type": {}}},
                                  metadatos={"returncode": 0})

    registros = []
    monkeypatch.setitem(despachador.ADAPTADORES_EJECUCION, "codex-app-server", Adaptador())
    monkeypatch.setattr(despachador, "log", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(despachador, "anotar_consumo", lambda _path, dato: registros.append(dato))
    monkeypatch.setattr(despachador, "aviso_talla", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(despachador, "alertas_presupuesto", lambda: None)
    monkeypatch.setattr(despachador, "leer_consumo", lambda *_args, **_kwargs: [])
    log = tmp_path / "codex.log"

    salida = despachador._ejecutar_motor(
        {"clave": "ARQ-219", "motor": "codex"}, tmp_path, "prompt", despachador.TALLAS["talla-xs"],
        despachador.TALLAS["talla-xs"].tope, log, tmp_path / "resultado.json",
    )

    assert salida["result"] == "hecho"
    assert observado["contexto"]["rol"] == "programador"
    assert observado["contexto"]["cwd"] == str(tmp_path)
    assert observado["presupuesto_usd"] == CodexAppServerAdapter.PRESUPUESTO_MAXIMO_USD
    assert observado["contexto"]["tope"] == CodexAppServerAdapter.PRESUPUESTO_MAXIMO_USD
    assert registros[0]["tope"] == CodexAppServerAdapter.PRESUPUESTO_MAXIMO_USD
    assert registros[0]["tokens"] == 123 and registros[0]["coste_verificado"]
    assert log.read_text() == "hecho"


def test_codex_persists_validated_handoff_checkpoints(tmp_path):
    import despachador
    import traspasos

    almacen = traspasos.AlmacenEjecuciones(tmp_path / "logs")
    estado = almacen.iniciar("ARQ-219", "ARQ-219-test", str(tmp_path))

    final = despachador.guardar_checkpoint_codex(
        almacen, estado, {"plan": "plan del ticket", "hallazgos": "revisión aprobada"})

    guardado = almacen.leer("ARQ-219", estado["execution_id"], "ARQ-219-test", str(tmp_path))
    assert final["phase"] == guardado["phase"] == "completada"
    assert guardado["plan"] == "plan del ticket"
    assert guardado["findings"] == "revisión aprobada"
    assert not (almacen.raiz / "ARQ-219" / "incompleta.json").exists()


def test_codex_prompt_uses_sequential_roles_without_claude_delegation():
    import despachador

    prompt = despachador.prompt_codex_roles(
        "Delega en `planificador` (pásale el ticket completo). Conserva el plan.\n"
        "Delega en `programador` pasando explícitamente el plan de esta ejecución; prueba el cambio.\n"
        "Delega en `revisor` pasando el mismo plan y los hallazgos de esta ejecución."
    )

    assert "Delega" not in prompt
    assert prompt.count("Actúa") == 3


def test_coste_desconocido_exige_tope_finito(monkeypatch):
    monkeypatch.setattr(motores, "CONTRATOS", {
        **motores.CONTRATOS,
        "experimental": motores.ContratoMotor(1, "experimental", motores.ROLES_FACTORÍA, ("XS",), "desconocido", None),
    })
    with pytest.raises(motores.ErrorPreflightMotor, match="coste desconocido"):
        motores.preflight("experimental", talla="XS")
    with pytest.raises(motores.ErrorPreflightMotor, match="no satisface"):
        motores.preflight("experimental", talla="XS", presupuesto_usd=0.3)


@pytest.mark.parametrize("adaptador", [None, "future-adaptador"])
def test_motor_sin_adaptador_implementado_no_caera_en_ruta_de_claude(monkeypatch, tmp_path, adaptador):
    import despachador

    monkeypatch.setattr(motores, "CONTRATOS", {
        **motores.CONTRATOS,
        "experimental": motores.ContratoMotor(1, "experimental", motores.ROLES_FACTORÍA, ("XS",), "presupuesto", adaptador),
    })
    with pytest.raises(motores.ErrorPreflightMotor, match="adaptador de ejecución"):
        despachador._ejecutar_motor(
            {"motor": "experimental"}, tmp_path, "prompt", despachador.TALLAS["talla-xs"],
            0.3, tmp_path / "agente.log", tmp_path / "resultado.json",
        )


def test_preflight_fallido_no_reclama_ticket(monkeypatch, tmp_path):
    import despachador
    from types import SimpleNamespace

    reclamar = mock.Mock()
    refinar = mock.Mock()
    monkeypatch.setattr(despachador, "LOGS", tmp_path)
    monkeypatch.setattr(despachador, "ruta_resultado", lambda _clave: tmp_path / "resultado.json")
    monkeypatch.setattr(despachador, "reclamar_seguro", reclamar)
    monkeypatch.setattr(despachador, "refinar_ticket", refinar)
    monkeypatch.setattr(despachador, "diagnosticar_motor",
                        lambda _motor: motores.DiagnosticoMotor(False, "ejecutable ausente"))
    monkeypatch.setattr(despachador, "_marca", lambda *args, **kwargs: None)
    monkeypatch.setattr(despachador, "log", lambda *_args, **_kwargs: None)
    config = SimpleNamespace(modelo="modelo", tallas={})
    ticket = {"clave": "ARQ-1", "talla": despachador.TALLAS["talla-xs"], "refinar": True}

    assert despachador.procesar_ticket(ticket, config, []) == (0, False)
    reclamar.assert_not_called()
    refinar.assert_not_called()


def test_opencode_indisponible_no_rompe_la_ruta_alternativa(monkeypatch):
    import despachador

    seleccionar = mock.Mock()
    monkeypatch.setattr(despachador, "diagnosticar_motor",
                        lambda _motor: motores.DiagnosticoMotor(False, "opencode ausente"))
    monkeypatch.setattr(despachador, "siguiente_ticket", seleccionar)
    monkeypatch.setattr(despachador, "log", lambda *_args, **_kwargs: None)

    assert despachador.intentar_con_opencode(object(), [], despachador.dt.datetime.now()) == 0
    seleccionar.assert_not_called()


def test_resultado_normalizado_distingue_coste_medible_de_desconocido():
    medido = motores.normalizar_resultado({"total_cost_usd": 0.0, "result": "ok"}, {"tokens": 7})
    desconocido = motores.normalizar_resultado({"result": "sin metadatos"})

    assert (medido.version_contrato, medido.estado, medido.coste_usd, medido.uso) == (1, "ok", 0.0, {"tokens": 7})
    assert desconocido.coste_usd is None
