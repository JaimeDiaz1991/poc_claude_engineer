"""ARQ-291: modo de motor «auto» y veto manual a Claude."""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador  # noqa: E402
import despachador as d  # noqa: E402
import motores  # noqa: E402
import informe_consumo  # noqa: E402

DIAGNOSTICAR_MOTOR = d.diagnosticar_motor
MOTIVO_DE_PAUSA = d.motivo_de_pausa

AHORA = dt.datetime(2026, 12, 24, 12, 0)
CONFIG = SimpleNamespace(motores_auto=("claude", "opencode"))


@pytest.fixture(autouse=True)
def entorno(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "PAUSA", tmp_path / "pausa-hasta")
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "consumo.jsonl")
    monkeypatch.setattr(d, "VETO_CLAUDE", tmp_path / "veto-claude")
    monkeypatch.setenv("DESPACHADOR_MOTOR", "auto")
    monkeypatch.setattr(d, "log", lambda *a: None)
    monkeypatch.setattr(d, "nitro_activo", lambda: False)
    ok = SimpleNamespace(diagnosticar=lambda: motores.DiagnosticoMotor(True, ""))
    monkeypatch.setattr(d, "ADAPTADORES_EJECUCION",
                        {c.adaptador: ok for c in motores.CONTRATOS.values()})
    monkeypatch.setattr(d, "preflight_ticket_motor", lambda *a, **k: None)
    llamadas = []

    def siguiente(*a, motor=None, sin_cuota_claude=False, **k):
        llamadas.append((motor, sin_cuota_claude, k))
        return {"clave": "ARQ-1", "talla": SimpleNamespace(nombre="S", tope=1.0)}

    monkeypatch.setattr(d, "siguiente_ticket", siguiente)
    return llamadas


def elegir():
    return d.elegir_auto(CONFIG, [], d.Presupuesto(), AHORA)


def test_auto_admitido_en_entorno_y_fichero(tmp_path):
    (tmp_path / "motor").write_text("auto\n")
    assert d.resolver_motor({}, tmp_path / "motor") == "auto"
    assert d.motor_de({"DESPACHADOR_MOTOR": "auto"}) == "auto"
    assert d.motor_de({}) == "claude"


def test_config_motores_auto(tmp_path):
    base = json.loads((Path(d.__file__).parents[1] / "config" / "despachador.json").read_text())
    assert base["motores_auto"] == ["codex", "claude"] == list(config_despachador.MOTORES_AUTO_POR_DEFECTO)
    ruta = tmp_path / "c.json"
    for valor in ([], ["claude", "claude"], ["auto"], "claude"):
        ruta.write_text(json.dumps({**base, "motores_auto": valor}))
        with pytest.raises(config_despachador.ErrorConfig, match="motores_auto"):
            config_despachador.cargar(ruta, {})
    ruta.write_text(json.dumps({**base, "motores_auto": ["codex", "claude"]}))
    assert config_despachador.cargar(ruta, {}).motores_auto == ("codex", "claude")


def test_claude_disponible_y_vuelta_tras_la_pausa(entorno):
    t, motor, _, _ = elegir()
    assert motor == t["motor"] == "claude" and t["modo_auto"]
    d.PAUSA.write_text((AHORA + dt.timedelta(hours=1)).isoformat())
    assert elegir()[1] == "opencode"
    assert entorno[-1][:2] == ("opencode", True) and "solo_opencode" not in entorno[-1][2]
    assert d.os.environ["DESPACHADOR_MOTOR"] == "opencode"
    d.PAUSA.write_text((AHORA - dt.timedelta(minutes=1)).isoformat())
    assert elegir()[1] == "claude"


def test_sin_motor_no_hay_ticket_y_dice_por_que(entorno, monkeypatch):
    d.VETO_CLAUDE.touch()
    monkeypatch.setattr(d, "ADAPTADORES_EJECUCION", {"legacy-opencode": SimpleNamespace(
        diagnosticar=lambda: motores.DiagnosticoMotor(False, "Ollama no responde"))})
    t, _, motivo, espera = elegir()
    assert t is None and espera and not entorno
    assert motivo == "claude: vetado a mano; opencode: Ollama no responde"


def test_veto_no_lanza_claude_en_ninguna_fase(monkeypatch, tmp_path):
    d.VETO_CLAUDE.touch()
    assert d.motor_fuera("claude", AHORA) == "vetado a mano"
    monkeypatch.setattr(d.subprocess, "run", lambda *a, **k: pytest.fail("no debe lanzar nada"))
    with pytest.raises(d.ErrorVetoClaude):
        d._ejecutar_claude_legacy({})
    monkeypatch.setenv("DESPACHADOR_MOTOR", "claude")
    d.retrospectiva_de_fallo({"clave": "ARQ-1", "motor": "claude"}, "x", None, tmp_path / "log")
    assert d.VETO_CLAUDE.exists()


def test_soltar_con_veto_o_limite_ajeno_no_pausa_claude(monkeypatch, tmp_path):
    anotados = []
    monkeypatch.setattr(d, "anotar_limite", lambda *a: anotados.append(a))
    monkeypatch.setattr(d, "api", lambda *a, **k: {})
    monkeypatch.setattr(d, "sh", lambda *a, **k: "")
    d.soltar_por_limite({"clave": "ARQ-1", "motor": "claude"}, d.ErrorVetoClaude(), mover=False)
    d.soltar_por_limite({"clave": "ARQ-1", "motor": "codex", "modo_auto": True},
                        d.ErrorLimiteUso("x", AHORA), mover=False)
    assert not d.PAUSA.exists() and not anotados
    assert (tmp_path / "pausa-hasta-codex").exists()


def test_ticket_empezado_solo_lo_sigue_su_motor(tmp_path):
    ruta = d.ruta_motor_ticket("ARQ-1")
    ruta.parent.mkdir()
    ruta.write_text("claude")
    assert d.motor_fijado("ARQ-1") == "claude" and d.motor_fijado("ARQ-2") == ""


def test_motor_auxiliar_nunca_es_auto():
    assert d.motor_auxiliar({}) == "claude"
    assert d.motor_auxiliar({"motor": "opencode"}) == "opencode"


def test_siguiente_ticket_filtra_el_fijado(monkeypatch, tmp_path):
    vistos = []
    monkeypatch.undo()
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "log", lambda *a: None)
    d.ruta_motor_ticket("ARQ-1").parent.mkdir()
    d.ruta_motor_ticket("ARQ-1").write_text("claude")
    monkeypatch.setattr(d, "api", lambda *a, **k: {"issues": [{"key": "ARQ-1", "fields": {"labels": []}}]})
    monkeypatch.setattr(d, "dependencias_textuales_pendientes", lambda *a: [])
    monkeypatch.setattr(d, "filtrar_main_en_rojo", lambda c: vistos.extend(c) or [])
    d.siguiente_ticket(motor="opencode")
    assert vistos == []
    d.siguiente_ticket(motor="claude")
    assert [c["clave"] for c in vistos] == ["ARQ-1"]


