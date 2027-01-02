"""Configuración del despachador (ARQ-22): config/despachador.json + variables de entorno.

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

import motores

try:  # importado como scripts.config_despachador o con scripts/ en sys.path
    from . import gasto
except ImportError:
    import gasto

DIAS = {"lun": 0, "mar": 1, "mie": 2, "jue": 3, "vie": 4, "sab": 5, "dom": 6}
NOMBRES_DIAS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")

# Presupuestos en $eq; «cuota_*» es la cuota total estimada del plan (para la reserva). En «api» no hay cuota: sin ventana de 5 h y la semana empieza el lunes.
PERFILES = {
    "pro":   {"dia": 6.0, "5h": 4.0, "semana": 35.0, "reinicio": (4, 16),
              "cuota_5h": 8.0, "cuota_semana": 110.0},
    "max5":  {"dia": 30.0, "5h": 20.0, "semana": 175.0, "reinicio": (4, 16),
              "cuota_5h": 40.0, "cuota_semana": 550.0},
    "max20": {"dia": 120.0, "5h": 80.0, "semana": 700.0, "reinicio": (4, 16),
              "cuota_5h": 160.0, "cuota_semana": 2200.0},
    "api":   {"dia": 5.0, "5h": None, "semana": 25.0, "reinicio": (0, 0),
              "cuota_5h": None, "cuota_semana": None},
}
PLAN_POR_DEFECTO = "pro"
MOTORES_AUTO_POR_DEFECTO = ("codex", "claude")  # ARQ-355: Codex primero; ARQ-429: opencode solo a mano
CLAVES = ("motores_auto", "aprovechar_cuota_horas", "plan", "presupuestos", "reinicio", "descanso_minutos", "modelo", "tareas",
          "franjas", "reserva_pct", "pausa_sesion_interactiva", "aceptar_talla_auto",
          "notificar", "ticket_tracker", "reserva_sesion_pct", "reserva_codex_sesion_pct",
          "reserva_codex_semana_pct", "descanso_tras_fallo_minutos", "tallas",
          "nitro_horas", "max_pr_abiertos", "tope_diario", "pesos_proyectos", "reintentos", "enfoque", "esquema_agentes",
          "cuentas_revision",
          "enrutado_coste", "freno_gasto_perdido", "topes_fases", "diagnostico",
          "cache_ttl", "cache_ttl_fases", "fases", "codex", "aviso_cola_minimo")
CACHE_TTLS = ("5m", "1h")  # duración de la caché de prompts del agente principal (ARQ-315); null = la de la CLI
FASES_CACHE_TTL = ("validacion", "correccion", "retrospectiva")
FASES_CLAUDE = ("refinado", "validacion", "correccion", "retrospectiva", "diagnostico")  # ARQ-316
CLAVES_CODEX = ("tallas", "fases")  # ARQ-309
FASES_CODEX = ("refinado", "validacion", "correccion")
ESFUERZO_CODEX = re.compile(r"[a-z]+")  # cuáles admite cada modelo lo dice `model/list` en el preflight
ESQUEMAS_AGENTES = ("tres_agentes", "constructor")
CLAVES_TOPE_DIARIO = ("total", "por_proyecto")
CLAVES_REINTENTOS = ("max", "espera_base_s", "factor")
PESOS_PROYECTOS_POR_DEFECTO = {"ARQ": 1, "BOLO": 1}
CLAVES_PRESUPUESTOS = ("dia", "5h", "semana")
CLAVES_TAREA = ("horario", "tope")
CLAVES_FRANJAS = ("permitidas", "prohibidas")
CLAVES_FRANJA = ("dias", "desde", "hasta")
VARIABLES = {"dia": "DESPACHADOR_PRESUPUESTO_DIA", "5h": "DESPACHADOR_PRESUPUESTO_5H",
             "semana": "DESPACHADOR_PRESUPUESTO_SEMANA"}
MODELOS = re.compile(r"sonnet|haiku|claude-(sonnet|haiku)-[a-z0-9-]+")  # nunca Opus en automático
TALLAS_AJUSTES = ("xs", "s", "m", "l")
CLAVES_TALLA = ("turnos", "contexto", "roles", "skills", "skills_web", "cache_ttl")
# ARQ-28: las vendorizadas en .claude/skills (ARQ-16); «skills_web» solo valen si se toca web/ o web-pyodide/
SKILLS = ("search-first", "python-testing", "security-review", "accessibility", "modern-web-guidance")
CLAVES_CONTEXTO = ("max_skills", "max_tokens")
ROLES = ("principal", "planificador", "constructor", "programador", "revisor")  # principal = la sesión de `claude -p`
CLAVES_ROL = ("modelo", "esfuerzo")
ESFUERZOS = ("low", "medium", "high", "xhigh", "max")  # los que lista `claude --help` en --effort


FRENO_POR_DEFECTO = {"activo": False, "umbral_pct": 30, "min_tickets": 5, "dias": 7}
DIAGNOSTICO_POR_DEFECTO = {"max_dia": 3, "tope": 0.20}  # ARQ-320
TOPES_FASES_POR_DEFECTO = {"validacion_max": 0.60, "retrospectiva_max": 0.45, "margen": 1.5,
                           "correccion_min": 0.40}  # ARQ-314: mínimo para lanzar una corrección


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
    notificar: bool = False              # notificación macOS al pausarse el despachador
    ticket_tracker: Optional[str] = None  # ticket donde comentar las alertas de presupuesto
    reserva_sesion_pct: float = 15.0     # ARQ-165: % de la sesión de 5 h que se deja libre (cuota real)
    descanso_tras_fallo_minutos: float = 15.0
    dia_explicito: bool = False          # ARQ-165: el tope diario lo fijó el usuario (si no, es dinámico)
    tallas: dict = field(default_factory=dict)  # ARQ-27: ajustes por talla y rol (vacío = como siempre)
    tope_diario_total: Optional[int] = 12
    tope_diario_por_proyecto: dict = field(default_factory=dict)
    pesos_proyectos: dict = field(default_factory=lambda: dict(PESOS_PROYECTOS_POR_DEFECTO))
    reintentos_fetch: dict = field(default_factory=lambda: {"max": 3, "espera_base_s": 30, "factor": 4})
    enfoque: tuple = ()                  # etiquetas de Jira a las que se limita Claude (vacío = todas)
    esquema_agentes: str = "tres_agentes"  # ARQ-176: «constructor» fusiona planificador+programador
    nitro_horas: Optional[float] = 2
    aviso_cola_minimo: int = 5  # ARQ-428: avisa con menos tickets disponibles; 0 = desactivado
    max_pr_abiertos: Optional[int] = 3  # ARQ-323: null = sin límite
    freno_gasto_perdido: dict = field(default_factory=lambda: dict(FRENO_POR_DEFECTO))  # ARQ-254
    topes_fases: dict = field(default_factory=lambda: dict(TOPES_FASES_POR_DEFECTO))
    diagnostico: dict = field(default_factory=lambda: dict(DIAGNOSTICO_POR_DEFECTO))  # ARQ-320
    reserva_codex_sesion_pct: float = 15.0  # ARQ-304: % de la ventana de 5 h de Codex que se deja libre
    reserva_codex_semana_pct: float = 40.0  # ARQ-304: ídem de la semanal
    # ARQ-253: elegir motor por coste por PR; apagado por defecto
    enrutado_coste: dict = field(default_factory=lambda: {"activo": False, "min_muestras": 5})
    cache_ttl: Optional[str] = None      # ARQ-315
    cache_ttl_fases: dict = field(default_factory=dict)
    fases: dict = field(default_factory=dict)  # ARQ-316: modelo y esfuerzo de Claude por fase
    cuentas_revision: tuple = ()         # ARQ-338: cuentas de GitHub que mandan /cambios y /rechazar
    motores_auto: tuple = MOTORES_AUTO_POR_DEFECTO  # ARQ-291: orden de preferencia del motor «auto»
    aprovechar_cuota_horas: float = 0.0  # ARQ-421: gastar antes la cuota semanal que caduca en este plazo; 0 = no
    codex: dict = field(default_factory=dict)  # ARQ-309: {"tallas": …, "fases": …} de Codex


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


def _entero_positivo(valor, donde: str, *, cero: bool = False) -> int:
    minimo = 0 if cero else 1
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < minimo:
        comparacion = "mayor o igual que 0" if cero else "entero mayor que 0"
        raise ErrorConfig(f"{donde}: tiene que ser un {comparacion}, no {valor!r}")
    return valor


def _topes_diarios(valor, donde: str) -> tuple[Optional[int], dict]:
    datos = _objeto(valor, donde, CLAVES_TOPE_DIARIO)
    total = datos.get("total", 12)
    if total is not None:
        total = _entero_positivo(total, f"{donde}.total")
    por_proyecto = _objeto(datos.get("por_proyecto", {}), f"{donde}.por_proyecto")
    topes = {}
    for proyecto, tope in por_proyecto.items():
        if not isinstance(proyecto, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*", proyecto):
            raise ErrorConfig(f"{donde}.por_proyecto: clave de proyecto no válida {proyecto!r}")
        topes[proyecto] = _entero_positivo(tope, f"{donde}.por_proyecto.{proyecto}")
    return total, topes


def _pesos_proyectos(valor, donde: str) -> dict:
    datos = _objeto(valor, donde)
    pesos = {}
    for proyecto, peso in datos.items():
        if not isinstance(proyecto, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*", proyecto):
            raise ErrorConfig(f"{donde}: clave de proyecto no válida {proyecto!r}")
        pesos[proyecto] = _entero_positivo(peso, f"{donde}.{proyecto}", cero=True)
    if pesos and not any(pesos.values()):
        raise ErrorConfig(f"{donde}: al menos un peso debe ser mayor que 0")
    return pesos


def _reintentos_fetch(valor, donde: str) -> dict:
    datos = _objeto(valor, donde, CLAVES_REINTENTOS)
    maximo = _entero_positivo(datos.get("max", 3), f"{donde}.max", cero=True)
    espera = _entero_positivo(datos.get("espera_base_s", 30), f"{donde}.espera_base_s")
    factor = _numero(datos.get("factor", 4), f"{donde}.factor")
    if factor <= 1:
        raise ErrorConfig(f"{donde}.factor: tiene que ser mayor que 1 para aumentar la espera")
    return {"max": maximo, "espera_base_s": espera, "factor": factor}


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


def _entero(valor, donde: str) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        raise ErrorConfig(f"{donde}: tiene que ser un entero mayor que 0 (o null), no {valor!r}")
    return valor


def _cache_ttl(valor, donde: str) -> Optional[str]:
    if valor is not None and valor not in CACHE_TTLS:
        raise ErrorConfig(f"{donde}: usa null, \"5m\" o \"1h\", no {valor!r}")
    return valor


def _modelo_esfuerzo(valor, donde: str) -> dict:
    """Modelo y esfuerzo de Claude, solo lo que tiene valor (mismas reglas para rol y fase)."""
    r = {k: v for k, v in _objeto(valor, donde, CLAVES_ROL).items() if v is not None}
    if "modelo" in r and (not isinstance(r["modelo"], str) or not MODELOS.fullmatch(r["modelo"])):
        raise ErrorConfig(f"{donde}.modelo: {r['modelo']!r} no admitido (sonnet, haiku o claude-sonnet-*/claude-haiku-*)")
    if "esfuerzo" in r and r["esfuerzo"] not in ESFUERZOS:
        raise ErrorConfig(f"{donde}.esfuerzo: {r['esfuerzo']!r} no admitido ({', '.join(ESFUERZOS)})")
    return r


def _codex(valor, donde: str) -> dict:
    """ARQ-309: modelo y esfuerzo de Codex por talla y fase; devuelve solo lo que tiene valor."""
    datos = _objeto(valor, donde, CLAVES_CODEX)
    salida, tarifas = {}, None
    for seccion, nombres in (("tallas", TALLAS_AJUSTES), ("fases", FASES_CODEX)):
        for nombre, ajuste in _objeto(datos.get(seccion, {}), f"{donde}.{seccion}", nombres).items():
            aqui = f"{donde}.{seccion}.{nombre}"
            r = {k: v for k, v in _objeto(ajuste, aqui, CLAVES_ROL).items() if v is not None}
            if "esfuerzo" in r and (not isinstance(r["esfuerzo"], str) or not ESFUERZO_CODEX.fullmatch(r["esfuerzo"])):
                raise ErrorConfig(f"{aqui}.esfuerzo: {r['esfuerzo']!r} no admitido (una palabra como low, medium o high)")
            if "modelo" in r:
                if not isinstance(r["modelo"], str) or not r["modelo"].strip():
                    raise ErrorConfig(f"{aqui}.modelo: usa el nombre del modelo o null, no {r['modelo']!r}")
                try:
                    tarifas = tarifas or gasto.cargar_tarifas()
                    gasto.modelo_codex(tarifas, r["modelo"])
                except (OSError, ValueError) as e:
                    raise ErrorConfig(f"{aqui}.modelo: {e}") from e
            if r:
                salida.setdefault(seccion, {})[nombre] = r
    return salida


def _tallas(valor, donde: str) -> dict:
    """Valida la tabla por talla y rol y devuelve solo lo que tiene valor (null = como hoy)."""
    salida = {}
    for talla, datos in _objeto(valor, donde, TALLAS_AJUSTES).items():
        aqui = f"{donde}.{talla}"
        _objeto(datos, aqui, CLAVES_TALLA)
        ajuste = {}
        if datos.get("turnos") is not None:
            ajuste["turnos"] = _entero(datos["turnos"], f"{aqui}.turnos")
        if _cache_ttl(datos.get("cache_ttl"), f"{aqui}.cache_ttl"):
            ajuste["cache_ttl"] = datos["cache_ttl"]
        contexto = _objeto(datos.get("contexto", {}), f"{aqui}.contexto", CLAVES_CONTEXTO)
        contexto = {k: _entero(v, f"{aqui}.contexto.{k}") for k, v in contexto.items() if v is not None}
        if contexto:
            ajuste["contexto"] = contexto
        roles = {}
        for rol, r in _objeto(datos.get("roles", {}), f"{aqui}.roles", ROLES).items():
            r = _modelo_esfuerzo(r, f"{aqui}.roles.{rol}")
            if r:
                roles[rol] = r
        if roles:
            ajuste["roles"] = roles
        for clave in ("skills", "skills_web"):
            lista = datos.get(clave)
            if lista is None:
                continue
            if not isinstance(lista, list) or any(s not in SKILLS for s in lista):
                raise ErrorConfig(f"{aqui}.{clave}: usa una lista con {', '.join(SKILLS)} (o null), no {lista!r}")
            ajuste[clave] = lista  # [] es «ninguna», distinto de null
        if ajuste:
            salida[talla] = ajuste
    return salida


ETIQUETA = re.compile(r"[a-z0-9][a-z0-9_-]*")


def _enrutado_coste(valor, donde: str) -> dict:
    datos = _objeto(valor, donde, ("activo", "min_muestras"))
    activo = datos.get("activo", False)
    if not isinstance(activo, bool):
        raise ErrorConfig(f"{donde}: activo: usa true o false, no {activo!r}")
    return {"activo": activo,
            "min_muestras": _entero_positivo(datos.get("min_muestras", 5), f"{donde}: min_muestras")}


def _enfoque(valor, donde: str) -> tuple:
    """Lista de etiquetas de Jira (p. ej. ["innovacion", "investigacion"]); [] o null = sin enfoque."""
    if valor is None:
        return ()
    if not isinstance(valor, list) or any(not isinstance(e, str) or not ETIQUETA.fullmatch(e) for e in valor):
        raise ErrorConfig(f"{donde}: usa una lista de etiquetas de Jira en minúsculas, p. ej. "
                          f"[\"innovacion\", \"investigacion\"] ([] = todas), no {valor!r}")
    return tuple(valor)


def _freno(valor, donde: str) -> dict:
    datos = {**FRENO_POR_DEFECTO, **_objeto(valor, donde, tuple(FRENO_POR_DEFECTO))}
    if not isinstance(datos["activo"], bool):
        raise ErrorConfig(f"{donde}.activo: usa true o false, no {datos['activo']!r}")
    for clave in ("umbral_pct", "dias"):
        datos[clave] = _numero(datos[clave], f"{donde}.{clave}")
    datos["min_tickets"] = _entero_positivo(datos["min_tickets"], f"{donde}.min_tickets")
    if not 0 <= datos["umbral_pct"] <= 100 or not 0 < datos["dias"] <= 365:
        raise ErrorConfig(f"{donde}: umbral_pct va de 0 a 100 y dias de 0 (sin incluir) a 365")
    return datos


def _topes_fases(valor, donde: str) -> dict:
    datos = {**TOPES_FASES_POR_DEFECTO, **_objeto(valor, donde, tuple(TOPES_FASES_POR_DEFECTO))}
    for clave in datos:
        datos[clave] = _numero(datos[clave], f"{donde}.{clave}")
        if not 0 < datos[clave] <= 100:
            raise ErrorConfig(f"{donde}.{clave}: tiene que ser un número positivo razonable")
    return datos


def _diagnostico(valor, donde: str) -> dict:
    datos = {**DIAGNOSTICO_POR_DEFECTO, **_objeto(valor, donde, tuple(DIAGNOSTICO_POR_DEFECTO))}
    datos["max_dia"] = _entero_positivo(datos["max_dia"], f"{donde}.max_dia", cero=True)
    datos["tope"] = _numero(datos["tope"], f"{donde}.tope")
    if not 0 < datos["tope"] <= 100:
        raise ErrorConfig(f"{donde}.tope: tiene que ser un número positivo razonable")
    return datos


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


def leer_ritmo(ruta: Path) -> dict:
    """ARQ-197: ajustes locales (logs/ritmo.json). Si no existe, {}; si está mal, ErrorConfig."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ErrorConfig(f"{ruta}: no se puede leer ({e}); bórralo para volver a la configuración") from e
    return _objeto(datos, str(ruta), ("descanso_minutos", "franjas_permitidas"))


