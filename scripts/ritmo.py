"""Ritmo y protecciones del despachador (CONV-25): lógica pura, sin red ni reloj real."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Callable, Optional


def proyecto_de_clave(clave: str) -> str:
    return clave.rsplit("-", 1)[0]


# --- Topes diarios ---------------------------------------------------------------------------
def tickets_hoy(registros: list[dict], ahora: dt.datetime, proyecto: Optional[str] = None) -> int:
    """Tickets distintos que empezaron en el día natural de «ahora» (opcionalmente de un proyecto)."""
    dia = ahora.date()
    claves = {r["clave"] for r in registros
              if dt.datetime.fromisoformat(r["inicio"]).date() == dia
              and (proyecto is None or proyecto_de_clave(r["clave"]) == proyecto)}
    return len(claves)


def motivo_tope(clave: str, registros: list[dict], ahora: dt.datetime,
                total: Optional[int], por_proyecto: dict) -> Optional[str]:
    """Motivo si el ticket rebasaría un tope diario; None si cabe. Reintentar el mismo ticket no suma."""
    if any(r["clave"] == clave and dt.datetime.fromisoformat(r["inicio"]).date() == ahora.date()
           for r in registros):
        return None
    proyecto = proyecto_de_clave(clave)
    tope = por_proyecto.get(proyecto)
    if tope is not None and tickets_hoy(registros, ahora, proyecto) >= tope:
        return f"tope diario de {proyecto}: {tickets_hoy(registros, ahora, proyecto)}/{tope}"
    if total is not None and tickets_hoy(registros, ahora) >= total:
        return f"tope diario: {tickets_hoy(registros, ahora)}/{total}"
    return None


# --- Reparto entre proyectos -----------------------------------------------------------------
def ordenar_por_pesos(candidatos: list[dict], registros: list[dict], pesos: dict,
                      ahora: dt.datetime) -> list[dict]:
    """Intercala los candidatos según los pesos: sale primero el proyecto al que, tras coger uno más,
    le quedaría menos cuota usada (arrancados hoy / peso). Conserva el orden de Jira dentro de cada
    proyecto; peso 0 (o proyecto sin peso) no se despacha; un proyecto sin candidatos no bloquea."""
    colas: dict[str, list[dict]] = {}
    for c in candidatos:
        proyecto = proyecto_de_clave(c["clave"])
        if pesos.get(proyecto, 0) > 0:
            colas.setdefault(proyecto, []).append(c)
    usados = {p: tickets_hoy(registros, ahora, p) for p in colas}
    resultado = []
    while colas:
        elegido = min(colas, key=lambda p: ((usados[p] + 1) / pesos[p], -pesos[p], candidatos.index(colas[p][0])))
        resultado.append(colas[elegido].pop(0))
        usados[elegido] += 1
        if not colas[elegido]:
            del colas[elegido]
    return resultado


# --- Circuito de corte -----------------------------------------------------------------------
def racha_fallos(registros: list[dict], desde: Optional[dt.datetime] = None) -> list[str]:
    """Claves de los fallos seguidos más recientes. `ok` reinicia la racha; `limite` y los registros
    sin resultado no cuentan. Solo hay registro si el agente llegó a lanzarse."""
    racha = []
    for r in sorted(registros, key=lambda r: r["inicio"], reverse=True):
        if desde is not None and dt.datetime.fromisoformat(r["inicio"]) < desde:
            break
        if r.get("resultado") == "ok":
            break
        if r.get("resultado") == "fallo":
            racha.append(r["clave"])
    return racha


def leer_corte(ruta: Path) -> Optional[str]:
    try:
        return ruta.read_text(encoding="utf-8").strip() or "sin motivo"
    except OSError:
        return None


def escribir_corte(ruta: Path, ahora: dt.datetime, motivo: str) -> None:
    ruta.write_text(f"{ahora:%Y-%m-%d %H:%M} {motivo}\n", encoding="utf-8")


def reanudar(ruta_corte: Path, ruta_desde: Path, ahora: dt.datetime) -> bool:
    """Quita el corte y reinicia la racha (los fallos anteriores a ahora dejan de contar)."""
    hubo = ruta_corte.exists()
    ruta_corte.unlink(missing_ok=True)
    ruta_desde.write_text(ahora.isoformat(), encoding="utf-8")
    return hubo


def racha_desde(ruta: Path) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromisoformat(ruta.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


# --- Reintentos con espera creciente ---------------------------------------------------------
TRANSITORIOS = ("timed out", "timeout", "connection reset", "could not resolve host",
                "temporary failure in name resolution", "502", "503", "504", "bad gateway",
                "service unavailable", "secondary rate limit", "network is unreachable")


def es_transitorio(e: Exception) -> bool:
    """Errores de red o de GitHub que suelen pasar solos. Tests rotos o CI en rojo, nunca."""
    texto = str(e).lower()
    if type(e).__name__ in ("ErrorLimiteUso", "ErrorCI", "ErrorFusion", "ErrorPublicacion"):
        return False
    return any(t in texto for t in TRANSITORIOS)


def con_reintentos(fn: Callable, es_transitorio: Callable[[Exception], bool], esperar: Callable[[float], None],
                   maximo: int, espera_base_s: float, factor: float,
                   registrar: Callable[[str], None] = lambda m: None):
    """Ejecuta fn(); si falla con un error transitorio, espera base, base*factor... y reintenta hasta
    «maximo» veces. Al agotarlos (o con un error no transitorio) relanza el error."""
    for intento in range(maximo + 1):
        try:
            return fn()
        except Exception as e:
            if intento == maximo or not es_transitorio(e):
                raise
            espera = espera_base_s * factor ** intento
            registrar(f"Fallo transitorio ({e}); reintento {intento + 1}/{maximo} en {espera:g} s.")
            esperar(espera)
