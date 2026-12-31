"""ARQ-312: lo que el motor no puede resolver se aparta como «manual» o «aplazado», no como «bloqueado»."""
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import despachador as d  # noqa: E402
import motor_codex  # noqa: E402


@pytest.fixture
def jira(monkeypatch):
    llamadas = {"jira": [], "comentarios": []}
    monkeypatch.setattr(d, "jira", lambda *a: llamadas["jira"].append(a))
    monkeypatch.setattr(d, "comentar", lambda clave, texto: llamadas["comentarios"].append(texto))
    monkeypatch.setattr(d, "anotar_estado", lambda *a, **k: None)
    monkeypatch.setattr(d, "log", lambda *a: None)
    return llamadas


@pytest.mark.parametrize("etiqueta", ["manual", "aplazado"])
def test_etiqueta_mueve_y_comenta_el_motivo(jira, etiqueta):
    with pytest.raises(d.ErrorEnEspera) as error:
        d.exigir_no_en_espera({"resultado": etiqueta, "motivo": "falta la factura"})
    d.apartar({"clave": "ARQ-1"}, error.value, Path("x.log"))
    assert jira["jira"] == [("issue", "edit", "ARQ-1", "--label", etiqueta, "--no-input"),
                            ("issue", "move", "ARQ-1", d.T_POR_HACER)]
    assert "falta la factura" in jira["comentarios"][0]


@pytest.mark.parametrize("datos", [{"resultado": "bloqueado", "motivo": "tests rotos"},
                                   {"resultado": "manual", "motivo": " "}, {"resultado": "ok"}])
def test_lo_demas_no_se_aparta(datos):
    d.exigir_no_en_espera(datos)


def test_si_la_etiqueta_falla_se_bloquea(jira, monkeypatch):
    def jira_caido(*a):
        raise RuntimeError("Jira caído")
    bloqueos = []
    monkeypatch.setattr(d, "jira", jira_caido)
    monkeypatch.setattr(d, "bloquear", lambda t, motivo, *a, **k: bloqueos.append(motivo))
    d.apartar({"clave": "ARQ-1"}, d.ErrorEnEspera("manual", "comprar dominio"), Path("x.log"))
    assert "comprar dominio" in bloqueos[0]


