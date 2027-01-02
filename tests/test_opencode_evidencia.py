"""ARQ-358: el revisor de opencode recibe el diff y la salida real de los tests. Motor simulado."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

RAIZ = Path(__file__).resolve().parent.parent
if "despachador" in sys.modules:
    d = sys.modules["despachador"]
else:
    _spec = importlib.util.spec_from_file_location("despachador", RAIZ / "scripts" / "despachador.py")
    d = importlib.util.module_from_spec(_spec)
    sys.modules["despachador"] = d
    _spec.loader.exec_module(d)

# Muestras reales de hallazgos.md (BOLO-257 y BOLO-258), sin datos personales
BOLO_258 = """[GRAVE] Falta el archivo Git diff (`origin/main...HEAD`). Es imposible realizar la revisión de código y verificar los cambios realizados.
[GRAVE] Falta la salida de la ejecución de los tests (`python3 -m pytest -q`). Es imposible verificar la consistencia de los datos y el cumplimiento de la lógica de negocio.
[GRAVE] No se pueden verificar los criterios de aceptación (e.g., `notas/investigacion.md` actualizado, tests en verde) sin acceso a los archivos y la salida de las pruebas.
[GRAVE] No se puede completar la revisión.

Skills usadas: ninguna
BLOQUEADO"""
BOLO_257_TESTS = ("[GRAVE] La verificación de la consistencia de los datos mediante `python3 -m pytest -q` "
                  "no ha sido ejecutada ni reportada.\nBLOQUEADO")
# Redacciones que la validación de aceptación encontró sin detectar
SIN_DIFF = "[GRAVE] No se ha proporcionado el diff.\nBLOQUEADO"
SIN_SALIDA = "[GRAVE] Falta la salida de `python3 -m pytest -q`.\nBLOQUEADO"
CODIGO = "[GRAVE] `scripts/x.py:12` divide por cero con la lista vacía.\nBLOQUEADO"


class Motor:
    """Devuelve en orden las respuestas dadas y guarda el rol y el mensaje de cada llamada."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []

    def __call__(self, argv, **kwargs):
        self.llamadas.append((argv[argv.index("--agent") + 1].removeprefix("factory-"), argv[-1]))
        for evento in ({"type": "text", "part": {"type": "text", "messageID": "f", "text": self.respuestas.pop(0)}},
                       {"type": "step_finish", "part": {"messageID": "f", "reason": "stop"}}):
            print(json.dumps(evento), file=kwargs["stdout"])
        return subprocess.CompletedProcess(argv, 0)

    def roles(self):
        return [rol for rol, _ in self.llamadas]


@pytest.fixture
def entorno(tmp_path):
    with mock.patch.object(d, "LOGS", tmp_path / "logs"), \
            mock.patch.object(d, "diff_de_la_rama", return_value="+linea nueva") as diff, \
            mock.patch.object(d, "salida_tests_para_revisor", return_value="854 passed") as tests, \
            mock.patch.object(d, "log"):
        yield tmp_path, diff, tests


def lanzar(ruta: Path, motor: Motor, **kwargs):
    return d.lanzar_opencode("P", ruta, ruta / "agente.log", correr=motor, **kwargs)


def test_revisor_recibe_diff_y_tests_tambien_tras_correccion(entorno):
    ruta, diff, tests = entorno
    diff.side_effect = ["+uno", "+uno", "+dos", "+dos"]
    tests.side_effect = ["1 failed", "854 passed"]
    motor = Motor("Plan", "Hecho", "CAMBIOS NECESARIOS", "Corregido", "APROBADO")
    lanzar(ruta, motor)
    primera, segunda = [m for rol, m in motor.llamadas if rol == "revisor"]
    assert "+uno" in primera and "1 failed" in primera
    assert "+dos" in segunda and "854 passed" in segunda


def test_diff_vacio_no_llama_al_revisor_y_al_reintentar_vuelve_a_programar(entorno):
    ruta, diff, tests = entorno
    diff.return_value = ""
    motor = Motor("Plan", "No hice nada")
    with pytest.raises(d.ErrorSinCambios, match="el programador no hizo cambios"):
        lanzar(ruta, motor)
    assert motor.roles() == ["planificador", "programador"]
    tests.assert_not_called()
    diff.return_value = "+x"
    reintento = Motor("Hecho", "APROBADO")
    lanzar(ruta, reintento)
    assert reintento.roles() == ["programador", "revisor"]


@pytest.mark.parametrize("queja", [BOLO_258, BOLO_257_TESTS, SIN_DIFF, SIN_SALIDA],
                         ids=["bolo258", "bolo257", "sin_diff", "sin_salida"])
def test_queja_de_evidencia_repite_una_vez(entorno, queja):
    ruta, _, _ = entorno
    motor = Motor("Plan", "Hecho", queja, "APROBADO")
    assert lanzar(ruta, motor)["veredicto"] == "APROBADO"
    assert motor.roles() == ["planificador", "programador", "revisor", "revisor"]


