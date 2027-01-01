#!/usr/bin/env python3
"""ARQ-425: telemetría en sombra de la capacidad del despachador y productor de snapshots del supervisor.

Dos mitades separadas:
- Registro: el despachador (único escritor, bajo su cerrojo) apunta puntos de decisión que ya ha tomado.
  Nunca decide, consulta motores ni propaga un error.
- Lectura: funciones puras que convierten esos puntos en los intervalos acreditados de `supervisor.py`.
  Lo que no se puede demostrar queda como hueco con su motivo, nunca como tiempo libre.

Uso: python3 scripts/telemetria_capacidad.py [--horas 48] [--logs RUTA] [--snapshot]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Iterable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import supervisor  # noqa: E402

VERSION = 1
CARPETA = "capacidad"
INTERRUPTOR = "desactivado"      # logs/capacidad/desactivado: deja de escribir, sin tocar el despacho
DIAS = 14
MAX_BYTES_DIA = 2_000_000
PULSO_S = 300                    # la mitad de la vigencia: un pulso perdido no abre un hueco
TOLERANCIA_RELOJ_S = 5.0         # diferencia admitida entre el reloj de pared y el monotónico

EPOCA = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)

TIPOS = {"inicio", "evaluacion", "ocupada", "pulso", "fase", "libre", "sin_evaluar", "fin"}
MODOS = {"auto", *supervisor.MOTORES}
FASES = {"agente", "verificacion", "pr", "ci", "revision", "fusion", "publicacion", "hecho", "bloqueado"}
# Cómo acabó un ticket según el latido. El tiempo hasta la siguiente evaluación se cuenta aparte.
CIERRES = {"hecho", "bloqueado", "pausa", "espera", "durmiendo", "sin_tickets", "error"}


# --- Registro (lo usa el despachador) ------------------------------------------------------------

class Registro:
    """Escritor de una pasada. Solo enumeraciones, contadores y relojes: ni claves de ticket, ni textos, ni rutas."""

    def __init__(self, logs: Path, version: str = "", *, utc: Optional[Callable[[], dt.datetime]] = None,
                 mono: Callable[[], float] = time.monotonic, pulso_s: float = PULSO_S):
        self.carpeta = Path(logs) / CARPETA
        self.version = version if len(version) <= 20 and version.replace(".", "").isdigit() else ""
        self.pasada = uuid.uuid4().hex[:12]
        self.utc = utc or (lambda: EPOCA + dt.timedelta(seconds=time.time()))
        self.mono, self.pulso_s = mono, pulso_s
        self.seq = 0
        self.ocupado = False
        self._cerrojo = threading.Lock()
        self._parar = threading.Event()

    def emitir(self, tipo: str, **campos) -> None:
        """Una línea con una sola escritura. Ante cualquier fallo no escribe; la lectura verá el hueco."""
        try:
            with self._cerrojo:
                if tipo == "pulso" and not self.ocupado:
                    return
                self.seq += 1  # también si no llega a escribirse: así se nota la pérdida
                if (self.carpeta / INTERRUPTOR).exists():
                    return
                ahora = self.utc()
                evento = {"v": VERSION, "tipo": tipo, "pasada": self.pasada, "seq": self.seq,
                          "ts": ahora.astimezone(dt.timezone.utc).isoformat(timespec="milliseconds"),
                          "mono": round(self.mono(), 3), "version": self.version, **campos}
                validar(evento)
                self.carpeta.mkdir(parents=True, exist_ok=True)
                ruta = self.carpeta / f"{ahora.astimezone(dt.timezone.utc):%Y-%m-%d}.jsonl"
                linea = (json.dumps(evento, ensure_ascii=False) + "\n").encode()
                fd = os.open(ruta, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
                try:
                    if os.fstat(fd).st_size + len(linea) <= MAX_BYTES_DIA:
                        os.write(fd, linea)
                finally:
                    os.close(fd)
        except Exception:  # noqa: BLE001 — la telemetría no condiciona el despacho
            pass

    def purgar(self) -> None:
        """Borra los días que pasan de la retención. Solo toca ficheros AAAA-MM-DD.jsonl de su carpeta."""
        try:
            limite = self.utc().astimezone(dt.timezone.utc).date() - dt.timedelta(days=DIAS)
            for ruta in self.carpeta.glob("????-??-??.jsonl"):
                try:
                    viejo = dt.date.fromisoformat(ruta.stem) < limite
                except ValueError:
                    continue
                if viejo:
                    ruta.unlink()
        except Exception:  # noqa: BLE001
            pass

    def ocupar(self, motor: str) -> None:
        self.ocupado = True
        self.emitir("ocupada", motor=motor)
        try:
            self._parar = parar = threading.Event()
            threading.Thread(target=self._latir, args=(parar,), daemon=True, name="telemetria").start()
        except Exception:  # noqa: BLE001 — sin hilo no hay pulsos: los tramos largos serán huecos
            pass

    def _latir(self, parar: threading.Event) -> None:
        while not parar.wait(self.pulso_s):
            self.emitir("pulso")

    def soltar(self, cierre: str) -> None:
        self._parar.set()
        with self._cerrojo:
            self.ocupado = False
        self.emitir("libre", cierre=cierre if cierre in CIERRES else "espera")


_ACTUAL: Optional[Registro] = None


def iniciar(logs: Path, version: str = "", **opciones) -> None:
    global _ACTUAL
    try:
        _ACTUAL = Registro(logs, version, **opciones)
        _ACTUAL.purgar()
        _ACTUAL.emitir("inicio")
    except Exception:  # noqa: BLE001
        _ACTUAL = None


def terminar() -> None:
    """Señal de fin: sin ella, la lectura no acredita el tiempo libre que venga después."""
    global _ACTUAL
    actual, _ACTUAL = _ACTUAL, None
    if actual:
        actual._parar.set()
        actual.emitir("fin")


def activa() -> bool:
    return _ACTUAL is not None


def huella_politica(*partes) -> str:
    """Identifica modo y configuración sin guardarlos: si cambia entre dos evaluaciones, no se comparan."""
    return hashlib.sha256(repr(partes).encode()).hexdigest()[:12]


def evaluacion(modo: str, motores: dict, *, freno: str = "ninguno", politica: str = "") -> None:
    """Decisión de admisión ya tomada: estado de cada motor habilitado o freno que la corta."""
    if _ACTUAL:
        _ACTUAL.emitir("evaluacion", modo=modo, freno=freno, motores=motores, politica=politica)


def ocupar(motor: str) -> None:
    if _ACTUAL:
        _ACTUAL.ocupar(motor)


def soltar(cierre: str) -> None:
    if _ACTUAL:
        _ACTUAL.soltar(cierre)


def fase(nombre: str) -> None:
    if _ACTUAL and _ACTUAL.ocupado and nombre in FASES:
        _ACTUAL.emitir("fase", fase=nombre)


def sin_evaluar() -> None:
    """La pasada usó el turno en otro canal: no se sabe si la cola podía avanzar."""
    if _ACTUAL:
        _ACTUAL.emitir("sin_evaluar")


# --- Lectura ------------------------------------------------------------------------------------

CAMPOS = {"evaluacion": {"modo", "freno", "motores", "politica"}, "ocupada": {"motor"}, "fase": {"fase"},
          "libre": {"cierre"}}
COMUNES = {"v", "tipo", "pasada", "seq", "ts", "mono", "version"}


def validar(e: object) -> dict:
    """Contrato de un evento. Se aplica al escribir y al leer, así un texto libre no entra ni sale."""
    if not isinstance(e, dict) or e.get("v") != VERSION or not supervisor.enum(e.get("tipo"), TIPOS):
        raise ValueError("evento no válido")
    if set(e) != COMUNES | CAMPOS.get(e["tipo"], set()):
        raise ValueError("campos no válidos")
    if (type(e["seq"]) is not int or isinstance(e["mono"], bool) or not isinstance(e["mono"], (int, float))
            or not isinstance(e["pasada"], str) or len(e["pasada"]) > 32
            or not isinstance(e["version"], str) or len(e["version"]) > 20):
        raise ValueError("identidad no válida")
    supervisor.fecha(e["ts"])
    if e["tipo"] == "evaluacion":
        motores = e["motores"]
        if (not supervisor.enum(e["modo"], MODOS) or not supervisor.enum(e["freno"], supervisor.FRENOS)
                or not isinstance(e["politica"], str) or len(e["politica"]) > 12 or not isinstance(motores, dict)
                or any(m not in supervisor.MOTORES or not supervisor.enum(x, supervisor.ESTADOS_MOTOR)
                       for m, x in motores.items())):
            raise ValueError("evaluación no válida")
    elif e["tipo"] == "ocupada" and not supervisor.enum(e["motor"], supervisor.MOTORES):
        raise ValueError("motor no válido")
    elif e["tipo"] == "fase" and not supervisor.enum(e["fase"], FASES):
        raise ValueError("fase no válida")
    elif e["tipo"] == "libre" and not supervisor.enum(e["cierre"], CIERRES):
        raise ValueError("cierre no válido")
    return e


def leer(logs: Path, desde: dt.datetime, hasta: dt.datetime) -> tuple[list[dict], int]:
    """(eventos válidos de la ventana y su víspera, líneas descartadas). Una línea rota no invalida el resto."""
    eventos, rotas = [], 0
    dia = desde.astimezone(dt.timezone.utc).date() - dt.timedelta(days=1)
    while dia <= hasta.astimezone(dt.timezone.utc).date():
        try:
            lineas = (Path(logs) / CARPETA / f"{dia}.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lineas = []
        for linea in lineas:
            try:
                eventos.append(validar(json.loads(linea)))
            except (ValueError, TypeError, RecursionError):
                rotas += 1
        dia += dt.timedelta(days=1)
    return eventos, rotas


def ordenar(eventos: Iterable[dict]) -> list[dict]:
    """Por hora, con los repetidos fuera. Un evento que llega tarde al fichero ocupa su sitio."""
    unicos = {(e["pasada"], e["seq"]): (supervisor.fecha(e["ts"]), e) for e in eventos}
    empieza: dict = {}  # desempata dos pasadas en el mismo milisegundo: va antes la que empezó antes
    for hora, e in unicos.values():
        empieza[e["pasada"]] = min(hora, empieza.get(e["pasada"], hora))
    return [e for _, e in sorted(unicos.values(), key=lambda x: (x[0], empieza[x[1]["pasada"]], x[1]["pasada"],
                                                                 x[1]["seq"]))]


def ruptura(a: dict, b: dict) -> str:
    """Motivo por el que no hay continuidad demostrada entre dos eventos seguidos; vacío si la hay."""
    if a["pasada"] == b["pasada"]:
        if b["seq"] != a["seq"] + 1:
            return "eventos_perdidos"
    elif a["tipo"] != "fin":
        return "ejecucion_interrumpida"
    elif b["tipo"] != "inicio" or b["seq"] != 1:
        return "eventos_perdidos"
    if b["mono"] < a["mono"]:
        return "reinicio"
    # En macOS y Linux el reloj monotónico se para con el equipo dormido y el de pared no.
    pared = supervisor.segundos(supervisor.fecha(a["ts"]), supervisor.fecha(b["ts"]))
    if abs(pared - (b["mono"] - a["mono"])) > TOLERANCIA_RELOJ_S:
        return "reposo_o_reloj"
    return ""


def _libre(a: dict, inicio: dt.datetime, fin: dt.datetime) -> dict:
    motores = a["motores"]
    return {"inicio": inicio.isoformat(), "fin": fin.isoformat(), "observado": a["ts"], "confirmado": True,
            "capacidad": "libre", "freno": a["freno"],
            "evaluacion_completa": bool(motores) and "desconocido" not in motores.values(),
            "motores_habilitados": list(motores), "motores": dict(motores)}


def construir(eventos: Iterable[dict], desde: dt.datetime, hasta: dt.datetime) -> tuple[list, dict, dict]:
    """(intervalos del contrato del supervisor, segundos sin acreditar por motivo, segundos ocupados por fase).

    - Ocupada: entre dos eventos seguidos de la misma ejecución, mientras no pase más que la vigencia.
    - Libre: desde una evaluación hasta que arranca la pasada siguiente, y solo si esa pasada llega a la
      misma conclusión con la misma versión y política. La vigencia del contrato acota el tramo.
    """
    intervalos: list[dict] = []
    huecos: dict[str, float] = {}
    fases: dict[str, float] = {}
    vigencia = dt.timedelta(seconds=supervisor.MAX_VIGENCIA_S)

    def recorte(a: dt.datetime, b: dt.datetime) -> tuple[dt.datetime, dt.datetime, float]:
        a, b = max(a, desde), min(b, hasta)
        return a, b, max(0.0, supervisor.segundos(a, b))

    def hueco(a: dt.datetime, b: dt.datetime, motivo: str) -> None:
        s = recorte(a, b)[2]
        if s:
            huecos[motivo] = huecos.get(motivo, 0.0) + s

    def anotar(a: dt.datetime, b: dt.datetime, hacer: Callable[[dt.datetime, dt.datetime], dict]) -> float:
        a, b, s = recorte(a, b)
        if s:
            intervalos.append(hacer(a, b))
        return s

    def estado(e: dict) -> tuple:
        return e["freno"], tuple(sorted(e["motores"].items()))

    motor = fase_actual = ""
    previo: Optional[dict] = None
    abierta: Optional[dict] = None       # evaluación libre pendiente de que otra la confirme
    arranque: Optional[dt.datetime] = None  # inicio de la pasada que la confirmará
    marca, motivo = desde, "sin_datos"   # tramo sin acreditar en curso

    def cerrar(fin: dt.datetime, porque: str) -> None:
        """Lo que quedara por acreditar pasa a hueco."""
        nonlocal abierta, arranque
        if abierta:
            hueco(supervisor.fecha(abierta["ts"]), fin, porque or motivo)
        else:
            hueco(marca, fin, porque or motivo)
        abierta = arranque = None

    for e in ordenar(eventos):
        ahora = supervisor.fecha(e["ts"])
        if ahora > hasta:
            break
        corte = ruptura(previo, e) if previo else ""
        if motor:  # tramo ocupado: cada evento de la misma ejecución acredita el anterior
            a = supervisor.fecha(previo["ts"])
            if corte or ahora - a > vigencia:
                hueco(a, ahora, corte or "sin_pulso")
            else:
                observado, efectivo = previo["ts"], motor
                s = anotar(a, ahora, lambda i, f: {
                    "inicio": i.isoformat(), "fin": f.isoformat(), "observado": observado, "confirmado": True,
                    "capacidad": "ocupada", "freno": "ninguno", "motores": {}, "motor_efectivo": efectivo})
                fases[fase_actual] = fases.get(fase_actual, 0.0) + s
            if corte or e["tipo"] in ("libre", "fin"):
                motor = ""
                motivo = f"tras_{e['cierre']}" if e["tipo"] == "libre" else "sin_evaluar"
            marca = ahora
        elif corte:
            cerrar(ahora, corte)
            marca, motivo = ahora, "sin_evaluar"
        if e["tipo"] == "ocupada":
            cerrar(ahora, "cambio_de_estado" if abierta else "")
            motor, fase_actual, marca = e["motor"], "preparacion", ahora
        elif e["tipo"] == "fase" and motor:
            fase_actual = e["fase"]
        elif e["tipo"] == "inicio":
            if abierta and not arranque:
                arranque = ahora
            elif not abierta and motivo == "sin_datos":
                cerrar(ahora, "")
                marca, motivo = ahora, "mantenimiento"
        elif e["tipo"] == "sin_evaluar":
            cerrar(ahora, "otro_canal")
            marca, motivo = ahora, "otro_canal"
        elif e["tipo"] == "evaluacion":
            if abierta:
                a, fin = supervisor.fecha(abierta["ts"]), arranque or ahora
                if (abierta["version"], abierta["modo"], abierta["politica"]) != (e["version"], e["modo"], e["politica"]):
                    porque = "cambio_de_configuracion"
                elif estado(abierta) != estado(e):
                    porque = "cambio_de_estado"
                else:
                    porque, previa = "", abierta
                    tope = min(fin, a + vigencia)
                    anotar(a, tope, lambda i, f: _libre(previa, i, f))
                    hueco(tope, fin, "evidencia_caducada")
                if porque:
                    hueco(a, fin, porque)
                hueco(fin, ahora, "mantenimiento")
                abierta = None
            else:
                cerrar(ahora, "")
            abierta, arranque, marca = e, None, ahora
        previo = e
    cola = "sin_cierre" if previo else "sin_datos"
    if motor:
        hueco(supervisor.fecha(previo["ts"]), hasta, cola)
    else:
        cerrar(hasta, cola)
    return intervalos, huecos, fases


def esperas(intervalos: list[dict]) -> dict:
    """Segundos libres acreditados por combinación exacta de estados. No suma motores: cada segundo va a una clave."""
    salida: dict[str, float] = {}
    for i in intervalos:
        if i["capacidad"] != "libre":
            continue
        clave = (f"freno:{i['freno']}" if i["freno"] != "ninguno" else
                 " ".join(f"{m}={i['motores'][m]}" for m in supervisor.MOTORES if m in i["motores"]))
        s = supervisor.segundos(supervisor.fecha(i["inicio"]), supervisor.fecha(i["fin"]))
        salida[clave] = salida.get(clave, 0.0) + s
    return salida


def informe(logs: Path, desde: dt.datetime, hasta: dt.datetime) -> tuple[dict, dict]:
    """(snapshot para supervisor.py, informe con la cobertura y los huecos explicados)."""
    eventos, rotas = leer(logs, desde, hasta)
    intervalos, huecos, fases = construir(eventos, desde, hasta)
    snapshot = {"version": 1, "origen": "runtime_declarado", "desde": desde.isoformat(), "hasta": hasta.isoformat(),
                "intervalos": intervalos}
    redondo = lambda d: {k: round(v, 1) for k, v in sorted(d.items(), key=lambda x: -x[1])}  # noqa: E731
    return snapshot, {**supervisor.analizar(snapshot), "modo": "observacion_en_sombra", "libre_por_estado_s": redondo(esperas(intervalos)),
                      "sin_acreditar_s": redondo(huecos), "ocupada_por_fase_s": redondo(fases),
                      "eventos": len(eventos), "lineas_descartadas": rotas}


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description="Informe de capacidad del despachador (solo lectura, sin modelos).")
    p.add_argument("--horas", type=float, default=48.0, help="ventana hasta ahora; como mucho 168")
    p.add_argument("--logs", type=Path, default=None, help="carpeta de logs (por defecto, DESPACHADOR_LOGS o logs/)")
    p.add_argument("--snapshot", action="store_true", help="imprime la entrada de supervisor.py en vez del informe")
    args = p.parse_args(argv)
    if not 0 < args.horas <= 168:
        p.error("--horas debe estar entre 0 y 168")
    logs = args.logs or Path(os.environ.get("DESPACHADOR_LOGS") or Path(__file__).resolve().parent.parent / "logs")
    hasta = dt.datetime.now(dt.timezone.utc)
    snapshot, datos = informe(logs, hasta - dt.timedelta(hours=args.horas), hasta)
    print(json.dumps(snapshot if args.snapshot else datos, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
