import os
import sys
from pathlib import Path

import pytest

# ARQ-205: cada prueba elige su motor sin heredar el del despachador que lanza pytest.
os.environ.pop("DESPACHADOR_MOTOR", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
# ARQ-164/ARQ-292: DESPACHADOR_LOGS lo aísla tests/__init__.py (vale también sin pytest)
# El enfoque por departamento de config/despachador.json no debe filtrar los tickets de prueba
os.environ["DESPACHADOR_ENFOQUE"] = ""


@pytest.fixture(autouse=True)
def sin_cuota_real(tmp_path_factory, monkeypatch):
    """ARQ-142: los tests no leen el logs/cuota.json real (lo escribe la línea de estado de Claude Code)."""
    import despachador
    monkeypatch.setattr(despachador, "CUOTA_REAL", tmp_path_factory.mktemp("cuota") / "cuota.json")


@pytest.fixture(autouse=True)
def sin_cuota_codex_real(monkeypatch):
    """ARQ-304: los tests no lanzan el app-server de Codex de la máquina."""
    import despachador
    monkeypatch.setattr(despachador, "leer_limites_codex", lambda: {})


@pytest.fixture(autouse=True)
def sin_cuota_claude_real(monkeypatch):
    """ARQ-421: los tests no llaman a la CLI de Claude para leer la cuota."""
    import cuota_claude
    monkeypatch.setattr(cuota_claude, "leer", lambda *_a: {})


@pytest.fixture(autouse=True)
def sin_ajustes_manuales(tmp_path_factory, monkeypatch):
    """ARQ-143: los tests no leen logs/hoy-desde ni logs/sin-tope-diario reales."""
    import despachador
    base = tmp_path_factory.mktemp("ajustes")
    monkeypatch.setattr(despachador, "HOY_DESDE", base / "hoy-desde")
    monkeypatch.setattr(despachador, "SIN_TOPE_DIA", base / "sin-tope-diario")
    monkeypatch.setattr(despachador, "LIMITE_USO", base / "limite.json")


@pytest.fixture(autouse=True)
def sin_produccion(request, monkeypatch):
    """ARQ-97: ningún test hace la prueba de humo ni lee señales reales."""
    import despachador
    for modulo in (despachador, getattr(request.module, "d", None)):  # algún test recarga el módulo
        for nombre in ("comprobar_produccion", "revisar_senales"):
            if hasattr(modulo, nombre):
                monkeypatch.setattr(modulo, nombre, lambda *a: None)


@pytest.fixture(autouse=True)
def sin_prs_fusionados(request, monkeypatch):
    """ARQ-357: reclamar en los tests no consulta PR reales."""
    import despachador
    for modulo in (despachador, getattr(request.module, "d", None),
                   getattr(request.module, "despachador", None)):
        if hasattr(modulo, "cerrar_si_ya_fusionado"):
            monkeypatch.setattr(modulo, "cerrar_si_ya_fusionado", lambda *a, **k: False)


@pytest.fixture(autouse=True)
def sin_atender_prs(request, monkeypatch):
    """ARQ-336: main() en los tests no mira PR reales."""
    import despachador
    for modulo in (despachador, getattr(request.module, "d", None),
                   getattr(request.module, "despachador", None)):
        if hasattr(modulo, "atender_prs_abiertos"):
            monkeypatch.setattr(modulo, "atender_prs_abiertos", lambda *a: None)
        if hasattr(modulo, "freno_pr_abiertos"):  # ARQ-323
            monkeypatch.setattr(modulo, "freno_pr_abiertos", lambda *a: "")


@pytest.fixture(autouse=True)
def sin_retrospectiva(request, monkeypatch):
    """ARQ-98: ningún test lanza la retrospectiva real (claude) al simular un fallo."""
    import despachador
    if request.module.__name__.split(".")[-1] != "test_retrospectiva":
        for modulo in (despachador, getattr(request.module, "d", None)):  # algún test recarga el módulo
            if hasattr(modulo, "retrospectiva_de_fallo"):
                monkeypatch.setattr(modulo, "retrospectiva_de_fallo", lambda *a: None)


@pytest.fixture(autouse=True)
def motores_disponibles_sin_instalacion(request, monkeypatch):
    """Los tests offline simulan diagnóstico OK; los casos de fallo lo sustituyen explícitamente."""
    import despachador
    import motores
    diagnostico = lambda: motores.DiagnosticoMotor(True)
    for modulo in (despachador, getattr(request.module, "d", None),
                   getattr(request.module, "despachador", None)):
        if hasattr(modulo, "diagnosticar_motor"):
            monkeypatch.setattr(modulo, "diagnosticar_motor", lambda _nombre: diagnostico())


@pytest.fixture(autouse=True)
def sin_red(tmp_path_factory, monkeypatch):
    """ARQ-222: ningún test habla con Jira ni con otra red. Con un ticket real «En curso», main() lo recogía
    como huérfano: la suite fallaba según el tablero y el runtime dejaba de actualizarse."""
    import urllib.request

    def bloqueada(*_a, **_k):
        raise AssertionError("red desactivada en los tests")  # no es transitorio: sin reintentos con espera
    monkeypatch.setattr(urllib.request, "urlopen", bloqueada)
    falsos = tmp_path_factory.mktemp("sin-red")
    for nombre in ("jira", "gh"):  # las CLI también: fallan al momento en vez de consultar el estado real
        binario = falsos / nombre
        binario.write_text("#!/bin/sh\necho 'red desactivada en los tests' >&2\nexit 1\n")
        binario.chmod(0o755)
    monkeypatch.setenv("PATH", f"{falsos}{os.pathsep}{os.environ.get('PATH', '')}")


@pytest.fixture(autouse=True)
def sin_resolutor(request, monkeypatch):
    """ARQ-319: main() no debe leer Jira con el resolutor salvo en sus propios tests."""
    import despachador
    if request.module.__name__.split(".")[-1] != "test_resolutor":
        for modulo in (despachador, getattr(request.module, "d", None)):
            if modulo is not None:
                monkeypatch.setattr(modulo, "resolver_atascos", lambda simular=False: [], raising=False)
                if request.module.__name__.split(".")[-1] != "test_diagnostico":
                    monkeypatch.setattr(modulo, "diagnosticar_fallos", lambda *a: True, raising=False)


@pytest.fixture(autouse=True)
def sin_vigia(request, monkeypatch):
    """ARQ-132: las pasadas de prueba no ejecutan el vigía (lee y escribe en Jira)."""
    import despachador
    if request.module.__name__.split(".")[-1] not in ("test_vigia_despachador", "test_aviso_cola"):
        for modulo in (despachador, getattr(request.module, "d", None)):  # algún test recarga el módulo
            if hasattr(modulo, "vigilar_atascos"):
                monkeypatch.setattr(modulo, "vigilar_atascos", lambda *a, **k: None)
