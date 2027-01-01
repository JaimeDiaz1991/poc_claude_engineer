"""ARQ-425: telemetría en sombra con relojes y motores simulados. No son medidas del Mac."""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402
import motores  # noqa: E402
import supervisor  # noqa: E402
import telemetria_capacidad as tc  # noqa: E402

CERO = dt.datetime(2027, 1, 1, 10, 0, tzinfo=dt.timezone.utc)
SIN_TRABAJO = {"codex": "sin_candidato", "claude": "cuota", "opencode": "sin_candidato"}


class Reloj:
    """Pared y monotónico separados, para simular reposo y reinicio."""

    def __init__(self):
        self.t, self.m = CERO, 1000.0

    def pasa(self, segundos, dormido=False):
        self.t += dt.timedelta(seconds=segundos)
        self.m += 0 if dormido else segundos

    def opciones(self):
        return {"utc": lambda: self.t, "mono": lambda: self.m, "pulso_s": 3600}


@pytest.fixture
def reloj():
    yield Reloj()
    tc.terminar()


def pasada(logs, reloj, motores_=None, *, freno="ninguno", politica="p", version="1.0.0", dura=10, modo="auto"):
    tc.iniciar(logs, version, **reloj.opciones())
    reloj.pasa(dura)
    tc.evaluacion(modo, SIN_TRABAJO if motores_ is None else motores_, freno=freno, politica=politica)
    tc.terminar()


def ver(logs, reloj, desde=CERO):
    return tc.informe(logs, desde, reloj.t)[1]


def suma(r):
    return sum(r["segundos_observados"].values())


# --- Intervalos ---

def test_falta_de_trabajo_entre_dos_evaluaciones_iguales(tmp_path, reloj):
    pasada(tmp_path, reloj)
    reloj.pasa(500)
    pasada(tmp_path, reloj)
    r = ver(tmp_path, reloj)
    assert r["segundos_observados"]["legitima"] == 500 and suma(r) == r["ventana_s"] == 520
    assert r["libre_por_estado_s"] == {"codex=sin_candidato claude=cuota opencode=sin_candidato": 500}
    assert r["sin_acreditar_s"] == {"mantenimiento": 20}


@pytest.mark.parametrize("cambio,motivo", [
    (dict(motores_={**SIN_TRABAJO, "codex": "cuota"}), "cambio_de_estado"),
    (dict(politica="otra"), "cambio_de_configuracion"),
    (dict(version="1.0.1"), "cambio_de_configuracion"),
])
def test_si_la_segunda_evaluacion_difiere_el_tramo_es_desconocido(tmp_path, reloj, cambio, motivo):
    pasada(tmp_path, reloj)
    reloj.pasa(500)
    pasada(tmp_path, reloj, **cambio)
    r = ver(tmp_path, reloj)
    assert r["cobertura_s"] == 0 and r["sin_acreditar_s"][motivo] == 500


def test_reposo_y_reinicio_no_son_tiempo_libre(tmp_path, reloj):
    pasada(tmp_path, reloj)
    reloj.pasa(500, dormido=True)
    pasada(tmp_path, reloj)
    reloj.pasa(100)
    reloj.m = 3.0
    pasada(tmp_path, reloj)
    r = ver(tmp_path, reloj)
    assert r["cobertura_s"] == 0
    assert r["sin_acreditar_s"]["reposo_o_reloj"] == 500 and r["sin_acreditar_s"]["reinicio"] == 100


def test_una_evaluacion_suelta_no_acredita_nada(tmp_path, reloj):
    pasada(tmp_path, reloj)
    reloj.pasa(300)
    r = ver(tmp_path, reloj)
    assert r["cobertura_s"] == 0 and r["ociosidad_pct_ventana_conocida"] is None
    assert r["sin_acreditar_s"]["sin_cierre"] == 300


def test_la_evidencia_caduca_a_los_600_segundos(tmp_path, reloj):
    pasada(tmp_path, reloj)
    reloj.pasa(1000)
    pasada(tmp_path, reloj)
    r = ver(tmp_path, reloj)
    assert r["cobertura_s"] == 600 and r["sin_acreditar_s"]["evidencia_caducada"] == 400


def test_pasada_sin_senal_de_fin(tmp_path, reloj):
    tc.iniciar(tmp_path, **reloj.opciones())
    tc.evaluacion("auto", SIN_TRABAJO, politica="p")
    tc._ACTUAL = None  # muere sin escribir «fin»
    reloj.pasa(300)
    pasada(tmp_path, reloj)
    r = ver(tmp_path, reloj)
    assert r["cobertura_s"] == 0 and r["sin_acreditar_s"]["ejecucion_interrumpida"] == 300


