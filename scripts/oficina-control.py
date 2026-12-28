"""Instala y diagnostica el LaunchAgent de la Oficina del usuario actual."""
import argparse
import json
import os
import plistlib
import re
import shutil
import socket
import subprocess
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import Optional

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
import oficina_copia  # noqa: E402
SERVIDOR = RAIZ / "scripts/oficina.py"
ETIQUETA = "dev.agentes-lab.oficina"
PLIST = Path.home() / "Library/LaunchAgents" / (ETIQUETA + ".plist")
DOMINIO = f"gui/{os.getuid()}"
SERVICIO = DOMINIO + "/" + ETIQUETA
HOST, PUERTO = "127.0.0.1", 8765


def validar() -> None:
    if sys.version_info < (3, 11) or not SERVIDOR.is_file():
        raise RuntimeError("Comprueba la instalación de la Oficina y usa Python 3.11 o posterior.")
    for herramienta in ("jira", "gh"):
        if not shutil.which(herramienta):
            raise RuntimeError(f"Falta {herramienta} en PATH. Corrige el entorno y vuelve a instalar.")


def configuracion() -> dict:
    entorno = {k: os.environ[k] for k in ("DESPACHADOR_LOGS", "DESPACHADOR_REPO_ARQ",
                                         "DESPACHADOR_REPO_BOLO") if k in os.environ}
    rutas = [Path(sys.executable).parent, *(Path(shutil.which(x)).parent for x in ("jira", "gh")
                                          if shutil.which(x))]
    entorno["PATH"] = ":".join(map(str, rutas)) + ":/usr/bin:/bin:/usr/sbin:/sbin"
    return {
        "Label": ETIQUETA,
        "ProgramArguments": [sys.executable, str(SERVIDOR)],
        "WorkingDirectory": str(RAIZ),
        "EnvironmentVariables": entorno,
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "StandardErrorPath": str(RAIZ / "oficina-error.log"),
    }


def activo() -> str:
    r = subprocess.run(["/bin/launchctl", "print", SERVICIO], capture_output=True, text=True)
    if r.returncode:
        return ""
    if not any(
            linea.strip() == f"path = {PLIST}" for linea in r.stdout.splitlines()):
        raise RuntimeError("Hay otro servicio con esta etiqueta. Comprueba launchctl print " + SERVICIO)
    return r.stdout


def ejecutar(*args: str) -> None:
    subprocess.run(["/bin/launchctl", *args], check=True)


def ocupante() -> str:
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((HOST, PUERTO))
            return ""
        except OSError:
            r = subprocess.run(["/usr/sbin/lsof", "-nP", f"-iTCP:{PUERTO}", "-sTCP:LISTEN"],
                               capture_output=True, text=True)
            return r.stdout.strip() or "Proceso sin identificar"


def verificar_puerto(informe: str) -> None:
    pid = re.search(r"^\s*pid = (\d+)$", informe, re.MULTILINE)
    r = subprocess.run(["/usr/sbin/lsof", "-nP", f"-iTCP:{PUERTO}", "-sTCP:LISTEN", "-Fpn"],
                       capture_output=True, text=True)
    campos = [linea for linea in r.stdout.splitlines() if not re.fullmatch(r"f[0-9]+", linea)]
    if not pid or r.returncode or campos != ["p" + pid[1], f"n{HOST}:{PUERTO}"]:
        raise RuntimeError(f"No se confirma escucha exclusiva de la Oficina en {HOST}:{PUERTO}. "
                           f"Comprueba lsof -nP -iTCP:{PUERTO} -sTCP:LISTEN y repite estado.")


def diagnostico() -> None:
    conexion = HTTPConnection(HOST, PUERTO, timeout=60)
    try:
        conexion.request("GET", "/estado.json")
        respuesta = conexion.getresponse()
        if respuesta.status != 200:
            raise RuntimeError(f"HTTP {respuesta.status}. Revisa oficina-error.log.")
        datos = json.load(respuesta)
        if "Jira" in datos["cola"]["motivo"]:
            raise RuntimeError("Servicio activo con Jira incompleto. Comprueba jira-cli y el llavero.")
        print(f"Oficina disponible en http://{HOST}:{PUERTO}/ · {len(datos['tickets'])} tickets")
    finally:
        conexion.close()


