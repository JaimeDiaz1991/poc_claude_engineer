"""ARQ-316: modelo y esfuerzo de Claude por fase. Nada de esto llama a Claude."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador as cd  # noqa: E402
import despachador as d  # noqa: E402
import evaluar_factoria as ev  # noqa: E402
import gasto  # noqa: E402

RETROSPECTIVA = d.retrospectiva_de_fallo  # conftest la anula en cada test
FASES = ("refinado", "validacion", "correccion", "retrospectiva")
CRITERIOS = "## Criterios de aceptación\n\n- Dado x, cuando y, entonces z."
SALIDA = json.dumps({"total_cost_usd": 0.1, "result": "{}"})


def cargar(tmp_path, datos):
    ruta = tmp_path / "despachador.json"
    ruta.write_text(json.dumps(datos))
    return cd.cargar(ruta, {})


def configurar(monkeypatch, tmp_path, datos):
    config = cargar(tmp_path, datos)
    monkeypatch.setattr(d, "cargar_config", lambda: config)
    monkeypatch.setattr(d, "opciones_cli", lambda: {"--effort"})


def valor(cmd, opcion):
    return cmd[cmd.index(opcion) + 1] if opcion in cmd else None


def capturar(monkeypatch):
    comandos = []

    def correr(cmd, **kw):
        comandos.append(cmd)
        if "stdout" in kw:
            kw["stdout"].write(SALIDA)
        return subprocess.CompletedProcess(cmd, 0, SALIDA, "")

    monkeypatch.setattr(d.subprocess, "run", correr)
    return comandos


def test_por_defecto_todo_vacio(tmp_path):
    assert cargar(tmp_path, {}).fases == {}
    ruta = Path(__file__).resolve().parent.parent / "config" / "despachador.json"
    assert set(json.loads(ruta.read_text())["fases"]) == set(cd.FASES_CLAUDE)
    assert cd.cargar(ruta, {}).fases == {}


@pytest.mark.parametrize("fases", [
    {"validacion": {"modelo": "opus"}}, {"refinado": {"modelo": 3}}, {"correccion": {"esfuerzo": "mucho"}},
    {"retrospectiva": {"turnos": 3}}, {"construccion": {"modelo": "haiku"}},
])
def test_valor_no_admitido_se_rechaza(tmp_path, fases):
    with pytest.raises(cd.ErrorConfig, match="fases"):
        cargar(tmp_path, {"fases": fases})


def lanzar_principal(monkeypatch, tmp_path, fase, datos):
    configurar(monkeypatch, tmp_path, datos)
    comandos = capturar(monkeypatch)
    ticket = {"ajustes": d.cargar_config().tallas}
    d._ejecutar_claude_legacy({"ticket": ticket, "ruta": tmp_path, "talla": d.TALLAS["talla-s"], "prompt": "p",
                               "tope": 1.0, "log_agente": tmp_path / "a.log",
                               "resultado": tmp_path / "r.json", "fase": fase})
    return comandos[-1]


TALLA_S = {"tallas": {"s": {"roles": {"principal": {"modelo": "claude-sonnet-talla", "esfuerzo": "high"}}}}}


@pytest.mark.parametrize("fase", ["refinado", "correccion"])
def test_la_fase_pisa_a_la_talla(monkeypatch, tmp_path, fase):
    cmd = lanzar_principal(monkeypatch, tmp_path, fase,
                           {**TALLA_S, "fases": {fase: {"modelo": "haiku", "esfuerzo": "low"}}})
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == ("haiku", "low")


def test_fase_sin_valor_usa_la_talla_clave_a_clave(monkeypatch, tmp_path):
    cmd = lanzar_principal(monkeypatch, tmp_path, "correccion", TALLA_S)
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == ("claude-sonnet-talla", "high")
    cmd = lanzar_principal(monkeypatch, tmp_path, "correccion",
                           {**TALLA_S, "fases": {"correccion": {"esfuerzo": "low"}}})
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == ("claude-sonnet-talla", "low")


def test_la_construccion_no_usa_las_fases(monkeypatch, tmp_path):
    fases = {f: {"modelo": "haiku", "esfuerzo": "low"} for f in FASES}
    cmd = lanzar_principal(monkeypatch, tmp_path, "completa", {"fases": fases})
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == ("sonnet", None)


@pytest.mark.parametrize("ajuste,esperado", [
    ({}, ("sonnet", None)), ({"modelo": "haiku", "esfuerzo": "low"}, ("haiku", "low"))])
def test_validacion_comando_y_libro(monkeypatch, tmp_path, ajuste, esperado):
    configurar(monkeypatch, tmp_path, {"fases": {"validacion": ajuste}})
    monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "logs" / "consumo.jsonl")
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(d, "motor_auxiliar", lambda t: "claude")
    monkeypatch.setattr(d, "tope_calibrado", lambda *a: 0.5)
    monkeypatch.setattr(d.validador, "preparar_copia", lambda ruta, sha, destino: destino)
    monkeypatch.setattr(d.validador, "instalar_dependencias", lambda *a: False)
    monkeypatch.setattr(d.validador, "notas_excluidas", lambda *a: {})
    eventos = []
    monkeypatch.setattr(gasto, "apuntar", lambda evento, **kw: eventos.append(evento))
    comandos = capturar(monkeypatch)
    d.validar({"clave": "ARQ-1", "descripcion": CRITERIOS}, tmp_path, "abc")
    cmd = next(c for c in comandos if c[:2] == ["claude", "-p"])
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == esperado
    assert (eventos[-1]["modelo"], eventos[-1]["esfuerzo"]) == esperado
    registro = json.loads(d.CONSUMO.read_text().splitlines()[-1])
    assert (registro["modelo"], registro["esfuerzo"]) == esperado


@pytest.mark.parametrize("ajuste,esperado", [
    ({}, ("sonnet", None)), ({"modelo": "haiku", "esfuerzo": "medium"}, ("haiku", "medium"))])
def test_retrospectiva_comando_y_libro(monkeypatch, tmp_path, ajuste, esperado):
    configurar(monkeypatch, tmp_path, {"fases": {"retrospectiva": ajuste}})
    monkeypatch.setattr(d, "motor_auxiliar", lambda t: "claude")
    monkeypatch.setattr(d, "tope_calibrado", lambda *a: 0.4)
    monkeypatch.setattr(d, "anotar_consumo", lambda *a: None)
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    monkeypatch.setattr(d.retrospectiva, "interpretar", lambda *a: (_ for _ in ()).throw(ValueError("fin")))
    eventos = []
    monkeypatch.setattr(gasto, "apuntar", lambda evento, **kw: eventos.append(evento))
    comandos = capturar(monkeypatch)
    RETROSPECTIVA({"clave": "ARQ-1"}, "motivo", None, tmp_path / "no.log")
    cmd = comandos[0]
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == esperado
    assert eventos and all((e["modelo"], e["esfuerzo"]) == esperado for e in eventos)


def test_el_libro_conserva_el_esfuerzo():
    assert "esfuerzo" in gasto.CAMPOS


@pytest.mark.parametrize("fase,esperado", [(None, ("sonnet", None)), ("validacion", ("haiku", "low"))])
def test_evaluar_factoria_usa_la_fase(monkeypatch, tmp_path, fase, esperado):
    configurar(monkeypatch, tmp_path, {"fases": {"validacion": {"modelo": "haiku", "esfuerzo": "low"}}})
    comandos, eventos = [], []
    monkeypatch.setattr(gasto, "apuntar", lambda evento, **kw: eventos.append(evento))

    def correr(cmd, **kw):
        comandos.append(cmd)
        salida = "abc\n" if "rev-parse" in cmd else "1\n" if "rev-list" in cmd else SALIDA
        return SimpleNamespace(returncode=0, stdout=salida, stderr="")

    ev.ejecutor_real(tmp_path, correr=correr, fase=fase)(ev.cargar_dorados()[0])
    cmd = next(c for c in comandos if c[0] == "claude")
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == esperado
    assert (eventos[-1]["modelo"], eventos[-1]["esfuerzo"]) == esperado


@pytest.mark.parametrize("motor", ["codex", "opencode"])
def test_las_fases_no_afectan_a_otros_motores(monkeypatch, tmp_path, motor):
    configurar(monkeypatch, tmp_path, {"fases": {f: {"modelo": "haiku", "esfuerzo": "low"} for f in FASES}})
    monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "logs" / "consumo.jsonl")
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(d, "motor_auxiliar", lambda t: motor)
    monkeypatch.setattr(d, "tope_calibrado", lambda *a: 0.5)
    monkeypatch.setattr(d.validador, "preparar_copia", lambda ruta, sha, destino: destino)
    monkeypatch.setattr(d.validador, "instalar_dependencias", lambda *a: False)
    monkeypatch.setattr(d, "validar_con_opencode", lambda *a: "")
    monkeypatch.setattr(d, "validar_con_codex", lambda *a: ("", 0.1, "1"))
    eventos = []
    monkeypatch.setattr(gasto, "apuntar", lambda evento, **kw: eventos.append(evento))
    comandos = capturar(monkeypatch)
    ticket = {"clave": "ARQ-1", "descripcion": CRITERIOS}
    d.validar(ticket, tmp_path, "abc")
    RETROSPECTIVA(ticket, "motivo", None, tmp_path / "no.log")
    assert not [c for c in comandos if c[0] == "claude"]
    assert (eventos[-1]["modelo"], eventos[-1]["esfuerzo"]) == (None, None)


def test_fase_sin_real_se_rechaza(tmp_path):
    with pytest.raises(SystemExit):
        ev.main(["ejecutar", "--fase", "validacion", "--salida", str(tmp_path / "s.jsonl")])

@pytest.fixture(params=["incidente", "401-texto", "401-result", "401-errors", "401-json",
                        "resultado-401-texto", "resultado-401-json", "resultado-incidente"])
def respuesta_sin_sesion(request):
    """Muestra real del incidente y variantes simuladas del 401 de OAuth."""
    datos_cuenta = "email=persona@example.test\ncredential=valor-simulado"
    if request.param == "incidente":
        mensaje = (Path(__file__).parent / "fixtures" / "claude_auth_arq409.txt").read_text()
        return 1, mensaje + datos_cuenta
    error = {"type": "error", "error": {"type": "authentication_error", "message": datos_cuenta}}
    mensaje = "API Error: 401 " + json.dumps(error)
    if request.param.startswith("resultado-"):
        previo = json.dumps({"type": "result", "is_error": False, "result": "Salida parcial"}, indent=2)
        if request.param == "resultado-incidente":
            muestra = Path(__file__).parent / "fixtures" / "claude_auth_arq409.txt"
            return 1, previo + "\n" + muestra.read_text() + datos_cuenta
        if request.param == "resultado-401-json":
            return 1, previo + "\n" + json.dumps(error, indent=2)
        return 1, previo + "\n" + mensaje
    if request.param == "401-texto":
        return 1, mensaje
    if request.param == "401-result":
        return 0, json.dumps({"is_error": True, "result": mensaje})
    if request.param == "401-errors":
        return 1, json.dumps({"is_error": True, "errors": [mensaje]})
    return 1, json.dumps({"status": 401, **error})


@pytest.fixture
def claude_sin_sesion(monkeypatch, tmp_path, respuesta_sin_sesion):
    codigo, respuesta = respuesta_sin_sesion
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "comprobar_pytest", lambda clave: None)

    def correr(cmd, **kw):
        assert cmd[:2] == ["claude", "-p"]
        stderr = respuesta
        if "stdout" in kw:
            kw["stdout"].write(stderr)
            stderr = ""
        return subprocess.CompletedProcess(cmd, codigo, "", stderr)

    monkeypatch.setattr(d.subprocess, "run", correr)
    monkeypatch.setattr(d, "opciones_cli", lambda: set())
    monkeypatch.setattr(d, "avisar_autenticacion_claude", lambda: None)


@pytest.mark.parametrize("fase", ["completa", "refinado", "correccion"])
def test_caducidad_del_agente_propaga_el_fallo_y_filtra_el_log(claude_sin_sesion, tmp_path, fase):
    log = tmp_path / "agente.log"
    ticket = {"clave": "ARQ-1", "motor": "claude"}
    talla = d.TALLAS["talla-s"]
    with pytest.raises(d.ErrorAutenticacionClaude, match=d._SESION_CLAUDE):
        d._ejecutar_motor(ticket, tmp_path, "prueba", talla, talla.tope,
                         log, tmp_path / "resultado.json", fase=fase)
    assert log.read_text().strip() == d._SESION_CLAUDE
    assert "inicio" not in ticket


def test_codex_arranca_tras_caducidad_de_claude_con_plan(claude_sin_sesion, monkeypatch, tmp_path):
    clave, rama = "ARQ-409", "ARQ-409-relevo"
    ruta = tmp_path / clave
    ruta.mkdir()
    resultado = tmp_path / "resultado.json"
    almacen = d.traspasos.AlmacenEjecuciones(tmp_path)
    ticket = {"clave": clave, "rama": rama, "tipo": "Task", "resumen": "Relevo",
              "descripcion": "", "comentarios": "", "talla": d.TALLAS["talla-s"], "motor": "claude"}
    ejecutar = d._ejecutar_motor
    ejecutar_cli = d.subprocess.run
    ejecuciones = {}

    def claude_planifica(cmd, **kwargs):
        estado = almacen.reanudar(clave, rama, str(ruta))
        ejecuciones["claude"] = estado["execution_id"]
        almacen.guardar(estado, "planificada", plan="Plan de la primera ejecución", validar=True)
        return ejecutar_cli(cmd, **kwargs)

    def ejecutar_motor(t, *args, **kwargs):
        if t["motor"] == "claude":
            return ejecutar(t, *args, **kwargs)
        assert t["motor"] == "codex"
        estado = almacen.reanudar(clave, rama, str(ruta))
        ejecuciones["codex"] = estado["execution_id"]
        assert estado["phase"] == "iniciada"
        resultado.write_text(json.dumps({"resultado": "ok", "plan": "Plan de Codex",
                                         "veredicto": "APROBADO"}))
        return {}

    monkeypatch.setattr(d.traspasos, "_snapshot_git", lambda _: ("a" * 40, [], None))
    monkeypatch.setattr(d.subprocess, "run", claude_planifica)
    monkeypatch.setattr(d, "_ejecutar_motor", ejecutar_motor)
    monkeypatch.setattr(d, "exigir_guardarrailes", lambda _: None)
    monkeypatch.setattr(d, "prevision_coste", lambda _: "")
    monkeypatch.setattr(d, "puntero_git", lambda _: None)
    monkeypatch.setattr(d, "confirmar_trabajo_codex", lambda *args: None)
    with pytest.raises(d.ErrorAutenticacionClaude):
        d.lanzar_agente(dict(ticket), ruta, resultado, tmp_path / "claude.log")

    siguiente = {**ticket, "motor": "codex"}
    datos = d.lanzar_agente(siguiente, ruta, resultado, tmp_path / "codex.log")
    assert datos["plan"] == "Plan de Codex"
    assert ejecuciones["codex"] != ejecuciones["claude"]
    assert almacen.leer(clave, ejecuciones["claude"], rama, str(ruta))["phase"] == "planificada"
    assert almacen.leer(clave, ejecuciones["codex"], rama, str(ruta))["phase"] == "completada"


def test_caducidad_al_validar_preview_no_se_convierte_en_veredicto(claude_sin_sesion, monkeypatch, tmp_path):
    monkeypatch.setattr(d, "motor_auxiliar", lambda t: "claude")
    monkeypatch.setattr(d.validador, "preparar_copia", lambda ruta, sha, destino: destino)
    monkeypatch.setattr(d.validador, "instalar_dependencias", lambda *a: False)
    monkeypatch.setattr(d.validador, "notas_excluidas", lambda *a: {})
    monkeypatch.setattr(d.config_proyecto, "url_preview", lambda *a: "https://preview.example.test")
    monkeypatch.setattr(d, "sh_resultado", lambda *a, **kw: (
        0, d.WORKFLOW_PREVIEW if a[0] == "git" else json.dumps(
            [{"name": d.CHECK_PREVIEW, "bucket": "pass"}]), ""))
    ticket = {"clave": "ARQ-1", "motor": "claude", "descripcion": CRITERIOS, "validacion": "ok"}
    with pytest.raises(d.ErrorAutenticacionClaude):
        d.validar_contra_preview(ticket, tmp_path, "https://example.test/owner/repo/pull/1", "abc")
    assert not ticket.get("validacion_incompleta")
    assert all("valor-simulado" not in log.read_text() for log in tmp_path.glob("*.log"))


def test_caducidad_en_retrospectiva_no_publica_la_respuesta(claude_sin_sesion, monkeypatch, tmp_path):
    monkeypatch.setattr(d, "motor_auxiliar", lambda t: "claude")
    monkeypatch.setattr(d, "comentar_info", lambda *a: pytest.fail("No debe comentar en Jira"))
    with pytest.raises(d.ErrorAutenticacionClaude, match=d._SESION_CLAUDE):
        RETROSPECTIVA({"clave": "ARQ-1"}, "motivo", None, tmp_path / "agente.log")


def test_caducidad_al_revalidar_version_se_propaga(claude_sin_sesion, monkeypatch, tmp_path):
    monkeypatch.setattr(d, "desactivar_automerge", lambda *a: {"state": "OPEN", "autoMergeRequest": None})
    monkeypatch.setattr(d, "recalcular_version", lambda *a: "sha-nuevo")
    ticket = {"clave": "ARQ-409", "version": "1.0.1"}

    def fusionar(sha, opciones):
        assert sha == "sha-anterior"
        raise d.ErrorVersionOcupada("versión ocupada")

    def revalidar(sha):
        assert sha == "sha-nuevo"
        d.ejecutar_claude_con_log(["claude", "-p", "validar"], tmp_path / "revalidacion.log")

    with pytest.raises(d.ErrorAutenticacionClaude):
        d.fusionar_con_version_propia(ticket, tmp_path, "rama", "pr", "sha-anterior", fusionar, revalidar)
    assert ticket["pr_abierto"] == ("pr", "rama")


def test_salida_exitosa_que_cita_el_incidente_no_es_error():
    mensaje = (Path(__file__).parent / "fixtures" / "claude_auth_arq409.txt").read_text()
    d.comprobar_autenticacion_claude(0, json.dumps({"is_error": False, "result": mensaje}))


@pytest.mark.parametrize("codigo", [0, 1])
def test_resultado_sin_error_que_cita_un_401_no_es_fallo_de_autenticacion(codigo):
    mensaje = 'API Error: 401 {"error": {"type": "authentication_error"}}'
    d.comprobar_autenticacion_claude(codigo, json.dumps({"is_error": False, "result": mensaje}))


def test_un_401_sin_error_de_autenticacion_sigue_siendo_un_error_generico():
    d.comprobar_autenticacion_claude(1, 'API Error: 401 {"error": {"type": "permission_error"}}')
