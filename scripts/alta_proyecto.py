"""ARQ-352: añade un proyecto a la factoría desde la Oficina, solo en esta máquina, y dice qué le falta.

Escribe únicamente logs/proyectos-locales.json (docs/adr/ADR-352-proyectos-locales.md): ni commit ni push, y
nada en GitHub ni en Jira. El proyecto nace sin marcar: el despachador no lo atiende hasta que una persona lo marque.
"""
from __future__ import annotations

import datetime as dt
import os
import threading
import time
import urllib.error
from pathlib import Path
from typing import Callable, Mapping, Optional

import acciones_oficina
import config_proyecto
import despachador as motor
import doctor
from acciones_oficina import Rechazo, _limpio

BOTON = "Añadir"
MAX_RUTA = 1024
VIGENCIA = 60       # segundos que vale lo comprobado de un proyecto

_cerrojo = threading.Lock()
_pendientes: dict = {}


def _carpeta(repo: str) -> Path:
    if not repo.isprintable() or len(repo) > MAX_RUTA:
        raise Rechazo("La ruta tiene caracteres no admitidos o es demasiado larga", 400)
    try:
        ruta = Path(repo.strip()).expanduser()
    except RuntimeError:  # «~usuario» que no existe
        ruta = Path()
    if not ruta.is_absolute():
        raise Rechazo("La ruta del repo debe ser absoluta o empezar por ~/", 400)
    if not ruta.is_dir():
        raise Rechazo(f"No existe la carpeta {ruta}")
    ruta = ruta.resolve()
    if not str(ruta).isprintable():  # el destino de un enlace también se enseña en el diálogo
        raise Rechazo("La ruta tiene caracteres no admitidos", 400)
    return ruta


def _git(repo: Path, run: Callable, que: str) -> Optional[Path]:
    codigo, salida = run(["git", "rev-parse", que], repo)
    salida = salida.rstrip("\n")
    return (repo / salida).resolve() if codigo == 0 and salida else None


def _nombre_en_jira(sitio: str, clave: str, run: Callable, pedir: Callable, env: Mapping[str, str]) -> str:
    login, token = doctor.credenciales(run, env)
    if not (login and token):
        raise Rechazo("Falta el login o el token de Jira: no se puede comprobar la clave", 502)
    try:
        datos = pedir(f"{sitio}/rest/api/3/project/{clave}", login, token)
        real, nombre = datos["key"], _limpio(datos["name"])
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise Rechazo(f"No existe el proyecto {clave} en Jira, o tu cuenta no lo ve") from e
        raise Rechazo(f"Jira rechazó la consulta ({e.code}): revisa el token y los permisos", 502) from e
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Rechazo("No se pudo comprobar la clave en Jira", 502) from e
    if real != clave:  # Jira sigue respondiendo a la clave antigua de un proyecto renombrado
        raise Rechazo(f"En Jira ese proyecto tiene ahora la clave {_limpio(real, 20)}")
    return nombre


def validar(clave: str, repo: str, logs: Path, *, run: Callable, pedir: Callable, env: Mapping[str, str]) -> dict:
    """Datos del alta tal como se guardarían. Lanza Rechazo con el motivo; no escribe nada."""
    if not config_proyecto.CLAVE.fullmatch(clave) or len(clave) > config_proyecto.MAX_CLAVE_LOCAL:
        raise Rechazo("La clave no es válida: de 2 a 20 letras mayúsculas o números, empezando por letra", 400)
    try:
        config_proyecto.leer_locales(logs)  # roto: no se podría guardar, mejor decirlo antes de preguntar
        config, _ = config_proyecto.cargar_con_locales(logs)
    except config_proyecto.ErrorProyecto as e:
        raise Rechazo(f"No se puede añadir: {e}. Corrígelo a mano") from e
    if clave in config.claves:
        raise Rechazo(f"{clave} ya está en la factoría")
    ruta = _carpeta(repo)
    raiz, comun = _git(ruta, run, "--show-toplevel"), _git(ruta, run, "--git-common-dir")
    if raiz is None or comun is None:
        raise Rechazo(f"{ruta} no es un repositorio de git con copia de trabajo")
    if not os.path.samefile(raiz, ruta):
        raise Rechazo(f"Indica la raíz del repo ({_limpio(raiz, MAX_RUTA)}), no una subcarpeta")
    try:
        motor.ruta_worktrees(motor.Proyecto(clave, ruta, ""), env)
    except ValueError as e:
        raise Rechazo(f"No se puede trabajar en la carpeta {_limpio(ruta.name)}: {e}. Su nombre necesita alguna letra "
                      "sin tilde o algún número") from e
    try:
        publicacion = "auto" if config_proyecto.tiene_despliegue(ruta) else "ninguna"
    except (OSError, ValueError) as e:
        raise Rechazo("No se puede leer .github/workflows/ci.yml como texto UTF-8: corrígelo antes") from e
    for otro in motor.construir_proyectos(config, env).values():
        if otro.repo.is_dir() and comun == _git(otro.repo, run, "--git-common-dir"):
            raise Rechazo(f"Ese repo ya es el de {otro.clave}")
    return {"clave": clave, "nombre": _nombre_en_jira(config.sitio, clave, run, pedir, env), "repo": str(ruta),
            "publicacion": publicacion}


