"""Contrato común de traspasos entre Claude y OpenCode (ARQ-189)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import traspasos  # noqa: E402

HALLAZGOS = "- [OK] sin fallos\nSkills usadas: ninguna\nAPROBADO"


def _claude(tmp_path, registro, fase, tipo=None, texto=""):
    carpeta = traspasos.AlmacenEjecuciones(tmp_path).ruta(registro["ticket"], registro["execution_id"])
    ruta = None
    if tipo:
        ruta = carpeta / f"{tipo}.md"
        ruta.write_text(texto, encoding="utf-8")
    return traspasos.checkpoint(carpeta / "estado.json", fase, ruta if tipo == "plan" else None,
                                ruta if tipo == "hallazgos" else None)


def _opencode(tmp_path, registro, fase, tipo=None, texto=""):
    claves = {"plan": {"plan": texto}, "hallazgos": {"findings": texto}}.get(tipo, {})
    return traspasos.AlmacenEjecuciones(tmp_path).guardar(registro, fase, validar=True, **claves)


@pytest.fixture(params=[_claude, _opencode], ids=["claude", "opencode"])
def entregar(request, tmp_path):
    almacen = traspasos.AlmacenEjecuciones(tmp_path)
    registro = almacen.iniciar("ARQ-1", "rama", str(tmp_path))
    return almacen, registro, lambda reg, *a: request.param(tmp_path, reg, *a)


def test_traspaso_valido_se_recupera_al_reanudar(entregar, tmp_path):
    almacen, registro, paso = entregar
    registro = paso(registro, "planificada", "plan", "1. hacer")
    registro = paso(registro, "implementada")
    paso(registro, "revisada", "hallazgos", HALLAZGOS)
    leido = almacen.reanudar("ARQ-1", "rama", str(tmp_path))
    assert (leido["plan"], leido["findings"]) == ("1. hacer", HALLAZGOS)
    assert traspasos.veredicto_revisor(leido["findings"]) == "APROBADO"


@pytest.mark.parametrize("texto", ["", "sin veredicto", "[GRAVE] fallo\nAPROBADO", "token: abc\nAPROBADO"])
def test_hallazgos_invalidos_no_confirman_la_fase(entregar, tmp_path, texto):
    almacen, registro, paso = entregar
    registro = paso(paso(registro, "planificada", "plan", "plan"), "implementada")
    with pytest.raises(traspasos.ErrorRegistro, match="hallazgos|credenciales"):
        paso(registro, "revisada", "hallazgos", texto)
    assert almacen.reanudar("ARQ-1", "rama", str(tmp_path))["phase"] == "implementada"


def test_plan_vacio_se_rechaza(entregar):
    _, registro, paso = entregar
    with pytest.raises(traspasos.ErrorRegistro, match="plan"):
        paso(registro, "planificada", "plan", "  \n")


def test_no_completa_con_cambios_pendientes(entregar):
    _, registro, paso = entregar
    registro = paso(paso(registro, "planificada", "plan", "plan"), "implementada")
    registro = paso(registro, "revisada", "hallazgos", "- [GRAVE] x\nCAMBIOS NECESARIOS")
    with pytest.raises(traspasos.ErrorRegistro, match="APROBADO"):
        paso(registro, "completada")


def test_registro_anterior_al_contrato_se_reanuda(tmp_path):
    almacen = traspasos.AlmacenEjecuciones(tmp_path)
    registro = almacen.iniciar("ARQ-1", "rama", str(tmp_path))
    registro = almacen.guardar(registro, "planificada", plan="plan")
    registro = almacen.guardar(registro, "implementada")
    almacen.guardar(registro, "revisada", findings="texto libre")
    assert almacen.reanudar("ARQ-1", "rama", str(tmp_path))["findings"] == "texto libre"
    almacen.guardar(almacen.reanudar("ARQ-1", "rama", str(tmp_path)), "completada", validar=True)
    ruta = almacen.ruta("ARQ-1", registro["execution_id"])
    assert almacen.leer("ARQ-1", ruta.name, "rama", str(tmp_path))["phase"] == "completada"