@pytest.mark.parametrize("motor_local", ["codex", "opencode"])
@pytest.mark.parametrize("cuota", [True, False])
@pytest.mark.parametrize("etiquetas", [["web"], []])
def test_auto_web_y_cuota(monkeypatch, tmp_path, motor_local, cuota, etiquetas):
    monkeypatch.undo()
    mensajes = []
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "log", mensajes.append)
    monkeypatch.setattr(d, "motores_frenados", lambda *a: {})
    monkeypatch.setattr(d, "opencode_frenado", lambda *a: False)
    monkeypatch.setattr(d, "nitro_activo", lambda: False)
    config = SimpleNamespace(motores_auto=("claude", motor_local))
    monkeypatch.setattr(d, "preparar_motor_auto", lambda motor, p, *a: (
        p, "sin cuota" if motor == "claude" and not cuota else ""))
    monkeypatch.setattr(d, "preflight_ticket_motor", lambda *a, **k: None)
    if not etiquetas:
        reserva = d.ruta_reserva_web("ARQ-1")
        reserva.parent.mkdir()
        reserva.touch()
    issues = [{"key": "ARQ-1", "fields": {"labels": etiquetas}},
              {"key": "ARQ-2", "fields": {"labels": []}}]
    monkeypatch.setattr(d, "api", lambda metodo, *a, **k: {"issues": issues} if metodo == "GET"
                        else pytest.fail("La selección no modifica Jira"))
    monkeypatch.setattr(d, "dependencias_textuales_pendientes", lambda *a: [])
    for nombre in ("filtrar_main_en_rojo", "aplicar_definicion_de_listo", "aplicar_topes_diarios",
                   "elegibles_para_motor"):
        monkeypatch.setattr(d, nombre, lambda candidatos, *a, **k: candidatos)
    monkeypatch.setattr(d, "elegir_ticket", lambda candidatos, *a: (candidatos[0], "") if candidatos else (None, ""))
    monkeypatch.setattr(d, "_detalle_ticket", lambda t, *a: {**t, "talla": d.TALLAS["talla-s"]})
    monkeypatch.setenv("DESPACHADOR_MOTOR", "auto")

    registros = [{"clave": "ARQ-1", "motor": motor_local}]
    t, motor, _, _ = d.elegir_auto(config, registros, d.Presupuesto(), AHORA)
    assert (t["clave"], motor) == (("ARQ-1", "claude") if cuota else ("ARQ-2", motor_local))
    if not cuota:
        assert any("ARQ-1" in m and motor_local in m and "web en vivo" in m for m in mensajes)
    monkeypatch.setenv("DESPACHADOR_MOTOR", motor_local)
    assert d.siguiente_ticket()["clave"] == "ARQ-1"


def test_oficina_auto_y_veto(tmp_path):
    import oficina
    ruta = tmp_path / "motor"
    oficina.cambiar_motor("auto", ruta)
    assert oficina.leer_motor(ruta) == "auto"
    assert oficina.RE_MOTOR.match("Motor: opencode (auto)").group(1) == "opencode"
    veto = tmp_path / "veto-claude"
    oficina.cambiar_veto_claude(True, veto)
    assert veto.exists()
    oficina.cambiar_veto_claude(False, veto)
    assert not veto.exists()
    (tmp_path / "motor-trabajando").write_text("opencode")
    assert oficina.leer_motor_trabajando(tmp_path / "motor-trabajando") == "opencode"


def test_main_auto_sin_motor_no_reclama_y_lo_dice(monkeypatch):
    marcas = []
    for nombre in ("cargar_token", "recoger_huerfanos", "revisar_senales", "publicar_lecciones", "proponer_tallas"):
        monkeypatch.setattr(d, nombre, lambda *a: None)
    monkeypatch.setattr(d, "MOTOR", d.LOGS / "motor")
    monkeypatch.setattr(d, "cargar_config", lambda: SimpleNamespace(aceptar_talla_auto=False))
    monkeypatch.setattr(d, "presupuesto_de_config", lambda c: d.Presupuesto())
    monkeypatch.setattr(d, "con_ventanas_reales", lambda p, a: p)
    monkeypatch.setattr(d, "con_ajustes_manuales", lambda p, a: p)
    monkeypatch.setattr(d, "leer_consumo", lambda r: [])
    monkeypatch.setattr(d, "motivo_de_pausa", lambda *a, **k: "")
    monkeypatch.setattr(d, "elegir_auto", lambda *a: (None, "", "claude: vetado a mano; opencode: x", True))
    monkeypatch.setattr(d, "procesar_ticket", lambda *a: pytest.fail("no debe reclamar"))
    monkeypatch.setattr(d, "_marca", lambda *a: marcas.append(a))
    monkeypatch.setattr(d.sys, "argv", ["despachador.py"])
    assert d.main(lambda: AHORA) == 0
    assert marcas[-1] == ("espera", "claude: vetado a mano; opencode: x")


def test_veto_antes_de_la_preview_pide_revision_humana(monkeypatch, tmp_path):
    """El veto no puede dejar como «superada» una validación que no se ha repetido."""
    def vetado(*a, **k):
        raise d.ErrorVetoClaude()

    monkeypatch.setattr(d, "tiene_criterios", lambda _: True)
    monkeypatch.setattr(d, "proyecto_de", lambda _: {})
    monkeypatch.setattr(d.config_proyecto, "url_preview", lambda *a: "https://preview.example")
    monkeypatch.setattr(d, "sh_resultado", lambda *a, **k: (0, "preview.yml", ""))
    monkeypatch.setattr(d, "_leer_json", lambda *a: [{"name": d.CHECK_PREVIEW, "bucket": "pass"}])
    monkeypatch.setattr(d, "validar", vetado)
    t = {"clave": "ARQ-1", "validacion": "ok"}
    with pytest.raises(d.ErrorRevisionHumana):
        d.validar_contra_preview(t, tmp_path, "https://github.com/o/r/pull/1", "abc")


def test_ticket_con_pr_conserva_su_motor(tmp_path):
    registros = [{"clave": "ARQ-1", "motor": "opencode"}, {"clave": "ARQ-1", "motor": "claude", "fase": "validacion"}]
    assert d.motor_del_ticket("ARQ-1", registros) == "opencode"
    assert d.motor_del_ticket("ARQ-2", registros) == "claude"  # sin constancia: el de siempre
    d.ruta_motor_ticket("ARQ-1").parent.mkdir()
    d.ruta_motor_ticket("ARQ-1").write_text("codex")
    assert d.motor_del_ticket("ARQ-1", registros) == "codex"


def test_reserva_de_codex_tambien_en_auto():
    p = d.Presupuesto(cuota_codex={"sesion": {"pct": 99}})
    talla = d.TALLAS["talla-s"]
    ok, motivo = d.cabe(talla, [], AHORA, p, sin_cuota_claude=True)
    assert not ok and "Codex" in motivo


@pytest.mark.parametrize("vetado, esperado", [(False, "opencode"), (True, None)])
def test_enrutado_por_coste_solo_entre_disponibles(monkeypatch, vetado, esperado):
    """ARQ-253 en auto: un motor vetado o fuera no se elige aunque sea más barato."""
    barato = "claude" if vetado else "opencode"
    actual = "opencode" if vetado else "claude"
    if vetado:
        d.VETO_CLAUDE.touch()
    monkeypatch.setitem(d.enrutado_coste.PERMITIDOS, actual, (barato,))
    monkeypatch.setattr(d, "_vigilar_enrutado", lambda *a: True)
    monkeypatch.setattr(d.enrutado_coste, "estadisticas", lambda *a: {
        m: {"eur_por_pr": 1.0, "exito_primera": 90} for m in ("claude", "opencode")})
    monkeypatch.setattr(d.enrutado_coste, "comparable", lambda *a: True)
    monkeypatch.setattr(d.enrutado_coste, "elegir", lambda s, a, c, m: c[0] if c else a)
    monkeypatch.setattr(d, "elegibles_para_motor", lambda c, m: c)
    monkeypatch.setattr(d, "apto_opencode", lambda *a: True)
    config = SimpleNamespace(motores_auto=("claude", "opencode"),
                             enrutado_coste={"activo": True, "min_muestras": 1})
    t = {"clave": "ARQ-1", "motor": actual, "modo_auto": True, "talla": d.TALLAS["talla-s"]}
    d.aplicar_enrutado_coste(t, config, AHORA)
    assert t["motor"] == (esperado or actual)


