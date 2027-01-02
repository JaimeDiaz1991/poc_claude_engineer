"""Registro versionado de contexto entre fases de una ejecución (ARQ-201)."""
from __future__ import annotations

import json
import os
import re
import sys
import subprocess
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

SCHEMA_VERSION = 2
GIT_EXECUTABLE = shutil.which("git") or "/usr/bin/git"
FASES = ("iniciada", "planificada", "implementada", "revisada", "completada")
TRANSICIONES = {"iniciada": {"planificada"}, "planificada": {"implementada"},
                "implementada": {"revisada"}, "revisada": {"implementada", "completada"},
                "completada": set()}
_TICKET = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
_EJECUCION = re.compile(r"^[a-f0-9-]{16,64}$")


class ErrorRegistro(ValueError):
    """El registro no existe, está corrupto o no pertenece a este checkout."""


def _lista_texto(valor: Any, campo: str) -> list[str]:
    if not isinstance(valor, list) or any(not isinstance(item, str) or not item.strip()
                                          or len(item) > 300 for item in valor):
        raise ErrorRegistro(f"{campo} debe ser una lista de textos breves")
    if len(valor) > 100:
        raise ErrorRegistro(f"{campo} excede el máximo de elementos")
    patron_secreto = re.compile(r"(?i)(?:api[_-]?key|token|password|secret|authorization)\s*[:=]\s*\S+|bearer\s+\S+")
    if any(patron_secreto.search(item) for item in valor):
        raise ErrorRegistro(f"{campo} no puede contener credenciales")
    return [item.strip() for item in valor]


def _evidencia(valor: Any) -> dict:
    if not isinstance(valor, dict) or set(valor) != {"tests", "pending"}:
        raise ErrorRegistro("evidencia debe contener solo tests y pending")
    tests = valor["tests"]
    if not isinstance(tests, list) or len(tests) > 100:
        raise ErrorRegistro("tests debe ser una lista breve")
    normalizados = []
    for prueba in tests:
        if (not isinstance(prueba, dict) or set(prueba) != {"name", "status"}
                or not isinstance(prueba["name"], str) or not prueba["name"].strip()
                or len(prueba["name"]) > 300
                or not isinstance(prueba["status"], str)
                or prueba["status"] not in {"passed", "failed", "not_run"}):
            raise ErrorRegistro("cada test debe tener name y status válido")
        _lista_texto([prueba["name"]], "tests.name")
        normalizados.append({"name": prueba["name"].strip(), "status": prueba["status"]})
    return {"tests": normalizados, "pending": _lista_texto(valor["pending"], "pending")}