@pytest.mark.parametrize("clave,motivo,resultado,motor", [
    ("ARQ-1", "sin evidencia", "aplazado", "codex"),
    *((clave, motivo, resultado, motor) for clave, motivo in json.loads(
        (Path(__file__).parent / "fixtures/motivos_web_arq360.json").read_text()).items()
      for resultado, motor in [("aplazado", "codex"), ("bloqueado", "opencode")]),
])
def test_procesar_ticket_no_lo_cuenta_como_fallo(jira, monkeypatch, tmp_path, clave, motivo, resultado, motor):
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "motor_fuera", lambda motor, ahora: "")
    monkeypatch.setattr(d, "leer_limites_codex", lambda: {"sesion": {"pct": 0}, "semana": {"pct": 0}})
    vistos = {}
    for nombre in ("preflight_ticket_motor", "aplicar_enrutado_coste", "anotar_presupuesto", "_marca",
                   "anotar_coste_real", "_traza", "exigir_sin_rama_previa", "proponer_division", "limpiar"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    monkeypatch.setattr(d, "cortar_reintentos", lambda t: False)
    monkeypatch.setattr(d, "reclamar_seguro", lambda t: True)
    monkeypatch.setattr(d, "_traza_iniciar", lambda *a, **k: None)
    monkeypatch.setattr(d, "_reanudar_trabajo", lambda *a: None)
    monkeypatch.setattr(d, "preparar_worktree", lambda t: (tmp_path, "rama"))
    datos = {"resultado": resultado, "motivo": motivo}

    def lanzar(t, *args):
        d.exigir_relevo_web(t, datos)
        d.exigir_no_en_espera(datos)

    monkeypatch.setattr(d, "lanzar_agente", lanzar)
    monkeypatch.setattr(d, "anotar_resultado", lambda t, final, *a: vistos.update(final=final))
    monkeypatch.setattr(d, "_cerrar_gasto", lambda *a: None)
    monkeypatch.setattr(d, "bloquear", mock.Mock(side_effect=AssertionError("no debe bloquear")))
    t = {"clave": clave, "talla": d.TALLAS["talla-s"], "motor": motor, "modo_auto": True}
    config = d.config_despachador.cargar(None, {})
    assert d.procesar_ticket(t, config, []) == (0, True)
    assert vistos["final"] == "espera"
    if clave == "ARQ-1":
        assert jira["jira"][0][4] == "aplazado"
    else:
        assert jira["jira"] == [("issue", "move", clave, d.T_POR_HACER)]
        assert d.requiere_claude_web({"clave": clave})
        d.exigir_relevo_web(t, datos)  # la reserva persistida impide repetir el relevo
        d.exigir_relevo_web({**t, "clave": "ARQ-2", "modo_auto": False}, datos)
        d.exigir_relevo_web({**t, "clave": "ARQ-2", "motor": "claude"}, datos)


def test_la_espera_no_altera_la_racha_de_fallos():
    registros = [{"inicio": "1", "resultado": "fallo"}, {"inicio": "2", "resultado": "espera"}]
    assert d.fallos_seguidos(registros) == 1


@pytest.mark.parametrize("etiqueta", ["manual", "aplazado"])
def test_codex_admite_declararlo(tmp_path, etiqueta):
    datos = {"resultado": etiqueta, "plan": "p", "resumen": "", "veredicto": "BLOQUEADO", "hallazgos": "",
             "skills": [], "tests": [], "motivo": "falta"}
    motor_codex.validar_y_guardar_salida(json.dumps(datos), "completa", tmp_path / "r.json")


@pytest.mark.parametrize("etiqueta", ["manual", "aplazado"])
def test_codex_admite_declararlo_al_refinar(tmp_path, etiqueta):
    assert etiqueta in motor_codex.output_schema_for("refinado")["properties"]["resultado"]["enum"]
    datos = {"resultado": etiqueta, "spec": "", "escenarios": [], "motivo": "falta"}
    motor_codex.validar_y_guardar_salida(json.dumps(datos), "refinado", tmp_path / "r.json")
    with pytest.raises(Exception, match="sin motivo"):
        motor_codex.validar_y_guardar_salida(json.dumps({**datos, "motivo": " "}), "refinado", tmp_path / "r.json")


def test_refinar_aparta_sin_mover_el_ticket(jira, monkeypatch, tmp_path):
    resultado = tmp_path / "resultado.json"
    for nombre in ("exigir_guardarrailes", "prompt_refinado", "_marca", "anotar_coste_real", "_cerrar_gasto", "limpiar"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    monkeypatch.setattr(d, "preparar_worktree", lambda t: (tmp_path, "rama"))
    monkeypatch.setattr(d, "_ejecutar_motor", lambda *a, **k: resultado.write_text(
        json.dumps({"resultado": "manual", "motivo": "crear la cuenta"})))
    monkeypatch.setattr(d, "retrospectiva_de_fallo", mock.Mock(side_effect=AssertionError("no es un fallo")))
    t = {"clave": "ARQ-1", "talla": d.TALLAS["talla-s"]}
    assert d.refinar_ticket(t, Path("x.log"), resultado) == (0, False)
    assert jira["jira"] == [("issue", "edit", "ARQ-1", "--label", "manual", "--no-input")]
    assert "crear la cuenta" in jira["comentarios"][0]


def test_lanzar_agente_convierte_el_resultado_en_espera(tmp_path, monkeypatch):
    resultado = tmp_path / "resultado.json"
    monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(d, "log", lambda *a: None)
    monkeypatch.setattr(d, "exigir_guardarrailes", lambda ruta: None)
    monkeypatch.setattr(d, "_ejecutar_motor", lambda *a, **k: resultado.write_text(
        json.dumps({"resultado": "aplazado", "motivo": "sin fuente"})))
    t = {"clave": "ARQ-1", "tipo": "Tarea", "resumen": "r", "descripcion": "d", "comentarios": ""}
    with pytest.raises(d.ErrorEnEspera, match="sin fuente"):
        d.lanzar_agente(t, tmp_path, resultado, tmp_path / "agente.log")