def ocupar(logs, reloj, pulsos, cada=300):
    tc.iniciar(logs, "1.0.0", **reloj.opciones())
    tc.ocupar("codex")
    for _ in range(pulsos):
        reloj.pasa(cada)
        tc._ACTUAL.emitir("pulso")


def test_ocupacion_con_fases_y_motor(tmp_path, reloj):
    ocupar(tmp_path, reloj, 2)
    tc.fase("ci")
    tc.fase("texto libre")
    reloj.pasa(200)
    tc.soltar("hecho")
    tc.terminar()
    r = ver(tmp_path, reloj)
    assert r["segundos_observados"]["ocupada"] == 800 and r["por_motor_no_aditivo"]["codex"]["actividad_atribuida_s"] == 800
    assert r["ocupada_por_fase_s"] == {"preparacion": 600, "ci": 200}


def test_ocupacion_sin_pulso_o_interrumpida(tmp_path, reloj):
    ocupar(tmp_path, reloj, 1, cada=900)
    reloj.pasa(50)
    tc._ACTUAL._parar.set()
    tc._ACTUAL = None
    reloj.pasa(100)
    pasada(tmp_path, reloj, dura=0)
    r = ver(tmp_path, reloj)
    assert r["cobertura_s"] == 0
    assert r["sin_acreditar_s"] == {"sin_pulso": 900, "ejecucion_interrumpida": 150}


def test_eventos_tardios_repetidos_perdidos_y_rotos(tmp_path, reloj):
    ocupar(tmp_path, reloj, 3)
    tc.soltar("hecho")
    tc.terminar()
    ruta = next((tmp_path / "capacidad").glob("*.jsonl"))
    lineas = ruta.read_text().splitlines()
    completo = ver(tmp_path, reloj)
    ruta.write_text("\n".join([*reversed(lineas), lineas[2], "{roto", '{"v": 1}']))
    desordenado = ver(tmp_path, reloj)
    assert desordenado["lineas_descartadas"] == 2
    assert desordenado["segundos_observados"] == completo["segundos_observados"]
    ruta.write_text("\n".join(lineas[:3] + lineas[4:]))  # falta un pulso: no se rellena
    r = ver(tmp_path, reloj)
    assert r["sin_acreditar_s"]["eventos_perdidos"] == 600 and r["segundos_observados"]["ocupada"] == 300


def test_cambio_de_dia_rotacion_y_ventana_recortada(tmp_path, reloj):
    reloj.t = dt.datetime(2027, 1, 1, 23, 57, tzinfo=dt.timezone.utc)
    inicio = reloj.t
    (tmp_path / "capacidad").mkdir()
    viejo, ajeno = tmp_path / "capacidad" / "2026-12-01.jsonl", tmp_path / "capacidad" / "notas.jsonl"
    viejo.write_text("")
    ajeno.write_text("")
    pasada(tmp_path, reloj, dura=0)
    reloj.pasa(400)
    pasada(tmp_path, reloj, dura=0)
    assert not viejo.exists() and ajeno.exists()
    assert {p.name for p in (tmp_path / "capacidad").glob("2027*")} == {"2027-01-01.jsonl", "2027-01-02.jsonl"}
    assert ver(tmp_path, reloj, inicio)["cobertura_s"] == 400
    assert ver(tmp_path, reloj, inicio + dt.timedelta(seconds=300))["cobertura_s"] == 100


def test_otro_canal_no_se_cuenta_como_libre(tmp_path, reloj):
    pasada(tmp_path, reloj)
    reloj.pasa(200)
    tc.iniciar(tmp_path, "1.0.0", **reloj.opciones())
    tc.sin_evaluar()
    tc.terminar()
    reloj.pasa(200)
    pasada(tmp_path, reloj)
    r = ver(tmp_path, reloj)
    assert r["cobertura_s"] == 0 and r["sin_acreditar_s"]["otro_canal"] >= 200


@pytest.mark.parametrize("freno", ["manual", "horario", "ci"])
def test_frenos_son_espera_legitima(tmp_path, reloj, freno):
    pasada(tmp_path, reloj, {}, freno=freno)
    reloj.pasa(300)
    pasada(tmp_path, reloj, {}, freno=freno)
    r = ver(tmp_path, reloj)
    assert r["motivos_s"][f"legitima:{freno}"] == 300 and r["libre_por_estado_s"] == {f"freno:{freno}": 300}


# --- Registro: nunca estorba ---

