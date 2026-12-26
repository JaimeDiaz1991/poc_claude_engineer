"""ARQ-94: piezas del validador de aceptación (escenarios reservados, copia limpia y check)."""
import io
import json
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Optional

CONTEXTO = "validacion-aceptacion"
# «pending»: ni superado ni fallido; lo publica como success quien lo compruebe a mano
ESTADOS_GITHUB = {"ok": "success", "fallo": "failure", "error": "error", "sin_comprobar": "pending"}
MAX_ESCENARIOS = 12
MAX_CAMPO = 600
CAMPOS = ("nombre", "dado", "cuando", "entonces")
MARCA_SIN_COMPROBAR = "SIN COMPROBAR:"  # ARQ-350: en el detalle, equivale a `comprobado: false`
MAX_RUTAS_NOTAS = 500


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


def notas_excluidas(ruta: Path, sha: str) -> dict:
    """ARQ-350: rutas (nunca contenido) de los ficheros de notas/ del commit, que `preparar_copia` quita."""
    arbol = subprocess.run(["git", "ls-tree", "-r", "-z", "--full-tree", sha, "--", "notas"], cwd=ruta, check=True,
                           capture_output=True, timeout=300).stdout.decode("utf-8", errors="replace")
    # «modo tipo hash\truta»; solo ficheros normales (100…): ni enlaces ni submódulos
    rutas = [nombre for meta, _, nombre in (e.partition("\t") for e in arbol.split("\0")) if meta.startswith("100")]
    completa = len(rutas) <= MAX_RUTAS_NOTAS
    aviso = "La carpeta notas/ se excluye a propósito de la copia: aquí solo van las rutas del commit."
    if not completa:
        aviso += " Lista recortada: que falte una ruta no prueba que no exista (SIN COMPROBAR)."
    return {"aviso": aviso, "rutas": rutas[:MAX_RUTAS_NOTAS], "lista_completa": completa}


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
    """(estado, fallidos, escenarios). Ante cualquier duda es «error», nunca «ok».
    ARQ-237: `comprobado: false` es «sin comprobar», no un fallo (ver `no_comprobados`)."""
    try:
        lista = json.loads(texto)["escenarios"]
        if not lista or not all(isinstance(e, dict) and e.get("nombre") and isinstance(e.get("pasa"), bool)
                                and isinstance(e.get("comprobado", True), bool) for e in lista):
            raise ValueError("escenarios sin resultado")
    except (ValueError, KeyError, TypeError):
        return "error", [], []
    if set(esperados) - {str(e["nombre"])[:MAX_CAMPO] for e in lista}:
        return "error", [], []
    lista = [con_marca(e) for e in lista]
    fallidos = [e for e in lista if not e["pasa"] and e.get("comprobado") is not False]
    estado = "fallo" if fallidos else "sin_comprobar" if _sin_ejecutar(lista) else "ok"
    return estado, fallidos, _acotar_escenarios(lista)


def con_marca(e: dict) -> dict:
    """ARQ-350: la marca en `detalle` equivale a `comprobado: false` (ARQ-237) y nunca pasa."""
    if str(e.get("detalle") or "").lstrip().upper().startswith(MARCA_SIN_COMPROBAR):
        return {**e, "comprobado": False, "pasa": False}
    return e


def _sin_ejecutar(lista: list[dict]) -> list[dict]:
    return [e for e in lista if e.get("comprobado") is False]


def no_comprobados(texto: str) -> list[dict]:
    """Escenarios que no se pudieron ejecutar, con su motivo en `detalle`. Vacío si el veredicto no vale."""
    if interpretar(texto)[0] == "error":
        return []
    return _sin_ejecutar([con_marca(e) for e in json.loads(texto)["escenarios"]])


def leer_parcial(texto: str) -> Optional[tuple[list[dict], list[dict]]]:
    """ARQ-349: (comprobados, pendientes) de un fichero quizá a medias; None si no es el JSON de escenarios."""
    try:
        lista = [e for e in json.loads(texto)["escenarios"] if isinstance(e, dict) and e.get("nombre")]
    except (ValueError, KeyError, TypeError):
        return None
    lista = [{**e, "nombre": str(e["nombre"])[:MAX_CAMPO]} for e in lista]

    def hecho(e: dict) -> bool:
        return isinstance(e.get("pasa"), bool) and isinstance(e.get("comprobado", True), bool)

    return [con_marca(e) for e in lista if hecho(e)], [e for e in lista if not hecho(e)]


def texto_fallidos(fallidos: list[dict]) -> str:
    """Lo único que llega al programador: los escenarios que no pasan."""
    return "\n\n".join(
        f"Escenario: {e.get('nombre')}\nDado {e.get('dado', '')}\nCuando {e.get('cuando', '')}\n"
        f"Entonces {e.get('entonces', '')}\nObservado: {str(e.get('detalle', ''))[:MAX_CAMPO]}"
        for e in fallidos)


def resumen_fallidos(fallidos: list[dict], limite: int = 3600, etiqueta: str = "observado") -> str:
    """ARQ-311: lo que ven Jira y el PR: nombre del escenario y lo observado (no el escenario entero).
    El reparto del límite recorta lo observado, que siempre conserva un mínimo: nunca se lo come el nombre."""
    visibles = fallidos[:MAX_ESCENARIOS]
    lineas = []
    for e in visibles:
        cabecera = f"- {' '.join(str(e.get('nombre')).split())[:150]}: {etiqueta}: "
        observado = " ".join(str(e.get("detalle") or "sin detalle").split())
        lineas.append(cabecera + observado[:max(120, limite // len(visibles) - len(cabecera))])
    return "\n".join(lineas)


# --- ARQ-311: reintentos tras un fallo de validación (estado local, no va al repo) -----------
def ruta_reintento(logs: Path, clave: str) -> Path:
    return Path(logs) / "reintentos-validacion" / f"{clave}.json"


def leer_reintento(logs: Path, clave: str) -> Optional[dict]:
    try:
        datos = json.loads(ruta_reintento(logs, clave).read_text())
    except (OSError, ValueError):
        return None
    validos = isinstance(datos, dict) and datos.get("url_pr") and datos.get("rama")
    return datos if validos else None


def guardar_reintento(logs: Path, clave: str, datos: dict) -> None:
    ruta = ruta_reintento(logs, clave)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2))


def borrar_reintento(logs: Path, clave: str) -> None:
    ruta_reintento(logs, clave).unlink(missing_ok=True)


def claves_con_reintento(logs: Path) -> list[str]:
    return sorted(r.stem for r in (Path(logs) / "reintentos-validacion").glob("*.json"))


def publicar_status(ejecutar, repo: str, sha: str, estado: str, descripcion: str) -> None:
    ejecutar("gh", "api", f"repos/{repo}/statuses/{sha}", "-f", f"context={CONTEXTO}",
             "-f", f"state={ESTADOS_GITHUB[estado]}", "-f", f"description={descripcion[:140]}")
