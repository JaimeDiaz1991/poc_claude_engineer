#!/usr/bin/env python3
"""Guardián del despachador (ARQ-318): lo relanza si deja de latir. Sin modelos ni tokens.

Lo lanza launchd cada 5 minutos (dev.agentes-lab.guardian, scripts/guardian.plist). Actúa solo si
el latido lleva más de 2 intervalos sin actualizarse, el cerrojo está libre, no hay pausa (manual
o por límite) y el servicio del despachador está cargado. Anota en logs/guardian.jsonl.
Con el cerrojo ocupado observa el plazo de fase de la pasada en curso.
"""
import datetime as dt
import fcntl
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

import config_despachador
import horarios
import informe_consumo
from traspasos import _atomico

SERVICIO = "dev.agentes-lab.despachador"
MAX_INTENTOS_HORA = 3
GRACIA_FASE = 5 * 60  # segundos: el plazo se anota antes de lanzar y el despachador debe poder cortar él mismo
DIAGNOSTICOS_SANOS = {"ejecucion_activa", "espera_saludable", "host_no_observable", "inactivo"}
INTERVALO_DEFECTO = 10  # minutos; el mismo que despachador-control.sh


def _leer_json(ruta: Path) -> dict:
    try:
        datos = json.loads(ruta.read_text())
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _fecha(valor) -> Optional[dt.datetime]:
    """ISO a hora local sin zona; None si no se entiende."""
    try:
        t = dt.datetime.fromisoformat(str(valor).strip())
    except ValueError:
        return None
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def intervalo_minutos(logs: Path) -> int:
    try:
        valor = int((logs / "intervalo").read_text().strip())
    except (OSError, ValueError):
        return INTERVALO_DEFECTO
    return valor if valor >= 1 else INTERVALO_DEFECTO


