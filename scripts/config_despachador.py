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

# Presupuestos en $eq; «cuota_*» es la cuota total estimada del plan (para la reserva). En «api» no hay cuota: sin ventana de 5 h y la semana empieza el lunes.
PERFILES = {
    "pro":   {"dia": 6.0, "5h": 4.0, "semana": 35.0, "reinicio": (4, 9),
              "cuota_5h": 8.0, "cuota_semana": 110.0},
    "max5":  {"dia": 30.0, "5h": 20.0, "semana": 175.0, "reinicio": (4, 9),
              "cuota_5h": 40.0, "cuota_semana": 550.0},
    "max20": {"dia": 120.0, "5h": 80.0, "semana": 700.0, "reinicio": (4, 9),
              "cuota_5h": 160.0, "cuota_semana": 2200.0},
    "api":   {"dia": 5.0, "5h": None, "semana": 25.0, "reinicio": (0, 0),
              "cuota_5h": None, "cuota_semana": None},
}
PLAN_POR_DEFECTO = "pro"
CLAVES = ("plan", "presupuestos", "reinicio", "descanso_minutos", "modelo", "tareas",
          "franjas", "reserva_pct", "pausa_sesion_interactiva", "aceptar_talla_auto",
          "descanso_por_talla", "tope_diario", "corte_fallos", "reintentos", "pesos_proyectos")
# Ritmo y protecciones (CONV-25). Valores por defecto documentados en el README.
TALLAS_RITMO = ("xs", "s", "m", "l")
DESCANSO_POR_TALLA = {"xs": 2.0, "s": 10.0, "m": 20.0, "l": 30.0}  # minutos
PROYECTOS_CONOCIDOS = ("CONV", "BOLO")
TOPE_DIARIO_TOTAL = 12                  # tickets por día natural
CORTE_FALLOS = 3
REINTENTOS = {"max": 3, "espera_base_s": 30.0, "factor": 4.0}
PESOS_PROYECTOS = {"CONV": 1.0, "BOLO": 1.0}
CLAVES_TOPE = ("total", "por_proyecto")
CLAVES_PRESUPUESTOS = ("dia", "5h", "semana")
CLAVES_TAREA = ("horario", "tope")
CLAVES_FRANJAS = ("permitidas", "prohibidas")
CLAVES_FRANJA = ("dias", "desde", "hasta")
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
    franjas: dict = field(default_factory=dict)
    reserva_pct: float = 40.0
    pausa_sesion_interactiva: bool = False
    cuota_5h: Optional[float] = None
    cuota_semana: Optional[float] = None
    aceptar_talla_auto: bool = False
    descanso_por_talla: dict = field(default_factory=lambda: dict(DESCANSO_POR_TALLA))  # minutos
    tope_total: int = TOPE_DIARIO_TOTAL
    tope_proyecto: dict = field(default_factory=dict)
    corte_fallos: int = CORTE_FALLOS
    reintentos: dict = field(default_factory=lambda: dict(REINTENTOS))
    pesos_proyectos: dict = field(default_factory=lambda: dict(PESOS_PROYECTOS))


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


def _positivo(valor, donde: str, entero: bool = False) -> float:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor) \
            or valor <= 0 or (entero and valor != int(valor)):
        raise ErrorConfig(f"{donde}: tiene que ser un número{' entero' if entero else ''} mayor que 0, no {valor!r}")
    return int(valor) if entero else float(valor)


