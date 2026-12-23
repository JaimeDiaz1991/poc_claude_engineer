"""Proyección de gasto por intento y semana de cuota."""
from collections import defaultdict
from datetime import datetime
import gasto

DIMENSIONES = ("motor", "fase", "departamento", "cubo")


def clasificar(libro):
    pendientes = defaultdict(list)
    salida = []
    for e in sorted((e for e in libro if e.get("ticket")), key=lambda e: e["ts"]):
        ticket = e["ticket"]
        if e.get("origen") != "cierre":
            pendientes[ticket].append(e)
            continue
        fusion = e["resultado"] == "fusionado"
        for llamada in pendientes.pop(ticket, []):
            fallo = llamada.get("resultado") in ("error", "limite", "timeout", "fallo", "tope", "abandonado")
            fase = llamada.get("fase")
            if fallo or not fusion:
                cubo = "perdido"
                causa = (llamada.get("causa") or llamada["resultado"]) if fallo else e.get("causa") or e["resultado"]
            elif llamada.get("vuelta") or fase in ("correccion", "validacion"):
                cubo, causa = "retrabajo", fase or "correccion"
            else:
                cubo, causa = "entregado", "fusionado"
            salida.append(dict(llamada, cubo=cubo, motivo=causa, pr=e.get("id", ticket) if fusion else None,
                               talla=llamada.get("talla") or e.get("talla"), previsto=e.get("estimacion_micro")))
    for grupo in pendientes.values():
        for llamada in grupo:
            salida.append(dict(llamada, cubo="pendiente", motivo="sin cierre", pr=None))
    return salida


def _suma(filas, campo):
    valores = [f.get(campo) for f in filas]
    return None if None in valores else sum(valores)


def _ratio(n, d, factor=100):
    return round(factor * n / d, 6) if d and n is not None else None


def _reparto(e, pesos):
    eur = e.get("eur_micro")
    return gasto.repartir_micro(eur, pesos) if eur is not None else dict.fromkeys(pesos)


def _motor(eventos, motor, cuadre):
    datos = {}
    for cubo in ("perdido", "retrabajo"):
        parte = _suma([e for e in eventos if e["cubo"] == cubo], "eur_micro")
        datos[f"% {cubo}"] = _ratio(parte, _suma(eventos, "eur_micro"))
    tokens = [e["tokens"] for e in eventos if (e.get("tokens") or {}).get("entrada") is not None]
    cache = sum(t.get("cache_lectura") or 0 for t in tokens)
    entrada = sum(t["entrada"] for t in tokens)
    if motor == "claude":
        entrada += cache + sum(t.get("cache_creacion") or 0 for t in tokens)
    datos["% entrada en caché"] = _ratio(cache, entrada)
    datos["estimados"] = sum(e.get("fuente") == "tope_supuesto" for e in eventos)
    datos["residuo EUR"] = cuadre.get(motor, {}).get("residuo_eur")
    return datos


def _rendimiento(eventos, tarifas, cuadre, completos):
    motor = eventos[0].get("motor_pagador")
    prs = {e["pr"]: e.get("previsto") for e in eventos if e["pr"]}
    capacidad = tarifas["motores"].get(motor, {}).get("capacidad_eq_semana")
    if motor == "codex" and cuadre.get("codex", {}).get("usd_por_pct"):
        capacidad = 100 * cuadre["codex"]["usd_por_pct"]
    cadena = [e for pr in prs for e in completos[pr]]
    fusionados = [e for e in cadena if e.get("motor_pagador") == motor
                  and e.get("talla") == eventos[0].get("talla")]
    previsto = sum(prs.values()) if motor in ("claude", "codex") and None not in prs.values() else None
    real = _suma(cadena, "coste_nativo_micro")
    coste = _suma(fusionados, "coste_nativo_micro")
    return {"PR": len(prs), "EUR/PR": _ratio(_suma(fusionados, "eur_micro"), len(prs) * 1e6, 1),
            "% cuota/PR": _ratio(coste, capacidad * len(prs) * 1e6 if capacidad else None),
            "% error estimación": _ratio(real - previsto, previsto) if previsto and real is not None else None}


def informe(libro, semana, tarifas, cuadre, por="motor"):
    grupos = defaultdict(lambda: defaultdict(list))
    completos = defaultdict(list)
    for e in clasificar(libro):
        if e["pr"]:
            completos[e["pr"]].append(e)
        if gasto.semana_cuota(datetime.fromisoformat(e["ts"])) != semana:
            continue
        motor = e.get("motor_pagador") or "sin motor"
        fase = e.get("fase") or "sin fase"
        for dim, clave in (("motor", motor), ("fase", fase), ("cubo", e["cubo"]),
                           ("motor y cubo", f"{motor} / {e['cubo']}"), ("ticket", e["ticket"]),
                           ("motor y talla", f"{motor} / {e.get('talla') or 'sin talla'}")):
            grupos[dim][clave].append(e)
        if e["cubo"] in ("perdido", "retrabajo"):
            grupos["causa"][e["motivo"]].append(e)
            grupos["causa por motor"][f"{motor} / {e['motivo']}"].append(e)
        departamentos = gasto.departamentos_de(e.get("departamentos"))
        pesos = dict.fromkeys(departamentos or ["sin departamento"], 1)
        for dep, eur in _reparto(e, pesos).items():
            grupos["departamento"][dep].append(dict(e, eur_micro=eur))
        roles = defaultdict(int)
        for r in e.get("roles") or []:
            roles[r["rol"]] += r.get("coste_nativo_micro") or 0
        for rol, eur in _reparto(e, roles or {"sin rol": 1}).items():
            grupos["fase y rol"][f"{fase} / {rol}"].append(dict(e, eur_micro=eur))

    secciones = {}
    for dim in dict.fromkeys([por, "motor y cubo", *grupos]):
        filas = []
        for clave, eventos in grupos[dim].items():
            n = len({e["ticket"] for e in eventos})
            eur = _suma(eventos, "eur_micro")
            fila = {"grupo": clave, "tickets": n, "EUR": None if eur is None else eur / 1e6}
            if dim == "motor":
                fila.update(_motor(eventos, clave, cuadre))
            if dim == "motor y talla":
                fila.update(_rendimiento(eventos, tarifas, cuadre, completos))
            fila["muestra"] = "insuficiente (<5)" if fila.get("PR", n) < 5 else "≥5"
            filas.append(fila)
        filas.sort(key=lambda f: (f["EUR"] is not None, f["EUR"] or 0), reverse=True)
        if dim in ("ticket", "causa"):
            total = _suma(filas, "EUR")
            acumulado = 0
            for fila in filas:
                acumulado += fila["EUR"] or 0
                fila["% acumulado"] = _ratio(acumulado, total)
        secciones[dim] = filas[:{"ticket": 10, "causa": 5}.get(dim)]
    return {"semana": semana, "secciones": secciones}
