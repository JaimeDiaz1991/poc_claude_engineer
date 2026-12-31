"""ARQ-421: gastar primero la cuota semanal que caduca antes. Sin CLI ni red."""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador  # noqa: E402
import cuota_claude  # noqa: E402
import despachador as d  # noqa: E402
import motores  # noqa: E402

LEER = cuota_claude.leer  # el conftest lo sustituye en cada test
MADRID = ZoneInfo("Europe/Madrid")
AHORA = dt.datetime(2026, 12, 31, 11, 40)
FIN_CLAUDE = dt.datetime(2027, 1, 1, 16, 0)
FIN_CODEX = dt.datetime(2027, 1, 6, 3, 42)
USO = """You are currently using your subscription to power your Claude Code usage

Current session: 13% used · 1h 9m of 5h · resets Dec 31 at 3:30pm (Europe/Madrid)
Current week (all models): 85% used · day 6 of 7 · resets Jan 1, 2027 at 4pm (Europe/Madrid)

Last 24h · 204 requests · 28 sessions
  58%  See what fills your context"""


def salida(texto=USO, **extra):
    return json.dumps({"is_error": False, "num_turns": 0, "total_cost_usd": 0, "result": texto, **extra})


def epoch(*a):
    return int(dt.datetime(*a, tzinfo=MADRID).timestamp())


@pytest.fixture
def ahora_real():
    """El mismo instante de AHORA en la zona de la máquina (el CI va en UTC)."""
    return AHORA.replace(tzinfo=MADRID).astimezone().replace(tzinfo=None)


def presupuesto(claude=85.0, fin_claude=FIN_CLAUDE, codex=66.0, fin_codex=FIN_CODEX, horas=36.0, sesion_codex=10.0):
    return d.Presupuesto(
        cuota_semana_pct=claude, inicio_semana=fin_claude - dt.timedelta(days=7), aprovechar_horas=horas,
        cuota_codex=None if codex is None else {
            "sesion": {"pct": sesion_codex, "reinicio": None},
            "semana": {"pct": codex, "reinicio": fin_codex.timestamp()}})


def test_interpreta_usage_real(ahora_real):
    assert cuota_claude.interpretar(salida(), ahora_real) == {
        "sesion": 13.0, "reinicio_sesion_ts": epoch(2026, 12, 31, 15, 30),
        "semana": 85.0, "reinicio_semana_ts": epoch(2027, 1, 1, 16)}


def test_reinicio_sin_fecha_y_sin_anio(ahora_real):
    texto = ("Current session: 5% used · resets 3:30pm (Europe/Madrid)\n"
             "Current week (all models): 7.5% used · resets Jan 1 at 4pm (Europe/Madrid)")
    datos = cuota_claude.interpretar(salida(texto), ahora_real)
    assert datos["reinicio_sesion_ts"] == epoch(2026, 12, 31, 15, 30)
    assert (datos["semana"], datos["reinicio_semana_ts"]) == (7.5, epoch(2027, 1, 1, 16))


@pytest.mark.parametrize("texto", [
    "no es json", "[]", salida("Usage is unavailable"), salida(is_error=True),
    salida(num_turns=1),  # la CLI lo trató como un prompt: no es /usage
    salida("Current week (all models): 140% used · resets Jan 1 at 4pm (Europe/Madrid)")])
def test_salida_no_reconocida_no_inventa(texto, ahora_real):
    assert cuota_claude.interpretar(texto, ahora_real) == {}


@pytest.mark.parametrize("reinicio", ["resets soon", "resets Jan 20 at 4pm (Europe/Madrid)",
                                      "resets Jan 1 at 4pm (Marte/Olimpo)", "resets Feb 31 at 4pm (Europe/Madrid)"])
def test_reinicio_dudoso_se_omite(reinicio, ahora_real):
    texto = f"Current week (all models): 85% used · {reinicio}"
    assert cuota_claude.interpretar(salida(texto), ahora_real) == {"semana": 85.0}


def test_leer_nunca_lanza(ahora_real):
    def con(codigo=0, error=None):
        def ejecutar(orden, **k):
            assert orden[:3] == ("claude", "-p", "/usage")
            if error:
                raise error
            return SimpleNamespace(returncode=codigo, stdout=salida())
        return LEER(ahora_real, None, ejecutar)
    assert con()["semana"] == 85.0
    assert con(codigo=1) == {}
    assert con(error=FileNotFoundError()) == {}
    assert con(error=subprocess.TimeoutExpired("claude", 30)) == {}


