"""ARQ-253: elección de motor por coste por PR fusionado, con guardarraíl de calidad."""
import datetime as dt
import json
from pathlib import Path

import auditoria_gasto
import metricas_factoria

# Motores a los que puede desviar cada pasada: nunca hacia uno que la pasada no usa (p. ej. Claude con Codex)
PERMITIDOS = {"claude": ("claude", "codex", "opencode"), "codex": ("codex", "opencode"), "opencode": ("opencode",)}
MARGEN_EXITO = 10  # puntos porcentuales
SEMANA = dt.timedelta(days=7)
NO_ENTREGAN = ("revision_pr", "evaluacion", "retrospectiva", "diagnostico")  # orígenes que gastan pero no entregan el PR


def _tickets_con_exito(registros: list) -> list:
    return [r for r in registros if "fase" not in r and isinstance(r.get("verde_primera"), bool)]


def _atribuir(libro: list) -> list:
    """Carga cada cadena cerrada (incluida su revisión) al motor que la entregó; sin él, no cuenta."""
    abiertas, salida = {}, []
    for e in sorted((e for e in libro if e.get("ticket")), key=lambda e: e["ts"]):
        if e.get("origen") != "cierre":
            abiertas.setdefault(e["ticket"], []).append(e)
            continue
        cadena = abiertas.pop(e["ticket"], [])
        motor = next((x["motor_ticket"] for x in reversed(cadena)
                      if x.get("origen") not in NO_ENTREGAN and x.get("motor_ticket")), None)
        if motor:
            salida += [dict(x, motor_ticket=motor) for x in cadena] + [e]
    return salida


def estadisticas(libro: list, registros: list, talla: str) -> dict:
    """Por motor y talla: PR fusionados, EUR por PR (incluye lo perdido) y éxito a la primera."""
    llamadas = {}
    for f in auditoria_gasto.clasificar(_atribuir(libro)):
        if f["cubo"] != "pendiente" and f.get("talla") == talla and f.get("motor_ticket"):
            llamadas.setdefault(f["motor_ticket"], []).append(f)
    salida = {}
    for motor, filas in llamadas.items():
        prs = {f["pr"] for f in filas if f["pr"] is not None}
        eur = [f.get("eur_micro") for f in filas]
        propios = [r for r in registros if r.get("motor") == motor and r.get("talla") == talla]
        salida[motor] = {
            "prs": len(prs),
            # Un importe desconocido no es cero: sin él no hay coste comparable
            "eur_por_pr": sum(eur) / 1e6 / len(prs) if prs and None not in eur else None,
            "exito_primera": metricas_factoria.calcular(propios)["exito_primera"],
            "n_exito": len({r.get("clave") for r in _tickets_con_exito(propios)}),
        }
    return salida


def comparable(s, min_muestras: int) -> bool:
    return bool(s and s["prs"] >= min_muestras and s["n_exito"] >= min_muestras
                and s["eur_por_pr"] is not None and s["exito_primera"] is not None)


def elegir(stats: dict, actual: str, candidatos: list, min_muestras: int) -> str:
    """El motor más barato sin perder más de MARGEN_EXITO puntos; ante la duda, el actual."""
    if not comparable(stats.get(actual), min_muestras):
        return actual
    validos = [actual] + [m for m in candidatos if m != actual and comparable(stats.get(m), min_muestras)]
    mejor = max(stats[m]["exito_primera"] for m in validos)
    validos = [m for m in validos if mejor - stats[m]["exito_primera"] <= MARGEN_EXITO + 1e-9]
    # min() se queda con el primero en caso de empate, y el actual va delante
    return min(validos, key=lambda m: stats[m]["eur_por_pr"])


def guardarrail(registros: list, ahora: dt.datetime, activado: dt.datetime, min_muestras: int):
    """(motivo o None, métricas antes, métricas después) comparando con la semana anterior."""
    def ventana(desde, hasta):
        salida = []
        for r in registros:
            try:
                inicio = dt.datetime.fromisoformat(r["inicio"])
            except (KeyError, TypeError, ValueError):
                continue
            if desde <= inicio < hasta:
                salida.append(r)
        return salida

    # La primera semana el corte es la activación: la base es la semana anterior a ella
    corte = max(activado, ahora - SEMANA)
    previos = ventana(corte - SEMANA, corte)
    nuevos = ventana(corte, ahora + dt.timedelta(seconds=1))
    antes, despues = metricas_factoria.calcular(previos), metricas_factoria.calcular(nuevos)
    muestras = {
        "exito_primera": lambda regs: len(_tickets_con_exito(regs)),
        "tasa_rollback": lambda regs: sum(1 for r in regs if "fase" not in r and isinstance(r.get("rollback"), bool)),
    }
    motivos = [f"{f['metrica']} {f['antes']} % -> {f['despues']} %"
               for f in metricas_factoria.comparar(antes, despues)
               if f["metrica"] in muestras and f["veredicto"] == "empeora"
               and min(muestras[f["metrica"]](previos), muestras[f["metrica"]](nuevos)) >= min_muestras]
    return "; ".join(motivos) or None, antes, despues


def leer_estado(ruta: Path, ahora: dt.datetime) -> dict:
    """Estado persistido; si no existe, uno nuevo. ValueError si está corrupto."""
    if not ruta.exists():
        return {"version": 1, "activado": ahora.isoformat(timespec="seconds"), "desactivado": None,
                "motivo": None, "antes": None, "despues": None, "avisado": False}
    estado = json.loads(ruta.read_text(encoding="utf-8"))
    if not isinstance(estado, dict) or estado.get("version") != 1 or "desactivado" not in estado:
        raise ValueError("formato no reconocido")
    dt.datetime.fromisoformat(str(estado.get("activado")))
    return estado


def guardar_estado(ruta: Path, estado: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")
    temporal.replace(ruta)