def gestionar(accion: str) -> None:
    existe = PLIST.exists()
    if PLIST.is_symlink():
        raise RuntimeError("El plist es un enlace. Comprueba su origen antes de continuar.")
    if existe:
        datos = plistlib.loads(PLIST.read_bytes())
        if (PLIST.stat().st_uid != os.getuid() or datos.get("Label") != ETIQUETA
                or datos.get("ProgramArguments", [])[1:] != [str(SERVIDOR)]):
            raise RuntimeError("El plist pertenece a otra instalación. Revisa " + str(PLIST))
    cargado = activo()
    if cargado and not existe:
        raise RuntimeError("Servicio cargado sin plist propio. Comprueba launchctl print " + SERVICIO)
    if accion == "desinstalar":
        if cargado:
            ejecutar("bootout", SERVICIO)
        PLIST.unlink(missing_ok=True)
        print("Servicio retirado. Se conservan datos y configuración.")
        return
    if cargado:
        if accion == "estado":
            verificar_puerto(cargado)
            diagnostico()
        else:
            print("Servicio ya cargado. Comprueba su estado.")
        return
    conflicto = ocupante()
    if conflicto:
        raise RuntimeError(f"Puerto {PUERTO} ocupado. Identifica y cierra la instancia anterior si es tuya.\n{conflicto}")
    if accion == "estado":
        raise RuntimeError("Servicio sin cargar. Ejecuta instalar.")
    validar()
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    if not existe:
        with PLIST.open("xb") as f:
            plistlib.dump(configuracion(), f)
    try:
        ejecutar("bootstrap", DOMINIO, str(PLIST))
    except (OSError, subprocess.CalledProcessError):
        if not existe and not activo():
            PLIST.unlink()
        raise
    print("Servicio registrado. Comprueba su disponibilidad con estado.")


def reiniciar_copia(destino: Path) -> None:
    """Relanza solo el servicio de la Oficina, y solo si sirve `destino`. El despachador no se toca."""
    propio = PLIST.is_file() and not PLIST.is_symlink() and plistlib.loads(PLIST.read_bytes()).get(
        "ProgramArguments", [])[1:] == [str(destino.resolve() / "scripts/oficina.py")]
    if propio and activo():
        ejecutar("kickstart", "-k", SERVICIO)
        print("Oficina reiniciada. Comprueba con estado.")
    else:
        print("No hay servicio cargado de esta copia: arráncalo o reinícialo tú.")


def mantener(accion: str, desde: Optional[Path], destino: Path, seguir_versiones: bool = False) -> None:
    if accion != "revertir" and desde is None:
        raise RuntimeError(f"{accion} exige --desde CHECKOUT")
    if accion == "revisar":
        r = oficina_copia.revisar(desde, oficina_copia.validar_destino(destino))
        print(f"Checkout revisado anotado: {r['commit'][:12]} (versión {r['version']})")
        return
    if accion == "revertir":
        r = oficina_copia.revertir(destino)
        print(f"Copia revertida a {(r['commit'] or 'commit desconocido')[:12]} (versión {r['version']}).")
    else:
        r = oficina_copia.actualizar(desde, destino, seguir_versiones)
        if not r["cambiada"]:
            print(f"La copia ya está al día en {r['commit'][:12]}. Si la Oficina aún muestra otro commit, "
                  f"reiníciala: launchctl kickstart -k {SERVICIO}")
            return
        print(f"Copia actualizada a {r['commit'][:12]} (versión {r['version']}).")
        for ruta in r["conservados"]:
            print(f"Se conserva tu {ruta} (difiere del checkout).")
    reiniciar_copia(destino)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("accion", choices=("instalar", "estado", "desinstalar",
                                           "actualizar", "revertir", "revisar"))
    parser.add_argument("--desde", type=Path, help="checkout de origen (actualizar, revisar)")
    parser.add_argument("--destino", type=Path, default=oficina_copia.destino_por_defecto())
    parser.add_argument("--seguir-versiones", action="store_true",
                        help="deja que el actualizador automático siga cambiando la copia")
    try:
        args = parser.parse_args()
        if args.accion in ("actualizar", "revertir", "revisar"):
            mantener(args.accion, args.desde, args.destino, args.seguir_versiones)
        else:
            gestionar(args.accion)
    except (RuntimeError, ValueError, OSError, HTTPException, KeyError, plistlib.InvalidFileException,
            subprocess.CalledProcessError) as error:
        sys.exit(f"Oficina: {error}. Consulta docs/oficina-mac.md y oficina-error.log.")