def en_pasada(logs: Path) -> bool:
    """¿Tiene alguien el cerrojo del despachador? Se suelta al momento."""
    with open(logs / "despachador.lock", "a") as cerrojo:
        try:
            fcntl.flock(cerrojo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(cerrojo, fcntl.LOCK_UN)
    return False


def motor(logs: Path) -> str:
    """Misma precedencia que el despachador: DESPACHADOR_MOTOR > logs/motor > claude."""
    elegido = (os.environ.get("DESPACHADOR_MOTOR") or "").strip()
    if not elegido:
        try:
            elegido = (logs / "motor").read_text().strip()
        except OSError:
            pass
    return elegido.lower() or "claude"


def motores_auto(ruta: Path = Path(__file__).resolve().parent.parent / "config" / "despachador.json") -> list:
    try:
        return json.loads(ruta.read_text()).get("motores_auto", list(config_despachador.MOTORES_AUTO_POR_DEFECTO))
    except (OSError, ValueError, AttributeError):
        return []


def en_pausa(logs: Path, ahora: dt.datetime) -> bool:
    if horarios.pausa_manual(logs / "pausa-manual", ahora.astimezone()):
        return True
    elegido = motor(logs)
    if elegido == "opencode":  # sin límites de Claude, como en el despachador (ARQ-181)
        return False
    if elegido == "auto" and set(motores_auto()) - {"claude"}:  # ARQ-291: puede seguir otro motor
        return False
    try:
        limite = _fecha((logs / "pausa-hasta").read_text())
    except OSError:
        return False
    return bool(limite and ahora < limite)


def ultimo_despertar(ejecutar: Callable) -> Optional[dt.datetime]:
    """Hora del último despertar (sysctl kern.waketime); None si no se puede leer."""
    try:
        r = ejecutar(["sysctl", "-n", "kern.waketime"], capture_output=True, text=True, timeout=10)
        m = re.search(r"\bsec\s*=\s*(\d+)", r.stdout or "") if r.returncode == 0 else None
        return dt.datetime.fromtimestamp(int(m.group(1))) if m else None
    except (OSError, subprocess.SubprocessError, ValueError, OverflowError):
        return None


def evaluar_progreso(fase: str, ahora: float, latido: float, timeout: float, *,
                     host_disponible: bool, despertar: Optional[float] = None) -> str:
    """Diagnóstico puro para la PoC ARQ-412. Las marcas usan el mismo reloj.

    El latido de espera se renueva al observar el proveedor. En ejecución lo
    renueva el progreso del trabajo. El arranque del supervisor queda intacto.
    """
    if not host_disponible or (despertar is not None and despertar > latido):
        return "host_no_observable"
    if fase == "Running":
        return "ejecucion_colgada" if ahora - latido >= timeout else "ejecucion_activa"
    if fase in {"WaitingCI", "WaitingHuman", "WaitingMerge", "WaitingPublish", "RetryAt"}:
        return "sondeo_atrasado" if ahora - latido >= timeout else "espera_saludable"
    return "inactivo"


def observar_fase(logs: Path, ahora: dt.datetime, ejecutar: Callable, notificar: Callable) -> str:
    """Observa la última fase de la pasada con lock ocupado, aunque no haya latido final."""
    try:
        inicio = (logs / "despachador.lock").stat().st_mtime
        recientes = [(ruta.stat().st_mtime, ruta) for ruta in logs.glob("*.estado.json")]
        actualizado, ruta = max(recientes, default=(0, None))
    except OSError:
        return ""
    if ruta is None or actualizado < inicio:
        return ""
    estado = _leer_json(ruta)
    fase = {"agente": "Running", "ci": "WaitingCI", "revision": "WaitingCI", "fusion": "WaitingMerge",
            "publicacion": "WaitingPublish"}.get(str(estado.get("fase")))
    desde, limite = map(_fecha, (estado.get("desde"), estado.get("timeout")))
    if not fase or not desde or not limite or limite <= desde:
        return ""
    despertar = ultimo_despertar(ejecutar)
    # El timeout del agente es un plazo absoluto. Reescribir la fase no lo amplía.
    plazo = limite.timestamp() - actualizado + (GRACIA_FASE if fase == "Running" else 0)
    diagnostico = evaluar_progreso(fase, ahora.timestamp(), actualizado, plazo,
                                   host_disponible=despertar is not None,
                                   despertar=despertar.timestamp() if despertar else None)
    if diagnostico == "ejecucion_colgada":
        ruta_aviso = logs / "guardian-fase.json"
        incidente = {"ticket": ruta.name.removesuffix(".estado.json"),
                     "desde": estado["desde"], "pasada": inicio}
        if _leer_json(ruta_aviso) != incidente:
            if notificar("Despachador con fase vencida", f"El agente de {incidente['ticket']} agotó su plazo.", True):
                _atomico(ruta_aviso, incidente)  # si el aviso no salió, se reintenta en la próxima pasada
    return diagnostico


def revisar(logs: Path, ahora: dt.datetime, *, ejecutar: Callable = subprocess.run,
            notificar: Callable = informe_consumo.notificar, uid: Optional[int] = None) -> str:
    """Una pasada. Devuelve la acción anotada o, con el cerrojo ocupado, el diagnóstico de la fase («» si nada)."""
    logs.mkdir(parents=True, exist_ok=True)
    destino = f"gui/{os.getuid() if uid is None else uid}/{SERVICIO}"
    if ejecutar(["launchctl", "print", destino], capture_output=True, text=True, timeout=30).returncode != 0:
        return ""  # apagado a propósito
    if en_pausa(logs, ahora):
        return ""
    if en_pasada(logs):
        return observar_fase(logs, ahora, ejecutar, notificar)

    ruta_estado = logs / "guardian.json"
    previo = _leer_json(ruta_estado)
    fin = _fecha(_leer_json(logs / "latido.json").get("fin"))
    # Sin latido legible se cuenta desde la primera vez que se echó en falta
    desde = fin or _fecha(previo.get("sin_latido_desde")) or ahora
    lista = previo.get("intentos") if isinstance(previo.get("intentos"), list) else []
    hora_atras = ahora - dt.timedelta(hours=1)
    intentos = [t for t in map(_fecha, lista) if t and t > hora_atras]
    avisado = bool(previo.get("avisado"))

    parado = ahora - desde
    accion = ""
    if parado <= dt.timedelta(minutes=2 * intervalo_minutos(logs)):
        if fin:
            avisado = False  # recuperado: un fallo futuro vuelve a avisar
    elif len(intentos) < MAX_INTENTOS_HORA:
        try:
            r = ejecutar(["launchctl", "kickstart", destino], capture_output=True, text=True, timeout=30)
            accion = "kickstart" if r.returncode == 0 else "kickstart_fallido"
        except subprocess.TimeoutExpired:  # cuenta como intento: el tope sigue valiendo
            accion = "kickstart_fallido"
        intentos.append(ahora)
    elif not avisado:
        accion, avisado = "aviso", True

    estado = {"intentos": [t.isoformat(timespec="seconds") for t in intentos], "avisado": avisado}
    if not fin:
        estado["sin_latido_desde"] = desde.isoformat(timespec="seconds")
    tmp = ruta_estado.with_name(ruta_estado.name + ".tmp")
    tmp.write_text(json.dumps(estado))
    os.replace(tmp, ruta_estado)

    if not accion:
        return ""
    minutos = int(parado.total_seconds() // 60)
    despertado = ultimo_despertar(ejecutar)
    linea = {"hora": ahora.isoformat(timespec="seconds"), "minutos_parados": minutos, "accion": accion,
             # ¿despertó el Mac después del último latido? None: no se puede saber
             "reposo": None if despertado is None or not fin else despertado > fin,
             "despertado": despertado.isoformat(timespec="seconds") if despertado else None}
    with (logs / "guardian.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(linea, ensure_ascii=False) + "\n")
    if accion == "aviso":
        notificar("Despachador sin latido",
                  f"{minutos} min parado; {MAX_INTENTOS_HORA} relanzamientos no lo han recuperado.", True)
    return accion


def main() -> int:
    logs = Path(os.environ.get("DESPACHADOR_LOGS") or Path(__file__).resolve().parent.parent / "logs")
    accion = revisar(logs, dt.datetime.now())
    if accion and accion not in DIAGNOSTICOS_SANOS:
        print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} guardián: {accion}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
