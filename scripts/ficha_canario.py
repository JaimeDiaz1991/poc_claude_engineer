#!/usr/bin/env python3
"""ARQ-439: ficha agregada del canario de capacidad para el ticket privado ARQ-426.

La publica el despachador (único escritor, bajo su cerrojo) como mucho una vez por ventana UTC cerrada de 6 h.
Solo cifras agregadas de una lista cerrada; lo que no se puede medir es «desconocido», nunca 0. Sin modelos.

Uso (en seco, no escribe ni publica): python3 scripts/ficha_canario.py [--logs RUTA]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import supervisor  # noqa: E402
import telemetria_capacidad as tc  # noqa: E402

DESTINO = "ARQ-426"
HORAS = 6
ESTADO = "ficha.json"             # en logs/capacidad/: última ventana intentada (deduplicación)
ULTIMA = "ficha-ultima.json"      # copia local de la última ficha
INTERRUPTOR = "sin-publicar"      # logs/capacidad/sin-publicar: la ficha se queda en local
DESCONOCIDO = "desconocido"
CIERRES = tuple(sorted(tc.CIERRES))

RE_VERSION = re.compile(r"[0-9]{1,6}(\.[0-9]{1,6}){1,3}")
RE_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z")
NUMEROS = ("ventana_s", "eventos", "eventos_otras_versiones", "lineas_descartadas", "evaluaciones")
MEDIDAS = ("observados_s", "desconocidos_s", "cobertura_pct", "ocupada_s", "ocio_evitable_s",
           "espera_legitima_s", "bloqueada_s", "evaluaciones_con_fallo_preflight", "trabajos_iniciados",
           "recuperaciones", "intervenciones")
MAPAS = {"trabajos_por_motor": supervisor.MOTORES, "cierres": CIERRES}
CAMPOS = {"version", "version_medida", "desde", "hasta", *NUMEROS, *MEDIDAS, *MAPAS}


def ventana(ahora: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """Última ventana cerrada: 00, 06, 12 o 18 h UTC."""
    ahora = ahora.astimezone(dt.timezone.utc)
    hasta = ahora.replace(hour=ahora.hour - ahora.hour % HORAS, minute=0, second=0, microsecond=0)
    return hasta - dt.timedelta(hours=HORAS), hasta


def construir(logs: Path, version: str, desde: dt.datetime, hasta: dt.datetime) -> Optional[dict]:
    """La ficha, o None si no consta la versión instalada o la ventana no tiene eventos.

    Mide una sola versión, la del último evento de la ventana: el runtime puede actualizarse justo después de
    cerrarla y esa ventana no debe perderse.
    """
    if not RE_VERSION.fullmatch(version or ""):
        return None
    eventos, rotas = tc.leer(logs, desde, hasta)
    dentro = [e for e in tc.ordenar(eventos) if desde <= supervisor.fecha(e["ts"]) < hasta]
    medida = dentro[-1]["version"] if dentro else ""
    if not RE_VERSION.fullmatch(medida):
        return None
    propios = [e for e in dentro if e["version"] == medida]
    # Solo la versión medida acredita tiempo: lo de otras versiones queda como desconocido.
    intervalos, _, _ = tc.construir([e for e in eventos if e["version"] == medida], desde, hasta)
    datos = supervisor.analizar({"version": 1, "origen": "runtime_declarado", "desde": desde.isoformat(),
                                 "hasta": hasta.isoformat(), "intervalos": intervalos})
    total, observado = datos["ventana_s"], datos["cobertura_s"]
    completa = observado >= total
    clases = datos["segundos_observados"]

    def segundos(clase: str):
        return round(clases[clase], 1) if observado else DESCONOCIDO

    def contar(valores: list, claves: tuple) -> dict:
        # Un 0 solo es un 0 si se observó la ventana entera.
        return {k: valores.count(k) if k in valores or completa else DESCONOCIDO for k in claves}

    evaluaciones = [e for e in propios if e["tipo"] == "evaluacion"]
    trabajos = [e["motor"] for e in propios if e["tipo"] == "ocupada"]
    cierres = [e["cierre"] for e in propios if e["tipo"] == "libre"]
    fallos = sum(1 for e in evaluaciones if {"error", "sesion", "incompatible"} & set(e["motores"].values()))
    utc = "%Y-%m-%dT%H:%MZ"
    return validar({
        "version": version, "version_medida": medida, "desde": desde.strftime(utc), "hasta": hasta.strftime(utc),
        "ventana_s": round(total), "eventos": len(propios), "eventos_otras_versiones": len(dentro) - len(propios),
        "lineas_descartadas": rotas, "evaluaciones": len(evaluaciones),
        "observados_s": round(observado, 1), "desconocidos_s": round(total - observado, 1),
        "cobertura_pct": datos["cobertura_pct"], "ocupada_s": segundos("ocupada"),
        "ocio_evitable_s": segundos("evitable"), "espera_legitima_s": segundos("legitima"),
        "bloqueada_s": segundos("bloqueada"),
        "evaluaciones_con_fallo_preflight": fallos if evaluaciones else DESCONOCIDO,
        "trabajos_iniciados": len(trabajos) if trabajos or completa else DESCONOCIDO,
        "trabajos_por_motor": contar(trabajos, supervisor.MOTORES),
        "cierres": contar(cierres, CIERRES),
        # La telemetría en sombra no las registra.
        "recuperaciones": DESCONOCIDO, "intervenciones": DESCONOCIDO,
    })


def _cifra(valor: object) -> bool:
    return type(valor) in (int, float) and 0 <= valor < 10**9


def validar(ficha: object) -> dict:
    """Lista cerrada de campos y tipos. Ante cualquier duda no se exporta."""
    if not isinstance(ficha, dict) or set(ficha) != CAMPOS:
        raise ValueError("campos no permitidos")
    if any(not (isinstance(ficha[k], str) and RE_VERSION.fullmatch(ficha[k])) for k in ("version", "version_medida")):
        raise ValueError("versión no válida")
    if any(not (isinstance(ficha[k], str) and RE_UTC.fullmatch(ficha[k])) for k in ("desde", "hasta")):
        raise ValueError("fecha no válida")
    if any(not _cifra(ficha[k]) for k in NUMEROS):
        raise ValueError("cifra no válida")
    sueltas = [ficha[k] for k in MEDIDAS]
    for nombre, claves in MAPAS.items():
        if not isinstance(ficha[nombre], dict) or set(ficha[nombre]) != set(claves):
            raise ValueError("recuento no permitido")
        sueltas += ficha[nombre].values()
    if any(v != DESCONOCIDO and not _cifra(v) for v in sueltas):
        raise ValueError("medida no válida")
    return ficha


def texto(ficha: dict) -> str:
    ficha = validar(ficha)
    huella = hashlib.sha256(json.dumps(ficha, sort_keys=True).encode()).hexdigest()[:12]
    lineas = [f"Ficha agregada de capacidad (ARQ-439) · {huella}",
              "Segundos sobre ventana_s; recuentos sobre los eventos observados. «desconocido» no es 0."]
    orden = ("version", "version_medida", "desde", "hasta", "ventana_s", "observados_s", "desconocidos_s", "cobertura_pct", "eventos",
             "eventos_otras_versiones", "lineas_descartadas", "ocupada_s", "ocio_evitable_s", "espera_legitima_s",
             "bloqueada_s", "evaluaciones", "evaluaciones_con_fallo_preflight", "trabajos_iniciados",
             "trabajos_por_motor", "cierres", "recuperaciones", "intervenciones")
    for k in orden:
        v = ficha[k]
        lineas.append(f"{k}: " + (", ".join(f"{a}={b}" for a, b in v.items()) if isinstance(v, dict) else str(v)))
    return "\n".join(lineas)


def _estado_anonimo(url: str) -> int:
    """Código HTTP de una lectura SIN credenciales."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}),
                                    timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def destino_privado(sitio: str, api: Callable, anonimo: Callable[[str], int] = _estado_anonimo) -> bool:
    """Solo si el ticket existe con credenciales y sin ellas se deniega. Cualquier duda o error: no."""
    try:
        if not re.fullmatch(r"https://[a-z0-9-]+\.atlassian\.net", sitio or ""):
            return False
        ruta = f"/rest/api/3/issue/{DESTINO}"
        datos = api("GET", ruta, params={"fields": "status"}, esperas=[], timeout=10)
        return datos.get("key") == DESTINO and anonimo(sitio + ruta + "?fields=status") in (401, 403, 404)
    except Exception:  # noqa: BLE001
        return False


