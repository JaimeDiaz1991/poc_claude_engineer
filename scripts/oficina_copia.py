"""ARQ-373: qué commit sirve la copia instalada de la Oficina, y cómo actualizarla o revertirla.

La copia guarda `instalada.json` (commit, versión, fecha) y `logs/oficina-revisado.json` anota el checkout
revisado más reciente. Solo se sustituyen `scripts`, `oficina` y los `config` sin cambios locales; `logs`
no se toca. Lo puesto a mano queda fijado (`FIJADA`) para que actualizar-runtime.sh no lo pise.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Optional

CARPETAS = ("scripts", "config", "oficina")
PROPIOS = ("scripts/oficina.py", "scripts/oficina-control.py", "oficina/index.html")
MANIFIESTO = "instalada.json"
REVISADO = "logs/oficina-revisado.json"
FIJADA = "FIJADA"
ANTERIOR = ".anterior"
RESPALDO = ".respaldo"


def destino_por_defecto() -> Path:
    return Path(os.environ.get("OFICINA_DESTINO")
                or Path.home() / "Library/Application Support/Oficina de agentes")


def _git(repo: Path, *args: str) -> Optional[bytes]:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    return None if r.returncode else r.stdout


def _json(ruta: Path) -> Optional[dict]:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return datos if isinstance(datos, dict) else None


def _escribir(ruta: Path, texto: str) -> None:
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(texto, encoding="utf-8")
    os.replace(temporal, ruta)


def _numero(version: Optional[str]) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", version or ""))


def _ahora() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def instalada(raiz: Path) -> dict:
    """{commit, version, instalada} de la carpeta `raiz`; None en lo que no se sepa."""
    datos = _json(raiz / MANIFIESTO) or {}
    commit, version, fecha = (v if isinstance(v, str) else None
                              for v in (datos.get(k) for k in ("commit", "version", "instalada")))
    try:
        version = version or (raiz / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    if not commit and (raiz / ".git").exists():  # servida desde un checkout, sin instalar
        commit = (_git(raiz, "rev-parse", "HEAD") or b"").decode().strip() or None
    return {"commit": commit, "version": version.lstrip("v") if version else None, "instalada": fecha}


def estado_copia(raiz: Path, copia: dict) -> dict:
    """Lo que publica /estado.json. `copia` se lee al arrancar: es el código que este proceso sirve."""
    revisado = _json(raiz / REVISADO)
    desfasada = False
    if revisado:
        campo = "commit" if copia["commit"] and revisado.get("commit") else "version"
        otra = str(revisado.get(campo) or "").lstrip("v")
        desfasada = bool(copia[campo] and otra and copia[campo] != otra)
        revisado = {k: v if isinstance(v := revisado.get(k), str) else None
                    for k in ("commit", "version", "revisado")}
    return {**copia, "revisado": revisado, "desfasada": desfasada, "fijada": (raiz / FIJADA).exists()}


def _checkout(origen: Path) -> tuple[Path, str, Optional[str]]:
    origen = origen.expanduser().resolve()
    top = _git(origen, "rev-parse", "--show-toplevel")
    if top is None or Path(top.decode().strip()).resolve() != origen:
        raise RuntimeError(f"{origen} no es la raíz de un checkout de git")
    for f in PROPIOS:
        if _git(origen, "cat-file", "-e", f"HEAD:{f}") is None:
            raise RuntimeError(f"{origen} no es un checkout de la Oficina: falta {f} en HEAD")
    commit = _git(origen, "rev-parse", "HEAD").decode().strip()
    version = (_git(origen, "show", "HEAD:VERSION") or b"").decode().strip().lstrip("v")
    return origen, commit, version or None


def validar_destino(destino: Path) -> Path:
    """Solo se escribe en una copia de la Oficina, propia y que no sea un checkout."""
    if destino.is_symlink() or not destino.is_dir() or destino.stat().st_uid != os.getuid():
        raise RuntimeError(f"{destino} no es una carpeta propia; la primera instalación es manual")
    if (destino / ".git").exists():
        raise RuntimeError(f"{destino} es un checkout de git, no una copia instalada")
    if (destino / RESPALDO).exists():
        raise RuntimeError(f"Quedó a medias un cambio anterior: revisa {destino / RESPALDO}")
    if any((destino / c).is_symlink() for c in CARPETAS) or not all((destino / f).is_file() for f in PROPIOS):
        raise RuntimeError(f"{destino} no parece una copia de la Oficina; no se sobrescribe")
    return destino.resolve()


def revisar(origen: Path, destino: Path, forzar: bool = True) -> dict:
    """Anota `origen` como checkout revisado. Sin `forzar`, no retrocede a una versión anterior."""
    origen, commit, version = _checkout(origen)
    previo = _json(destino / REVISADO) or {}
    if (destino / "logs").is_dir() and (forzar or _numero(version) >= _numero(previo.get("version"))):
        _escribir(destino / REVISADO,
                  json.dumps({"commit": commit, "version": version, "revisado": _ahora()}))
    return {"commit": commit, "version": version}


def _intercambiar(destino: Path, nuevas: Path, nombres: list[str]) -> None:
    """Cambia cada entrada de `destino` por la de `nuevas`; si algo falla, deja todo como estaba."""
    respaldo = destino / RESPALDO
    respaldo.mkdir()
    hechos: list[tuple[Path, Path]] = []
    try:
        for nombre in nombres:
            for origen, final in ((destino / nombre, respaldo / nombre), (nuevas / nombre, destino / nombre)):
                if origen.exists():
                    os.rename(origen, final)
                    hechos.append((origen, final))
    except BaseException:
        for origen, final in reversed(hechos):
            os.rename(final, origen)
        respaldo.rmdir()
        raise
    shutil.rmtree(destino / ANTERIOR, ignore_errors=True)
    os.rename(respaldo, destino / ANTERIOR)


def _preparar(origen: Path, commit: str, destino: Path, nuevas: Path) -> list[str]:
    """Monta en `nuevas` las carpetas de `commit` sobre las actuales; devuelve los config conservados."""
    paquete = _git(origen, "archive", commit, *CARPETAS)
    if paquete is None:
        raise RuntimeError("No se pudieron extraer scripts, config y oficina del checkout")
    ignorar = shutil.ignore_patterns("__pycache__")
    for carpeta in CARPETAS:
        if (destino / carpeta).is_dir():
            shutil.copytree(destino / carpeta, nuevas / carpeta, symlinks=True, ignore=ignorar)
    previo = instalada(destino)["commit"]
    conservados = []
    with tarfile.open(fileobj=io.BytesIO(paquete)) as tar:
        for miembro in tar.getmembers():
            if not miembro.isfile():
                continue
            ruta = Path(miembro.name)
            if ruta.is_absolute() or ".." in ruta.parts or ruta.parts[0] not in CARPETAS:
                raise RuntimeError(f"Ruta inesperada en el paquete: {miembro.name}")
            final = nuevas / ruta
            contenido = tar.extractfile(miembro).read()
            if ruta.parts[0] == "config" and final.exists() and final.read_bytes() != contenido:
                if not previo or _git(origen, "show", f"{previo}:{miembro.name}") != final.read_bytes():
                    conservados.append(miembro.name)
                    continue
            final.parent.mkdir(parents=True, exist_ok=True)
            if final.is_symlink():
                final.unlink()
            final.write_bytes(contenido)
            final.chmod(miembro.mode & 0o777)
    return conservados


def _anotar(destino: Path, commit: Optional[str], version: Optional[str]) -> None:
    _escribir(destino / MANIFIESTO, json.dumps({"commit": commit, "version": version, "instalada": _ahora()}))
    if version:
        _escribir(destino / "VERSION", f"v{version}\n")


def actualizar(origen: Path, destino: Path, seguir_versiones: bool = False) -> dict:
    """Pone la copia en el HEAD de `origen`. {cambiada, commit, version, conservados}."""
    destino = validar_destino(destino)
    origen, commit, version = _checkout(origen)
    if destino == origen or destino in origen.parents or origen in destino.parents:
        raise RuntimeError("El checkout y la copia instalada deben ser carpetas separadas")
    fijada_antes = (destino / FIJADA).exists()
    (destino / FIJADA).touch()  # antes de copiar: que el actualizador automático no se cruce
    cambiada, conservados = instalada(destino)["commit"] != commit, []
    try:
        if cambiada:
            nuevas = destino / ".nueva"
            shutil.rmtree(nuevas, ignore_errors=True)
            try:
                nuevas.mkdir()
                conservados = _preparar(origen, commit, destino, nuevas)
                manifiesto = destino / MANIFIESTO
                if not manifiesto.exists():  # para que revertir recupere los datos de la copia previa
                    _escribir(manifiesto, json.dumps(instalada(destino)))
                _anotar(nuevas, commit, version)
                _intercambiar(destino, nuevas, [*CARPETAS, MANIFIESTO, "VERSION"])
            finally:
                shutil.rmtree(nuevas, ignore_errors=True)
    except BaseException:
        if not fijada_antes:
            (destino / FIJADA).unlink(missing_ok=True)
        raise
    if seguir_versiones:
        (destino / FIJADA).unlink(missing_ok=True)
    revisar(origen, destino, forzar=False)
    return {"cambiada": cambiada, "commit": commit, "version": version, "conservados": conservados}


def revertir(destino: Path) -> dict:
    """Vuelve a los `scripts` y `oficina` anteriores (config y logs se quedan). Repetirlo lo deshace."""
    destino = validar_destino(destino)
    anterior = destino / ANTERIOR
    if not all((anterior / f).is_file() for f in PROPIOS):
        raise RuntimeError("No hay una copia anterior a la que volver")
    previo = instalada(anterior)
    nuevas = destino / ".nueva"
    shutil.rmtree(nuevas, ignore_errors=True)
    shutil.copytree(anterior, nuevas, symlinks=True)
    try:
        _anotar(nuevas, previo["commit"], previo["version"])
        fijada_antes = (destino / FIJADA).exists()
        (destino / FIJADA).touch()
        try:
            _intercambiar(destino, nuevas, ["scripts", "oficina", MANIFIESTO, "VERSION"])
        except BaseException:
            if not fijada_antes:
                (destino / FIJADA).unlink(missing_ok=True)
            raise
    finally:
        shutil.rmtree(nuevas, ignore_errors=True)
    return previo
