"""ARQ-96: clasificación de riesgo y puerta de revisión."""
import unittest
from unittest import mock

import pytest

from tests import test_despachador as td
import despachador as d
import riesgo


def nivel(ruta="app.py", lineas=10, talla="S", validacion="ok", veredicto="APROBADO", politica=None):
    return riesgo.clasificar([(ruta, lineas)], talla, validacion, veredicto, politica)[0]


@pytest.mark.parametrize("ruta", [
    ".github/workflows/ci.yml", "scripts/despachador.py", "scripts/riesgo.py", "FACTORY_RULES.md",
    "notas/.env", "notas/migracion.sql", "config/proyecto.json", ".env", "web/.env.local", "api/secretos.py", "db/migrations/1.py",
    "package.json", "examples/x/wrangler.jsonc", "tests/conftest.py"])
def test_rutas_sensibles_son_altas(ruta):
    assert nivel(ruta) == "alto"


@pytest.mark.parametrize("kwargs,esperado", [
    ({}, "bajo"), ({"lineas": 151}, "medio"), ({"lineas": 601}, "alto"), ({"lineas": -1}, "medio"),
    ({"talla": "M"}, "medio"), ({"talla": ""}, "medio"), ({"veredicto": ""}, "medio"),
    ({"veredicto": "CAMBIOS_NECESARIOS"}, "alto"),
    ({"veredicto": "CAMBIOS NECESARIOS"}, "alto"), ({"validacion": "fallo"}, "alto"),
    ({"politica": {"rutas_altas": ("app.*",)}}, "alto")])
def test_clasificacion(kwargs, esperado):
    assert nivel(**kwargs) == esperado


@pytest.mark.parametrize("veredicto", ["NO APROBADO", "DESAPROBADO"])
def test_solo_aprueba_un_veredicto_que_empieza_por_aprobado(veredicto):
    assert nivel(veredicto=veredicto) != "bajo"


def test_sin_diff_es_alto():
    assert riesgo.clasificar([])[0] == "alto"


def test_parsear_numstat():
    assert riesgo.parsear_numstat("1\t2\ta b.py\0-\t-\ti.png\0") == [("a b.py", 3), ("i.png", -1)]


@pytest.mark.parametrize("args,auto", [
    (("alto", 3, True), False), (("bajo", 1, True), False), (("bajo", 2, False), True),
    (("medio", 2, True), False), (("medio", 3, True), True), (("medio", 3, False), False)])
def test_decidir(args, auto):
    assert riesgo.decidir(*args)[0] is auto


class TestPuerta(td.BasePublicar, unittest.TestCase):
    def test_despachador_o_workflows_nunca_se_fusionan_solos(self):
        for ruta in ("scripts/despachador.py", ".github/workflows/ci.yml"):
            self.orden, self.diff = [], f"1\t0\t{ruta}\0"
            (self.ruta / "VERSION").write_text("1.1.0\n")
            with self.assertRaises(d.ErrorRevisionHumana):
                self.publicar(mock.Mock(return_value=(0, "", "")))
            self.assertEqual(self.merges(), [])
            self.assertEqual(self.cierres(), [])
            self.assertIn(("gh", "pr", "edit", td.URL_PR, "--add-label", "revision-humana"), self.orden)
