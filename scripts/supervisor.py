"""ARQ-424: PoC del supervisor, sin efectos externos ni llamadas a modelos.

El productor de snapshots debe acreditar intervalos continuos, no inferirlos
de un latido aislado. No se conecta al runtime en esta versión.
"""
from __future__ import annotations

import datetime as dt
import json
import sys

MOTORES = ("codex", "claude", "opencode")
ESTADOS_MOTOR = {"apto", "cuota", "reserva", "sesion", "error", "incompatible",
                 "sin_candidato", "pausa", "desconocido"}
FRENOS = {"ninguno", "manual", "horario", "tope", "seguridad", "ci",
          "revision_humana", "publicacion", "desconocido"}
CAUSAS = {"selector", "relevo_cuota", "checkpoint", "espera_ci", "sin_despacho",
          "desconocida"}
ENCARGOS = {
    "selector": "Medir selección de candidatos compatibles y coste del preflight.",
    "relevo_cuota": "Comparar relevo por motor y espera tras recuperar cuota.",
    "checkpoint": "Investigar rescate de checkpoints sin repetir trabajo.",
    "espera_ci": "Medir liberación de capacidad durante CI y publicación.",
    "sin_despacho": "Reproducir discrepancia entre admisión y despacho efectivo.",
    "motor_sesion": "Investigar detección y recuperación segura de sesiones no disponibles.",
    "motor_error": "Investigar aislamiento de fallos de preflight entre motores.",
}
CLASES = ("ocupada", "evitable", "legitima", "bloqueada", "desconocida")
MAX_VIGENCIA_S = 600  # Contrato provisional del ensayo; no es un cambio de ritmo.
MAX_ENTRADA = 1_000_000
MAX_INTERVALOS = 10_000


def fecha(valor: object) -> dt.datetime:
    if not isinstance(valor, str):
        raise ValueError("fecha no válida")
    instante = dt.datetime.fromisoformat(valor.replace("Z", "+00:00"))
    if instante.tzinfo is None:
        raise ValueError("fecha sin zona")
    return instante.astimezone(dt.timezone.utc)


def segundos(a: dt.datetime, b: dt.datetime) -> float:
    return (b - a).total_seconds()


def porcentaje(n: float, d: float) -> float | None:
    return round(100 * n / d, 2) if d else None


def enum(valor: object, posibles: set | tuple) -> bool:
    return isinstance(valor, str) and valor in posibles


def clasificar(i: dict, motor: dict) -> tuple[str, str, tuple[str, ...]]:
    """Exige evidencia completa para una oportunidad; no sugiere acciones."""
    if i.get("confirmado") is not True:
        return "desconocida", "evidencia_incompleta", ()
    if i.get("capacidad") == "ocupada":
        return "ocupada", "trabajo_en_curso", ()
    if i.get("capacidad") != "libre" or i.get("freno") == "desconocido":
        return "desconocida", "capacidad_o_freno_desconocido", ()
    if i["freno"] != "ninguno":
        return "legitima", i["freno"], ()
    habilitados = i.get("motores_habilitados") or []
    if i.get("evaluacion_completa") is not True or not habilitados or set(motor) != set(habilitados):
        return "desconocida", "evaluacion_incompleta", ()
    aptos = tuple(m for m in MOTORES if motor.get(m) == "apto")
    if aptos:
        # La causa solo se atribuye si el productor la ha confirmado.
        causa = i.get("causa") if i.get("causa_confirmada") is True else "desconocida"
        return "evitable", causa or "desconocida", aptos
    if "desconocido" in motor.values():
        return "desconocida", "motor_desconocido", ()
    # Una sesión ausente o un preflight fallido confirmado no son una espera
    # normal de cuota. Tampoco prueban que hubiera demanda elegible para ese motor.
    if "sesion" in motor.values():
        return "bloqueada", "motor_sesion", ()
    if "error" in motor.values():
        return "bloqueada", "motor_error", ()
    return "legitima", "sin_motor_y_ticket_aptos", ()