@pytest.mark.parametrize("motor", ["claude", "codex", "opencode"])
def test_tope_validacion_riesgo_y_ci_iguales_con_cualquier_motor(monkeypatch, tmp_path, motor):
    talla = d.TALLAS["talla-s"]
    t = {"clave": "ARQ-1", "motor": motor, "talla": talla, "inicio": AHORA.isoformat(),
         "validacion": "fallo", "validacion_nota": "n"}
    assert d.tope_restante(t, talla, []) == d.tope_correccion(talla)
    # la validación rechazada deja el PR abierto y publica el check en rojo, que es lo que frena el CI
    publicados = []
    monkeypatch.setattr(d.validador, "publicar_status", lambda f, r, sha, estado, nota: publicados.append(estado))
    monkeypatch.setattr(d, "repo_de_url_pr", lambda u: "o/r")
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    with pytest.raises(Exception):
        d.publicar_validacion(t, tmp_path, "rama", "https://github.com/o/r/pull/1", "abc")
    assert publicados == ["fallo"] and t["pr_abierto"]

    # puerta de riesgo: sin poder leer el diff, a una persona
    def sin_diff(*a, **k):
        if a[0] == "git":
            raise RuntimeError("sin diff")
        return ""

    monkeypatch.setattr(d, "sh", sin_diff)
    monkeypatch.setattr(d, "sh_resultado", sin_diff)
    with pytest.raises(d.ErrorRevisionHumana):
        d.puerta_de_riesgo(t, tmp_path, "rama", "https://github.com/o/r/pull/1")