def _ritmo(datos: dict, ruta) -> dict:
    """Valida las claves de ritmo y protecciones y devuelve los campos de Config."""
    # descanso_minutos, si se escribe, vale para las tallas que no se indiquen
    base = _numero(datos["descanso_minutos"], f"{ruta}: descanso_minutos") if "descanso_minutos" in datos else None
    descansos = {t: (DESCANSO_POR_TALLA[t] if base is None else base) for t in TALLAS_RITMO}
    por_talla = _objeto(datos.get("descanso_por_talla", {}), f"{ruta}: descanso_por_talla", TALLAS_RITMO)
    for t, v in por_talla.items():
        descansos[t] = _numero(v, f"{ruta}: descanso_por_talla.{t}")

    tope = _objeto(datos.get("tope_diario", {}), f"{ruta}: tope_diario", CLAVES_TOPE)
    total = _positivo(tope["total"], f"{ruta}: tope_diario.total", True) if "total" in tope else TOPE_DIARIO_TOTAL
    por_proyecto = _objeto(tope.get("por_proyecto", {}), f"{ruta}: tope_diario.por_proyecto", PROYECTOS_CONOCIDOS)
    por_proyecto = {k: _positivo(v, f"{ruta}: tope_diario.por_proyecto.{k}", True) for k, v in por_proyecto.items()}

    corte = _positivo(datos.get("corte_fallos", CORTE_FALLOS), f"{ruta}: corte_fallos", True)

    rein = _objeto(datos.get("reintentos", {}), f"{ruta}: reintentos", tuple(REINTENTOS))
    reintentos = dict(REINTENTOS)
    if "max" in rein:
        reintentos["max"] = int(_numero(rein["max"], f"{ruta}: reintentos.max"))
        if reintentos["max"] != rein["max"]:
            raise ErrorConfig(f"{ruta}: reintentos.max: tiene que ser un entero, no {rein['max']!r}")
    for k in ("espera_base_s", "factor"):
        if k in rein:
            reintentos[k] = _positivo(rein[k], f"{ruta}: reintentos.{k}")

    pesos = dict(PESOS_PROYECTOS)
    pesos.update({k: _numero(v, f"{ruta}: pesos_proyectos.{k}")
                  for k, v in _objeto(datos.get("pesos_proyectos", {}), f"{ruta}: pesos_proyectos",
                                      PROYECTOS_CONOCIDOS).items()})
    if not any(v > 0 for v in pesos.values()):
        raise ErrorConfig(f"{ruta}: pesos_proyectos: al menos un proyecto tiene que tener peso mayor que 0")
    return {"descanso_minutos": 20.0 if base is None else base, "descanso_por_talla": descansos,
            "tope_total": total, "tope_proyecto": por_proyecto, "corte_fallos": corte,
            "reintentos": reintentos, "pesos_proyectos": pesos}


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


def _franjas(valor, donde: str) -> dict:
    franjas = _objeto(valor, donde, CLAVES_FRANJAS)
    for tipo, lista in franjas.items():
        if not isinstance(lista, list):
            raise ErrorConfig(f"{donde}.{tipo}: tiene que ser una lista [...], no {lista!r}")
        for i, franja in enumerate(lista):
            aqui = f"{donde}.{tipo}[{i}]"
            _objeto(franja, aqui, CLAVES_FRANJA)
            dias = franja.get("dias", list(DIAS))
            if not isinstance(dias, list) or not dias or any(x not in tuple(DIAS) for x in dias):
                raise ErrorConfig(f"{aqui}.dias: usa una lista con {', '.join(DIAS)}, no {dias!r}")
            desde, hasta = franja.get("desde", "00:00"), franja.get("hasta", "24:00")
            for clave, hora, patron in (("desde", desde, r"([01]\d|2[0-3]):[0-5]\d"),
                                        ("hasta", hasta, r"([01]\d|2[0-3]):[0-5]\d|24:00")):
                if not isinstance(hora, str) or not re.fullmatch(patron, hora):
                    raise ErrorConfig(f"{aqui}.{clave}: usa HH:MM (p. ej. «08:30»), no {hora!r}")
            if desde == hasta:
                raise ErrorConfig(f"{aqui}: «desde» y «hasta» no pueden ser iguales ({desde})")
    return franjas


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

    ritmo = _ritmo(datos, ruta)
    modelo = datos.get("modelo", "sonnet")
    if not isinstance(modelo, str) or not MODELOS.fullmatch(modelo):
        raise ErrorConfig(f"{ruta}: modelo {modelo!r} no admitido (sonnet, haiku o claude-sonnet-*/claude-haiku-*)")
    tareas = _tareas(datos.get("tareas", {}), f"{ruta}: tareas")
    franjas = _franjas(datos.get("franjas", {}), f"{ruta}: franjas")
    reserva = _numero(datos.get("reserva_pct", 40), f"{ruta}: reserva_pct")
    if reserva > 100:
        raise ErrorConfig(f"{ruta}: reserva_pct: tiene que estar entre 0 y 100, no {reserva:g}")
    pausa_sesion = datos.get("pausa_sesion_interactiva", False)
    if not isinstance(pausa_sesion, bool):
        raise ErrorConfig(f"{ruta}: pausa_sesion_interactiva: usa true o false, no {pausa_sesion!r}")
    talla_auto = datos.get("aceptar_talla_auto", False)
    if not isinstance(talla_auto, bool):
        raise ErrorConfig(f"{ruta}: aceptar_talla_auto: usa true o false, no {talla_auto!r}")

    for clave, variable in VARIABLES.items():
        texto = (env.get(variable) or "").strip()
        if texto:
            valores[clave] = _numero_env(texto, variable)
    texto = (env.get("DESPACHADOR_REINICIO") or "").strip()
    if texto:
        valores["reinicio"] = leer_reinicio(texto, "DESPACHADOR_REINICIO")

    return Config(plan, valores["dia"], valores["5h"], valores["semana"], valores["reinicio"],
                  ritmo.pop("descanso_minutos"), modelo, tareas, franjas, reserva, pausa_sesion,
                  valores["cuota_5h"], valores["cuota_semana"], talla_auto, **ritmo)