def test_si_insiste_es_fallo_del_motor(entorno):
    ruta, _, _ = entorno
    motor = Motor("Plan", "Hecho", BOLO_258, BOLO_258)
    with pytest.raises(d.ErrorMotorRevisor) as error:
        lanzar(ruta, motor)
    assert d.es_fallo_motor({}, error.value)
    assert motor.roles().count("revisor") == 2


@pytest.mark.parametrize("hallazgos", [CODIGO, BOLO_258.replace("\n\nSkills", "\n" + CODIGO.split("\n")[0] + "\n\nSkills")],
                         ids=["solo_codigo", "mezclados"])
def test_hallazgos_de_codigo_bloquean_sin_repetir(entorno, hallazgos):
    ruta, _, _ = entorno
    motor = Motor("Plan", "Hecho", hallazgos)
    with pytest.raises(RuntimeError, match="BLOQUEADO por el revisor") as error:
        lanzar(ruta, motor)
    assert not d.es_fallo_motor({}, error.value)
    assert motor.roles().count("revisor") == 1


@pytest.mark.parametrize("linea", [
    "[GRAVE] Faltan tests para la lista vacía.",
    "[GRAVE] El diff no incluye tests del caso de error.",
    "[GRAVE] Falta el test de `diff_de_la_rama`.",
    "[GRAVE] La salida de los tests muestra 1 failed en test_x.",
    "[GRAVE] lanzar_opencode llama al revisor sin el diff de la rama.",
    "[GRAVE] La función divide por cero; además falta la salida de los tests.",
    "[GRAVE] El JSON de resultado queda sin la salida de los tests.",
    "[GRAVE] Falta la salida de los tests.\n- [ALTA] x.py divide por cero",
    "[GRAVE] Falta la salida de los tests.\nAdemás hay una inyección de comandos en x.py.",
    "[GRAVE] Falta la salida de los tests. La función divide por cero.",
    "[GRAVE] No se ha proporcionado el diff al revisor en `lanzar_opencode`.",
    "[GRAVE] No se han incluido los tests.",
    "[GRAVE] No hay tests.",
    "[GRAVE] Falta la salida de `python3 -m pytest -q` en el JSON de resultado.",
    "[GRAVE] No se ha proporcionado el diff. La función divide por cero.",
])
def test_no_confunde_hallazgos_con_falta_de_evidencia(linea):
    assert not d.solo_falta_evidencia(linea + "\nCAMBIOS NECESARIOS")


@pytest.mark.parametrize("linea", [
    "No se ha proporcionado el diff ni la salida de los tests.",
    "No se incluye el diff de la rama.",
    "No he recibido la salida de pytest.",
    "No tengo acceso al diff.",
    "No tengo acceso a el diff.",
    "No hay salida de los tests para la revisión.",
    "El diff no está disponible.",
    "No se han ejecutado los tests.",
    "Falta la salida de `python3 -m pytest -q examples/conversor-temperaturas`.",
    "Falta la salida de `node --test examples/conversor-temperaturas/tests-js/*.test.js`.",
    "Falta el `git diff origin/main...HEAD`.",
    "Sin el diff, no se puede realizar la revisión.",
])
def test_otras_redacciones_de_falta_de_evidencia(linea):
    assert d.solo_falta_evidencia(f"[GRAVE] {linea}\nBLOQUEADO")


def test_diff_y_tests_reales(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t", *args], cwd=tmp_path, check=True,
                       capture_output=True)
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    assert d.diff_de_la_rama(tmp_path) == ""
    (tmp_path / "a.txt").write_text("nuevo\n")
    git("add", "a.txt")
    git("commit", "-q", "-m", "cambio")
    assert "+nuevo" in d.diff_de_la_rama(tmp_path)
    proyecto = mock.Mock(tests=("python3 -c 'print(854); raise SystemExit(1)'",))
    with mock.patch.dict(d.TODOS_LOS_PROYECTOS, {tmp_path.name.split("-")[0]: proyecto}), \
            mock.patch.object(d, "exigir_guardarrailes"):
        salida = d.salida_tests_para_revisor(tmp_path)
    assert "(código 1)" in salida and "854" in salida


def test_cambios_sin_commit_se_dicen(entorno):
    ruta, diff, _ = entorno
    diff.return_value = ""
    with mock.patch.object(d, "sh_resultado", return_value=(0, " M x.py", "")), \
            pytest.raises(d.ErrorSinCambios, match="no hizo cambios .dejó cambios sin commit"):
        lanzar(ruta, Motor("Plan", "Editado"))


def test_sin_git_es_fallo_del_motor(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent.resolve()))
    with pytest.raises(d.ErrorMotorRevisor):
        d.diff_de_la_rama(tmp_path)