def test_encadenado_tras_codex_no_arrastra_su_cuota(monkeypatch):
    """La reserva de Codex no puede frenar al siguiente ticket de otro motor (vía main)."""
    for nombre in ("cargar_token", "recoger_huerfanos", "revisar_senales", "publicar_lecciones", "proponer_tallas",
                   "resolver_atascos", "conciliar_revisiones", "atender_prs_abiertos", "liberar_fallos_validacion",
                   "vigilar_atascos", "_marca"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    for nombre in ("freno_motor", "freno_pr_abiertos", "motivo_de_pausa"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: "")
    monkeypatch.setattr(d, "desviar_a_opencode", lambda *a: None)
    monkeypatch.setattr(d, "MOTOR", d.LOGS / "motor")
    monkeypatch.setattr(d, "cargar_config", lambda: SimpleNamespace(aceptar_talla_auto=False))
    monkeypatch.setattr(d, "presupuesto_de_config", lambda c: d.Presupuesto())
    monkeypatch.setattr(d, "con_ventanas_reales", lambda p, a: p)
    monkeypatch.setattr(d, "con_ajustes_manuales", lambda p, a: p)
    monkeypatch.setattr(d, "leer_limites_codex", lambda: {"sesion": {"pct": 99}, "semana": {"pct": 99}})
    presupuestos = []

    def elegir_falso(config, registros, presupuesto, *a):
        presupuestos.append(presupuesto)
        if len(presupuestos) > 1:
            return None, "", "", False
        d.os.environ["DESPACHADOR_MOTOR"] = "codex"
        t = {"clave": "ARQ-1", "tipo": "Tarea", "resumen": "r", "talla": d.TALLAS["talla-s"], "motor": "codex"}
        return t, "codex", "", True

    monkeypatch.setattr(d, "elegir_auto", elegir_falso)
    monkeypatch.setattr(d, "procesar_ticket", lambda *a: (0, True))
    monkeypatch.setattr(d.sys, "argv", ["despachador.py"])
    d.main(lambda: AHORA)
    assert len(presupuestos) == 2 and not presupuestos[1].cuota_codex


@pytest.mark.parametrize("previo", ["claude", "codex"])
def test_ticket_empezado_sin_fichero_no_cambia_de_motor(monkeypatch, previo):
    """Empezado en manual, o soltado el fichero tras un fallo: mandan los registros de consumo."""
    vistos = []
    monkeypatch.undo()
    monkeypatch.setattr(d, "LOGS", Path("/no-existe"))
    monkeypatch.setattr(d, "log", lambda *a: None)
    monkeypatch.setattr(d, "api", lambda *a, **k: {"issues": [{"key": "ARQ-1", "fields": {"labels": []}}]})
    monkeypatch.setattr(d, "dependencias_textuales_pendientes", lambda *a: [])
    monkeypatch.setattr(d, "filtrar_main_en_rojo", lambda c: vistos.extend(c) or [])
    registros = [{"clave": "ARQ-1", "motor": previo, "resultado": "fallo"}]
    otro = "codex" if previo == "claude" else "claude"
    d.siguiente_ticket(registros, motor=otro)
    assert vistos == []
    d.siguiente_ticket(registros, motor=previo)
    assert [c["clave"] for c in vistos] == ["ARQ-1"]
    assert d.motor_empezado("ARQ-1", [{**registros[0], "fase": "refinado"}]) == ""
    assert d.motor_empezado("ARQ-1", [{**registros[0], "devuelto_motor": True}]) == ""
    vistos.clear()  # ARQ-429: lo empezado por un motor fuera de motores_auto lo releva otro
    d.siguiente_ticket([{"clave": "ARQ-1", "motor": "opencode"}], motor=otro)
    assert [c["clave"] for c in vistos] == ["ARQ-1"]


def test_guardian_en_auto_no_da_por_pausado_por_claude(monkeypatch, tmp_path):
    import guardian
    (tmp_path / "pausa-hasta").write_text((AHORA + dt.timedelta(hours=1)).isoformat())
    monkeypatch.setenv("DESPACHADOR_MOTOR", "auto")
    assert not guardian.en_pausa(tmp_path, AHORA)
    monkeypatch.setattr(guardian, "motores_auto", lambda: ["claude"])
    assert guardian.en_pausa(tmp_path, AHORA)


CONFIG_CODEX = SimpleNamespace(motores_auto=("codex", "claude", "opencode"))


def cuota(sesion=0, semana=0):
    return {"sesion": {"pct": sesion}, "semana": {"pct": semana}}


def test_codex_preferido_relee_cuota_y_recupera_prioridad(entorno, monkeypatch):
    ventanas = iter([cuota(10, 10), cuota(85, 10), cuota(10, 60), cuota(10, 10)])
    monkeypatch.setattr(d, "leer_limites_codex", lambda: next(ventanas))
    motores = [d.elegir_auto(CONFIG_CODEX, [], d.Presupuesto(), AHORA)[1] for _ in range(4)]
    assert motores == ["codex", "claude", "claude", "codex"]
    assert [m for m, _, _ in entorno] == motores  # no consulta tickets de Codex durante la reserva


@pytest.mark.parametrize("dato", [{}, {"sesion": {"pct": 0}}, cuota(-1, 0), cuota(float("nan"), 0), cuota(True, 0)])
def test_cuota_desconocida_o_invalida_no_reclama_codex(entorno, monkeypatch, dato):
    monkeypatch.setattr(d, "leer_limites_codex", lambda: dato)
    p = d.Presupuesto(cuota_codex=cuota())  # ni siquiera reutiliza una lectura anterior
    _, motor, _, _ = d.elegir_auto(CONFIG_CODEX, [], p, AHORA)
    assert motor == "claude" and [m for m, _, _ in entorno] == ["claude"]


def test_codex_sin_cuota_y_claude_vetado_no_lanza_claude(entorno, monkeypatch):
    d.VETO_CLAUDE.touch()
    monkeypatch.setattr(d, "leer_limites_codex", lambda: cuota(10, 80))
    t, motor, _, _ = d.elegir_auto(CONFIG_CODEX, [], d.Presupuesto(), AHORA)
    assert t["motor"] == motor == "opencode"
    assert [m for m, _, _ in entorno] == ["opencode"]


def test_codex_sin_dato_y_sin_alternativa_explica_espera(entorno, monkeypatch):
    monkeypatch.setattr(d, "leer_limites_codex", lambda: {})
    t, motor, motivo, espera = d.elegir_auto(SimpleNamespace(motores_auto=("codex",)), [], d.Presupuesto(), AHORA)
    assert (t, motor, espera) == (None, "", True)
    assert "cuota de Codex no verificable" in motivo and not entorno
    assert d.os.environ["DESPACHADOR_MOTOR"] == "auto"


def test_nitro_no_salva_cuota_desconocida_ni_agotada(entorno, monkeypatch):
    monkeypatch.setattr(d, "nitro_activo", lambda: True)
    ventanas = iter([cuota(99, 99), cuota(100, 99), {}])
    monkeypatch.setattr(d, "leer_limites_codex", lambda: next(ventanas))
    assert [d.elegir_auto(CONFIG_CODEX, [], d.Presupuesto(), AHORA)[1] for _ in range(3)] == [
        "codex", "claude", "claude"]


def test_diagnostico_auto_respeta_veto_y_nunca_usa_codex(entorno, monkeypatch):
    monkeypatch.setattr(d, "leer_limites_codex", lambda: cuota(10, 10))
    monkeypatch.setattr(d, "ollama_responde", lambda: True)
    assert d._motor_diagnostico(CONFIG_CODEX, set(), True, AHORA, d.Presupuesto(), False, []) == "claude"
    d.VETO_CLAUDE.touch()
    assert d._motor_diagnostico(CONFIG_CODEX, set(), True, AHORA, d.Presupuesto(), False, []) == "opencode"
    monkeypatch.setattr(d, "ollama_responde", lambda: False)
    assert d._motor_diagnostico(CONFIG_CODEX, set(), True, AHORA, d.Presupuesto(), False, []) == ""


def test_preflight_fallido_codex_no_sondea_cuota(entorno, monkeypatch):
    monkeypatch.setattr(d, "motor_fuera", lambda motor, ahora: "app-server caído" if motor == "codex" else "")
    monkeypatch.setattr(d, "leer_limites_codex", lambda: pytest.fail("no debe sondear sin app-server"))
    assert d.elegir_auto(CONFIG_CODEX, [], d.Presupuesto(), AHORA)[1] == "claude"


def test_coste_no_reintroduce_codex_sin_cuota(entorno, monkeypatch):
    monkeypatch.setattr(d, "leer_limites_codex", lambda: {})
    monkeypatch.setattr(d, "presupuesto_de_config", lambda c: d.Presupuesto())
    monkeypatch.setattr(d, "_vigilar_enrutado", lambda *a: True)
    monkeypatch.setattr(d.enrutado_coste, "estadisticas", lambda *a: {
        m: {"eur_por_pr": 1.0, "exito_primera": 90} for m in ("claude", "codex")})
    monkeypatch.setattr(d.enrutado_coste, "comparable", lambda s, *_: s is not None)
    monkeypatch.setattr(d.enrutado_coste, "elegir", lambda s, a, c, m: c[0] if c else a)
    monkeypatch.setattr(d, "elegibles_para_motor", lambda c, m: c)
    config = SimpleNamespace(motores_auto=("codex", "claude"),
                             enrutado_coste={"activo": True, "min_muestras": 1})
    t = {"clave": "ARQ-1", "motor": "claude", "modo_auto": True, "talla": d.TALLAS["talla-s"]}
    d.aplicar_enrutado_coste(t, config, AHORA)
    assert t["motor"] == "claude"


def test_presupuesto_codex_no_contamina_otro_motor(entorno):
    p, fuera = d.preparar_motor_auto("claude", d.Presupuesto(cuota_codex=cuota(100, 100)), AHORA)
    assert fuera == "" and p.cuota_codex is None


@pytest.mark.parametrize("ventanas,pausa,esperado,motivo", [
    ({"sesion": {"pct": 10}, "semana": {"pct": 10}}, False, "codex", ""),
    ({"sesion": {"pct": 10}}, False, "claude", "cuota de Codex no verificable"),
    ({}, False, None, "cuota de Codex no verificable"),  # ARQ-429: sin opencode
    ({"sesion": {"pct": 10}, "semana": {"pct": 90}}, False, "claude", "reserva"),
    ({}, True, "claude", "límite de uso"),
])
def test_prevision_oficina_auto(monkeypatch, ventanas, pausa, esperado, motivo):
    import oficina
    from tests.test_oficina import _it
    monkeypatch.setattr(oficina, "motor_cola", d)

    monkeypatch.setattr(d, "leer_limites_codex", lambda: ventanas)
    monkeypatch.setattr(d, "motivo_de_pausa", lambda *a: "")
    monkeypatch.setattr(d, "con_ajustes_manuales", lambda p, a: p)
    monkeypatch.setattr(d, "con_ventanas_reales", lambda p, a: p)
    monkeypatch.setattr(d, "presupuesto_de_config",
                        lambda c: d.Presupuesto(dia=10 if esperado == "claude" else 0))
    monkeypatch.setattr(oficina, "locales_sin_marcar", lambda: ())
    if pausa:
        d.ruta_pausa_motor("codex").write_text((AHORA + dt.timedelta(hours=1)).isoformat())
    tickets = oficina.parsear_tickets([_it("ARQ-1", labels=["talla-xs", "spec-ok"])])
    cola = oficina._prevision(tickets, AHORA, "auto", True, False, set(), False)
    assert (cola["siguiente"], cola["motor"]) == ("ARQ-1" if esperado else None, esperado)
    assert "opencode" not in cola["motivo"]
    assert motivo in cola["motivo"]
    assert d.os.environ["DESPACHADOR_MOTOR"] == "auto"


def test_motor_enrutado_se_registra_en_oficina_latido_y_consumo(monkeypatch, tmp_path, capsys):
    import oficina

    config = SimpleNamespace(modelo="modelo", tallas={})
    talla = d.TALLAS["talla-xs"]
    t = {"clave": "ARQ-1", "motor": "claude", "modo_auto": True, "talla": talla, "refinar": True}
    ruta = tmp_path / "worktrees" / t["clave"]
    monkeypatch.setattr(d, "aplicar_enrutado_coste", lambda t, c: t.update(motor="opencode"))
    monkeypatch.setattr(d, "falta_aprobacion", lambda t: False)
    monkeypatch.setattr(d, "LATIDO", tmp_path / "latido.json")
    monkeypatch.setattr(d, "log", lambda msg: print(f"[2026-12-27 15:32:56] {msg}"))
    monkeypatch.setattr(d, "_apuntar_gasto", lambda *a: None)
    monkeypatch.setattr(d, "aviso_talla", lambda *a: None)
    monkeypatch.setattr(d, "alertas_presupuesto", lambda: None)
    contrato = motores.CONTRATOS["opencode"]
    d.ADAPTADORES_EJECUCION[contrato.adaptador].ejecutar = lambda **kw: motores.ResultadoMotor(
        1, "ok", 0.0, {}, {}, metadatos={"returncode": 0})

    def refinar(ticket, log, resultado):
        d._ejecutar_motor(ticket, ruta, "", talla, talla.tope, log, resultado, fase="refinado")
        d._marca("hecho", "", ticket["clave"])
        return 0, False

    monkeypatch.setattr(d, "refinar_ticket", refinar)
    monkeypatch.setattr(d, "main", lambda reloj: d.procesar_ticket(t, config, [])[0])
    assert d.main_con_latido() == 0
    # Marcador real anterior al enrutado, reducido a una línea sin datos de tickets.
    previo = "[2026-12-27 15:32:56] Motor: codex (auto)\n"
    eventos = oficina.parsear_log(previo + capsys.readouterr().out)
    assert oficina.estado_despachador(eventos)["motor"] == "opencode"
    assert oficina.leer_latido(d.LATIDO)["motor"] == "opencode"
    assert d.leer_consumo(d.CONSUMO)[0]["motor"] == "opencode"


def test_fallback_claude_no_hereda_gasto_ni_cupo_codex():
    ahora = AHORA
    codex = [{"clave": f"ARQ-{i}", "inicio": (ahora - dt.timedelta(hours=i)).isoformat(),
              "motor": "codex", "coste": 3.99, "factor_tope": 2.0, "talla": "XS"} for i in (1, 2, 3)]
    claude = {"clave": "ARQ-10", "inicio": (ahora - dt.timedelta(hours=1)).isoformat(),
              "coste": 0.1, "talla": "XS"}  # fila histórica sin motor
    registros = codex + [claude]
    p = d.Presupuesto(dia=4, semana=4, ventana_5h=4, descanso=0, tope_diario_total=2)
    talla = d.TALLAS["talla-xs"]
    assert d.gastado(registros, ahora - dt.timedelta(hours=5)) == 0.1
    assert d.cabe(talla, registros, ahora, p) == d.cabe(talla, [claude], ahora, p) == (True, "ok")
    assert d.cuando_cabe(talla, registros, ahora, p) is None
    assert d.freno_actual(registros, ahora, p) == "ninguno"
    assert d.estado_presupuesto(registros, ahora, p) == d.estado_presupuesto([claude], ahora, p)
    assert d.aplicar_topes_diarios([{"clave": "ARQ-11"}], registros, ahora, p) == [{"clave": "ARQ-11"}]
    # La protección común por fallos sigue contando todos los motores.
    fallidos = [{**r, "resultado": "fallo"} for r in codex]
    assert d.fallos_seguidos(fallidos) == 3

@pytest.mark.parametrize("alternativo", ["codex", "opencode"])
def test_sesion_caducada_elige_otro_motor_y_avisa_una_vez(monkeypatch, tmp_path, entorno, alternativo):
    confirmada = False
    llamadas, avisos, logs = [], [], []

    def estado(cmd, **kw):
        assert cmd == ["claude", "auth", "status"]
        llamadas.append(cmd)
        return subprocess.CompletedProcess(cmd, 0 if confirmada else 1, json.dumps({
            "loggedIn": confirmada, "email": "persona@example.test", "credential": "valor-simulado",
        }), "")

    monkeypatch.setattr(d.shutil, "which", lambda nombre: nombre)
    monkeypatch.setattr(d.subprocess, "run", estado)
    monkeypatch.setattr(d, "log", logs.append)
    monkeypatch.setattr(informe_consumo, "notificar", lambda titulo, aviso, activo: avisos.append((titulo, aviso)))
    monkeypatch.setattr(d, "leer_limites_codex", lambda: {
        "sesion": {"pct": 1}, "semana": {"pct": 1},
    })
    d.ADAPTADORES_EJECUCION["legacy-claude"] = SimpleNamespace(
        diagnosticar=lambda: DIAGNOSTICAR_MOTOR("claude"))
    config = SimpleNamespace(motores_auto=("claude", alternativo))
    for _ in range(2):
        assert d.elegir_auto(config, [], d.Presupuesto(), AHORA)[1] == alternativo
    assert len(llamadas) == 2 and len(avisos) == 1
    assert len([linea for linea in logs if d._SESION_CLAUDE in linea]) == 1
    assert "claude auth login" in avisos[0][1]
    assert "example.test" not in str((avisos, logs))
    assert "valor-simulado" not in str((avisos, logs))

    confirmada = True
    assert d.elegir_auto(config, [], d.Presupuesto(), AHORA)[1] == "claude"
    assert not (tmp_path / "claude-auth-pendiente").exists()
    respuesta = ('{"type": "result", "is_error": false, "result": "Salida parcial"}\n'
                 'API Error: 401 {"error": {"type": "authentication_error"}}')
    with pytest.raises(d.ErrorAutenticacionClaude, match=d._SESION_CLAUDE):
        d.comprobar_autenticacion_claude(1, respuesta)
    assert len(avisos) == 2
    assert "claude auth login" in avisos[-1][1]
    confirmada = False
    assert d.elegir_auto(config, [], d.Presupuesto(), AHORA)[1] == alternativo
    assert len(avisos) == 2


def test_simular_muestra_el_descarte_por_sesion_cerrada_sin_avisar(monkeypatch, tmp_path):
    logs = []
    monkeypatch.setattr(d.sys, "argv", ["despachador.py", "--simular"])
    monkeypatch.setattr(d.shutil, "which", lambda nombre: nombre)
    monkeypatch.setattr(d.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 1, '{"loggedIn": false}', ""))
    monkeypatch.setattr(d, "log", logs.append)
    monkeypatch.setattr(informe_consumo, "notificar", lambda *a: pytest.fail("Simular no avisa"))
    d.ADAPTADORES_EJECUCION["legacy-claude"] = SimpleNamespace(
        diagnosticar=lambda: DIAGNOSTICAR_MOTOR("claude"))

    ticket, motor, _, _ = elegir()

    assert ticket["clave"] == "ARQ-1" and motor == "opencode"
    assert f"Motor auto: claude: {d._SESION_CLAUDE}" in logs
    assert not (tmp_path / "claude-auth-pendiente").exists()