def _git_output(args: list[str]) -> str:
    proceso = subprocess.Popen(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        stdout, stderr = proceso.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        proceso.kill()
        proceso.communicate()
        raise
    if proceso.returncode:
        raise subprocess.CalledProcessError(proceso.returncode, args, stdout, stderr)
    return stdout


def _snapshot_git(worktree: str) -> tuple[str | None, list[str], str | None]:
    try:
        git = [GIT_EXECUTABLE, "-C", worktree]
        revision = _git_output([*git, "rev-parse", "HEAD"]).strip()
        if not re.fullmatch(r"[a-fA-F0-9]{40,64}", revision):
            raise ErrorRegistro("git devolvió una revisión no válida")
        estado = _git_output([*git, "status", "--short", "--untracked-files=all", "-z"])
        cambios = []
        entradas = estado.split("\0")
        indice = 0
        while indice < len(entradas):
            entrada = entradas[indice]
            indice += 1
            if not entrada:
                break
            ruta = entrada[3:] if len(entrada) >= 4 else ""
            if ruta and ruta not in cambios:
                cambios.append(ruta)
            if ("R" in entrada[:2] or "C" in entrada[:2]) and indice < len(entradas):
                original = entradas[indice]
                indice += 1
                if original and original not in cambios:
                    cambios.append(original)
        return revision, cambios[:1000], None
    except (OSError, subprocess.SubprocessError, ErrorRegistro):
        return None, [], "no se pudo leer revisión o cambios de Git"


def _leer_artefacto(path: Path | None, carpeta: Path) -> str | None:
    if path is None:
        return None
    ruta = Path(path).resolve()
    if not ruta.is_relative_to(carpeta.resolve()):
        raise ErrorRegistro("los artefactos del checkpoint deben quedar dentro de su ejecución en logs")
    texto = ruta.read_text(encoding="utf-8")
    if len(texto) > MAX_TRASPASO:
        raise ErrorRegistro("el artefacto del checkpoint excede el tamaño permitido")
    if _CREDENCIAL.search(texto):
        raise ErrorRegistro("el artefacto del checkpoint no puede contener credenciales")
    return texto


def _atomico(path: Path, datos: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, nombre = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(nombre, path)
    finally:
        try:
            os.unlink(nombre)
        except FileNotFoundError:
            pass


def registrar_apartamiento(ruta: Path, evidencia: dict) -> bool:
    """Guarda la última evidencia del conflicto y devuelve si cambió."""
    try:
        if json.loads(ruta.read_text(encoding="utf-8")) == evidencia:
            return False
    except (FileNotFoundError, ValueError):
        pass
    _atomico(ruta, evidencia)
    return True


CONTRATO_TRASPASOS = 1
MAX_TRASPASO = 200_000
DESCRIPCION_CONTRATO = ("Contrato de traspaso: el plan no puede estar vacío; la última línea de los hallazgos es solo "
                        "el veredicto (`APROBADO`, `CAMBIOS NECESARIOS` o `BLOQUEADO`), sin otro veredicto antes.")
_CREDENCIAL = re.compile(r"(?i)(?:api[_-]?key|token|password|secret|authorization)\s*[:=]\s*\S+|bearer\s+\S+")


def veredicto_revisor(texto: str) -> Optional[str]:
    """La última línea debe contener el único veredicto, sin señales contradictorias."""
    estados = {"OK": "APROBADO", "APROBADO": "APROBADO", "BLOQUEADO": "BLOQUEADO",
               "CAMBIOS": "CAMBIOS NECESARIOS", "CAMBIOS NECESARIOS": "CAMBIOS NECESARIOS"}
    lineas = [linea.strip().strip("*`").strip().upper() for linea in texto.splitlines() if linea.strip()]
    if lineas and re.match(r"[-*\s]*SKILLS USADAS\b", lineas[-1]):  # los modelos locales la ponen tras el veredicto
        lineas.pop()
    if not lineas:
        return None
    ultima = re.sub(r"^(?:\[OK\]\s*)?\W*VEREDICTO(?:\s+FINAL)?\W*:\W*", "", lineas[-1]).rstrip("*`. ")
    if ultima not in estados:
        return None
    final = estados[ultima]
    previo = "\n".join(lineas[:-1]).translate(str.maketrans("", "", "*_\x60\"'"))
    declaracion = (r"(?m)^[\s>#•+{-]*(?:\d+[.)]\s*)?(?:(?:VEREDICTO|ESTADO|RESULTADO)\s*:\s*)?"
                   r"(?:OK|APROBADO|CAMBIOS(?: NECESARIOS)?|BLOQUEADO|RECHAZADO)(?:$|\s*[:.!;,—–-])")
    if re.search(declaracion, previo):
        return None
    if final == "APROBADO" and re.search(
            r"\[GRAVE\]|\b(?:NO\s+APROBADO|CAMBIOS\s+NECESARIOS)\b"
            r"|\b(?:VEREDICTO|ESTADO|RESULTADO)\s*:\s*(?:CAMBIOS|BLOQUEADO|RECHAZADO)\b", previo):
        return None
    return final


def validar_traspaso(tipo: str, texto: Any) -> None:
    """Contrato común de `plan` y `hallazgos` para Claude y OpenCode (ARQ-189)."""
    if tipo not in ("plan", "hallazgos"):
        raise ErrorRegistro(f"tipo de traspaso desconocido: {tipo}")
    if not isinstance(texto, str) or not texto.strip():
        raise ErrorRegistro(f"contrato de {tipo}: el contenido está vacío")
    if len(texto) > MAX_TRASPASO:
        raise ErrorRegistro(f"contrato de {tipo}: excede el tamaño permitido")
    if _CREDENCIAL.search(texto):
        raise ErrorRegistro(f"contrato de {tipo}: no puede contener credenciales")
    if tipo == "hallazgos" and veredicto_revisor(texto) is None:
        raise ErrorRegistro("contrato de hallazgos: la última línea debe ser el único veredicto "
                            "(APROBADO, CAMBIOS NECESARIOS o BLOQUEADO)")


class AlmacenEjecuciones:
    """Registros aislados por ticket y ejecución dentro de LOGS/ejecuciones."""

    def __init__(self, logs: Path):
        self.raiz = Path(logs) / "ejecuciones"

    def ruta(self, ticket: str, execution_id: str) -> Path:
        if not _TICKET.fullmatch(ticket) or not _EJECUCION.fullmatch(execution_id):
            raise ErrorRegistro("ticket o execution_id inválido")
        return self.raiz / ticket / execution_id

    def iniciar(self, ticket: str, branch: str, worktree: str, execution_id: str | None = None, *,
                motor: str | None = None) -> dict:
        import uuid
        execution_id = execution_id or str(uuid.uuid4())
        registro = {"schema_version": SCHEMA_VERSION, "execution_id": execution_id,
                    "ticket": ticket, "branch": branch, "worktree": str(Path(worktree).resolve()),
                    "phase": "iniciada", "plan": None, "findings": None,
                    "git_revision": None, "git_snapshot_error": None,
                    "changes": [], "tests": [], "pending": [],
                    "updated_at": datetime.now(timezone.utc).isoformat()}
        if motor is not None:
            registro["motor"] = motor
        carpeta = self.ruta(ticket, execution_id)
        _atomico(carpeta / "estado.json", registro)
        _atomico(self.raiz / ticket / "incompleta.json", {"execution_id": execution_id})
        return registro

    def guardar(self, registro: dict, phase: str, *, plan: str | None = None,
                findings: str | None = None, evidencia: dict | None = None,
                exigir_git: bool = False, validar: bool = False) -> dict:
        if phase not in FASES:
            raise ErrorRegistro(f"fase desconocida: {phase}")
        nuevo = {"git_revision": None, "git_snapshot_error": None,
                 "changes": [], "tests": [], "pending": [],
                 **registro, "schema_version": SCHEMA_VERSION, "phase": phase,
                 "updated_at": datetime.now(timezone.utc).isoformat()}
        fase_anterior = registro.get("phase", "iniciada")
        if phase != fase_anterior and phase not in TRANSICIONES.get(fase_anterior, set()):
            raise ErrorRegistro(f"transición de fase inválida: {registro.get('phase')} → {phase}")
        if validar:
            for tipo, texto in (("plan", plan), ("hallazgos", findings)):
                if texto is not None:
                    validar_traspaso(tipo, texto)
            if phase == "completada" and veredicto_revisor(
                    (findings if findings is not None else nuevo.get("findings")) or "") != "APROBADO":
                # Los registros anteriores al contrato se completan como antes (salvo CAMBIOS NECESARIOS, abajo)
                if registro.get("contrato"):
                    raise ErrorRegistro("contrato de hallazgos: solo se completa con veredicto APROBADO")
            if fase_anterior == "iniciada":
                nuevo["contrato"] = CONTRATO_TRASPASOS
        if phase == "completada" and veredicto_revisor(
                (findings if findings is not None else nuevo.get("findings")) or "") == "CAMBIOS NECESARIOS":
            raise ErrorRegistro("no se puede completar: los hallazgos dicen CAMBIOS NECESARIOS")
        if plan is not None:
            nuevo["plan"] = plan
        if findings is not None:
            nuevo["findings"] = findings
        revision, cambios, error_git = _snapshot_git(nuevo["worktree"])
        if exigir_git and error_git:
            raise ErrorRegistro(error_git)
        nuevo["git_revision"], nuevo["changes"], nuevo["git_snapshot_error"] = revision, cambios, error_git
        if evidencia is not None:
            datos = _evidencia(evidencia)
            nuevo["tests"], nuevo["pending"] = datos["tests"], datos["pending"]
        else:
            if not nuevo["tests"]:
                nuevo["tests"] = [{"name": "suite del proyecto", "status": "not_run"}]
            if not nuevo["pending"]:
                nuevo["pending"] = {
                    "planificada": ["implementación", "pruebas", "revisión"],
                    "implementada": ["pruebas", "revisión"],
                    "revisada": ["CI/PR"],
                    "completada": ["CI/PR"],
                }.get(phase, [])
        if phase in ("planificada", "implementada", "revisada", "completada") and not nuevo.get("plan"):
            raise ErrorRegistro(f"falta el plan para la fase {phase}")
        if phase in ("revisada",) and nuevo.get("findings") is None:
            raise ErrorRegistro("falta findings para la fase revisada")
        carpeta = self.ruta(nuevo["ticket"], nuevo["execution_id"])
        _atomico(carpeta / "estado.json", nuevo)
        if phase == "completada":
            (carpeta.parent / "incompleta.json").unlink(missing_ok=True)
        return nuevo

    def reanudar(self, ticket: str, branch: str, worktree: str) -> dict:
        puntero = self.raiz / ticket / "incompleta.json"
        if not puntero.exists():
            raise ErrorRegistro(f"no hay ejecución incompleta para {ticket}; inspecciona {puntero}")
        try:
            execution_id = json.loads(puntero.read_text(encoding="utf-8"))["execution_id"]
            registro = self.leer(ticket, execution_id, branch, worktree)
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise ErrorRegistro(f"registro de ejecución corrupto: {puntero}; diagnóstico: {e}") from e
        return registro

    def leer(self, ticket: str, execution_id: str, branch: str, worktree: str) -> dict:
        path = self.ruta(ticket, execution_id) / "estado.json"
        try:
            registro = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as e:
            raise ErrorRegistro(f"registro corrupto o ausente: {path}: {e}") from e
        if (registro.get("schema_version") not in (1, SCHEMA_VERSION) or registro.get("ticket") != ticket
                or registro.get("execution_id") != execution_id or registro.get("branch") != branch
                or Path(registro.get("worktree", "")).resolve() != Path(worktree).resolve()
                or registro.get("phase") not in FASES):
            raise ErrorRegistro(f"registro incompatible con ticket/rama/worktree actuales: {path}")
        if registro.get("schema_version") == 1:
            registro = {**registro, "schema_version": SCHEMA_VERSION, "git_revision": None,
                        "git_snapshot_error": "registro previo sin evidencia Git", "changes": [],
                        "tests": [], "pending": []}
        if registro.get("contrato"):
            if registro["phase"] != "iniciada":
                validar_traspaso("plan", registro.get("plan"))
            # Antes de la revisión, `findings` puede traer comentarios externos del PR
            if registro["phase"] in ("revisada", "completada"):
                validar_traspaso("hallazgos", registro.get("findings"))
        return registro

    def purgar_completadas(self, dias: int = 30, ahora: datetime | None = None) -> int:
        """Elimina solo ejecuciones completadas cuyo updated_at supera la retención."""
        from datetime import timedelta
        ahora = ahora or datetime.now(timezone.utc)
        limite = ahora - timedelta(days=dias)
        borradas = 0
        if not self.raiz.exists():
            return 0
        for archivo in self.raiz.glob("*/*/estado.json"):
            try:
                datos = json.loads(archivo.read_text(encoding="utf-8"))
                fecha = datetime.fromisoformat(datos["updated_at"])
                if datos.get("phase") == "completada" and fecha < limite:
                    import shutil
                    shutil.rmtree(archivo.parent)
                    borradas += 1
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return borradas


def checkpoint(estado_path: Path, phase: str, plan_path: Path | None = None,
               findings_path: Path | None = None, evidence_path: Path | None = None) -> dict:
    """Confirma una fase desde los contenidos escritos por el agente bajo LOGS."""
    estado_path = Path(estado_path)
    try:
        estado = json.loads(estado_path.read_text(encoding="utf-8"))
        almacen = AlmacenEjecuciones(estado_path.parents[3])
        carpeta = estado_path.parent
        plan = _leer_artefacto(Path(plan_path) if plan_path else None, carpeta)
        findings = _leer_artefacto(Path(findings_path) if findings_path else None, carpeta)
        evidence = _leer_artefacto(Path(evidence_path) if evidence_path else None, carpeta)
        evidencia = json.loads(evidence) if evidence is not None else None
        actualizado = almacen.guardar(estado, phase, plan=plan, findings=findings,
                                      evidencia=evidencia, exigir_git=evidencia is not None,
                                      validar=True)
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ErrorRegistro(f"no se pudo confirmar {phase} en {estado_path}: {e}") from e
    return actualizado


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[0] != "checkpoint":
        print("Uso: traspasos.py checkpoint ESTADO FASE [--plan ARCHIVO] [--findings ARCHIVO]", file=sys.stderr)
        return 2
    estado_path, phase = Path(argv[1]), argv[2]
    args = argv[3:]
    plan = findings = evidence = None
    while args:
        flag, *args = args
        if not args:
            print(f"Falta ruta tras {flag}", file=sys.stderr)
            return 2
        value, args = args[0], args[1:]
        if flag == "--plan":
            plan = Path(value)
        elif flag == "--findings":
            findings = Path(value)
        elif flag == "--evidence":
            evidence = Path(value)
        else:
            print(f"Opción desconocida: {flag}", file=sys.stderr)
            return 2
    try:
        checkpoint(estado_path, phase, plan, findings, evidence)
    except ErrorRegistro as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