def _anadir(clave: str, repo: str, logs: Path, ejecutar: Callable, **red) -> None:
    visto = validar(clave, repo, logs, **red)
    publica = "auto (la que ya tiene el repo)" if visto["publicacion"] == "auto" else "ninguna"
    mensaje = (f"¿Añadir el proyecto {clave} a la factoría?\n\nEn Jira: {visto['nombre']}\nRepo: {visto['repo']}\n"
               f"Publicación: {publica}\n\nSe añade sin marcar: no se atenderá hasta que lo marques en la Oficina.\n"
               "Si no has pulsado tú el botón de la Oficina, cancela.")
    if not acciones_oficina.confirmar("Oficina de agentes", mensaje, ejecutar, BOTON, "añadido"):
        raise Rechazo("Sin confirmar en el Mac: no se ha añadido")
    if validar(clave, repo, logs, **red) != visto:  # pudo cambiar con el diálogo abierto
        raise Rechazo("El repo o el proyecto han cambiado mientras confirmabas: vuelve a intentarlo")
    try:
        config_proyecto.guardar_local(logs, clave, visto["repo"], visto["publicacion"])
    except (OSError, config_proyecto.ErrorProyecto) as e:
        raise Rechazo("No se pudo guardar el proyecto en logs", 500) from e


def alta(clave: str, repo: str, logs: Path, registro: Path, *, ejecutar: Optional[Callable] = None,
         run: Optional[Callable] = None, pedir: Optional[Callable] = None,
         env: Mapping[str, str] = os.environ) -> tuple[int, dict]:
    """Valida, confirma en el Mac, revalida y guarda. Devuelve (código HTTP, respuesta) y lo anota en `registro`."""
    return acciones_oficina._registrada(
        registro, {"accion": "alta_proyecto", "clave": _limpio(clave, 20), "repo": _limpio(repo, MAX_RUTA)},
        f"alta de {_limpio(clave, 20)}",
        lambda: _anadir(clave, repo, logs, ejecutar or motor.sh_resultado, run=run or doctor.ejecutar,
                        pedir=pedir or doctor.pedir_json, env=env),
        "añadido", f"{clave} añadido, sin marcar: no se atiende hasta que lo marques", "no añadido",
        "Algo falló: comprueba si el proyecto sale en la lista")


def pendiente(p, sitio: str, *, run: Optional[Callable] = None, pedir: Optional[Callable] = None,
              env: Mapping[str, str] = os.environ, ahora: Optional[float] = None) -> dict:
    """Qué le falta a un proyecto para que se pueda atender y cómo arreglarlo (doctor.py). Solo lectura."""
    with _cerrojo:  # gh y Jira tardan: dos peticiones a la vez no lo comprueban dos veces
        ahora = time.time() if ahora is None else ahora
        t, datos = _pendientes.get(p.clave, (0.0, None))
        if datos and 0 <= ahora - t < VIGENCIA:
            return datos
        run = run or doctor.ejecutar
        try:
            login, token = doctor.credenciales(run, env)
            res = doctor.comprobar_proyecto(sitio, p, login, token, run=run, pedir=pedir or doctor.pedir_json, env=env)
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise Rechazo("No se pudo comprobar el proyecto: usa scripts/doctor.py --clave " + p.clave, 502) from e
        datos = {"clave": p.clave, "comprobado": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                 "comprobaciones": [{"nombre": n.removeprefix(f"{p.clave}: "), "ok": ok, "arreglo": "" if ok else arreglo}
                                    for n, ok, arreglo in res]}
        _pendientes[p.clave] = (ahora, datos)
        return datos
