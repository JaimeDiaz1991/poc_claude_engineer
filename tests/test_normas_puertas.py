"""ARQ-229: las normas de cada talla no pueden contradecir las puertas del motor (origen ARQ-222)."""
import json
import re
import subprocess
from pathlib import Path
from unittest import mock

import pytest

import despachador as d
from traspasos import AlmacenEjecuciones, ErrorRegistro, checkpoint

FASES = ("planificada", "implementada", "revisada", "completada")


def _lanzar(tmp_path: Path, talla: str, motor_simulado) -> dict:
    """lanzar_agente con la plantilla real y el motor sustituido por `motor_simulado(prompt, resultado)`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    for orden in (["init"], ["-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                             "commit", "--allow-empty", "-m", "base"]):
        subprocess.run(["git", "-C", str(repo), *orden], check=True, capture_output=True)
    logs = tmp_path / "logs"
    resultado = logs / "resultado.json"
    ticket = {"clave": "ARQ-1", "rama": "ARQ-1-test", "tipo": "Tarea", "resumen": "prueba", "descripcion": "",
              "comentarios": "", "motor": "claude", "talla": d.TALLAS[talla]}

    def motor(t, ruta, prompt, *args, **kwargs):
        motor_simulado(prompt, resultado)
        return {"total_cost_usd": 0, "subagent_stats": {"by_type": {}}}

    with mock.patch.object(d, "LOGS", logs), mock.patch.object(d, "exigir_guardarrailes"), \
            mock.patch.object(d, "comentar_info"), mock.patch.object(d, "_ejecutar_motor", side_effect=motor):
        return d.lanzar_agente(ticket, repo, resultado, logs / "agente.log")


def _escribir_resultado(resultado: Path) -> None:
    resultado.write_text(json.dumps({"resultado": "ok", "plan": "plan breve", "resumen": "hecho",
                                     "veredicto": "APROBADO"}), encoding="utf-8")


def _confirmar(prompt: str, fases) -> None:
    """Como un agente XS sin subagentes: confirma cada fase con las rutas que le da el propio prompt."""
    estado = Path(re.search(r"(?m)^Registro: (.+)$", prompt).group(1))
    plan, hallazgos, evidencia = (estado.parent / n for n in ("plan.md", "hallazgos.md", "evidencia.json"))
    plan.write_text("plan breve", encoding="utf-8")
    for fase in fases:
        if fase == "revisada":
            hallazgos.write_text("Diff revisado por el propio agente.\nAPROBADO", encoding="utf-8")
        evidencia.write_text(json.dumps({"tests": [], "pending": []}), encoding="utf-8")
        checkpoint(estado, fase, plan if fase == "planificada" else None,
                   hallazgos if fase == "revisada" else None, evidencia)


@pytest.mark.parametrize("talla", ["talla-xs", "talla-s", "talla-m", "talla-l"])
def test_norma_de_checkpoints_manda_sobre_las_de_consumo(tmp_path, talla):
    prompts = []

    def agente(prompt, resultado):
        prompts.append(prompt)
        _confirmar(prompt, FASES)
        _escribir_resultado(resultado)

    _lanzar(tmp_path, talla, agente)

    prompt = prompts[0]
    consumo = prompt.index("## NORMAS DE CONSUMO")
    assert f"Talla del ticket: {d.TALLAS[talla].nombre}." in prompt[consumo:]
    assert prompt.count(d.NORMA_CHECKPOINTS) == 1
    assert prompt.index(d.NORMA_CHECKPOINTS) > consumo
    # La norma va al final: nada posterior puede desdecirla
    assert prompt.endswith(d.NORMA_CHECKPOINTS)
    for fase in FASES:
        assert f"`{fase}`" in d.NORMA_CHECKPOINTS


def test_xs_sin_subagentes_con_las_cuatro_fases_se_acepta(tmp_path):
    def agente(prompt, resultado):
        _confirmar(prompt, FASES)
        _escribir_resultado(resultado)

    datos = _lanzar(tmp_path, "talla-xs", agente)

    assert datos["resultado"] == "ok" and datos["plan"] == "plan breve"
    almacen = AlmacenEjecuciones(tmp_path / "logs")
    estado = json.loads(next((almacen.raiz / "ARQ-1").glob("*/estado.json")).read_text(encoding="utf-8"))
    assert estado["phase"] == "completada"


def test_xs_sin_completada_se_rechaza(tmp_path):
    def agente(prompt, resultado):
        _confirmar(prompt, FASES[:-1])
        _escribir_resultado(resultado)

    with pytest.raises(ErrorRegistro, match="no confirmó todas las fases .última: revisada"):
        _lanzar(tmp_path, "talla-xs", agente)
