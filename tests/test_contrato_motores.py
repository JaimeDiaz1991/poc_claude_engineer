"""Contrato común y preflight de motores; todo offline."""

import pytest
from unittest import mock

import motores


def test_despachador_y_registro_comparten_catalogo():
    import despachador
    import oficina

    assert despachador.MOTORES is motores.MOTORES
    assert oficina.MOTORES is motores.MOTORES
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
    with pytest.raises(motores.ErrorPreflightMotor, match="no registrado"):
        motores.preflight("codex")
    with pytest.raises(motores.ErrorPreflightMotor, match="offline"):
        motores.preflight("claude", diagnostico=motores.DiagnosticoMotor(False, "offline"))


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
