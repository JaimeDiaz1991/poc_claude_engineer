"""ARQ-100: base para bucles en paralelo (cerrojo por proyecto, presupuesto, logs)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import bucles  # noqa: E402


def test_cerrojo_por_proyecto_es_exclusivo_y_independiente(tmp_path):
    a = bucles.tomar_cerrojo(tmp_path, "ARQ")
    assert a is not None
    assert bucles.tomar_cerrojo(tmp_path, "ARQ") is None
    b = bucles.tomar_cerrojo(tmp_path, "BOL")  # otro proyecto no se ve afectado
    assert b is not None
    a.close()
    c = bucles.tomar_cerrojo(tmp_path, "ARQ")
    assert c is not None
    b.close()
    c.close()


def test_logs_separados_y_clave_invalida(tmp_path):
    assert bucles.ruta_log(tmp_path, "ARQ") != bucles.ruta_log(tmp_path, "BOL")
    with pytest.raises(ValueError):
        bucles.ruta_log(tmp_path, "../x")


def test_reparto_de_presupuesto_no_supera_el_total():
    r = bucles.repartir_presupuesto(10.0, ["ARQ", "BOL", "ARQ", "CON"])
    assert set(r) == {"ARQ", "BOL", "CON"} and sum(r.values()) <= 10.0
    assert bucles.repartir_presupuesto(5, []) == {}
    with pytest.raises(ValueError):
        bucles.repartir_presupuesto(-1, ["ARQ"])
