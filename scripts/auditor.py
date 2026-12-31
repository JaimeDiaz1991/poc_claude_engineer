"""Auditor post-ticket (ARQ-104): coste previsto frente a real al cerrar un ticket.

Solo compara coste, que es lo que tiene previsión y medición (`costes.py`). Propone talla, nunca
la cambia. No importa el despachador: la función `api` de Jira y las tallas se reciben.
"""
from __future__ import annotations

import math
from typing import Callable, Iterable

import costes

ALZA = 1.5  # real > previsto * ALZA: desviación relevante
BAJA = 0.5  # real < previsto * BAJA: desviación relevante


def informe(registro: dict, tallas: Iterable, esperadas: Iterable[str] = ()) -> str:
    """Texto del comentario. `tallas`: objetos con `nombre` y `coste_medio`. `esperadas`: ids de
    las ejecuciones de este cierre, que tienen que estar en el registro."""
    presupuesto = registro.get("presupuesto") or {}
    ejecuciones = registro.get("ejecuciones") or {}
    t = costes.totales(registro)
    previsto = presupuesto.get("previsto_usd")

    faltan = []
    if not previsto:
        faltan.append("la previsión fijada al reclamar el ticket")
    if not ejecuciones:
        faltan.append("el coste de alguna ejecución")
    if t["sin_dato"]:
        faltan.append(f"el coste de {t['sin_dato']} de {t['ejecuciones']} ejecuciones")
    ausentes = [i for i in esperadas if i not in ejecuciones]
    if ausentes:
        faltan.append(f"el registro de {len(ausentes)} ejecuciones de este cierre")

    # En EUR con los factores congelados al reclamar; los registros sin ellos se comparan en $eq
    factores = costes.factores_de(registro, None)
    previsto_eur = presupuesto.get("previsto_eur")
    en_eur = bool(factores and previsto_eur is not None)
    unidad = "EUR" if en_eur else "$eq"
    estimado = previsto_eur if en_eur else previsto
    real = costes.a_eur(t["usd"], factores) if en_eur else t["usd"]

    lineas = ["📊 Auditoría de coste (ARQ-104)",
              (f"Previsto: {estimado:.2f} {unidad} (talla {presupuesto.get('talla')})" if previsto
               else "Previsto: sin dato")]
    hay_coste = t["ejecuciones"] > t["sin_dato"]
    lineas.append(f"Real: {real:.2f} {unidad} en {t['ejecuciones']} ejecuciones"
                  + (" (parcial)" if faltan else "") if hay_coste else "Real: sin dato")
    if faltan:
        lineas.append(f"Valoración: no concluyente. Falta {'; '.join(faltan)}.")
        return "\n".join(lineas)

    lineas.append(f"Diferencia: {real - estimado:+.2f} {unidad}")
    razon = t["usd"] / previsto
    if BAJA <= razon <= ALZA:
        lineas.append(f"Valoración: sin desviación relevante ({razon:.2f}x lo previsto).")
        return "\n".join(lineas)
    sentido = "al alza" if razon > ALZA else "a la baja"
    lineas.append(f"Valoración: ⚠️ desviación relevante {sentido} ({razon:.2f}x lo previsto).")
    tope = presupuesto.get("tope_usd")
    if tope and t["usd"] > tope:
        lineas.append(f"El total supera el tope de la talla ({tope:.2f} $eq).")

    fallidas = [e for e in ejecuciones.values() if e.get("estado") != "ok"]
    if len(ejecuciones) > 1 or fallidas:
        mayor = max(e["usd"] for e in ejecuciones.values())
        lineas.append(f"Evidencia: {len(ejecuciones)} ejecuciones, {len(fallidas)} no terminadas bien "
                      f"({sum(e['usd'] for e in fallidas):.2f} $eq); la mayor, {mayor:.2f} $eq.")
        lineas.append("Causa: no basta para atribuirla a la talla (hay reintentos, correcciones u otras "
                      "fases sumadas). Sin propuesta de ajuste.")
        return "\n".join(lineas)

    lineas.append("Evidencia: una sola ejecución, terminada bien, sin reintentos.")
    lineas.append("Causa probable: la talla no refleja el tamaño del trabajo (indicio de un solo ticket).")
    validas = [x for x in tallas if x.coste_medio > 0]
    mejor = min(validas, key=lambda x: abs(math.log(max(t["usd"], 1e-6) / x.coste_medio)), default=None)
    if mejor is None or mejor.nombre == presupuesto.get("talla"):
        lineas.append("Sin propuesta de ajuste: ninguna otra talla se acerca más al coste real.")
    else:
        lineas.append(f"Propuesta: talla {mejor.nombre} para tickets parecidos (su coste medio, "
                      f"{mejor.coste_medio:.2f} $eq, es el más cercano al real). No se cambia nada solo.")
    return "\n".join(lineas)


def auditar(clave: str, api: Callable, *, tallas: Iterable, comentar: Callable,
            esperadas: Iterable[str] = (), log: Callable = print) -> None:
    """Lee el registro del ticket y publica el informe. Nunca lanza: es informativo."""
    try:
        comentar(clave, informe(costes._leer_registro(clave, api), tallas, esperadas))
    except Exception as e:
        log(f"No pude auditar el coste de {clave}: {e}")
