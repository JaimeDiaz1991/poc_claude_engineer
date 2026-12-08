"""Configuración del despachador (CONV-22): config/despachador.json + variables de entorno.

Orden de preferencia: variable de entorno > fichero > perfil del plan. Sin dependencias.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional

DIAS = {"lun": 0, "mar": 1, "mie": 2, "jue": 3, "vie": 4, "sab": 5, "dom": 6}
NOMBRES_DIAS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")

# Presupuestos en $eq. En «api» no hay cuota: sin ventana de 5 h y la semana empieza el lunes.
PERFILES = {
    "pro":   {"dia": 6.0, "5h": 4.0, "semana": 35.0, "reinicio": (4, 9)},
    "max5":  {"dia": 30.0, "5h": 20.0, "semana": 175.0, "reinicio": (4, 9)},
    "max20": {"dia": 120.0, "5h": 80.0, "semana": 700.0, "reinicio": (4, 9)},
    "api":   {"dia": 5.0, "5h": None, "semana": 25.0, "reinicio": (0, 0)},
}
PLAN_POR_DEFECTO = "pro"
CLAVES = ("plan", "presupuestos", "reinicio", "descanso_minutos", "modelo", "tareas")
CLAVES_PRESUPUESTOS = ("dia", "5h", "semana")
CLAVES_TAREA = ("horario", "tope")
VARIABLES = {"dia": "DESPACHADOR_PRESUPUESTO_DIA", "5h": "DESPACHADOR_PRESUPUESTO_5H",
             "semana": "DESPACHADOR_PRESUPUESTO_SEMANA"}
MODELOS = re.compile(r"sonnet|haiku|claude-(sonnet|haiku)-[a-z0-9-]+")  # nunca Opus en automático


class ErrorConfig(ValueError):
    """Configuración mal escrita; el mensaje dice dónde y cómo arreglarlo."""


@dataclass(frozen=True)
class Config:
    plan: str
    dia: float
    ventana_5h: Optional[float]
    semana: float
    reinicio: tuple
    descanso_minutos: float
    modelo: str
    tareas: dict = field(default_factory=dict)


def _objeto(valor, donde: str, claves=None) -> dict:
    if not isinstance(valor, dict):
        raise ErrorConfig(f"{donde}: tiene que ser un objeto {{...}}, no {valor!r}")
    sobran = [k for k in valor if claves is not None and k not in claves]
    if sobran:
        raise ErrorConfig(f"{donde}: clave desconocida «{sobran[0]}» (válidas: {', '.join(claves)})")
    return valor


def _numero(valor, donde: str) -> float:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) \
            or not math.isfinite(valor) or valor < 0:
        raise ErrorConfig(f"{donde}: tiene que ser un número mayor o igual que 0, no {valor!r}")
    return float(valor)


def _numero_env(texto: str, donde: str) -> float:
    try:
        valor = float(texto.replace(",", "."))
    except ValueError:
        valor = texto
    return _numero(valor, donde)


def leer_reinicio(texto, donde: str) -> tuple:
    """«vie 09», «viernes 9» o «vie 09:00» → (4, 9)."""
    if isinstance(texto, str):
        limpio = unicodedata.normalize("NFKD", texto.strip().lower()).encode("ascii", "ignore").decode()
        m = re.fullmatch(r"([a-z]+)\s+(\d{1,2})(?::00)?", limpio)
        if m and int(m.group(2)) <= 23:
            for numero, (corto, largo) in enumerate(zip(DIAS, NOMBRES_DIAS)):
                if m.group(1) in (corto, largo):
                    return numero, int(m.group(2))
    raise ErrorConfig(f"{donde}: reinicio mal escrito {texto!r}; usa día y hora en punto, p. ej. «vie 09» "
                      f"(días: {', '.join(DIAS)}; horas: 0-23)")


def _tareas(valor, donde: str) -> dict:
    tareas = _objeto(valor, donde)
    for nombre, tarea in tareas.items():
        aqui = f"{donde}.{nombre}"
        _objeto(tarea, aqui, CLAVES_TAREA)
        if "horario" in tarea:
            h = tarea["horario"]
            if not isinstance(h, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", h):
                raise ErrorConfig(f"{aqui}.horario: usa HH:MM (p. ej. «08:30»), no {h!r}")
        if "tope" in tarea:
            _numero(tarea["tope"], f"{aqui}.tope")
    return tareas


def _leer_fichero(ruta: Optional[Path]) -> dict:
    if ruta is None:
        return {}
    try:
        texto = ruta.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        raise ErrorConfig(f"{ruta}: no se puede leer ({e})") from e
    try:
        return _objeto(json.loads(texto), str(ruta), CLAVES)
    except json.JSONDecodeError as e:
        raise ErrorConfig(f"{ruta}: JSON mal escrito en la línea {e.lineno}, columna {e.colno} ({e.msg})") from e


def cargar(ruta: Optional[Path], env: Mapping[str, str]) -> Config:
    """Perfil del plan, pisado por el fichero (si existe) y este por las variables de entorno."""
    datos = _leer_fichero(ruta)
    plan = datos.get("plan", PLAN_POR_DEFECTO)
    if not isinstance(plan, str) or plan not in PERFILES:
        raise ErrorConfig(f"{ruta}: plan desconocido {plan!r} (válidos: {', '.join(PERFILES)})")
    valores = dict(PERFILES[plan])

    presupuestos = _objeto(datos.get("presupuestos", {}), f"{ruta}: presupuestos", CLAVES_PRESUPUESTOS)
    for clave, v in presupuestos.items():
        valores[clave] = _numero(v, f"{ruta}: presupuestos.{clave}")
    if "reinicio" in datos:
        reinicio = leer_reinicio(datos["reinicio"], f"{ruta}: reinicio")
        if plan != "api":  # sin cuota no hay reinicio: así basta con cambiar «plan»
            valores["reinicio"] = reinicio
    if plan == "api" and "5h" in presupuestos:
        raise ErrorConfig(f"{ruta}: presupuestos.5h: el plan «api» no tiene ventanas de cuota; quítalo")

    descanso = _numero(datos.get("descanso_minutos", 20), f"{ruta}: descanso_minutos")
    modelo = datos.get("modelo", "sonnet")
    if not isinstance(modelo, str) or not MODELOS.fullmatch(modelo):
        raise ErrorConfig(f"{ruta}: modelo {modelo!r} no admitido (sonnet, haiku o claude-sonnet-*/claude-haiku-*)")
    tareas = _tareas(datos.get("tareas", {}), f"{ruta}: tareas")

    for clave, variable in VARIABLES.items():
        texto = (env.get(variable) or "").strip()
        if texto:
            valores[clave] = _numero_env(texto, variable)
    texto = (env.get("DESPACHADOR_REINICIO") or "").strip()
    if texto:
        valores["reinicio"] = leer_reinicio(texto, "DESPACHADOR_REINICIO")

    return Config(plan, valores["dia"], valores["5h"], valores["semana"], valores["reinicio"],
                  descanso, modelo, tareas)