def analizar(entrada: dict) -> dict:
    """Clasifica una ventana cerrada, sin solapar ni sumar slots por motor."""
    if not isinstance(entrada, dict) or type(entrada.get("version")) is not int or entrada["version"] != 1:
        raise ValueError("contrato no válido")
    if not enum(entrada.get("origen"), {"fixture", "runtime_declarado"}):
        raise ValueError("origen no válido")
    desde, hasta = fecha(entrada.get("desde")), fecha(entrada.get("hasta"))
    total = segundos(desde, hasta)
    if total <= 0 or total > 7 * 86400:
        raise ValueError("ventana no válida")
    intervalos = entrada.get("intervalos")
    if not isinstance(intervalos, list) or len(intervalos) > MAX_INTERVALOS:
        raise ValueError("intervalos no válidos")

    duracion = dict.fromkeys(CLASES, 0.0)
    motivos: dict[str, float] = {}
    por_motor = {m: {"evaluado_s": 0.0, "oportunidad_s": 0.0, "actividad_atribuida_s": 0.0} for m in MOTORES}
    actividad_sin_motor = 0.0
    hallazgos: dict[str, dict] = {}
    cursor, anterior = desde, None

    def sumar(clase: str, motivo: str, dur: float) -> None:
        duracion[clase] += dur
        clave = f"{clase}:{motivo}"
        motivos[clave] = motivos.get(clave, 0.0) + dur

    for i in intervalos:
        if not isinstance(i, dict):
            raise ValueError("intervalo no válido")
        inicio, fin = fecha(i.get("inicio")), fecha(i.get("fin"))
        if inicio < cursor or fin <= inicio or fin > hasta:
            raise ValueError("intervalos desordenados, solapados o fuera de ventana")
        if inicio > cursor:
            sumar("desconocida", "sin_cobertura", segundos(cursor, inicio))
            anterior = None
        dur = segundos(inicio, fin)
        cursor = fin
        if not enum(i.get("capacidad"), {"libre", "ocupada", "desconocida"}) or not enum(i.get("freno"), FRENOS):
            raise ValueError("capacidad o freno no válido")
        motor = i.get("motores")
        if not isinstance(motor, dict) or any(m not in MOTORES or not enum(e, ESTADOS_MOTOR) for m, e in motor.items()):
            raise ValueError("estado de motor no válido")
        habilitados = i.get("motores_habilitados")
        if habilitados is not None and (not isinstance(habilitados, list)
                                      or any(not enum(m, MOTORES) for m in habilitados)
                                      or len(set(habilitados)) != len(habilitados)):
            raise ValueError("motores habilitados no válidos")
        causa = i.get("causa", "desconocida")
        if not enum(causa, CAUSAS):
            raise ValueError("causa no válida")
        efectivo = i.get("motor_efectivo")
        if efectivo is not None and not enum(efectivo, MOTORES):
            raise ValueError("motor efectivo no válido")
        for campo in ("confirmado", "evaluacion_completa", "causa_confirmada"):
            if i.get(campo) is not None and type(i[campo]) is not bool:
                raise ValueError("indicador no válido")

        observado = i.get("observado")
        if observado is None:
            clase, motivo, aptos = "desconocida", "sin_frescura", ()
        else:
            obs = fecha(observado)
            if obs > inicio or segundos(obs, fin) > MAX_VIGENCIA_S:
                clase, motivo, aptos = "desconocida", "evidencia_caducada", ()
            else:
                clase, motivo, aptos = clasificar(i, motor)
        sumar(clase, motivo, dur)
        if clase == "ocupada" and efectivo:
            por_motor[efectivo]["actividad_atribuida_s"] += dur
        elif clase == "ocupada":
            actividad_sin_motor += dur
        # Disponibilidad por motor solo cuando se ha evaluado la admisión libre.
        if clase in {"evitable", "legitima", "bloqueada"} and i["freno"] == "ninguno":
            for m, estado in motor.items():
                if estado != "desconocido":
                    por_motor[m]["evaluado_s"] += dur
        for m in aptos:
            por_motor[m]["oportunidad_s"] += dur

        # Dos muestras contiguas de una misma causa son un episodio, no dos.
        if clase in {"evitable", "bloqueada"} and motivo in ENCARGOS:
            h = hallazgos.setdefault(motivo, {"causa": motivo, "episodios": 0, "segundos": 0.0})
            h["segundos"] += dur
            if anterior != motivo:
                h["episodios"] += 1
            anterior = motivo
        else:
            anterior = None
    if cursor < hasta:
        sumar("desconocida", "sin_cobertura", segundos(cursor, hasta))

    conocida = total - duracion["desconocida"]
    for datos in por_motor.values():
        if not datos["evaluado_s"]:
            datos["oportunidad_s"] = None  # sin evaluación no equivale a cero
    propuestas = [{**h, "hipotesis": ENCARGOS[c], "accion": "proponer_poc_no_ejecutar"}
                  for c, h in sorted(hallazgos.items()) if h["episodios"] >= 2]
    return {"version": 1, "origen_declarado": entrada["origen"], "modo": "observacion_offline",
            "ventana_s": total, "cobertura_s": conocida, "cobertura_pct": porcentaje(conocida, total),
            "segundos_observados": duracion, "motivos_s": motivos,
            "ociosidad_pct_ventana_conocida": porcentaje(duracion["evitable"], conocida),
            "actividad_sin_motor_s": actividad_sin_motor, "por_motor_no_aditivo": por_motor,
            "hallazgos": list(hallazgos.values()), "propuestas_id": propuestas}


def _objeto_sin_duplicados(pares: list) -> dict:
    objeto = {}
    for clave, valor in pares:
        if clave in objeto:
            raise ValueError("clave repetida")
        objeto[clave] = valor
    return objeto


def main() -> int:
    try:
        bruto = sys.stdin.buffer.read(MAX_ENTRADA + 1)
        if len(bruto) > MAX_ENTRADA:
            raise ValueError("entrada demasiado grande")
        resultado = analizar(json.loads(bruto, object_pairs_hook=_objeto_sin_duplicados))
    except (ValueError, TypeError, RecursionError, OverflowError):
        # No devolver el texto de entrada ni mensajes con valores externos.
        print("Snapshot de supervisor inválido; revisar contrato.", file=sys.stderr)
        return 2
    print(json.dumps(resultado, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
