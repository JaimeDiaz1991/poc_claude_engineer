"""Conversor de temperaturas entre Celsius, Fahrenheit, Kelvin y Rankine, con validación."""

from __future__ import annotations

import math

CERO_ABSOLUTO = {"C": -273.15, "F": -459.67, "K": 0.0, "R": 0.0}

# Alias aceptados (en minúsculas) -> unidad canónica.
# "º" (U+00BA, ordinal masculino) es la confusión habitual del teclado español con "°";
# "℃" (U+2103) y "℉" (U+2109) son los símbolos Unicode de grado Celsius y Fahrenheit.
# Debe coincidir con ALIAS en web/temperatura.js.
_ALIAS = {
    "grado celsius": "C", "grados celsius": "C",
    "c": "C", "celsius": "C", "centigrade": "C", "°c": "C", "ºc": "C", "\u2103": "C",
    "f": "F", "fahrenheit": "F", "°f": "F", "ºf": "F", "\u2109": "F",
    "k": "K", "kelvin": "K",
    # Rankine sin alias con grado ("°R"/"ºR"): decisión de ARQ-4
    "r": "R", "rankine": "R",
}

# Conversiones directas entre escalas, para no acumular error pasando por una intermedia
_FORMULAS = {
    ("C", "F"): lambda c: c * 9 / 5 + 32,
    ("F", "C"): lambda f: (f - 32) * 5 / 9,
    ("C", "K"): lambda c: c + 273.15,
    ("K", "C"): lambda k: k - 273.15,
    ("F", "K"): lambda f: (f + 459.67) * 5 / 9,
    ("K", "F"): lambda k: k * 9 / 5 - 459.67,
    ("K", "R"): lambda k: k * 9 / 5,
    ("R", "K"): lambda r: r * 5 / 9,
    ("F", "R"): lambda f: f + 459.67,
    ("R", "F"): lambda r: r - 459.67,
    ("C", "R"): lambda c: (c + 273.15) * 9 / 5,
    ("R", "C"): lambda r: r * 5 / 9 - 273.15,
}


class ErrorTemperatura(ValueError):
    """Base de los errores de valor del conversor.

    Se lanza directamente cuando el valor o el resultado no son finitos;
    `valor` guarda el valor de entrada.
    """

    def __init__(self, mensaje: str, valor=None):
        super().__init__(mensaje)
        self.valor = valor


class UnidadDesconocidaError(ErrorTemperatura):
    """La unidad indicada no es Celsius, Fahrenheit, Kelvin ni Rankine."""

    def __init__(self, unidad):
        super().__init__(f"Unidad desconocida: {unidad!r}")
        self.unidad = unidad  # entrada original, sin normalizar


class TemperaturaBajoCeroAbsolutoError(ErrorTemperatura):
    """La temperatura está por debajo del cero absoluto."""

    def __init__(self, valor, unidad: str, limite: float):
        super().__init__(
            f"{valor} {unidad} está por debajo del cero absoluto ({limite} {unidad})",
            valor,
        )
        self.unidad = unidad  # unidad canónica
        self.limite = limite


def normalizar_unidad(unidad: str) -> str:
    """Devuelve "C", "F", "K" o "R" a partir de la unidad o de uno de sus alias."""
    if not isinstance(unidad, str):
        raise TypeError(f"La unidad debe ser str, no {type(unidad).__name__}")
    canonica = _ALIAS.get(unidad.strip().lower())
    if canonica is None:
        raise UnidadDesconocidaError(unidad)
    return canonica


def _error_desbordamiento(valor) -> ErrorTemperatura:
    return ErrorTemperatura("El valor o el resultado no caben en un float finito", valor)


def _validar_valor(valor) -> None:
    # bool es subclase de int, pero no tiene sentido como temperatura
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise TypeError(f"El valor debe ser int o float, no {type(valor).__name__}")
    try:
        finito = math.isfinite(valor)
    except OverflowError:
        # int demasiado grande para convertirlo a float (p. ej. 10**400)
        raise _error_desbordamiento(valor) from None
    if not finito:
        raise ErrorTemperatura(f"El valor debe ser finito, no {valor}", valor)


def convertir(valor: int | float, desde: str, hacia: str) -> float:
    """Convierte `valor` de la escala `desde` a la escala `hacia`. No redondea."""
    _validar_valor(valor)
    origen = normalizar_unidad(desde)
    destino = normalizar_unidad(hacia)

    limite = CERO_ABSOLUTO[origen]
    if valor < limite:
        raise TemperaturaBajoCeroAbsolutoError(valor, origen, limite)

    try:
        # Se opera siempre en float: con int grandes la aritmética exacta de int
        # redondearía distinto que float/JS (paridad con web/temperatura.js)
        numero = float(valor)
        resultado = numero if origen == destino else _FORMULAS[(origen, destino)](numero)
    except OverflowError:
        # Red de seguridad: float() de un int enorme lanza OverflowError en vez de dar inf
        raise _error_desbordamiento(valor) from None
    if not math.isfinite(resultado):
        # Con float, c * 9 desborda a inf en silencio (p. ej. 1e308 C -> F)
        raise _error_desbordamiento(valor)
    return resultado
