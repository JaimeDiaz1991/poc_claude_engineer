"""Presupuesto previsto, gastado y desviación por épica de la semana (ARQ-106). Solo lee Jira.

Previsto: suma del campo «Presupuesto (EUR)» de los tickets con gasto en la semana. Gastado: gasto de la
semana según el registro de consumo. Desviación: gastado de los tickets con presupuesto - previsto
(positivo = por encima). Un ticket sin presupuesto no cuenta como 0: su gasto sale aparte.
"""
from __future__ import annotations

import os
import re
import subprocess
from typing import Callable

import costes

SIN_EPICA = "Sin épica"
_CLAVE = re.compile(r"[A-Z][A-Z0-9]*-\d+")


def api_real(despachador) -> Callable:
    """Cliente Jira del despachador; el token sale del entorno o del llavero."""
    if not os.environ.get("JIRA_API_TOKEN"):
        os.environ["JIRA_API_TOKEN"] = subprocess.run(
            ["security", "find-generic-password", "-s", "jira-cli", "-w"],
            capture_output=True, text=True, timeout=30, check=True).stdout.strip()
    return despachador.api


def _es_epica(issue: dict) -> bool:
    return ((issue.get("fields") or {}).get("issuetype") or {}).get("hierarchyLevel") == 1


def _ficha(api: Callable, clave: str, campo: str | None) -> tuple:
    """(épica o SIN_EPICA, previsto en EUR o None). Un ticket inexistente (404) no tiene ni uno ni otro."""
    if not _CLAVE.fullmatch(clave):
        return SIN_EPICA, None
    try:
        issue = api("GET", f"/rest/api/3/issue/{clave}",
                    params={"fields": ",".join(filter(None, ["parent", "issuetype", campo]))})
    except Exception as e:
        if getattr(e, "code", None) == 404:
            return SIN_EPICA, None
        raise
    previsto = issue["fields"].get(campo) if campo else None
    if _es_epica(issue):
        return clave, previsto
    padre = issue["fields"].get("parent")
    if padre and not _es_epica(padre):  # subtarea: la épica es la de su tarea
        padre = api("GET", f"/rest/api/3/issue/{padre['key']}",
                    params={"fields": "parent"})["fields"].get("parent")
    return (padre["key"] if padre and _es_epica(padre) else SIN_EPICA), previsto


def calcular(por_ticket: dict, factores: costes.Factores, api: Callable) -> dict:
    """{épica: cifras en EUR} a partir del gasto en $eq por ticket."""
    if not por_ticket:
        return {}
    campo = next((c["id"] for c in api("GET", "/rest/api/3/field")
                  if c.get("name") == costes.CAMPO_PRESUPUESTO), None)
    if campo is None:
        raise ValueError(f"no existe el campo «{costes.CAMPO_PRESUPUESTO}»")
    grupos: dict = {}
    for clave, usd in sorted(por_ticket.items()):
        epica, previsto = _ficha(api, clave, campo)
        g = grupos.setdefault(epica, {"previsto_eur": None, "gastado_eur": 0.0,
                                      "sin_presupuesto_eur": 0.0, "sin_presupuesto": []})
        gastado = costes.a_eur(usd, factores)
        g["gastado_eur"] += gastado
        if previsto is None:
            g["sin_presupuesto_eur"] += gastado
            g["sin_presupuesto"].append(clave)
        else:
            g["previsto_eur"] = (g["previsto_eur"] or 0.0) + previsto
    for g in grupos.values():
        previsto = g["previsto_eur"]
        desviacion = None if previsto is None else g["gastado_eur"] - g["sin_presupuesto_eur"] - previsto
        g["desviacion_eur"] = desviacion
        g["desviacion_pct"] = desviacion / previsto * 100 if previsto else None
        for k in ("previsto_eur", "gastado_eur", "sin_presupuesto_eur", "desviacion_eur", "desviacion_pct"):
            if g[k] is not None:
                g[k] = round(g[k], 4)
    return grupos


COLUMNAS = ["Épica", "Previsto EUR", "Gastado EUR", "Desviación EUR", "Desviación %", "Sin presupuesto"]


def filas(grupos: dict) -> list:
    def num(x, fmt="{:.2f}"):
        return "-" if x is None else fmt.format(x)

    return [[epica, num(g["previsto_eur"]), num(g["gastado_eur"]), num(g["desviacion_eur"], "{:+.2f}"),
             num(g["desviacion_pct"], "{:+.0f} %"),
             f"{num(g['sin_presupuesto_eur'])} EUR ({', '.join(g['sin_presupuesto'])})"
             if g["sin_presupuesto"] else "-"]
            for epica, g in sorted(grupos.items(), key=lambda kv: (kv[0] == SIN_EPICA, kv[0]))]
