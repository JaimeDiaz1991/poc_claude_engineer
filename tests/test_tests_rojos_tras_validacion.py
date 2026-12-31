"""ARQ-414: los tests en rojo tras una corrección de la validación vuelven al programador. Sin gasto."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tope_agotado import d, ticket

ESC = {"nombre": "suma", "esperado": "4", "observado": "5"}
MOTORES = ["claude", "codex", "opencode"]


def preparar(monkeypatch, tmp_path, verificaciones, *, commit=True):
    """Motor y git simulados; `verificaciones` es la cola de salidas (texto de error o None si pasa)."""
    prompts, head = [], [0]
    # Codex: su prompt real, con el commit y el puntero de git simulados
    monkeypatch.setattr(d, "puntero_git", lambda _r: "p")
    monkeypatch.setattr(d, "confirmar_trabajo_codex", lambda *a: None)

    def motor(t, ruta, prompt, talla, tope, log, resultado, **k):
        prompts.append(prompt)
        head[0] += 1 if commit or len(prompts) == 1 else 0
        resultado.parent.mkdir(parents=True, exist_ok=True)
        resultado.write_text(json.dumps({"resultado": "ok", "resumen": "r"}))

    def verificar(_ruta):
        fallo = verificaciones.pop(0)
        if fallo:
            raise RuntimeError(fallo)
        return ""

    monkeypatch.setattr(d, "_ejecutar_motor", motor)
    monkeypatch.setattr(d, "verificar", verificar)
    monkeypatch.setattr(d, "sh", lambda *a, **k: str(head[0]))
    monkeypatch.setattr(d, "tope_restante", lambda *a: 1.0)
    monkeypatch.setattr(d, "ruta_resultado", lambda c, s="": tmp_path / f"res{s}.json")
    monkeypatch.setattr(d, "LOGS", tmp_path)
    for nombre in ("comentar_info", "anotar_estado", "avisar_e2e"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    return prompts


def validaciones(*estados):
    cola, hechas = list(estados), []

    def validar(t, ruta, sha):
        hechas.append(sha)
        return cola.pop(0), [{**ESC, "pasa": False}]
    return validar, hechas


@pytest.mark.parametrize("motor", MOTORES)
def test_tests_en_rojo_vuelven_al_programador_y_se_revalida(monkeypatch, tmp_path, motor):
    prompts = preparar(monkeypatch, tmp_path, ["FAILED tests/test_x.py::test_y", None])
    validar, hechas = validaciones("fallo", "ok")
    t = ticket(motor=motor)
    d.validar_con_correccion(t, Path("/x"), validar_fn=validar)
    if motor == "opencode":
        assert "FAILED tests/test_x.py::test_y" in t["findings"] and "suma" in t["findings"]
    assert t["validacion"] == "ok" and len(hechas) == 2 and len(prompts) == 2
    assert "FAILED tests/test_x.py::test_y" in prompts[1] and "suma" in prompts[1]


def test_vueltas_agotadas_con_tests_en_rojo_bloquea(monkeypatch, tmp_path):
    prompts = preparar(monkeypatch, tmp_path, ["rojo 1", "rojo 2"])
    validar, hechas = validaciones("fallo")
    with pytest.raises(RuntimeError, match="(?s)rojo 2.*2 vueltas"):
        d.validar_con_correccion(ticket(motor="claude"), Path("/x"), validar_fn=validar)
    assert len(prompts) == d.VUELTAS_REVISOR and len(hechas) == 1


def test_las_vueltas_se_comparten(monkeypatch, tmp_path):
    prompts = preparar(monkeypatch, tmp_path, [None, "rojo"])
    validar, _ = validaciones("fallo", "fallo")
    with pytest.raises(RuntimeError, match="rojo"):
        d.validar_con_correccion(ticket(motor="claude"), Path("/x"), validar_fn=validar)
    assert len(prompts) == d.VUELTAS_REVISOR


@pytest.mark.parametrize("motor", MOTORES)
def test_sin_cambios_con_tests_en_rojo_no_abre_pr(monkeypatch, tmp_path, motor):
    preparar(monkeypatch, tmp_path, ["rojo"], commit=False)
    validar, _ = validaciones("fallo")
    with pytest.raises(d.ErrorSinCambios, match="rojo"):
        d.validar_con_correccion(ticket(motor=motor), Path("/x"), validar_fn=validar)


def test_tope_agotado_con_tests_en_rojo_no_abre_pr(monkeypatch, tmp_path):
    preparar(monkeypatch, tmp_path, ["rojo"])
    topes = [1.0]

    def tope(*a):
        if not topes:
            raise d.ErrorTopeSinLanzar("agotado")
        return topes.pop()
    monkeypatch.setattr(d, "tope_restante", tope)
    validar, _ = validaciones("fallo")
    t = ticket(motor="claude")
    with pytest.raises(d.ErrorTopeSinLanzar, match="(?s)agotado.*rojo"):
        d.validar_con_correccion(t, Path("/x"), validar_fn=validar)
    assert "tope_agotado" not in t


@pytest.mark.parametrize("error", [d.ErrorLimiteUso, d.ErrorRed, d.ErrorGuardarrailes])
def test_errores_que_no_se_corrigen(monkeypatch, tmp_path, error):
    prompts = preparar(monkeypatch, tmp_path, [])
    fallo = error.__new__(error)

    def verificar(_ruta):
        raise fallo
    monkeypatch.setattr(d, "verificar", verificar)
    validar, _ = validaciones("fallo")
    with pytest.raises(error) as e:
        d.validar_con_correccion(ticket(motor="claude"), Path("/x"), validar_fn=validar)
    assert e.value is fallo and len(prompts) == 1


def test_hallazgos_acotados():
    texto = d.hallazgos_tests_y_criterios(RuntimeError("x" * 100000 + "FIN"), "c" * 100000)
    assert len(texto) <= d.MAX_HALLAZGOS and "FIN" in texto