def test_interruptor_y_fallos_de_disco(tmp_path, reloj, monkeypatch):
    (tmp_path / "capacidad").mkdir()
    (tmp_path / "capacidad" / tc.INTERRUPTOR).touch()
    pasada(tmp_path, reloj)
    assert not list((tmp_path / "capacidad").glob("*.jsonl"))
    fichero = tmp_path / "no-es-carpeta"
    fichero.write_text("")
    pasada(fichero, reloj)
    monkeypatch.setattr(tc, "MAX_BYTES_DIA", 300)
    (tmp_path / "capacidad" / tc.INTERRUPTOR).unlink()
    for _ in range(5):
        pasada(tmp_path, reloj)
    assert sum(p.stat().st_size for p in (tmp_path / "capacidad").glob("*.jsonl")) <= 300


def test_no_admite_textos_ni_campos_de_mas(tmp_path, reloj):
    tc.iniciar(tmp_path, "/Users/ejemplo", **reloj.opciones())
    tc.evaluacion("auto", {"codex": "token secreto"}, politica="p")
    tc._ACTUAL.emitir("pulso", ticket="ARQ-1")
    tc._ACTUAL.emitir("fase", fase="/Users/ejemplo")
    tc.terminar()
    texto = next((tmp_path / "capacidad").glob("*.jsonl")).read_text()
    assert [json.loads(x)["tipo"] for x in texto.splitlines()] == ["inicio", "fin"]
    assert "secreto" not in texto and "Users" not in texto and "ARQ" not in texto


def test_el_hilo_deja_de_latir_al_soltar(tmp_path):
    tc.iniciar(tmp_path, pulso_s=0.01)
    tc.ocupar("claude")
    limite = dt.datetime.now() + dt.timedelta(seconds=5)
    ruta = None
    while dt.datetime.now() < limite and (not ruta or "pulso" not in ruta.read_text()):
        ruta = next((tmp_path / "capacidad").glob("*.jsonl"), None)
    tc.soltar("hecho")
    tc.terminar()
    tipos = [json.loads(x)["tipo"] for x in ruta.read_text().splitlines()]
    assert "pulso" in tipos and tipos[-2:] == ["libre", "fin"]


# --- El despachador como fuente ---

@pytest.fixture
def auto(tmp_path, monkeypatch, reloj):
    """elegir_auto real, con motores y cola simulados."""
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "PAUSA", tmp_path / "pausa-hasta")
    monkeypatch.setattr(d, "VETO_CLAUDE", tmp_path / "veto-claude")
    monkeypatch.setenv("DESPACHADOR_MOTOR", "auto")
    monkeypatch.setattr(d, "log", lambda *a: None)
    monkeypatch.setattr(d, "nitro_activo", lambda: False)
    monkeypatch.setattr(d, "_issues_pendientes", lambda: [])
    monkeypatch.setattr(d, "con_cuota_codex", lambda p, m=None: d.replace(
        p, cuota_codex={"sesion": {"pct": cuota["codex"]}, "semana": {"pct": 0}}))
    cuota = {"codex": 0}
    sanos = {c.adaptador: SimpleNamespace(diagnosticar=lambda: motores.DiagnosticoMotor(True, ""))
             for c in motores.CONTRATOS.values()}
    monkeypatch.setattr(d, "ADAPTADORES_EJECUCION", sanos)
    respuestas, preflights = {}, []
    monkeypatch.setattr(d, "preflight_ticket_motor", lambda *a, **k: preflights.append(a))

    def siguiente(*a, motor=None, salida=None, **k):
        r = respuestas.get(motor, {})
        if r == "ticket":
            return {"clave": "ARQ-1", "talla": d.TALLAS["talla-s"]}
        salida.update(r)
        return None

    monkeypatch.setattr(d, "siguiente_ticket", siguiente)
    config = SimpleNamespace(motores_auto=("codex", "claude", "opencode"))

    def evaluar():
        tc.iniciar(tmp_path, "1.0.0", **reloj.opciones())
        t = d.elegir_auto(config, [], d.Presupuesto(), CERO.replace(tzinfo=None))[0]
        evento = json.loads(next((tmp_path / "capacidad").glob("*.jsonl")).read_text().splitlines()[-1])
        return t, evento
    return SimpleNamespace(evaluar=evaluar, respuestas=respuestas, cuota=cuota, sanos=sanos, logs=tmp_path,
                           config=config, preflights=preflights)