def _con_ritmo(datos: dict, ruta: Path) -> dict:
    local = leer_ritmo(ruta)
    datos = dict(datos)
    if "descanso_minutos" in local:
        datos["descanso_minutos"] = local["descanso_minutos"]
    if "franjas_permitidas" in local:
        franjas = _objeto(datos.get("franjas", {}), "franjas", CLAVES_FRANJAS)
        datos["franjas"] = {**franjas, "permitidas": local["franjas_permitidas"]}
    return datos


def cargar(ruta: Optional[Path], env: Mapping[str, str], ritmo: Optional[Path] = None) -> Config:
    """Perfil del plan, pisado por el fichero (si existe) y este por las variables de entorno."""
    datos = _leer_fichero(ruta)
    if ritmo is not None:
        datos = _con_ritmo(datos, ritmo)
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

    descanso = _numero(datos.get("descanso_minutos", 0), f"{ruta}: descanso_minutos")
    modelo = datos.get("modelo", "sonnet")
    if not isinstance(modelo, str) or not MODELOS.fullmatch(modelo):
        raise ErrorConfig(f"{ruta}: modelo {modelo!r} no admitido (sonnet, haiku o claude-sonnet-*/claude-haiku-*)")
    tareas = _tareas(datos.get("tareas", {}), f"{ruta}: tareas")
    franjas = _franjas(datos.get("franjas", {}), f"{ruta}: franjas")
    reserva = _numero(datos.get("reserva_pct", 40), f"{ruta}: reserva_pct")
    if reserva > 100:
        raise ErrorConfig(f"{ruta}: reserva_pct: tiene que estar entre 0 y 100, no {reserva:g}")
    reserva_sesion = _numero(datos.get("reserva_sesion_pct", 15), f"{ruta}: reserva_sesion_pct")
    if reserva_sesion > 100:
        raise ErrorConfig(f"{ruta}: reserva_sesion_pct: tiene que estar entre 0 y 100, no {reserva_sesion:g}")
    reservas_codex = {}
    for clave, defecto in (("reserva_codex_sesion_pct", 15), ("reserva_codex_semana_pct", 40)):
        reservas_codex[clave] = _numero(datos.get(clave, defecto), f"{ruta}: {clave}")
        if reservas_codex[clave] > 100:
            raise ErrorConfig(f"{ruta}: {clave}: tiene que estar entre 0 y 100, no {reservas_codex[clave]:g}")
    tras_fallo = _numero(datos.get("descanso_tras_fallo_minutos", 15), f"{ruta}: descanso_tras_fallo_minutos")
    pausa_sesion = datos.get("pausa_sesion_interactiva", False)
    if not isinstance(pausa_sesion, bool):
        raise ErrorConfig(f"{ruta}: pausa_sesion_interactiva: usa true o false, no {pausa_sesion!r}")
    talla_auto = datos.get("aceptar_talla_auto", False)
    if not isinstance(talla_auto, bool):
        raise ErrorConfig(f"{ruta}: aceptar_talla_auto: usa true o false, no {talla_auto!r}")
    notificar = datos.get("notificar", False)
    if not isinstance(notificar, bool):
        raise ErrorConfig(f"{ruta}: notificar: usa true o false, no {notificar!r}")
    cola_minimo = datos.get("aviso_cola_minimo", 5)
    if type(cola_minimo) is not int or cola_minimo < 0:
        raise ErrorConfig(f"{ruta}: aviso_cola_minimo: usa un entero de 0 o más, no {cola_minimo!r}")
    tracker = datos.get("ticket_tracker")
    if tracker is not None and (not isinstance(tracker, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*-\d+", tracker)):
        raise ErrorConfig(f"{ruta}: ticket_tracker: usa una clave tipo ARQ-1, no {tracker!r}")

    tallas = _tallas(datos.get("tallas", {}), f"{ruta}: tallas")
    motores_auto = datos.get("motores_auto", list(MOTORES_AUTO_POR_DEFECTO))
    if (not isinstance(motores_auto, list) or not motores_auto
            or any(m not in motores.MOTORES for m in motores_auto) or len(set(motores_auto)) != len(motores_auto)):
        raise ErrorConfig(f"{ruta}: motores_auto debe ser una lista sin repetidos de {', '.join(motores.MOTORES)}")
    aprovechar = _numero(datos.get("aprovechar_cuota_horas", 0), f"{ruta}: aprovechar_cuota_horas")
    if aprovechar > 168:
        raise ErrorConfig(f"{ruta}: aprovechar_cuota_horas: tiene que estar entre 0 y 168, no {aprovechar:g}")
    horas = datos.get("nitro_horas", 2)
    if horas is not None:
        horas = _numero(horas, f"{ruta}: nitro_horas")
        if not horas or not math.isfinite(horas * 3600):
            raise ErrorConfig(f"{ruta}: nitro_horas debe ser una duración positiva en horas o null")
    max_pr = datos.get("max_pr_abiertos", 3)
    if max_pr is not None:
        max_pr = _entero_positivo(max_pr, f"{ruta}: max_pr_abiertos", cero=True)
    tope_total, topes_proyecto = _topes_diarios(datos.get("tope_diario", {}), f"{ruta}: tope_diario")
    pesos_proyectos = _pesos_proyectos(
        datos.get("pesos_proyectos", PESOS_PROYECTOS_POR_DEFECTO), f"{ruta}: pesos_proyectos")
    reintentos_fetch = _reintentos_fetch(datos.get("reintentos", {}), f"{ruta}: reintentos")
    enfoque = _enfoque(datos.get("enfoque", []), f"{ruta}: enfoque")

    cuentas = datos.get("cuentas_revision") or []
    if not isinstance(cuentas, list) or not all(isinstance(c, str) and c.strip() for c in cuentas):
        raise ErrorConfig(f"{ruta}: cuentas_revision: usa una lista de cuentas de GitHub, no {cuentas!r}")

    esquema = datos.get("esquema_agentes", "tres_agentes")
    if esquema not in ESQUEMAS_AGENTES:
        raise ErrorConfig(f"{ruta}: esquema_agentes {esquema!r} no válido (usa {', '.join(ESQUEMAS_AGENTES)})")

    freno = _freno(datos.get("freno_gasto_perdido", {}), f"{ruta}: freno_gasto_perdido")
    topes_fases = _topes_fases(datos.get("topes_fases", {}), f"{ruta}: topes_fases")
    enrutado = _enrutado_coste(datos.get("enrutado_coste", {}), f"{ruta}: enrutado_coste")

    cache_ttl = _cache_ttl(datos.get("cache_ttl"), f"{ruta}: cache_ttl")
    cache_ttl_fases = {
        fase: _cache_ttl(v, f"{ruta}: cache_ttl_fases.{fase}")
        for fase, v in _objeto(datos.get("cache_ttl_fases", {}), f"{ruta}: cache_ttl_fases", FASES_CACHE_TTL).items()}

    fases = {
        fase: _modelo_esfuerzo(v, f"{ruta}: fases.{fase}")
        for fase, v in _objeto(datos.get("fases", {}), f"{ruta}: fases", FASES_CLAUDE).items()}

    codex = _codex(datos.get("codex", {}), f"{ruta}: codex")

    dia_explicito = "dia" in presupuestos
    for clave, variable in VARIABLES.items():
        texto = (env.get(variable) or "").strip()
        if texto:
            valores[clave] = _numero_env(texto, variable)
            dia_explicito = dia_explicito or clave == "dia"
    texto = (env.get("DESPACHADOR_REINICIO") or "").strip()
    if texto:
        valores["reinicio"] = leer_reinicio(texto, "DESPACHADOR_REINICIO")
    if "DESPACHADOR_ENFOQUE" in env:  # «innovacion,investigacion»; vacía = sin enfoque
        texto = env["DESPACHADOR_ENFOQUE"].strip()
        enfoque = _enfoque([e.strip() for e in texto.split(",") if e.strip()], "DESPACHADOR_ENFOQUE")

    return Config(plan, valores["dia"], valores["5h"], valores["semana"], valores["reinicio"],
                  descanso, modelo, tareas, franjas, reserva, pausa_sesion,
                  valores["cuota_5h"], valores["cuota_semana"], talla_auto, notificar, tracker,
                  reserva_sesion, tras_fallo, dia_explicito, tallas, tope_total, topes_proyecto,
                  pesos_proyectos, reintentos_fetch, enfoque, esquema, horas,
                  diagnostico=_diagnostico(datos.get("diagnostico", {}), f"{ruta}: diagnostico"),
                  freno_gasto_perdido=freno, topes_fases=topes_fases, enrutado_coste=enrutado, cache_ttl=cache_ttl,
                  cache_ttl_fases={k: v for k, v in cache_ttl_fases.items() if v}, max_pr_abiertos=max_pr,
                  fases={k: v for k, v in fases.items() if v}, motores_auto=tuple(motores_auto), codex=codex,
                  aprovechar_cuota_horas=aprovechar, aviso_cola_minimo=cola_minimo,
                  cuentas_revision=tuple(c.strip() for c in cuentas), **reservas_codex)