def test_refrescar_solo_si_es_viejo_y_lo_entiende_el_despachador(tmp_path, monkeypatch, ahora_real):
    ruta, llamadas = tmp_path / "cuota.json", []

    def leer(ahora, _env):
        llamadas.append(ahora)
        return cuota_claude.interpretar(salida(), ahora_real)
    monkeypatch.setattr(cuota_claude, "leer", leer)
    assert cuota_claude.refrescar(ruta, ahora_real)
    assert not cuota_claude.refrescar(ruta, ahora_real + dt.timedelta(minutes=4))
    assert cuota_claude.refrescar(ruta, ahora_real + dt.timedelta(minutes=6)) and len(llamadas) == 2
    p = d.con_ventanas_reales(d.Presupuesto(), ahora_real + dt.timedelta(minutes=6), ruta)
    assert (p.cuota_sesion_pct, p.cuota_semana_pct) == (13.0, 85.0)
    assert (p.inicio_semana + dt.timedelta(days=7)).timestamp() == epoch(2027, 1, 1, 16)


def test_lectura_fallida_no_toca_el_fichero_y_conserva_el_reinicio(tmp_path, monkeypatch, ahora_real):
    ruta = tmp_path / "cuota.json"
    previo = {"sesion": 90.0, "reinicio_sesion_ts": 123, "origen": "claude-code", "anotado": "2026-12-30T10:00:00"}
    ruta.write_text(json.dumps(previo))
    assert not cuota_claude.refrescar(ruta, ahora_real)  # el conftest devuelve {}
    monkeypatch.setattr(cuota_claude, "leer", lambda *_a: {"sesion": 20.0})  # a medias: tampoco
    assert not cuota_claude.refrescar(ruta, ahora_real)
    assert json.loads(ruta.read_text()) == previo
    monkeypatch.setattr(cuota_claude, "leer", lambda *_a: {"semana": 85.0})
    assert cuota_claude.refrescar(ruta, ahora_real)
    assert json.loads(ruta.read_text())["ultimo_reinicio_sesion_ts"] == 123


def test_vetado_o_simulando_no_se_llama_a_la_cli_y_va_sin_tokens(tmp_path, monkeypatch):
    monkeypatch.setenv("JIRA_API_TOKEN", "x")
    monkeypatch.setattr(d, "VETO_CLAUDE", tmp_path / "veto")
    llamadas = []
    monkeypatch.setattr(cuota_claude, "refrescar", lambda *a: llamadas.append(a))
    d.refrescar_cuota_claude(AHORA)
    d.VETO_CLAUDE.touch()
    d.refrescar_cuota_claude(AHORA)
    d.VETO_CLAUDE.unlink()
    monkeypatch.setattr(sys, "argv", ["despachador.py", "--simular"])
    d.refrescar_cuota_claude(AHORA)
    assert len(llamadas) == 1 and "JIRA_API_TOKEN" not in llamadas[0][2]


def test_reserva_baja_hasta_cero():
    def r(horas_antes, horas=36):
        return d.reserva_viva(40, FIN_CLAUDE, FIN_CLAUDE - dt.timedelta(hours=horas_antes), horas)
    assert [r(100), r(36), r(18), r(9), r(0.01)] == [40, 40, 20, 10, 0]
    assert r(1, horas=0) == 40 and r(-1) == 40
    assert d.reserva_viva(40, None, AHORA, 36) == 40


def test_frenos_sin_nitro_usan_la_reserva_viva():
    p = presupuesto()
    assert "reserva 31.5 %" in d.freno_cuota(p, AHORA)[0]
    assert d.freno_cuota(p, dt.datetime(2027, 1, 1, 4)) is None  # reserva 13,3 % y queda 15 %
    assert d.freno_cuota(presupuesto(horas=0), dt.datetime(2027, 1, 1, 4))
    assert "semana al 66 %" in d.freno_codex(p, AHORA)
    assert d.freno_codex(p, FIN_CODEX - dt.timedelta(hours=20)) == ""
    assert d.freno_codex(presupuesto(codex=100.0), FIN_CODEX - dt.timedelta(hours=1), nitro=True)


@pytest.mark.parametrize("p, ahora, orden", [
    (presupuesto(), AHORA, ["claude", "codex", "opencode"]),  # el ejemplo de docs/despachador.md
    (presupuesto(), FIN_CLAUDE + dt.timedelta(minutes=1), ["codex", "claude", "opencode"]),
    (presupuesto(), AHORA - dt.timedelta(days=2), ["codex", "claude", "opencode"]),
    (presupuesto(claude=100.0), AHORA, ["codex", "claude", "opencode"]),
    (presupuesto(claude=None), AHORA, ["codex", "claude", "opencode"]),
    (presupuesto(horas=0), AHORA, ["codex", "claude", "opencode"]),
    (presupuesto(codex=None), AHORA, ["claude", "codex", "opencode"]),
    (presupuesto(fin_codex=AHORA + dt.timedelta(hours=5)), AHORA, ["codex", "claude", "opencode"]),
])
def test_orden_por_caducidad(p, ahora, orden, tmp_path, monkeypatch):
    for nombre, ruta in (("LOGS", "."), ("PAUSA", "pausa-hasta"), ("VETO_CLAUDE", "veto-claude")):
        monkeypatch.setattr(d, nombre, tmp_path / ruta)
    assert d.orden_auto(("codex", "claude", "opencode"), p, ahora)[0] == orden