def test_arq_410_incompatible_no_es_falta_de_trabajo(auto, monkeypatch):
    """Un candidato rechazado por el preflight de la talla se distingue de una cola vacía."""
    def siguiente(*a, motor=None, salida=None, aceptar=None, **k):
        if motor == "codex":
            salida.update(motivo=aceptar(d.TALLAS["talla-m"], False), hay_candidatos=True)
        return None

    def rechaza(*a, **k):
        raise motores.ErrorPreflightCandidato("la talla M no tiene modelo")

    monkeypatch.setattr(d, "siguiente_ticket", siguiente)
    monkeypatch.setattr(d, "preflight_ticket_motor", rechaza)
    t, e = auto.evaluar()
    assert t is None
    assert e["motores"] == {"codex": "incompatible", "claude": "sin_candidato", "opencode": "sin_candidato"}


def test_busqueda_parcial_no_dice_que_falte_trabajo(auto, reloj):
    auto.respuestas["codex"] = {"motivo": "búsqueda parcial", "parcial": True, "hay_candidatos": False}
    _, e = auto.evaluar()
    assert set(e["motores"].values()) == {"desconocido"}
    reloj.pasa(100)
    tc.terminar()
    auto.evaluar()
    assert ver(auto.logs, reloj)["motivos_s"]["desconocida:evaluacion_incompleta"] == 100


def test_cuota_reserva_sesion_y_veto_por_motor(auto):
    auto.cuota["codex"] = 90
    auto.sanos[motores.CONTRATOS["claude"].adaptador] = SimpleNamespace(
        diagnosticar=lambda: motores.DiagnosticoMotor(False, d._SESION_CLAUDE))
    _, e = auto.evaluar()
    assert e["motores"] == {"codex": "reserva", "claude": "sesion", "opencode": "sin_candidato"}
    auto.cuota["codex"] = 100
    d.VETO_CLAUDE.touch()
    _, e = auto.evaluar()
    assert e["motores"] == {"codex": "cuota", "claude": "pausa", "opencode": "sin_candidato"}
    assert e["freno"] == "ninguno"  # la cuota de un motor no es un freno global


def test_arq_423_tras_un_limite_el_hueco_queda_medido_y_sin_atribuir(auto, reloj):
    """Codex se queda sin cuota, la pasada acaba y la siguiente coge otro ticket con Claude."""
    auto.respuestas["codex"] = "ticket"
    assert auto.evaluar()[0]["motor"] == "codex"
    tc.ocupar("codex")
    reloj.pasa(120)
    tc.soltar("pausa")
    tc.terminar()
    reloj.pasa(590)
    (auto.logs / "pausa-hasta-codex").write_text("2027-01-01T15:00")
    auto.respuestas["claude"] = "ticket"
    t, e = auto.evaluar()
    assert t["motor"] == "claude" and e["motores"] == {"codex": "cuota", "claude": "apto", "opencode": "desconocido"}
    r = ver(auto.logs, reloj)
    assert r["sin_acreditar_s"]["tras_pausa"] == 590  # visible, pero no se afirma que fuera evitable
    assert r["segundos_observados"]["evitable"] == 0 and r["segundos_observados"]["ocupada"] == 120


def test_arq_416_tras_un_bloqueo(auto, reloj):
    auto.respuestas["codex"] = "ticket"
    auto.evaluar()
    tc.ocupar("codex")
    reloj.pasa(5)
    tc.soltar("bloqueado")
    auto.respuestas["codex"] = {}
    d.elegir_auto(auto.config, [], d.Presupuesto(), CERO.replace(tzinfo=None))
    tc.terminar()
    reloj.pasa(400)
    auto.evaluar()
    r = ver(auto.logs, reloj)
    assert r["segundos_observados"]["ocupada"] == 5 and r["segundos_observados"]["legitima"] == 400


def test_descanso_y_corte_por_fallos_son_frenos(auto):
    for motivo, freno in ((d.MOTIVO_DESCANSO, "tope"), (f"{d.MOTIVO_DESCANSO}: corte por fallos (3 seguidos)", "seguridad")):
        auto.respuestas["codex"] = {"motivo": motivo, "hay_candidatos": True}
        assert auto.evaluar()[1]["freno"] == freno


def test_apuntar_no_cambia_la_decision_ni_repite_consultas(auto, monkeypatch):
    """Con la telemetría activa, apagada o rota: misma elección y los mismos preflights."""
    auto.respuestas["claude"] = "ticket"

    def decidir():
        auto.preflights.clear()
        t = d.elegir_auto(auto.config, [], d.Presupuesto(), CERO.replace(tzinfo=None))
        return t, list(auto.preflights)

    apagada = decidir()
    activa = (auto.evaluar(), decidir())[1]
    monkeypatch.setattr(tc, "huella_politica", lambda *a: 1 / 0)
    monkeypatch.setattr(tc.os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("disco lleno")))
    assert apagada == activa == decidir()


