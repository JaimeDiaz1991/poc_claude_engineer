"""ARQ-92: misión, reglas de la factoría y nivel de autonomía."""
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import config_proyecto as cp  # noqa: E402
import despachador as d  # noqa: E402


def _config(**extra):
    return {"jira": {"sitio": "https://x.example", "board": "B"},
            "proyectos": [{"clave": "ABC", "repo": ".", **extra}]}


def test_autonomia_por_defecto_y_declarada():
    assert cp.validar(_config()).proyectos[0].autonomia == 1
    assert cp.validar(_config(autonomia=0)).proyectos[0].autonomia == 0
    assert cp.validar(_config(autonomia=3)).proyectos[0].autonomia == 3


@pytest.mark.parametrize("valor", [-1, 4, "2", 1.0, True, None])
def test_autonomia_no_valida(valor):
    with pytest.raises(cp.ErrorProyecto, match="autonomia"):
        cp.validar(_config(autonomia=valor))


@pytest.mark.parametrize("clave,texto,nivel", [("ARQ", "Laboratorio de agentes (ARQ)", 2),
                                               ("BOLO", "Bolómetro (BOLO)", 1)])
def test_guia_de_cada_proyecto(clave, texto, nivel, monkeypatch, tmp_path):
    # El repo real depende de DESPACHADOR_REPO_<CLAVE>: se fija para que el test no dependa de la máquina
    repo = RAIZ if clave == "ARQ" else tmp_path
    real = cp.cargar()
    datos = next(p for p in real.proyectos if p.clave == clave)
    monkeypatch.setitem(d.TODOS_LOS_PROYECTOS, clave, d.Proyecto(clave, repo, "", autonomia=datos.autonomia))
    guia = d.guia_factoria(f"{clave}-1")
    assert texto in guia and "# Reglas de la factoría" in guia
    assert f"autonomía de {clave}: {nivel}" in guia


def test_mision_del_repo_tiene_prioridad(tmp_path, monkeypatch):
    (tmp_path / "MISSION.md").write_text("Misión propia")
    monkeypatch.setitem(d.TODOS_LOS_PROYECTOS, "ABC", d.Proyecto("ABC", tmp_path, ""))
    assert "Misión propia" in d.guia_factoria("ABC-1")


def test_proyecto_desconocido_sin_guia():
    assert d.guia_factoria("NADA-1") == ""


@pytest.mark.parametrize("agente", ["planificador", "revisor"])
def test_agentes_leen_la_guia(agente):
    texto = (RAIZ / ".claude" / "agents" / f"{agente}.md").read_text(encoding="utf-8")
    assert "MISSION.md" in texto and "FACTORY_RULES.md" in texto


def test_lanzar_agente_incluye_la_guia(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "prompt-agente.md").write_text("ORIGEN_PRODUCTO {clave}")
    prompts = []

    def motor(t, ruta, prompt, *resto):
        prompts.append(prompt)
        raise RuntimeError("fin")

    monkeypatch.setattr(d, "exigir_guardarrailes", lambda ruta: None)
    monkeypatch.setattr(d, "_ejecutar_motor", motor)
    t = {"clave": "ARQ-1", "tipo": "Tarea", "resumen": "r", "descripcion": "d", "comentarios": ""}
    with pytest.raises(RuntimeError, match="fin"):
        d.lanzar_agente(t, tmp_path, tmp_path / "resultado.json", tmp_path / "agente.log")
    assert "GUÍA DE LA FACTORÍA" in prompts[0]
    assert "MODO AUTÓNOMO" in prompts[0]
    assert "ORIGEN_PRODUCTO" not in prompts[0]
