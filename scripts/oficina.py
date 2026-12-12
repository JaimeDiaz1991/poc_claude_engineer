#!/usr/bin/env python3
"""Oficina de agentes: servidor local que dibuja el trabajo REAL del despachador.

    python3 scripts/oficina.py            # http://127.0.0.1:8765
    python3 scripts/oficina.py --puerto 9000

Lee (solo lectura): tickets de Jira (jira-cli, proyectos ARQ y BOLO), `logs/despachador.log`
y `logs/pausa-hasta`. Sirve `oficina/index.html` y `/estado.json`. No escribe en Jira; en logs solo
crea o borra `logs/nitro`.
`POST /reiniciar` (solo desde esta máquina) relanza el propio proceso para cargar el código nuevo.
`POST /nitro` con `{"activo": true|false}` (solo desde esta máquina) activa o desactiva el Modo Nitro
(ARQ-113): con `logs/nitro` el despachador ignora el presupuesto de ritmo.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

RAIZ = Path(__file__).resolve().parent.parent
LOG = RAIZ / "logs" / "despachador.log"
PAUSA = RAIZ / "logs" / "pausa-hasta"
NITRO = RAIZ / "logs" / "nitro"  # misma señal que scripts/despachador.py
CUOTA = RAIZ / "logs" / "cuota.json"  # ARQ-140: % de /usage anotado a mano
HOY_DESDE = RAIZ / "logs" / "hoy-desde"          # ARQ-143: mismas señales que scripts/despachador.py
SIN_TOPE_DIA = RAIZ / "logs" / "sin-tope-diario"
LATIDO = RAIZ / "logs" / "latido.json"  # ARQ-163
LIMITE_USO = RAIZ / "logs" / "limite.json"  # ARQ-144: lo escribe el despachador al alcanzar un límite
MAX_CUERPO = 1024
PAGINA = RAIZ / "oficina" / "index.html"
PROYECTOS = ("ARQ", "BOLO")
INTERVALO = 600  # segundos: StartInterval de despachador.plist
MAX_FINALIZADAS = 4

RE_LINEA = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] (.*)$")
RE_CLAVE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
ESTADOS = {"Tareas por hacer": "por_hacer", "En curso": "en_curso", "In Review": "revision",
           "En revisión": "revision", "Finalizada": "hecho"}


def parsear_log(texto: str) -> list[dict]:
    """Líneas `[fecha] mensaje` → eventos; las que no cumplen el formato (trazas) se ignoran."""
    eventos = []
    for linea in texto.splitlines():
        m = RE_LINEA.match(linea)
        if m:
            eventos.append({"ts": dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"), "msg": m.group(2)})
    return eventos


def estado_despachador(eventos: list[dict]) -> dict:
    """Qué hace el despachador según las últimas líneas del log.

    modo: trabajando (agente lanzado sin HECHO/BLOQUEADO posterior), durmiendo (espera por un
    motivo), ocioso (nada pendiente), ocupado (otra instancia) o desconocido.
    """
    activo = None
    for e in eventos:
        msg = e["msg"]
        if msg.startswith("Lanzando agente"):
            m = re.search(r"worktrees/([A-Z][A-Z0-9]+-\d+)", msg)
            activo = {"clave": m.group(1), "desde": e["ts"]} if m else None
        elif activo and (msg.startswith(f"HECHO {activo['clave']}") or msg.startswith(f"BLOQUEADO {activo['clave']}")):
            activo = None
    ultimo = eventos[-1] if eventos else None
    res = {"modo": "desconocido", "motivo": "", "ticket": None, "ultimo_ts": None}
    if not ultimo:
        return res
    res["ultimo_ts"] = ultimo["ts"]
    if activo and (ultimo["ts"] - activo["desde"]).total_seconds() < 3600 + INTERVALO:
        res.update(modo="trabajando", ticket=activo["clave"], motivo="Agente trabajando en el ticket")
        return res
    # Último mensaje de «pasada» (ignora las líneas «Salto …», que son ruido de cada pasada).
    for e in reversed(eventos):
        msg = e["msg"]
        if msg.startswith("Salto "):
            continue
        m = re.match(r"Hay (\d+) tickets, pero espero: (.*)", msg)
        if m:
            res.update(modo="durmiendo", motivo=m.group(2), pendientes=int(m.group(1)))
        elif msg.startswith("No hay tickets pendientes"):
            res.update(modo="ocioso", motivo="No hay tickets pendientes")
        elif msg.startswith("Ya hay un despachador"):
            res.update(modo="ocupado", motivo="Otra instancia está trabajando")
        elif msg.startswith("BLOQUEADO "):
            res.update(modo="bloqueado", motivo=msg[:120], ticket=(RE_CLAVE.search(msg) or [None, None])[1])
        elif msg.startswith("Modo Nitro:"):
            res.update(modo="nitro", motivo="Nitro: el despachador ignora el presupuesto de ritmo")
        elif msg.startswith("HECHO "):
            res.update(modo="celebrando", motivo=msg[:90], ticket=(RE_CLAVE.search(msg) or [None, None])[1])
        else:
            continue
        break
    return res


def proximo_ciclo(ultimo: Optional[dt.datetime], ahora: dt.datetime, intervalo: int = INTERVALO) -> dt.datetime:
    """Próxima pasada: la última marca del log + k·intervalo, la primera que cae en el futuro."""
    if ultimo is None:
        return ahora + dt.timedelta(seconds=intervalo)
    k = int((ahora - ultimo).total_seconds() // intervalo) + 1
    return ultimo + dt.timedelta(seconds=max(k, 1) * intervalo)


def parsear_tickets(proyecto_json: list[dict], max_finalizadas: int = MAX_FINALIZADAS) -> list[dict]:
    salida, hechas = [], 0
    for it in proyecto_json:
        f = it.get("fields", {})
        estado = ESTADOS.get(f.get("status", {}).get("name", ""), "otro")
        if estado == "hecho":
            hechas += 1
            if hechas > max_finalizadas:
                continue
        etiquetas = f.get("labels") or []
        salida.append({"clave": it.get("key"), "resumen": f.get("summary", ""), "estado": estado,
                       "bloqueado": "bloqueado" in etiquetas,
                       "talla": next((e.split("-")[-1].upper() for e in etiquetas if e.startswith("talla-propuesta-")), None)})
    return salida


def _entorno_jira() -> dict:
    env = dict(os.environ)
    if not env.get("JIRA_API_TOKEN"):
        try:
            r = subprocess.run(["security", "find-generic-password", "-s", "jira-cli", "-w"],
                               capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and r.stdout.strip():
                env["JIRA_API_TOKEN"] = r.stdout.strip()
        except (subprocess.SubprocessError, OSError):  # sin `security` (no macOS): sigue sin token
            pass
    return env


def leer_tickets() -> list[dict]:
    env, tickets = _entorno_jira(), []
    for p in PROYECTOS:
        try:
            r = subprocess.run(["jira", "issue", "list", "-p", p, "--raw", "--paginate", "0:40"],
                               capture_output=True, text=True, timeout=40, env=env)
            tickets += parsear_tickets(json.loads(r.stdout) if r.returncode == 0 else [])
        except (subprocess.SubprocessError, ValueError, OSError):
            continue
    return tickets


def leer_consumo() -> str:
    try:
        r = subprocess.run(["python3", str(RAIZ / "scripts" / "despachador.py"), "--estado"],
                           capture_output=True, text=True, timeout=20)
        return r.stdout.splitlines()[0] if r.returncode == 0 and r.stdout else ""
    except (subprocess.SubprocessError, OSError):
        return ""


_cache: dict = {"t": 0.0, "tickets": [], "consumo": ""}
_cerrojo = threading.Lock()


def estado(ahora: Optional[dt.datetime] = None) -> dict:
    ahora = ahora or dt.datetime.now()
    with _cerrojo:  # Jira y --estado son lentos: se refrescan como mucho cada 30 s
        if time.time() - _cache["t"] > 30:
            _cache.update(t=time.time(), tickets=leer_tickets(), consumo=leer_consumo())
        tickets, consumo = list(_cache["tickets"]), _cache["consumo"]
    try:
        eventos = parsear_log(LOG.read_text(errors="replace")[-200_000:])
    except OSError:
        eventos = []
    d = estado_despachador(eventos)
    sig = proximo_ciclo(d["ultimo_ts"], ahora)
    pausa = PAUSA.read_text().strip() if PAUSA.exists() else ""
    try:  # el fichero se queda con la última pausa: solo cuenta si todavía no ha pasado
        if pausa and dt.datetime.fromisoformat(pausa) <= ahora:
            pausa = ""
    except ValueError:
        pausa = ""
    return {
        "ahora": ahora.isoformat(timespec="seconds"),
        "despachador": {"modo": d["modo"], "motivo": d["motivo"], "ticket": d["ticket"],
                        "pendientes": d.get("pendientes"),
                        "ultima_pasada": d["ultimo_ts"].isoformat(timespec="seconds") if d["ultimo_ts"] else None,
                        "siguiente": sig.isoformat(timespec="seconds"), "intervalo": INTERVALO, "pausa_hasta": pausa,
                        "nitro": nitro_restante() > 0, "nitro_restante": nitro_restante(),
                        "hoy_desde": leer_hoy_desde(), "sin_tope_diario": SIN_TOPE_DIA.exists()},
        "consumo": consumo,
        "cuota": leer_cuota(),
        "limite": leer_limite(),
        "latido": leer_latido(ahora=ahora, trabajando=d["modo"] == "trabajando"),
        "tickets": tickets,
        "eventos": [{"ts": e["ts"].isoformat(timespec="seconds"), "msg": e["msg"][:160]}
                    for e in eventos if not e["msg"].startswith("Salto ")][-12:],
    }


HOSTS_LOCALES = {"127.0.0.1", "localhost"}


def peticion_local_valida(ip_cliente: str, host: str, cabecera: str) -> bool:
    """Reinicio solo desde esta máquina: IP de loopback, Host local y cabecera propia.

    La cabecera personalizada obliga a un preflight CORS que este servidor nunca concede, así que
    una web externa abierta en el navegador no puede lanzar el POST (CSRF / DNS rebinding).
    """
    return ip_cliente == "127.0.0.1" and host.rsplit(":", 1)[0] in HOSTS_LOCALES and cabecera == "1"


NITRO_SEGUNDOS = 2 * 3600  # ARQ-117: igual que en scripts/despachador.py


def nitro_restante(ruta: Optional[Path] = None, ahora: Optional[float] = None) -> int:
    """Segundos de Nitro que quedan (0 = inactivo o caducado)."""
    ruta = NITRO if ruta is None else ruta
    try:
        edad = (time.time() if ahora is None else ahora) - ruta.stat().st_mtime
    except OSError:
        return 0
    return 0 if edad >= NITRO_SEGUNDOS else max(1, int(NITRO_SEGUNDOS - edad))


def cambiar_nitro(activo: bool, ruta: Optional[Path] = None) -> None:
    """Crea o borra el fichero señal del Modo Nitro."""
    ruta = NITRO if ruta is None else ruta
    if activo:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.touch()
    else:
        ruta.unlink(missing_ok=True)


def _porcentaje(v) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100:
        return None
    return round(float(v), 1)


def guardar_cuota(datos: dict, ruta: Optional[Path] = None, ahora: Optional[dt.datetime] = None,
                  origen: str = "manual") -> dict:
    """Guarda el % de /usage (sesión y/o semana). Lanza ValueError si el dato no es válido.

    Solo se guarda lo que da el usuario o la línea de estado de Claude Code, con su fecha y origen;
    nunca se calcula ni se infiere.
    """
    ruta = CUOTA if ruta is None else ruta
    if not isinstance(datos, dict):
        raise ValueError
    cuota = {}
    for clave in ("sesion", "semana"):
        if clave in datos:
            valor = _porcentaje(datos[clave])
            if valor is None:
                raise ValueError
            cuota[clave] = valor
            texto = datos.get(f"reinicio_{clave}", "")
            cuota[f"reinicio_{clave}"] = texto.strip()[:40] if isinstance(texto, str) else ""
            ts = datos.get(f"reinicio_{clave}_ts")
            if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
                cuota[f"reinicio_{clave}_ts"] = int(ts)  # ARQ-142: fecha exacta del reinicio (epoch)
    if not cuota:
        raise ValueError
    cuota.update(anotado=(ahora or dt.datetime.now()).isoformat(timespec="seconds"), origen=origen)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(cuota, ensure_ascii=False))
    return cuota


def leer_cuota(ruta: Optional[Path] = None) -> Optional[dict]:
    """La última cuota anotada, o None si no hay o el fichero no es válido."""
    ruta = CUOTA if ruta is None else ruta
    try:
        c = json.loads(ruta.read_text())
    except (OSError, ValueError):
        return None
    return c if isinstance(c, dict) and "anotado" in c else None


def cambiar_hoy(datos: dict, ahora: Optional[dt.datetime] = None,
                ruta_hoy: Optional[Path] = None, ruta_sin_tope: Optional[Path] = None) -> dict:
    """ARQ-143. {"accion": "reiniciar"}: el contador de hoy cuenta desde ahora (no borra registros).
    {"ignorar": bool}: no aplicar (o volver a aplicar) el tope diario. ValueError si no es ninguna."""
    ruta_hoy = HOY_DESDE if ruta_hoy is None else ruta_hoy
    ruta_sin_tope = SIN_TOPE_DIA if ruta_sin_tope is None else ruta_sin_tope
    if not isinstance(datos, dict):
        raise ValueError
    if datos.get("accion") == "reiniciar" and "ignorar" not in datos:
        ruta_hoy.parent.mkdir(parents=True, exist_ok=True)
        ruta_hoy.write_text((ahora or dt.datetime.now()).isoformat(timespec="seconds"))
    elif isinstance(datos.get("ignorar"), bool) and "accion" not in datos:
        if datos["ignorar"]:
            ruta_sin_tope.parent.mkdir(parents=True, exist_ok=True)
            ruta_sin_tope.touch()
        else:
            ruta_sin_tope.unlink(missing_ok=True)
    else:
        raise ValueError
    _cache["t"] = 0.0  # que el panel muestre ya el contador nuevo
    return {"hoy_desde": leer_hoy_desde(ruta_hoy), "sin_tope_diario": ruta_sin_tope.exists()}


def leer_hoy_desde(ruta: Optional[Path] = None) -> str:
    """Hora (ISO) del último «Reiniciar hoy» de hoy, o cadena vacía."""
    ruta = HOY_DESDE if ruta is None else ruta
    try:
        t = dt.datetime.fromisoformat(ruta.read_text().strip())
    except (OSError, ValueError):
        return ""
    return t.isoformat(timespec="seconds") if t.date() == dt.datetime.now().date() else ""


def leer_latido(ruta: Optional[Path] = None, ahora: Optional[dt.datetime] = None,
                trabajando: bool = False) -> Optional[dict]:
    """ARQ-163: latido del despachador con sus avisos: «error» si la última pasada falló,
    «viejo» si hace más de 25 min y no hay agente trabajando."""
    ruta = LATIDO if ruta is None else ruta
    ahora = ahora or dt.datetime.now()
    try:
        c = json.loads(ruta.read_text())
        fin = dt.datetime.fromisoformat(c["fin"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(c, dict):
        return None
    viejo = (ahora - fin) > dt.timedelta(minutes=25) and not trabajando
    return {"fin": fin.isoformat(timespec="seconds"), "resultado": c.get("resultado"),
            "motivo": str(c.get("motivo") or "")[:300], "ticket": c.get("ticket") or "",
            "error": c.get("resultado") == "error", "viejo": viejo}


CONSUMO = RAIZ / "logs" / "consumo.jsonl"


def _respaldado(c: dict, consumo: Path) -> bool:
    """ARQ-158: hay en consumo.jsonl una ejecución real del ticket cercana a «detectado»."""
    try:
        det = dt.datetime.fromisoformat(c["detectado"])
        clave = str(c["ticket"])
        lineas = consumo.read_text().splitlines()
    except (OSError, ValueError, KeyError, TypeError):
        return False
    for linea in lineas:
        try:
            r = json.loads(linea)
            ini = dt.datetime.fromisoformat(r["inicio"])
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(r, dict) and r.get("clave") == clave and dt.timedelta(minutes=-10) <= det - ini <= dt.timedelta(hours=12):
            return True
    return False


def leer_limite(ruta: Optional[Path] = None, ahora: Optional[dt.datetime] = None,
                consumo: Optional[Path] = None) -> Optional[dict]:
    """El límite de uso alcanzado (5 h o semana) mientras no llegue su reinicio; None si no hay o ya pasó.

    Un límite de tipo «desconocido» solo se da por bueno si una ejecución real de consumo.jsonl lo respalda."""
    ruta = LIMITE_USO if ruta is None else ruta
    ahora = ahora or dt.datetime.now()
    try:
        c = json.loads(ruta.read_text())
        fin = dt.datetime.fromisoformat(c.get("reinicio") or c["hasta"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(c, dict) or ahora >= fin or c.get("tipo") not in ("5h", "semana", "desconocido"):
        return None
    if c["tipo"] == "desconocido" and not _respaldado(c, CONSUMO if consumo is None else consumo):
        print("Aviso: limite.json «desconocido» sin ejecución real que lo respalde; se ignora.", file=sys.stderr)
        return None
    return {"tipo": c["tipo"], "detectado": c.get("detectado"), "reinicio": fin.isoformat(timespec="seconds"),
            "origen": "limite"}


def reiniciar() -> None:
    """Sustituye el proceso por una copia nueva con los mismos argumentos (mismo puerto).

    Los sockets de Python no se heredan en exec, así que el puerto queda libre para la copia.
    """
    os.execv(sys.executable, [sys.executable] + sys.argv)


class Manejador(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        ruta = self.path.split("?")[0]
        if ruta not in ("/reiniciar", "/nitro", "/cuota", "/hoy"):
            self.send_error(404)
            return
        if not peticion_local_valida(self.client_address[0], self.headers.get("Host", ""),
                                     self.headers.get("X-Oficina", "")):
            self.send_error(403)
            return
        if ruta == "/nitro":
            self._nitro()
            return
        if ruta == "/cuota":
            self._cuota()
            return
        if ruta == "/hoy":
            self._hoy()
            return
        self.send_response(202)
        self.send_header("Content-Length", "0")
        self.end_headers()
        self.wfile.flush()
        threading.Timer(0.3, reiniciar).start()  # deja terminar la respuesta antes del exec

    def _hoy(self) -> None:
        """Cuerpo {"accion": "reiniciar"} o {"ignorar": bool}; cualquier otra cosa es 400."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            res = cambiar_hoy(json.loads(self.rfile.read(largo)))
        except ValueError:
            self.send_error(400)
            return
        cuerpo = json.dumps(res).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _cuota(self) -> None:
        """Cuerpo JSON {"sesion": 0-100, "semana": 0-100, "reinicio_*": texto}; otra cosa es 400."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            cuota = guardar_cuota(json.loads(self.rfile.read(largo)))
        except ValueError:
            self.send_error(400)
            return
        cuerpo = json.dumps(cuota).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _nitro(self) -> None:
        """Cuerpo JSON {"activo": bool}; cualquier otra cosa es 400 (que "false" no active nada)."""
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= MAX_CUERPO:
                raise ValueError
            datos = json.loads(self.rfile.read(largo))
            if not isinstance(datos, dict) or not isinstance(datos.get("activo"), bool):
                raise ValueError
        except ValueError:  # incluye JSON roto y UnicodeDecodeError
            self.send_error(400)
            return
        cambiar_nitro(datos["activo"])
        cuerpo = json.dumps({"nitro": datos["activo"]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):  # noqa: N802
        ruta = self.path.split("?")[0]
        if ruta == "/estado.json":
            cuerpo, tipo = json.dumps(estado()).encode(), "application/json"
        elif ruta in ("/", "/index.html"):
            cuerpo, tipo = PAGINA.read_bytes(), "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *a):  # silencio
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--puerto", type=int, default=8765)
    a = ap.parse_args()
    print(f"Oficina en http://127.0.0.1:{a.puerto}  (Ctrl+C para salir)")
    ThreadingHTTPServer(("127.0.0.1", a.puerto), Manejador).serve_forever()


if __name__ == "__main__":
    main()
