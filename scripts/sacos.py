#!/usr/bin/env python3
"""Sacos de dinero de la Oficina (ARQ-72): coste por ticket y por ejecución desde logs/consumo.jsonl.

Funciones puras. Un ticket = un saco; su coste suma sus ejecuciones y fases (validación, correcciones).
Limitación: el coste no se registra por subagente. Sin coste o sin talla/tipo, el dato va a «sin_dato».
"""
from __future__ import annotations

from typing import Optional

TOPES = {"XS": 0.6, "S": 1.5, "M": 3.0, "L": 6.0}  # respaldo si no llega el tope en el registro


def _num(x) -> Optional[float]:
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _suma(d: dict, k: str, v: float) -> None:
    d[k] = round(d.get(k, 0.0) + v, 4)


def sacos(registros: list, topes: Optional[dict] = None, max_tickets: int = 40) -> dict:
    topes = topes or TOPES
    por_ticket: dict = {}
    for r in registros:
        clave, coste = r.get("clave"), _num(r.get("coste"))
        if not clave or coste is None:
            continue
        t = por_ticket.setdefault(clave, {"clave": clave, "coste": 0.0, "talla": None, "tipo": None,
                                          "tope": None, "ok": True, "ejecuciones": [], "inicio": ""})
        t["coste"] = round(t["coste"] + coste, 4)
        t["inicio"] = max(t["inicio"], str(r.get("inicio", "")))
        fase = r.get("fase")
        if not fase:  # ejecución de ticket: manda su talla, tope y resultado
            t["talla"] = r.get("talla") or t["talla"]
            t["tipo"] = r.get("tipo") or t["tipo"]
            t["tope"] = _num(r.get("tope")) or t["tope"]
            if r.get("resultado") or r.get("limite"):  # sin resultado no pisa un fallo anterior
                t["ok"] = r.get("resultado") != "fallo" and not r.get("limite")
        t["ejecuciones"].append({"inicio": r.get("inicio"), "fase": fase or "ejecución", "coste": coste,
                                 "resultado": r.get("resultado") or r.get("validacion")})
    lista = sorted(por_ticket.values(), key=lambda t: t["inicio"], reverse=True)
    for t in lista:
        t["tope"] = t["tope"] or topes.get(t["talla"])
        t["supera_tope"] = bool(t["tope"] and t["coste"] >= t["tope"])
    res: dict = {"por_proyecto": {}, "por_talla": {}, "por_tipo": {}}
    for t in lista:
        _suma(res["por_proyecto"], t["clave"].rsplit("-", 1)[0], t["coste"])
        _suma(res["por_talla"], t["talla"] or "sin_dato", t["coste"])
        _suma(res["por_tipo"], t["tipo"] or "sin_dato", t["coste"])
    return {"tickets": lista[:max_tickets], "resumen": res}
