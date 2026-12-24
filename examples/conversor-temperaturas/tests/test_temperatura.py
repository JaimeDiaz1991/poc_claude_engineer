import enum
import math
import unittest
from decimal import Decimal
from fractions import Fraction

from src.temperatura import (
    CERO_ABSOLUTO,
    ErrorTemperatura,
    TemperaturaBajoCeroAbsolutoError,
    UnidadDesconocidaError,
    convertir,
    normalizar_unidad,
)

TOL = 1e-9


class TestJerarquia(unittest.TestCase):
    def test_subclases(self):
        for exc in (UnidadDesconocidaError, TemperaturaBajoCeroAbsolutoError):
            self.assertTrue(issubclass(exc, ErrorTemperatura))
            self.assertTrue(issubclass(exc, ValueError))
        self.assertTrue(issubclass(ErrorTemperatura, ValueError))

    def test_constante_cero_absoluto(self):
        self.assertEqual(CERO_ABSOLUTO, {"C": -273.15, "F": -459.67, "K": 0.0, "R": 0.0})


class TestUnidades(unittest.TestCase):
    def test_unidades_validas(self):
        casos = {
            "C": "C", "F": "F", "K": "K",
            "c": "C", "f": "F", "k": "K",
            " Celsius ": "C", "celsius": "C", "centigrade": "C",
            "FAHRENHEIT": "F", "KELVIN": "K", "kelvin": "K",
            "°C": "C", "°F": "F", "°c": "C", " °f ": "F",
            # Ordinal masculino (teclado español) y símbolos Unicode de grado
            "ºC": "C", "ºF": "F", "ºc": "C", " ºf ": "F",
            "\u2103": "C", "\u2109": "F", " \u2103 ": "C",
            # Rankine (ARQ-4): solo "R" y "rankine", sin distinguir mayúsculas
            "R": "R", "r": "R", "rankine": "R", "RANKINE": "R", " Rankine ": "R",
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(normalizar_unidad(entrada), esperado)

    def test_unidades_desconocidas(self):
        for entrada in ("", "   ", "X", "°K", "ºK", "cel", "Réaumur", "Re",
                        # Decisión ARQ-4: Rankine no acepta alias con grado
                        "°R", "ºR"):
            with self.subTest(entrada=entrada):
                with self.assertRaises(UnidadDesconocidaError):
                    normalizar_unidad(entrada)

    def test_unidad_no_str(self):
        for entrada in (None, 5, 1.0, ["C"]):
            with self.subTest(entrada=entrada):
                with self.assertRaises(TypeError):
                    normalizar_unidad(entrada)

    def test_error_en_desde_y_hacia(self):
        with self.assertRaises(UnidadDesconocidaError):
            convertir(10, "X", "C")
        with self.assertRaises(UnidadDesconocidaError):
            convertir(10, "C", "X")
        with self.assertRaises(TypeError):
            convertir(10, "C", None)
        with self.assertRaises(TypeError):
            convertir(10, 5, "C")

    def test_alias_en_convertir(self):
        self.assertAlmostEqual(convertir(0, "Grado Celsius", "Fahrenheit"), 32.0)
        self.assertAlmostEqual(convertir(100, " grados Celsius ", "Fahrenheit"), 212.0)
        self.assertAlmostEqual(convertir(100, " celsius ", "°F"), 212.0, places=9)
        self.assertAlmostEqual(convertir(100, "centigrade", "°F"), 212.0, places=9)


class TestTipos(unittest.TestCase):
    def test_tipos_rechazados(self):
        for valor in (True, False, "25", None, [1], Decimal("1"), Fraction(1, 2), 1 + 0j):
            with self.subTest(valor=valor):
                with self.assertRaises(TypeError):
                    convertir(valor, "C", "F")

    def test_tipos_aceptados(self):
        self.assertAlmostEqual(convertir(10, "C", "F"), 50.0, places=9)
        self.assertAlmostEqual(convertir(10.5, "C", "C"), 10.5, places=9)

    def test_subclases_de_int_y_float_aceptadas(self):
        class MiFloat(float):
            pass

        class MiInt(int):
            pass

        class Nivel(enum.IntEnum):
            CIEN = 100

        self.assertAlmostEqual(convertir(MiFloat(100.0), "C", "F"), 212.0, places=9)
        self.assertAlmostEqual(convertir(MiInt(100), "C", "F"), 212.0, places=9)
        self.assertAlmostEqual(convertir(Nivel.CIEN, "C", "F"), 212.0, places=9)
        # En misma unidad se devuelve un float puro, no la subclase
        self.assertIs(type(convertir(MiFloat(1.5), "C", "C")), float)

    def test_cero_negativo(self):
        self.assertTrue(math.copysign(1.0, convertir(-0.0, "C", "C")) < 0)
        self.assertAlmostEqual(convertir(-0.0, "C", "K"), 273.15, places=9)

    def test_resultado_es_float(self):
        for desde in "CFKR":
            for hacia in "CFKR":
                with self.subTest(desde=desde, hacia=hacia):
                    self.assertIsInstance(convertir(300, desde, hacia), float)


class TestFinitud(unittest.TestCase):
    def test_no_finitos(self):
        for valor in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(valor=valor):
                with self.assertRaises(ErrorTemperatura) as ctx:
                    convertir(valor, "C", "F")
                self.assertIsInstance(ctx.exception, ValueError)
                # Es la base, no una subclase más específica
                self.assertIs(type(ctx.exception), ErrorTemperatura)


class TestDesbordamiento(unittest.TestCase):
    def test_resultado_no_finito_rechazado(self):
        casos = (
            (1e308, "C", "F"),          # c * 9 desborda a inf
            (1e308, "K", "F"),
            (1.7976931348623157e308, "F", "C"),  # (f - 32) * 5 desborda
            (10**308, "C", "F"),        # int: al pasar a float, c * 9 desborda a inf
            (10**400, "C", "F"),        # int que no cabe en float
            (10**400, "K", "K"),        # misma unidad: float(valor) desborda
            (-10**400, "C", "F"),
            (1e308, "K", "R"),          # k * 9 desborda a inf
            (1e308, "C", "R"),          # (c + 273.15) * 9 desborda a inf
        )
        for valor, desde, hacia in casos:
            with self.subTest(valor=valor if isinstance(valor, float) else "int enorme",
                              desde=desde, hacia=hacia):
                with self.assertRaises(ErrorTemperatura) as ctx:
                    convertir(valor, desde, hacia)
                self.assertIs(type(ctx.exception), ErrorTemperatura)
                self.assertNotIsInstance(ctx.exception, OverflowError)

    def test_valores_grandes_que_caben(self):
        self.assertTrue(math.isfinite(convertir(1e300, "C", "F")))
        self.assertTrue(math.isfinite(convertir(10**300, "C", "F")))
        self.assertEqual(convertir(1e308, "C", "C"), 1e308)

    def test_int_grande_igual_que_su_float(self):
        # Con int > 2**53/9, c * 9 es exacto en int y solo se redondearía una vez;
        # con float (y en JS) se redondea en cada operación. Deben coincidir bit a bit.
        valores = (10000000000000004, 2**53 + 1, 3 * 10**17 + 7, -(2**60) + 3, 10**300 + 1)
        for valor in valores:
            for desde in "CFKR":
                for hacia in "CFKR":
                    if valor < CERO_ABSOLUTO[desde]:
                        continue
                    with self.subTest(valor=valor, desde=desde, hacia=hacia):
                        self.assertEqual(
                            convertir(valor, desde, hacia).hex(),
                            convertir(float(valor), desde, hacia).hex(),
                        )
        # Caso concreto detectado en revisión (coincide con web/temperatura.js)
        self.assertEqual(convertir(10000000000000004, "C", "F"), 1.8000000000000038e16)


class TestOrdenValidacion(unittest.TestCase):
    def test_tipo_antes_que_unidad(self):
        with self.assertRaises(TypeError):
            convertir("25", "X", "C")

    def test_finitud_antes_que_unidad(self):
        for valor in (float("nan"), 10**400):
            with self.subTest(valor=type(valor).__name__):
                with self.assertRaises(ErrorTemperatura) as ctx:
                    convertir(valor, "X", "C")
                self.assertNotIsInstance(ctx.exception, UnidadDesconocidaError)

    def test_unidades_antes_que_cero_absoluto(self):
        with self.assertRaises(UnidadDesconocidaError):
            convertir(-500, "C", "X")
        with self.assertRaises(UnidadDesconocidaError):
            convertir(-500, "X", "C")


class TestValoresReferencia(unittest.TestCase):
    CASOS = [
        # (valor, desde, hacia, esperado)
        (0, "C", "F", 32.0), (0, "C", "K", 273.15),
        (32, "F", "C", 0.0), (32, "F", "K", 273.15),
        (273.15, "K", "C", 0.0), (273.15, "K", "F", 32.0),
        (100, "C", "F", 212.0), (100, "C", "K", 373.15),
        (212, "F", "C", 100.0), (373.15, "K", "C", 100.0),
        (-40, "C", "F", -40.0), (-40, "F", "C", -40.0),
        (0, "K", "C", -273.15), (0, "K", "F", -459.67),
        (-459.67, "F", "K", 0.0), (-273.15, "C", "K", 0.0),
        (37, "C", "F", 98.6), (300, "K", "C", 26.85),
        # Rankine
        (0, "K", "R", 0.0), (273.15, "K", "R", 491.67),
        (0, "C", "R", 491.67), (100, "C", "R", 671.67),
        (32, "F", "R", 491.67), (212, "F", "R", 671.67),
        (491.67, "R", "C", 0.0), (491.67, "R", "F", 32.0),
        (491.67, "R", "K", 273.15), (671.67, "R", "C", 100.0),
        (0, "R", "F", -459.67), (0, "R", "C", -273.15), (0, "R", "K", 0.0),
    ]

    def test_referencias(self):
        for valor, desde, hacia, esperado in self.CASOS:
            with self.subTest(valor=valor, desde=desde, hacia=hacia):
                self.assertTrue(
                    math.isclose(convertir(valor, desde, hacia), esperado, abs_tol=TOL),
                    f"{valor} {desde}->{hacia}: {convertir(valor, desde, hacia)} != {esperado}",
                )

    def test_misma_unidad(self):
        self.assertEqual(convertir(25, "C", "C"), 25.0)
        self.assertEqual(convertir(-459.67, "F", "F"), -459.67)
        self.assertEqual(convertir(0, "K", "K"), 0.0)
        self.assertEqual(convertir(0, "R", "R"), 0.0)


class TestCeroAbsoluto(unittest.TestCase):
    def test_limites_aceptados(self):
        # El valor exacto del cero absoluto en cada escala de origen no lanza,
        # hacia cualquier destino (incluido -0.0 K)
        for unidad, limite in CERO_ABSOLUTO.items():
            for hacia in "CFKR":
                with self.subTest(unidad=unidad, hacia=hacia):
                    convertir(limite, unidad, hacia)
        convertir(-0.0, "K", "C")

    def test_cero_absoluto_en_kelvin_y_fahrenheit(self):
        self.assertEqual(convertir(0, "K", "C"), -273.15)
        self.assertEqual(convertir(0.0, "K", "F"), -459.67)
        self.assertEqual(convertir(-459.67, "F", "K"), 0.0)
        self.assertAlmostEqual(convertir(-459.67, "F", "C"), -273.15, places=9)

    def test_cero_absoluto_en_rankine_exacto(self):
        self.assertEqual(convertir(-459.67, "F", "R"), 0.0)
        self.assertEqual(convertir(-273.15, "C", "R"), 0.0)
        self.assertEqual(convertir(0, "K", "R"), 0.0)
        self.assertEqual(convertir(0, "R", "F"), -459.67)
        self.assertEqual(convertir(0, "R", "C"), -273.15)
        self.assertEqual(convertir(0, "R", "K"), 0.0)

    def test_por_debajo_rechazados(self):
        casos = (
            (-0.0001, "K"), (-273.16, "C"), (-459.68, "F"), (-1000, "C"), (-0.0001, "R"),
            # Fruto típico de un cálculo previo: un ulp por debajo del límite
            (-273.15000000000003, "C"),
        )
        for valor, unidad in casos:
            with self.subTest(valor=valor, unidad=unidad):
                with self.assertRaises(TemperaturaBajoCeroAbsolutoError) as ctx:
                    convertir(valor, unidad, "K")
                # Se comprueban los datos del error, no el texto del mensaje
                exc = ctx.exception
                self.assertEqual(exc.valor, valor)
                self.assertEqual(exc.unidad, unidad)
                self.assertEqual(exc.limite, CERO_ABSOLUTO[unidad])
                self.assertTrue(str(exc))

    def test_unidad_canonica_en_el_error(self):
        with self.assertRaises(TemperaturaBajoCeroAbsolutoError) as ctx:
            convertir(-300, " celsius ", "K")
        self.assertEqual(ctx.exception.unidad, "C")
        self.assertEqual(ctx.exception.limite, -273.15)
        with self.assertRaises(TemperaturaBajoCeroAbsolutoError) as ctx:
            convertir(-1, "rankine", "K")
        self.assertEqual(ctx.exception.unidad, "R")
        self.assertEqual(ctx.exception.limite, 0.0)


class TestDatosDeLosErrores(unittest.TestCase):
    def test_unidad_desconocida_guarda_la_entrada_original(self):
        with self.assertRaises(UnidadDesconocidaError) as ctx:
            normalizar_unidad(" Réaumur ")
        self.assertEqual(ctx.exception.unidad, " Réaumur ")

    def test_no_finito_guarda_el_valor(self):
        with self.assertRaises(ErrorTemperatura) as ctx:
            convertir(float("inf"), "C", "F")
        self.assertEqual(ctx.exception.valor, float("inf"))


class TestIdaYVuelta(unittest.TestCase):
    VALORES_C = (-273.15, -40, 0, 36.6, 1000, 1e6)

    def test_ida_y_vuelta_doce_rutas(self):
        for c in self.VALORES_C:
            # Valores equivalentes en cada escala (derivados del Celsius), sin
            # recortar: si el redondeo los dejara bajo el cero absoluto, el test falla.
            por_unidad = {
                "C": c,
                "F": convertir(c, "C", "F"),
                "K": convertir(c, "C", "K"),
                "R": convertir(c, "C", "R"),
            }
            for desde in "CFKR":
                for hacia in "CFKR":
                    if desde == hacia:
                        continue
                    valor = por_unidad[desde]
                    with self.subTest(valor=valor, desde=desde, hacia=hacia):
                        ida = convertir(valor, desde, hacia)
                        vuelta = convertir(ida, hacia, desde)
                        self.assertTrue(
                            math.isclose(vuelta, valor, rel_tol=1e-12, abs_tol=TOL),
                            f"{valor} {desde}->{hacia}->{desde} = {vuelta}",
                        )

    def test_ida_y_vuelta_en_el_limite_no_lanza(self):
        # Partiendo del cero absoluto exacto, ni la ida ni la vuelta pueden
        # quedar por debajo del límite por redondeo
        for desde, limite in CERO_ABSOLUTO.items():
            for hacia in "CFKR":
                if desde == hacia:
                    continue
                with self.subTest(desde=desde, hacia=hacia):
                    try:
                        vuelta = convertir(convertir(limite, desde, hacia), hacia, desde)
                    except TemperaturaBajoCeroAbsolutoError as exc:
                        self.fail(f"Ida y vuelta {desde}->{hacia} lanzó {exc!r}")
                    self.assertTrue(math.isclose(vuelta, limite, abs_tol=TOL))


if __name__ == "__main__":
    unittest.main()