def _guardar(ruta: Path, datos: dict) -> None:
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, ruta)


def publicar(logs: Path, version: str, sitio: str, api: Callable, *, ahora: Optional[dt.datetime] = None,
             anonimo: Callable[[str], int] = _estado_anonimo, log: Callable[[str], None] = print) -> str:
    """Una pasada: como mucho un intento por ventana. Nunca propaga errores ni reintenta."""
    try:
        carpeta = Path(logs) / tc.CARPETA
        if (carpeta / tc.INTERRUPTOR).exists():
            return "apagada"
        desde, hasta = ventana(ahora or dt.datetime.now(dt.timezone.utc))
        marca = hasta.isoformat()
        try:
            previa = json.loads((carpeta / ESTADO).read_text(encoding="utf-8"))["ventana"]
        except FileNotFoundError:
            previa = ""
        # Con el estado ilegible salta la excepción: no se publica sin poder deduplicar.
        if previa and supervisor.fecha(previa) >= hasta:
            return "repetida"
        ficha = construir(logs, version, desde, hasta)
        if ficha is None:
            return "sin_eventos"

        def anotar(resultado: str) -> str:
            _guardar(carpeta / ESTADO, {"ventana": marca, "estado": resultado})
            return resultado

        _guardar(carpeta / ULTIMA, ficha)
        if (carpeta / INTERRUPTOR).exists():
            return anotar("local")
        if not destino_privado(sitio, api, anonimo):
            log("Ficha del canario solo en local: no he podido verificar que el destino sea privado.")
            return anotar("local")
        cuerpo = {"body": {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": linea}]} for linea in texto(ficha).split("\n")]}}
        anotar("intentando")  # antes del POST: si se corta, no se duplica
        try:
            api("POST", f"/rest/api/3/issue/{DESTINO}/comment", cuerpo, esperas=[], timeout=10)
        except Exception as e:  # noqa: BLE001
            log(f"No pude publicar la ficha del canario ({type(e).__name__}); queda en local y no reintento.")
            return anotar("fallida")
        return anotar("publicada")
    except Exception as e:  # noqa: BLE001 — la ficha no condiciona el despacho
        log(f"Ficha del canario omitida ({type(e).__name__}).")
        return "error"


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description="Ficha del canario en seco: no escribe ni publica.")
    p.add_argument("--logs", type=Path, default=None, help="carpeta de logs (por defecto, DESPACHADOR_LOGS o logs/)")
    args = p.parse_args(argv)
    raiz = Path(__file__).resolve().parent.parent
    logs = args.logs or Path(os.environ.get("DESPACHADOR_LOGS") or raiz / "logs")
    try:
        version = (raiz / "VERSION").read_text().strip()
    except OSError:
        version = ""
    ficha = construir(logs, version, *ventana(dt.datetime.now(dt.timezone.utc)))
    print(texto(ficha) if ficha else "Sin versión instalada o sin eventos en la última ventana: desconocido.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
