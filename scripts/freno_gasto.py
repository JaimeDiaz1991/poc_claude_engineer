"""ARQ-254: freno por gasto perdido de un motor y topes calibrados de validación y retrospectiva.

Un dato ausente nunca cuenta como cero: el ticket sin coste conocido queda fuera del porcentaje y el
guardarraíl solo juzga las métricas con muestra suficiente en las dos ventanas.
"""
import datetime as dt
import json
import os
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Callable, Optional

import auditoria_gasto
import metricas_factoria

MIN_MUESTRAS_METRICA = 5


def _fecha(texto) -> Optional[dt.datetime]:
    try:
        fecha = dt.datetime.fromisoformat(str(texto))
    except ValueError:
        return None
    return fecha.astimezone().replace(tzinfo=None) if fecha.tzinfo else fecha


def perdido_por_motor(libro: list, ahora: dt.datetime, dias: float, min_tickets: int) -> dict:
    """{motor: % perdido} de las llamadas ya cerradas de la ventana, con al menos `min_tickets`."""
    desde = ahora - dt.timedelta(days=dias)
    grupos = defaultdict(lambda: defaultdict(list))
    for e in auditoria_gasto.clasificar(libro):
        fecha = _fecha(e.get("ts"))
        if e["cubo"] != "pendiente" and e.get("motor_pagador") and fecha and desde <= fecha <= ahora:
            grupos[e["motor_pagador"]][e["ticket"]].append(e)
    salida = {}
    for motor, tickets in grupos.items():
        completos = [f for f in tickets.values() if all(e.get("eur_micro") is not None for e in f)]
        total = sum(e["eur_micro"] for f in completos for e in f)
        if len(completos) < min_tickets or not total:
            continue
        perdido = sum(e["eur_micro"] for f in completos for e in f if e["cubo"] == "perdido")
        salida[motor] = 100 * perdido / total
    return salida


def _ventana(registros: list, desde: dt.datetime, hasta: dt.datetime) -> list:
    return [r for r in registros if (f := _fecha(r.get("inicio"))) and desde <= f < hasta]


def empeora(registros: list, activado: dt.datetime, ahora: dt.datetime) -> str:
    """Compara desde la activación (máx. 7 días) con la semana anterior a activar. "" si no empeora."""
    semana = dt.timedelta(days=7)
    antes = _ventana(registros, activado - semana, activado)
    despues = _ventana(registros, max(activado, ahora - semana), ahora + dt.timedelta(seconds=1))
    previas, nuevas = metricas_factoria.calcular(antes), metricas_factoria.calcular(despues)
    motivos = []
    for metrica, campo, peor, nombre in (
            ("exito_primera", "verde_primera", lambda a, d: d < a, "el éxito a la primera baja"),
            ("tasa_rollback", "rollback", lambda a, d: d > a, "la tasa de rollback sube")):
        muestras = [sum(isinstance(r.get(campo), bool) for r in v if "fase" not in r) for v in (antes, despues)]
        a, d = previas[metrica], nuevas[metrica]
        if min(muestras) >= MIN_MUESTRAS_METRICA and a is not None and d is not None and peor(a, d):
            motivos.append(f"{nombre} ({a} % → {d} %)")
    return "; ".join(motivos)


def _leer_estado(ruta: Path) -> dict:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def _guardar_estado(ruta: Path, estado: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")
    os.replace(temporal, ruta)


def evaluar(config: dict, libro: list, registros: list, ruta_estado: Path, ahora: dt.datetime,
            avisar: Callable[[str], None], *, solo_lectura: bool = False) -> dict:
    """{motor: % perdido} de los motores frenados ahora. Apagarlo borra el estado (lo rearma)."""
    if not config["activo"]:
        if not solo_lectura:
            ruta_estado.unlink(missing_ok=True)
        return {}
    estado = _leer_estado(ruta_estado)

    def aviso(texto: str) -> bool:
        try:
            avisar(texto)
            return True
        except Exception:  # noqa: BLE001 - se reintenta en la pasada siguiente
            return False

    def avisar_desactivacion() -> None:
        if estado.get("aviso_pendiente") and aviso(estado["aviso_pendiente"]):
            del estado["aviso_pendiente"]
            _guardar_estado(ruta_estado, estado)

    if estado.get("desactivado"):
        if not solo_lectura:
            avisar_desactivacion()
        return {}
    activado = _fecha(estado.get("activado"))
    motivo = empeora(registros, activado, ahora) if activado else ""
    if motivo:
        if solo_lectura:
            return {}
        estado.update(desactivado=ahora.isoformat(timespec="seconds"), motivo=motivo, aviso_pendiente=(
            f"Freno por gasto perdido desactivado solo: {motivo}. Para rearmarlo, apágalo en "
            "config/despachador.json durante una pasada y vuelve a activarlo."))
        _guardar_estado(ruta_estado, estado)  # primero se desactiva; el aviso se reintenta si falla
        avisar_desactivacion()
        return {}
    frenados = {m: p for m, p in perdido_por_motor(libro, ahora, config["dias"], config["min_tickets"]).items()
                if p > config["umbral_pct"]}
    if solo_lectura:
        return frenados
    if not frenados:
        # El episodio dura al menos una semana: el guardarraíl sigue mirando y no se repiten avisos.
        if not activado or ahora - activado >= dt.timedelta(days=7):
            ruta_estado.unlink(missing_ok=True)
        return {}
    estado.setdefault("activado", ahora.isoformat(timespec="seconds"))
    avisados = estado.setdefault("avisados", [])
    for motor, pct in frenados.items():
        if motor not in avisados and aviso(
                f"Freno por gasto perdido: {motor} pierde el {pct:.0f} % del gasto en los últimos "
                f"{config['dias']:g} días. Cuando sea el motor de la pasada (Claude o Codex) y haya un ticket "
                "motor-opencode, este irá antes. Si el frenado es opencode, sus tickets van al final de la cola."):
            avisados.append(motor)
    _guardar_estado(ruta_estado, estado)
    return frenados


def tope_fase(registros: list, fase: str, defecto: float, maximo: float, margen: float) -> float:
    """Media móvil (10) del coste real de la fase por `margen`, sin pasar de `maximo`; con menos de
    3 muestras, `defecto`. El margen evita que el tope se encoja solo al cortar ejecuciones."""
    muestras = sorted((r for r in registros
                       if r.get("fase") == fase and not r.get("limite") and (r.get("coste") or 0) > 0
                       and r.get("motor") in (None, "claude")), key=lambda r: r.get("inicio", ""))[-10:]
    if len(muestras) < 3:
        return defecto
    return round(min(statistics.mean(r["coste"] for r in muestras) * margen, maximo), 2)