def test_auth_status_no_verificable_no_expone_la_salida(monkeypatch):
    def estado(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "credential=valor-simulado", "persona@example.test")

    monkeypatch.setattr(d.subprocess, "run", estado)
    diagnostico = d.diagnosticar_sesion_claude()
    assert not diagnostico.disponible
    assert "valor-simulado" not in diagnostico.detalle
    assert "example.test" not in diagnostico.detalle


@pytest.fixture
def oficina_con_cola(tmp_path, monkeypatch):
    import oficina

    monkeypatch.setattr(oficina, "motor_cola", d)
    for atributo, fichero in (("MOTOR", "motor"), ("LOG", "despachador.log"),
                              ("PAUSA", "pausa-hasta"), ("CONSUMO", "consumo.jsonl")):
        monkeypatch.setattr(oficina, atributo, tmp_path / fichero)
    oficina.MOTOR.write_text("auto\n")
    monkeypatch.setattr(oficina, "nitro_restante", lambda: 0)
    monkeypatch.setattr(oficina, "ollama_cacheado", lambda: True)
    monkeypatch.setattr(oficina, "_cache_codex", {"t": 0.0, "diagnostico": None})
    monkeypatch.setattr(d, "motivo_de_pausa", lambda *a: "")
    monkeypatch.setattr(d, "con_ajustes_manuales", lambda p, a: p)
    monkeypatch.setattr(d, "con_ventanas_reales", lambda p, a: p)
    monkeypatch.setattr(oficina, "locales_sin_marcar", lambda: ())
    tickets = oficina.parsear_tickets([{"key": "ARQ-1", "fields": {
        "status": {"name": "Tareas por hacer"},
        "labels": ["talla-s", "spec-ok", "web"],
        "priority": {"name": "Medium"},
    }}])
    monkeypatch.setattr(oficina, "_snapshot_tickets", lambda: {"tickets": tickets, "consumo": "", "freno": ""})
    return oficina