def test_freno_de_pausa_con_los_textos_reales(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "LOGS", tmp_path)
    config = SimpleNamespace(franjas={}, pausa_sesion_interactiva=True)
    momento = CERO.astimezone()
    monkeypatch.setattr(d, "sesion_abierta", lambda: True)
    assert d.freno_de_pausa(d.motivo_de_pausa(config, momento, momento.replace(tzinfo=None))) == "manual"
    monkeypatch.setattr(d.horarios, "en_franja", lambda *a: False)
    assert d.freno_de_pausa(d.motivo_de_pausa(config, momento, momento.replace(tzinfo=None))) == "horario"


def pasada_real(monkeypatch, tmp_path, procesar, tickets):
    for nombre in ("cargar_token", "recoger_huerfanos", "conciliar_revisiones", "atender_prs_abiertos", "revisar_senales",
                   "publicar_lecciones", "proponer_tallas", "resolver_atascos", "vigilar_atascos", "_resolver_gasto_humano",
                   "liberar_fallos_validacion", "avisar_runtime_descartado", "refrescar_cuota_claude"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "MOTOR", tmp_path / "motor")
    monkeypatch.setattr(d, "PAUSA", tmp_path / "pausa-hasta")
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "consumo.jsonl")
    monkeypatch.setattr(d, "VETO_CLAUDE", tmp_path / "veto")
    monkeypatch.setenv("DESPACHADOR_MOTOR", "claude")
    monkeypatch.setattr(d, "motivo_de_pausa", lambda *a, **k: "")
    monkeypatch.setattr(d, "diagnosticar_fallos", lambda *a: True)
    monkeypatch.setattr(d, "freno_pr_abiertos", lambda *a: "")
    monkeypatch.setattr(d, "desviar_a_opencode", lambda *a: None)
    monkeypatch.setattr(d, "siguiente_ticket", lambda *a, **k: next(tickets, None))
    monkeypatch.setattr(d, "procesar_ticket", procesar)
    monkeypatch.setattr(d.sys, "argv", ["despachador.py"])
    return lambda: [json.loads(x) for x in next((tmp_path / "capacidad").glob("*.jsonl")).read_text().splitlines()]


def _ticket():
    return {"clave": "ARQ-1", "tipo": "Tarea", "talla": d.TALLAS["talla-s"], "resumen": "x"}


def test_pasada_completa_deja_la_secuencia(monkeypatch, tmp_path):
    procesados = []
    leer = pasada_real(monkeypatch, tmp_path, lambda t, *a: (procesados.append(t["clave"]), (0, True))[1], iter([_ticket()]))
    assert d.main() == 0
    assert [e["tipo"] for e in leer()] == ["inicio", "evaluacion", "ocupada", "libre", "evaluacion", "fin"]
    assert procesados == ["ARQ-1"] and "ARQ-1" not in json.dumps(leer())


def test_una_excepcion_deja_senal_de_fin_y_se_propaga(monkeypatch, tmp_path):
    def falla(*a):
        raise RuntimeError("roto")
    leer = pasada_real(monkeypatch, tmp_path, falla, iter([_ticket()]))
    with pytest.raises(RuntimeError, match="roto"):
        d.main()
    assert [e["tipo"] for e in leer()][-2:] == ["ocupada", "fin"] and not tc.activa()


def test_simular_no_escribe(monkeypatch, tmp_path):
    pasada_real(monkeypatch, tmp_path, lambda *a: pytest.fail("no procesa"), iter([_ticket()]))
    monkeypatch.setattr(d.sys, "argv", ["despachador.py", "--simular"])
    monkeypatch.setattr(d, "escribir_salida", lambda *a: None)
    assert d.main() == 0 and not (tmp_path / "capacidad").exists()


def test_cli_informe_y_snapshot(tmp_path):
    script = str(Path(tc.__file__))
    orden = [sys.executable, script, "--logs", str(tmp_path), "--horas", "2"]
    r = json.loads(subprocess.run(orden, capture_output=True, text=True, check=True).stdout)
    assert r["cobertura_pct"] == 0 and r["sin_acreditar_s"] == {"sin_datos": 7200}
    snapshot = subprocess.run([*orden, "--snapshot"], capture_output=True, text=True, check=True).stdout
    assert supervisor.analizar(json.loads(snapshot))["cobertura_s"] == 0
    assert subprocess.run([*orden[:-1], "0"], capture_output=True).returncode == 2
