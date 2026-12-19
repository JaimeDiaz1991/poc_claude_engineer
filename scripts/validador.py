"""ARQ-94: piezas del validador de aceptación (escenarios reservados, copia limpia y check)."""
import io
import json
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

CONTEXTO = "validacion-aceptacion"
ESTADOS_GITHUB = {"ok": "success", "fallo": "failure", "error": "error"}
MAX_ESCENARIOS = 12
MAX_CAMPO = 600
CAMPOS = ("nombre", "dado", "cuando", "entonces")


def dir_escenarios(logs: Path) -> Path:
    return Path(logs) / "escenarios"


def ruta_escenarios(logs: Path, clave: str) -> Path:
    return dir_escenarios(logs) / f"{clave}.json"


def _acotar_escenarios(escenarios) -> list[dict]:
    if not isinstance(escenarios, list):
        return []
    limpios = [{c: str(e.get(c) or "")[:MAX_CAMPO] for c in CAMPOS} for e in escenarios if isinstance(e, dict)]
    return [e for e in limpios if e["nombre"]][:MAX_ESCENARIOS]


def guardar_escenarios(logs: Path, clave: str, escenarios) -> None:
    limpios = _acotar_escenarios(escenarios)
    ruta = ruta_escenarios(logs, clave)
    if not limpios:  # un refinado sin escenarios no deja los de una spec anterior
        ruta.unlink(missing_ok=True)
    else:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(limpios, ensure_ascii=False, indent=2))


def leer_escenarios(logs: Path, clave: str) -> list[dict]:
    try:
        return _acotar_escenarios(json.loads(ruta_escenarios(logs, clave).read_text()))
    except (OSError, ValueError):
        return []


def preparar_copia(ruta: Path, sha: str, destino: Path = None) -> Path:
    """Árbol del commit sin .git ni notas/: el validador no ve plan, notas ni historial."""
    destino = Path(destino or tempfile.mkdtemp(prefix="validacion-"))
    tar = subprocess.run(["git", "archive", "--format=tar", sha], cwd=ruta, check=True,
                         capture_output=True, timeout=300).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as archivo:
        for m in archivo.getmembers():
            partes = PurePosixPath(m.name).parts
            # Solo ficheros y carpetas normales: un enlace podría apuntar fuera de la copia
            if not (m.isfile() or m.isdir()) or m.name.startswith("/") or ".." in partes:
                continue
            archivo.extract(m, destino)
    shutil.rmtree(destino / "notas", ignore_errors=True)
    return destino


def instalar_dependencias(copia: Path, env: dict, registrar=lambda mensaje: None) -> bool:
    """ARQ-232: la copia sale de git, sin node_modules; sin ellos no se puede comprobar la interfaz ni `npm test`.
    `--ignore-scripts` y `--git=git` (manda sobre su .npmrc): la rama no ejecuta código al instalar. `env` debe venir de una lista de
    variables permitidas, porque npm expande las del entorno desde el .npmrc de la rama. False si no hay lock."""
    if not (copia / "package.json").exists() or not (copia / "package-lock.json").exists():
        return False
    r = subprocess.run(["npm", "ci", "--ignore-scripts", "--git=git", "--prefer-offline", "--no-audit", "--no-fund"],
                       cwd=copia, env=env, capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        # El motivo acaba en un PR público: sin la salida de npm, que incluye rutas del Mac
        registrar(f"npm ci falló al preparar la validación: {(r.stderr or r.stdout)[:1500]}")
        raise RuntimeError(f"no se pudieron instalar las dependencias para validar (npm ci, código {r.returncode})")
    return True


def interpretar(texto: str, esperados=()) -> tuple[str, list[dict], list[dict]]:
    """(estado, fallidos, escenarios). Ante cualquier duda es «error», nunca «ok»."""
    try:
        lista = json.loads(texto)["escenarios"]
        if not lista or not all(isinstance(e, dict) and e.get("nombre") and isinstance(e.get("pasa"), bool)
                                for e in lista):
            raise ValueError("escenarios sin resultado")
    except (ValueError, KeyError, TypeError):
        return "error", [], []
    if set(esperados) - {str(e["nombre"])[:MAX_CAMPO] for e in lista}:
        return "error", [], []
    fallidos = [e for e in lista if not e["pasa"]]
    return ("fallo" if fallidos else "ok"), fallidos, _acotar_escenarios(lista)


def texto_fallidos(fallidos: list[dict]) -> str:
    """Lo único que llega al programador: los escenarios que no pasan."""
    return "\n\n".join(
        f"Escenario: {e.get('nombre')}\nDado {e.get('dado', '')}\nCuando {e.get('cuando', '')}\n"
        f"Entonces {e.get('entonces', '')}\nObservado: {str(e.get('detalle', ''))[:MAX_CAMPO]}"
        for e in fallidos)


def publicar_status(ejecutar, repo: str, sha: str, estado: str, descripcion: str) -> None:
    ejecutar("gh", "api", f"repos/{repo}/statuses/{sha}", "-f", f"context={CONTEXTO}",
             "-f", f"state={ESTADOS_GITHUB[estado]}", "-f", f"description={descripcion[:140]}")