@pytest.fixture
def oficina_con_opencode(oficina_con_cola, tmp_path, monkeypatch):
    ruta = tmp_path / "despachador.json"
    ruta.write_text(json.dumps({"motores_auto": ["codex", "claude", "opencode"]}))
    monkeypatch.setattr(oficina_con_cola, "CONFIG_DESPACHADOR", ruta)
    return oficina_con_cola


@pytest.mark.parametrize("sin_sesion,sin_cuota,semana,pausa_codex", [
    (("claude",), "codex", True, False),
    (("claude",), "codex", True, True),
    (("claude",), "codex", False, False),
    (("claude",), "codex", False, True),
    (("codex",), "claude", True, False),
    (("claude", "codex"), None, True, False),
    (("claude", "codex"), None, True, True),
    (("claude",), None, True, False),
])
def test_oficina_explica_la_parada_con_un_ticket_reservado_a_claude(
        monkeypatch, oficina_con_cola, sin_sesion, sin_cuota, semana, pausa_codex):
    reinicio = AHORA + dt.timedelta(hours=1)
    ventanas = {"sesion": {"pct": 100 if sin_cuota == "codex" or pausa_codex else 10,
                           "reinicio": reinicio.timestamp()}}
    if semana:
        ventanas["semana"] = {"pct": 10}
    monkeypatch.setattr(d, "leer_limites_codex", lambda: ventanas)
    if pausa_codex:
        monkeypatch.setattr(informe_consumo, "notificar", lambda *a: None)
        error = d.error_limite_uso("Límite de uso", "codex", AHORA)
        d.soltar_por_limite({"clave": "ARQ-1", "motor": "codex", "modo_auto": True}, error, mover=False)
    monkeypatch.setattr(d, "presupuesto_de_config", lambda c: d.Presupuesto(
        cuota_sesion_pct=100 if sin_cuota == "claude" else None,
        inicio_5h=reinicio - dt.timedelta(hours=5)))
    for motor in sin_sesion:
        adaptador = motores.CONTRATOS[motor].adaptador
        detalle = d._TEXTOS_DESPACHADOR[f"{motor}_auth_titulo"]
        monkeypatch.setitem(d.ADAPTADORES_EJECUCION, adaptador, SimpleNamespace(
            diagnosticar=lambda detalle=detalle: motores.DiagnosticoMotor(False, detalle)))
    estado = oficina_con_cola.estado(AHORA)
    assert estado["despachador"]["motor"] == "auto"
    cola = estado["cola"]

    assert cola["siguiente"] is None
    motivos = {entrada["motor"]: entrada for entrada in cola["motores_en_espera"]}
    comandos = {"claude": "claude auth login", "codex": "codex login"}
    for motor in sin_sesion:
        assert "cerrada" in motivos[motor]["motivo"]
        assert "Acción pendiente" in motivos[motor]["accion"]
        assert comandos[motor] in motivos[motor]["accion"]
    if sin_cuota:
        assert "cuota" in motivos[sin_cuota]["motivo"]
        assert "agotada" in motivos[sin_cuota]["motivo"]
        assert "se reinicia a las 13:00" in motivos[sin_cuota]["motivo"]
    if pausa_codex:
        assert "límite de uso hasta 2026-12-24 13:05" in motivos["codex"]["motivo"]
    assert set(motivos) == {"codex", "claude"}
    if sin_sesion == ("claude",) and not sin_cuota:
        assert motivos["codex"]["motivo"] == "Sin tickets admisibles"


def test_oficina_codex_seleccionado_pide_iniciar_sesion(monkeypatch, oficina_con_cola):
    monkeypatch.setenv("DESPACHADOR_MOTOR", "claude")
    oficina_con_cola.MOTOR.write_text("codex\n")
    detalle = d._TEXTOS_DESPACHADOR["codex_auth_titulo"]
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, motores.CONTRATOS["codex"].adaptador,
                        SimpleNamespace(diagnosticar=lambda: motores.DiagnosticoMotor(False, detalle)))

    estado = oficina_con_cola.estado(AHORA)

    assert estado["despachador"]["motor"] == "codex"
    assert estado["cola"]["siguiente"] is None
    aviso, = estado["cola"]["motores_en_espera"]
    assert aviso["motor"] == "codex"
    assert aviso["motivo"] == detalle
    assert "codex login" in aviso["accion"]


def test_oficina_auto_muestra_login_de_codex_pausado_fuera_de_horario(monkeypatch, oficina_con_cola):
    monkeypatch.setattr(d, "leer_limites_codex", lambda: cuota(10, 10))
    monkeypatch.setattr(informe_consumo, "notificar", lambda *a: None)
    error = d.error_limite_uso("Límite de uso", "codex", AHORA)
    d.soltar_por_limite({"clave": "ARQ-1", "motor": "codex", "modo_auto": True}, error, mover=False)
    hasta = d.leer_pausa(d.ruta_pausa_motor("codex"))
    assert hasta is not None and hasta > AHORA
    fuera_de_horario = "Fuera de franja: no arranco nada."
    monkeypatch.setattr(d, "motivo_de_pausa", lambda *a: fuera_de_horario)
    detalle = d._TEXTOS_DESPACHADOR["codex_auth_titulo"]
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, motores.CONTRATOS["codex"].adaptador,
                        SimpleNamespace(diagnosticar=lambda: motores.DiagnosticoMotor(False, detalle)))

    cola = oficina_con_cola.estado(AHORA)["cola"]

    assert cola["siguiente"] is None
    assert cola["motivo"] == fuera_de_horario
    aviso, = cola["motores_en_espera"]
    assert aviso["motor"] == "codex"
    assert detalle in aviso["motivo"]
    assert f"límite de uso hasta {hasta:%Y-%m-%d %H:%M}" in aviso["motivo"]
    assert "Acción pendiente" in aviso["accion"]
    assert "codex login" in aviso["accion"]


@pytest.mark.parametrize("modo", ["auto", "codex"])
def test_oficina_muestra_login_de_codex_durante_pausa_manual(monkeypatch, oficina_con_cola, modo):
    oficina_con_cola.MOTOR.write_text(f"{modo}\n")
    monkeypatch.setattr(d, "motivo_de_pausa", MOTIVO_DE_PAUSA)
    d.horarios.escribir_pausa(d.LOGS / "pausa-manual", AHORA.astimezone() + dt.timedelta(hours=1))
    salida = (Path(__file__).parent / "fixtures/codex_login_status_sin_sesion.txt").read_text()
    monkeypatch.setattr(d.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", salida))
    monkeypatch.setattr(informe_consumo, "notificar", lambda *a: None)
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, "codex-app-server", d.CodexAppServerAdapter(
        binary_exists=lambda: True, comprobar_sesion=d.diagnosticar_sesion_codex))

    cola = oficina_con_cola.estado(AHORA)["cola"]

    assert cola["siguiente"] is None
    assert "pausa manual" in cola["motivo"]
    aviso, = cola["motores_en_espera"]
    assert aviso["motor"] == "codex"
    assert "codex login" in aviso["accion"]