@pytest.fixture
def auto(tmp_path, monkeypatch):
    for nombre, ruta in (("LOGS", "."), ("PAUSA", "pausa-hasta"), ("VETO_CLAUDE", "veto-claude")):
        monkeypatch.setattr(d, nombre, tmp_path / ruta)
    monkeypatch.setenv("DESPACHADOR_MOTOR", "auto")
    monkeypatch.setattr(d, "nitro_activo", lambda: True)
    ok = SimpleNamespace(diagnosticar=lambda: motores.DiagnosticoMotor(True, ""))
    monkeypatch.setattr(d, "ADAPTADORES_EJECUCION", {c.adaptador: ok for c in motores.CONTRATOS.values()})
    monkeypatch.setattr(d, "preflight_ticket_motor", lambda *a, **k: None)
    monkeypatch.setattr(d, "siguiente_ticket", lambda *a, **k: {
        "clave": "ARQ-1", "talla": SimpleNamespace(nombre="S", tope=1.0)})
    p = presupuesto()
    monkeypatch.setattr(d, "leer_limites_codex", lambda: p.cuota_codex)
    lineas = []
    monkeypatch.setattr(d, "log", lineas.append)
    config = SimpleNamespace(motores_auto=("codex", "claude", "opencode"))

    def elegir(ahora=AHORA, horas=36.0):
        return d.elegir_auto(config, [], presupuesto(codex=None, horas=horas), ahora)[1]
    return SimpleNamespace(elegir=elegir, lineas=lineas)


def test_auto_gasta_claude_antes_del_reinicio_y_luego_vuelve_a_codex(auto):
    assert auto.elegir() == "claude"
    assert any("Claude: semana 15 % (se reinicia mañana a las 16:00); Codex: 5 h 90 %, semana 34 %" in x
               for x in auto.lineas)
    assert any("claude va primero" in x for x in auto.lineas)
    assert auto.elegir(FIN_CLAUDE + dt.timedelta(minutes=1)) == "codex"
    assert auto.elegir(horas=0.0) == "codex"


def test_auto_respeta_veto_pausa_y_freno_por_gasto(auto, monkeypatch):
    d.VETO_CLAUDE.touch()
    assert auto.elegir() == "codex"
    assert not any("va primero" in x for x in auto.lineas)
    d.VETO_CLAUDE.unlink()
    d.PAUSA.write_text((AHORA + dt.timedelta(hours=1)).isoformat())
    assert auto.elegir() == "codex"
    d.PAUSA.unlink()
    monkeypatch.setattr(d, "motores_frenados", lambda *a, **k: {"claude": "gasto"})
    assert auto.elegir() == "codex"


def test_oficina_preve_el_mismo_motor(auto, monkeypatch):
    import oficina
    monkeypatch.setattr(oficina, "motor_cola", d)  # algún test recarga el módulo
    monkeypatch.setattr(oficina, "PAUSA", d.PAUSA)
    monkeypatch.setattr(oficina, "locales_sin_marcar", lambda: set())
    monkeypatch.setattr(d, "con_ventanas_reales", lambda p, _a: presupuesto(codex=None))
    monkeypatch.setattr(d, "motivo_de_pausa", lambda *a: "")
    monkeypatch.setattr(d, "freno_motor", lambda _r: "")
    monkeypatch.setattr(d, "leer_consumo", lambda _r: [])
    monkeypatch.setattr(d, "motores_frenados", lambda *a, **k: {})
    monkeypatch.setattr(oficina, "cola_despachador", lambda *a, **k: {
        "siguiente": "ARQ-1", "esperando": [], "motivo": ""})
    for ahora in (AHORA, FIN_CLAUDE + dt.timedelta(minutes=1)):
        assert oficina._prevision([], ahora, "auto", False, True, set(), False)["motor"] == auto.elegir(ahora)


def test_diagnostico_usa_el_mismo_orden(auto, monkeypatch):
    monkeypatch.setattr(d, "cabe", lambda *a, **k: (True, "ok"))
    config = SimpleNamespace(motores_auto=("codex", "claude"))
    assert d._motor_diagnostico(config, set(), True, AHORA, presupuesto(codex=None), True, []) == "claude"


def test_config(tmp_path):
    base = Path(d.__file__).parents[1] / "config" / "despachador.json"
    c = config_despachador.cargar(base, {})
    assert c.aprovechar_cuota_horas == d.presupuesto_de_config(c).aprovechar_horas == 36
    assert config_despachador.cargar(None, {}).aprovechar_cuota_horas == 0
    ruta = tmp_path / "c.json"
    for valor in (-1, 169, "36", True):
        ruta.write_text(json.dumps({"aprovechar_cuota_horas": valor}))
        with pytest.raises(config_despachador.ErrorConfig, match="aprovechar_cuota_horas"):
            config_despachador.cargar(ruta, {})
