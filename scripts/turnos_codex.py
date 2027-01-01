"""ARQ-408: registro de cada turno de corrección de Codex, para atribuir los cambios que deje sin commit.

Codex no puede hacer commit. Si un turno se corta (límite de uso, red), sus cambios se quedan en el worktree y el
intento siguiente debe saber si son suyos. El despachador anota aquí, fuera del alcance del sandbox, desde qué commit
limpio partió el turno, cómo acabó y el árbol Git exacto que dejó. Solo lee y escribe; decide quien llama."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

# Cortado desde fuera, o acabado con «ok» y caído antes del commit. Lo demás no se recupera
RECUPERABLES = ("interrumpido", "terminado")
# Sus hallazgos los vuelven a comprobar las puertas anteriores al PR. Los de una revisión de PR, no
ORIGENES = ("tests", "validación", "tope", "integración con main")
SIN_REGISTRO = "sin_registro"

_NOMBRES_SENSIBLES = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\.(?!example$|sample$|template$)[^/]*)?|\.dev\.vars(?:\.(?!example$)[^/]*)?|\.netrc|\.npmrc|"
    r"id_(?:rsa|dsa|ecdsa|ed25519)|[^/]+\.(?:pem|key|p12|pfx|keystore))$")
_VALORES_SENSIBLES = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:ATATT|gh[pousr]_|github_pat_|sk-ant-|xox[baprs]-|AKIA|AIza)[\w=+/.-]{12,}")


def _ruta(logs: Path, clave: str) -> Path:
    return Path(logs) / "turnos-codex" / f"{clave}.json"


def _git(ruta: Path, *args: str, indice: Optional[Path] = None) -> str:
    entorno = {**os.environ, "GIT_INDEX_FILE": str(indice)} if indice else None
    p = subprocess.run(["git", *args], cwd=ruta, env=entorno, capture_output=True, text=True, errors="replace",
                       timeout=120, check=False)
    if p.returncode:
        raise RuntimeError(f"Falló `git {args[0]}` (código {p.returncode}): {p.stderr.strip()[:300]}")
    return p.stdout


def leer(logs: Path, clave: str) -> Optional[dict]:
    try:
        datos = json.loads(_ruta(logs, clave).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return datos if isinstance(datos, dict) else None


def guardar(logs: Path, clave: str, datos: dict) -> None:
    destino = _ruta(logs, clave)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    temporal.replace(destino)


def borrar(logs: Path, clave: str) -> None:
    _ruta(logs, clave).unlink(missing_ok=True)


def huella_puntero(puntero: bytes) -> str:
    return hashlib.sha256(puntero).hexdigest()


def arbol(ruta: Path) -> str:
    """SHA del árbol con todo lo que entraría en el commit. No toca el índice del worktree."""
    with tempfile.TemporaryDirectory() as tmp:
        indice = Path(tmp) / "index"
        _git(ruta, "read-tree", "HEAD", indice=indice)
        _git(ruta, "add", "-A", indice=indice)
        return _git(ruta, "write-tree", indice=indice).strip()


def abrir(logs: Path, clave: str, *, rama: str, worktree: Path, base: str, puntero: bytes, vuelta: int,
          origen: str) -> None:
    guardar(logs, clave, {"ticket": clave, "rama": rama, "worktree": str(Path(worktree).resolve()), "base": base,
                          "puntero": huella_puntero(puntero), "vuelta": vuelta, "origen": origen,
                          "estado": "en_curso", "arbol": None})


def motivo_no_recuperable(turno: Optional[dict], *, clave: str, rama: str, worktree: Path, base: str,
                          arbol_actual: str) -> str:
    """Por qué no se puede atribuir el árbol al turno; "" si coincide todo."""
    if not turno or turno.get("estado") == SIN_REGISTRO:
        return "no hay registro del turno de Codex que los dejó"
    estado = turno.get("estado")
    if estado == "bloqueado":
        return "Codex dio el trabajo por incompleto en ese turno"
    if estado not in RECUPERABLES:
        return f"el turno de Codex no acabó de forma comprobable (estado: {estado})"
    if turno.get("origen") not in ORIGENES:
        return f"el turno corregía otra puerta ({turno.get('origen')}) y sus hallazgos no se vuelven a comprobar aquí"
    if (turno.get("ticket"), turno.get("rama"), turno.get("worktree")) != (clave, rama, str(Path(worktree).resolve())):
        return "el registro del turno es de otro ticket, rama o worktree"
    if turno.get("base") != base:
        return "la rama ha cambiado de commit desde ese turno"
    if not turno.get("arbol") or turno["arbol"] != arbol_actual:
        return "los ficheros han cambiado después de ese turno"
    return ""


def ficheros_con_secretos(ruta: Path, base: str, arbol_actual: str) -> list[str]:
    """Ficheros que no deben entrar en un commit automático. Devuelve rutas, nunca valores."""
    opciones = ("--no-ext-diff", "--no-textconv", "--no-renames", "--diff-filter=d")
    nombres = [n for n in _git(ruta, "diff", *opciones, "--name-only", "-z", base, arbol_actual).split("\0") if n]
    malos = []
    for nombre in nombres:
        sensible = _NOMBRES_SENSIBLES.search(nombre)
        if not sensible:
            diff = _git(ruta, "--literal-pathspecs", "diff", *opciones, "--text", "-U0", base, arbol_actual, "--", nombre)
            sensible = any(x.startswith("+") and _VALORES_SENSIBLES.search(x) for x in diff.splitlines())
        if sensible:
            malos.append(nombre)
    return malos


def rescatar(ruta: Path, rama: str, arbol_actual: str) -> str:
    """Copia el árbol en una rama local `rescate/` sin tocar el worktree. El mismo árbol da siempre la misma rama."""
    destino = f"rescate/{rama}-wip-{arbol_actual[:12]}"
    if not _git(ruta, "branch", "--list", destino).strip():
        sha = _git(ruta, "commit-tree", arbol_actual, "-p", "HEAD", "-m", "rescate: trabajo sin commit").strip()
        _git(ruta, "branch", destino, sha)
    return destino