def test_oficina_auto_preve_un_ticket_despues_de_la_primera_pagina(monkeypatch, oficina_con_opencode):
    issues = [{"key": f"ARQ-{numero}", "fields": {
        "status": {"name": "Tareas por hacer"},
        "labels": ["talla-s", "spec-ok", *(["web"] if numero < 1100 else [])],
        "priority": {"name": "Medium"},
    }} for numero in range(1000, 1101)]
    tickets = oficina_con_opencode.parsear_tickets(issues)
    monkeypatch.setattr(oficina_con_opencode, "_snapshot_tickets",
                        lambda: {"tickets": tickets, "consumo": "", "freno": ""})
    monkeypatch.setattr(d, "leer_limites_codex", lambda: {"sesion": {"pct": 100}})
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, "legacy-claude", SimpleNamespace(
        diagnosticar=lambda: motores.DiagnosticoMotor(False, d._TEXTOS_DESPACHADOR["claude_auth_titulo"])))

    cola = oficina_con_opencode.estado(AHORA)["cola"]

    assert (cola["siguiente"], cola["motor"]) == ("ARQ-1100", "opencode")


@pytest.mark.parametrize("disponible,sin_sesion,comando,pausa_codex", [
    ("claude", "codex", "codex login", False),
    ("claude", "codex", "codex login", True),
    ("codex", "claude", "claude auth login", False),
])
def test_oficina_auto_pide_iniciar_sesion_aunque_haya_siguiente_ticket(
        monkeypatch, tmp_path, oficina_con_cola, disponible, sin_sesion, comando, pausa_codex):
    oficina = oficina_con_cola
    ruta = tmp_path / "despachador.json"
    # Probar también el caso en que Auto descarta primero a Codex por la pausa.
    motores_auto = [sin_sesion, disponible] if pausa_codex else [disponible, sin_sesion]
    ruta.write_text(json.dumps({"motores_auto": motores_auto}))
    monkeypatch.setattr(d, "leer_limites_codex", lambda: cuota(10, 10))
    if pausa_codex:
        monkeypatch.setattr(informe_consumo, "notificar", lambda *a: None)
        error = d.error_limite_uso("Límite de uso", "codex", AHORA)
        d.soltar_por_limite({"clave": "ARQ-2", "motor": "codex", "modo_auto": True}, error, mover=False)
    monkeypatch.setattr(oficina, "CONFIG_DESPACHADOR", ruta)
    tickets = oficina.parsear_tickets([{"key": "ARQ-2", "fields": {
        "status": {"name": "Tareas por hacer"},
        "labels": ["talla-s", "spec-ok"],
        "priority": {"name": "Medium"},
    }}])
    monkeypatch.setattr(oficina, "_snapshot_tickets", lambda: {"tickets": tickets, "consumo": "", "freno": ""})
    detalle = d._TEXTOS_DESPACHADOR[f"{sin_sesion}_auth_titulo"]
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, motores.CONTRATOS[sin_sesion].adaptador,
                        SimpleNamespace(diagnosticar=lambda: motores.DiagnosticoMotor(False, detalle)))

    estado = oficina.estado(AHORA)
    cola = estado["cola"]

    assert (cola["siguiente"], cola["motor"]) == ("ARQ-2", disponible)
    aviso, = cola["motores_en_espera"]
    assert aviso["motor"] == sin_sesion
    if pausa_codex:
        hasta = d.leer_pausa(d.ruta_pausa_motor("codex"))
        assert hasta is not None and hasta > AHORA
        assert detalle in aviso["motivo"]
        assert f"límite de uso hasta {hasta:%Y-%m-%d %H:%M}" in aviso["motivo"]
    else:
        assert aviso["motivo"] == detalle
    assert comando in aviso["accion"]
    assert "titulo_motores_en_espera" not in cola



@pytest.mark.parametrize("estado,pausa_global,codex_admisible", [
    ("cerrada", False, False),
    ("cerrada", False, True),
    ("cerrada", True, False),
    ("disponible", False, False),
    ("desconocido", False, False),
])
def test_oficina_auto_claude_pausado_no_oculta_sesion(
        monkeypatch, oficina_con_cola, estado, pausa_global, codex_admisible):
    # ARQ-420: pausa de cuota y sesión cerrada a la vez; el freno no cambia.
    d.PAUSA.write_text((AHORA + dt.timedelta(hours=1)).isoformat())
    monkeypatch.setattr(d, "leer_limites_codex", lambda: cuota(10 if codex_admisible else 100, 10))
    if pausa_global:
        monkeypatch.setattr(d, "motivo_de_pausa", lambda *a: "Pausa manual")
    if codex_admisible:
        tickets = oficina_con_cola.parsear_tickets([{"key": "ARQ-2", "fields": {
            "status": {"name": "Tareas por hacer"},
            "labels": ["talla-s", "spec-ok"],
            "priority": {"name": "Medium"},
        }}])
        monkeypatch.setattr(oficina_con_cola, "_snapshot_tickets",
                            lambda: {"tickets": tickets, "consumo": "", "freno": ""})
    detalle = {
        "cerrada": d._TEXTOS_DESPACHADOR["claude_auth_titulo"],
        "disponible": "",
        "desconocido": d._TEXTOS_DESPACHADOR["claude_auth_sin_estado"],
    }[estado]
    llamadas = []
    def diagnosticar():
        llamadas.append(True)
        return motores.DiagnosticoMotor(estado == "disponible", detalle)
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, motores.CONTRATOS["claude"].adaptador,
                        SimpleNamespace(diagnosticar=diagnosticar))
    cola = oficina_con_cola.estado(AHORA)["cola"]
    avisos = [m for m in cola.get("motores_en_espera", []) if m["motor"] == "claude"]
    assert d.leer_pausa(d.PAUSA) == AHORA + dt.timedelta(hours=1)
    assert llamadas
    if estado == "cerrada":
        aviso, = avisos
        assert detalle in aviso["motivo"] and "límite de uso hasta" in aviso["motivo"]
        assert "claude auth login" in aviso["accion"]
    else:
        assert all("accion" not in a for a in avisos)
    if codex_admisible:
        assert (cola["siguiente"], cola["motor"]) == ("ARQ-2", "codex")
    else:
        assert cola["siguiente"] is None


@pytest.mark.parametrize("atascado,sin_sesion", [
    (False, ("claude", "codex")),
    (True, ("claude", "codex")),
    (True, ("claude",)),
])
def test_oficina_auto_con_alternativa_local(
        monkeypatch, oficina_con_opencode, atascado, sin_sesion):
    oficina = oficina_con_opencode
    etiquetas = ["talla-s", "spec-ok"]
    if atascado:
        etiquetas.append("atasco")
    tickets = oficina.parsear_tickets([{"key": "ARQ-2", "fields": {
        "status": {"name": "Tareas por hacer"},
        "labels": etiquetas,
        "priority": {"name": "Medium"},
    }}])
    monkeypatch.setattr(oficina, "_snapshot_tickets", lambda: {"tickets": tickets, "consumo": "", "freno": ""})
    reinicio = AHORA + dt.timedelta(hours=1)
    monkeypatch.setattr(d, "leer_limites_codex", lambda: {
        "sesion": {"pct": 100, "reinicio": reinicio.timestamp()},
        "semana": {"pct": 10},
    })
    for motor in sin_sesion:
        adaptador = motores.CONTRATOS[motor].adaptador
        detalle = d._TEXTOS_DESPACHADOR[f"{motor}_auth_titulo"]
        monkeypatch.setitem(d.ADAPTADORES_EJECUCION, adaptador, SimpleNamespace(
            diagnosticar=lambda detalle=detalle: motores.DiagnosticoMotor(False, detalle)))

    cola = oficina.estado(AHORA)["cola"]

    motivos = {entrada["motor"]: entrada for entrada in cola["motores_en_espera"]}
    assert "claude auth login" in motivos["claude"]["accion"]
    if "codex" in sin_sesion:
        assert "codex login" in motivos["codex"]["accion"]
    else:
        assert "se reinicia a las 13:00" in motivos["codex"]["motivo"]
    if atascado:
        assert cola["siguiente"] is None
        assert motivos["opencode"]["motivo"] == "Sin tickets admisibles"
        assert {"clave": "ARQ-2", "motivo": "atasco"} in cola["esperando"]
    else:
        assert (cola["siguiente"], cola["motor"]) == ("ARQ-2", "opencode")
        assert "titulo_motores_en_espera" not in cola


