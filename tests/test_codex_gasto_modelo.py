"""ARQ-303: modelo real, tokens reales y precio por modelo en el gasto de Codex. App-server simulado."""

import datetime as dt
from decimal import Decimal
import json

import pytest

import despachador
import gasto
from motor_codex import CodexAppServerAdapter
from tests.test_motor_codex import FakeProcess

LUNA_HOY = {"input": Decimal("0.10"), "cached": Decimal("0.01"), "cache_write": Decimal("0.25"),
            "output": Decimal("0.50")}


def adaptador(modelo, modo="completed"):
    procesos = []

    def arrancar():
        proceso = FakeProcess(modo)
        proceso.model = modelo
        procesos.append(proceso)
        return proceso

    return CodexAppServerAdapter(process_factory=arrancar, binary_exists=lambda: True), procesos


@pytest.fixture
def libro(monkeypatch, tmp_path):
    filas, consumo = [], []
    monkeypatch.setattr(despachador, "_apuntar_gasto",
                        lambda _t, campos=None, **kw: filas.append(campos() if campos else kw))
    monkeypatch.setattr(despachador, "anotar_consumo", lambda _ruta, dato: consumo.append(dato))
    monkeypatch.setattr(despachador, "log", lambda *_a, **_k: None)
    monkeypatch.setattr(despachador, "aviso_talla", lambda *_a, **_k: None)
    monkeypatch.setattr(despachador, "alertas_presupuesto", lambda: None)
    monkeypatch.setattr(despachador, "leer_consumo", lambda *_a, **_k: [])
    monkeypatch.setattr(despachador, "LOGS", tmp_path)
    return filas, consumo


def ejecutar(monkeypatch, tmp_path, motor, fase="completa"):
    monkeypatch.setitem(despachador.ADAPTADORES_EJECUCION, "codex-app-server", motor)
    return despachador._ejecutar_motor(
        {"clave": "ARQ-303", "motor": "codex"}, tmp_path, "prompt", despachador.TALLAS["talla-s"], 1.8,
        tmp_path / "codex.log", tmp_path / "resultado.json", fase=fase, vuelta=int(fase != "completa"))


TOKENS = {"entrada": 100, "salida": 100, "cache_lectura": 0, "cache_creacion": 0, "razonamiento": 0}


def test_libro_y_consumo_con_la_forma_real_de_usage(monkeypatch, tmp_path, libro):
    filas, consumo = libro
    motor, _ = adaptador("gpt-6.2-sol")

    ejecutar(monkeypatch, tmp_path, motor)

    assert filas[0]["tokens"] == TOKENS
    assert filas[0]["modelo"] == consumo[0]["modelo"] == "gpt-6.2-sol"
    assert filas[0]["coste_nativo_micro"] == 100 * 2 + 100 * 10
    assert (consumo[0]["factor_tope"], consumo[0]["tope"], consumo[0]["tokens"]) == (20.0, 6.0, 200)


def test_turno_con_error_conserva_tokens_y_modelo(monkeypatch, tmp_path, libro):
    filas, consumo = libro
    motor, _ = adaptador("gpt-6.2-sol", "umbral")

    with pytest.raises(RuntimeError):
        ejecutar(monkeypatch, tmp_path, motor)

    assert filas[0]["resultado"] == "error"
    assert filas[0]["tokens"]["salida"] == 560_000
    assert filas[0]["modelo"] == consumo[0]["modelo"] == "gpt-6.2-sol"


@pytest.mark.parametrize("fase", ["correccion", "validacion"])
def test_correccion_y_validacion_rellenan_tokens(monkeypatch, tmp_path, libro, fase):
    filas, consumo = libro
    motor, _ = adaptador("gpt-6.2-sol")
    if fase == "correccion":
        with pytest.raises(RuntimeError):  # el simulador responde con el formato de la ejecución completa
            ejecutar(monkeypatch, tmp_path, motor, fase)
        assert filas[0]["tokens"] == TOKENS and filas[0]["modelo"] == "gpt-6.2-sol"
        return
    monkeypatch.setitem(despachador.ADAPTADORES_EJECUCION, "codex-app-server", motor)
    medida = {}
    with pytest.raises(despachador.ErrorValidadorCodex):
        despachador.validar_con_codex(tmp_path, "valida", tmp_path / "r.json", tmp_path / "v.log", medida)
    assert medida == {"modelo": "gpt-6.2-sol", "factor_tope": 20.0, "tokens": TOKENS}


def test_preflight_dice_que_modelo_y_que_precio_faltan(monkeypatch):
    motor, procesos = adaptador("gpt-99")
    monkeypatch.setitem(despachador.ADAPTADORES_EJECUCION, "codex-app-server", motor)

    with pytest.raises(despachador.contrato_motores.ErrorPreflightMotor) as error:
        despachador.preflight_ticket_motor("codex", talla="talla-s", presupuesto_usd=1.8)

    assert "gpt-99" in str(error.value) and "output" in str(error.value)
    assert "turn/start" not in [r["method"] for r in procesos[0].requests]


def test_sin_precio_no_inicia_turno(tmp_path):
    motor, procesos = adaptador("gpt-99")

    resultado = motor.ejecutar(roles=("programador",), prompt="p", presupuesto_usd=0.30,
                               contexto={"rol": "programador", "cwd": str(tmp_path),
                                         "resultado": tmp_path / "r.json"})

    assert resultado.estado == "error" and resultado.coste_usd is None
    assert "turn/start" not in [r["method"] for r in procesos[0].requests]


def test_cada_modelo_permite_al_menos_los_tokens_de_hoy():
    tarifas = gasto.cargar_tarifas()
    assert tarifas["motores"]["codex"]["fecha_precios"]
    for modelo in tarifas["motores"]["codex"]["modelos"]:
        precios, tope = gasto.modelo_codex(tarifas, modelo)
        assert all(tope / Decimal("0.30") >= precios[k] / LUNA_HOY[k] for k in precios), modelo


def test_el_tope_de_la_talla_descuenta_en_la_escala_de_referencia():
    ahora = dt.datetime.now().isoformat()
    registros = [{"clave": "ARQ-1", "inicio": ahora, "coste": 4.0, "factor_tope": 20.0, "talla": despachador.TALLAS["talla-s"].nombre},
                 {"clave": "ARQ-1", "inicio": ahora, "coste": 0.5}]
    assert despachador.gastado_en_ticket(registros, "ARQ-1", dt.datetime.min) == pytest.approx(0.7)
    assert despachador.muestras(registros, despachador.TALLAS["talla-s"])[0]["coste"] == pytest.approx(0.2)


def test_preflight_rechaza_un_tope_que_no_cubre_la_reserva(monkeypatch):
    tarifas = gasto.cargar_tarifas()
    tarifas["motores"]["codex"]["modelos"]["gpt-6.2-sol"]["tope_usd"] = 2.0
    motor, _ = adaptador("gpt-6.2-sol")
    motor._tarifas = lambda: tarifas

    diagnostico = motor.diagnosticar()

    assert not diagnostico.disponible
    assert "gpt-6.2-sol" in str(diagnostico) and "reserva" in str(diagnostico)