def test_codex_avisa_una_vez_por_cierre_confirmado(monkeypatch, tmp_path):
    avisos = []
    # Línea real de stderr de `codex login status` con un perfil vacío, sin rutas del equipo.
    sin_sesion = (1, (Path(__file__).parent / "fixtures/codex_login_status_sin_sesion.txt").read_text())
    estado = sin_sesion

    def ejecutar(cmd, **kwargs):
        assert cmd == ["codex", "login", "status"]
        return subprocess.CompletedProcess(cmd, estado[0], "", estado[1])

    monkeypatch.setattr(d.subprocess, "run", ejecutar)
    monkeypatch.setattr(informe_consumo, "notificar", lambda titulo, aviso, activo: avisos.append(aviso))
    adaptador = d.CodexAppServerAdapter(binary_exists=lambda: True, comprobar_sesion=d.diagnosticar_sesion_codex)
    diagnostico = adaptador.diagnosticar()
    assert diagnostico.disponible is False
    assert diagnostico.detalle == d._TEXTOS_DESPACHADOR["codex_auth_titulo"]
    assert d.diagnosticar_sesion_codex().disponible is False
    estado = (1, "Unable to read login status")
    assert d.diagnosticar_sesion_codex() is None
    estado = sin_sesion
    d.diagnosticar_sesion_codex()
    assert len(avisos) == 1
    estado = (0, "Logged in using ChatGPT")
    assert d.diagnosticar_sesion_codex() is None
    assert not (tmp_path / "codex-auth-pendiente").exists()
    estado = sin_sesion
    d.diagnosticar_sesion_codex()
    assert len(avisos) == 2
    assert all("codex login" in aviso for aviso in avisos)


@pytest.mark.parametrize("motor,comando", [("claude", "claude auth login"), ("codex", "codex login")])
@pytest.mark.parametrize("pausa", ["", "Pausa manual"])
def test_prevision_de_motor_fijo_pide_iniciar_sesion(monkeypatch, motor, comando, pausa):
    import oficina

    monkeypatch.setattr(oficina, "motor_cola", d)
    monkeypatch.setattr(d, "motivo_de_pausa", lambda *a: pausa)
    monkeypatch.setattr(oficina, "locales_sin_marcar", lambda: ())
    detalle = d._TEXTOS_DESPACHADOR[f"{motor}_auth_titulo"]
    monkeypatch.setattr(d, "diagnosticar_motor", lambda _: motores.DiagnosticoMotor(False, detalle))
    cola = oficina._prevision([], AHORA, motor, False, False, set(), False,
                              {"disponible": False, "detalle": detalle})
    assert cola["siguiente"] is None
    assert comando in cola["motores_en_espera"][0]["accion"]


def test_prevision_auto_prueba_otro_ticket_si_falla_el_preflight_de_una_talla(monkeypatch):
    import oficina

    monkeypatch.setattr(oficina, "motor_cola", d)

    def preflight(motor, *, talla, presupuesto_usd, refinar):
        assert motor == "codex"
        if talla == "XS" and refinar:
            raise motores.ErrorPreflightCandidato("Ajuste incompatible")
        assert talla == "S" and not refinar

    monkeypatch.setattr(d, "preflight_ticket_motor", preflight)
    tickets = oficina.parsear_tickets([
        {"key": f"ARQ-{i}", "fields": {
            "status": {"name": "Tareas por hacer"},
            "labels": etiquetas,
            "priority": {"name": prioridad},
        }} for i, (prioridad, etiquetas) in enumerate(
            (("High", ["talla-s"]), ("Medium", ["talla-s", "spec-ok"])), start=1)
    ])
    cola = oficina.cola_despachador(tickets, motor="codex", auto=True, ahora=AHORA)

    assert cola["siguiente"] == "ARQ-2"


CONFIG_REPO = config_despachador.cargar(Path(d.__file__).parents[1] / "config" / "despachador.json", {})


def test_auto_sin_cuota_espera_y_no_lanza_opencode(entorno, monkeypatch, tmp_path):
    """ARQ-429"""
    d.VETO_CLAUDE.write_text("x")
    (tmp_path / "pausa-hasta-codex").write_text((AHORA + dt.timedelta(hours=1)).isoformat())
    t, _, motivo, hay_espera = d.elegir_auto(CONFIG_REPO, [], d.Presupuesto(), AHORA)
    assert t is None and hay_espera and "opencode" not in motivo
    assert all(m != "opencode" for m, _, _ in entorno)


def test_motor_retirado_no_retiene_el_ticket():
    """ARQ-429"""
    registros = [{"clave": "ARQ-1", "motor": "opencode"}]
    assert d.afinidad_auto("ARQ-1", registros, ("codex", "claude")) == ""
    assert d.afinidad_auto("ARQ-1", registros, ("claude", "opencode")) == "opencode"


@pytest.mark.parametrize("motores_auto,web,previsto", [
    (["codex", "claude"], False, "codex"),
    (["codex", "claude", "opencode"], False, "opencode"),
    (["codex", "claude", "opencode"], True, "claude"),
])
def test_oficina_auto_respeta_afinidad_y_reserva_web(
        monkeypatch, tmp_path, oficina_con_cola, motores_auto, web, previsto):
    oficina = oficina_con_cola
    ruta = tmp_path / "despachador.json"
    ruta.write_text(json.dumps({"motores_auto": motores_auto}))
    monkeypatch.setattr(oficina, "CONFIG_DESPACHADOR", ruta)
    monkeypatch.setattr(d, "leer_limites_codex", lambda: cuota(10, 10))
    afinidad = d.ruta_motor_ticket("ARQ-1")
    afinidad.parent.mkdir()
    afinidad.write_text("opencode")
    tickets = oficina._snapshot_tickets()["tickets"]
    if not web:
        tickets[0]["etiquetas"].remove("web")

    cola = oficina.estado(AHORA)["cola"]

    assert (cola["siguiente"], cola["motor"]) == ("ARQ-1", previsto)


@pytest.mark.parametrize("auto_con_opencode, esperado", [(False, "claude"), (True, "opencode")])
def test_diagnostico_auto_solo_usa_opencode_si_esta_en_motores_auto(monkeypatch, auto_con_opencode, esperado):
    """ARQ-429"""
    monkeypatch.setattr(d, "ollama_responde", lambda: True)
    monkeypatch.setattr(d, "cabe", lambda *a, **k: (True, ""))
    motores_auto = ("claude", "opencode") if auto_con_opencode else ("claude",)
    config = SimpleNamespace(motores_auto=motores_auto)
    assert d._motor_diagnostico(config, {d.ETIQUETA_OPENCODE}, True, AHORA, d.Presupuesto(), [], False) == esperado
