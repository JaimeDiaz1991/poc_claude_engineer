"""Registro versionado de contexto entre fases de una ejecución (ARQ-201)."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
FASES = ("iniciada", "planificada", "implementada", "revisada", "completada")
TRANSICIONES = {"iniciada": {"planificada"}, "planificada": {"implementada"},
                "implementada": {"revisada"}, "revisada": {"implementada", "completada"},
                "completada": set()}
_TICKET = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
_EJECUCION = re.compile(r"^[a-f0-9-]{16,64}$")


class ErrorRegistro(ValueError):
    """El registro no existe, está corrupto o no pertenece a este checkout."""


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


class AlmacenEjecuciones:
    """Registros aislados por ticket y ejecución dentro de LOGS/ejecuciones."""

    def __init__(self, logs: Path):
        self.raiz = Path(logs) / "ejecuciones"

    def ruta(self, ticket: str, execution_id: str) -> Path:
        if not _TICKET.fullmatch(ticket) or not _EJECUCION.fullmatch(execution_id):
            raise ErrorRegistro("ticket o execution_id inválido")
        return self.raiz / ticket / execution_id

    def iniciar(self, ticket: str, branch: str, worktree: str, execution_id: str | None = None) -> dict:
        import uuid
        execution_id = execution_id or str(uuid.uuid4())
        registro = {"schema_version": SCHEMA_VERSION, "execution_id": execution_id,
                    "ticket": ticket, "branch": branch, "worktree": str(Path(worktree).resolve()),
                    "phase": "iniciada", "plan": None, "findings": None,
                    "updated_at": datetime.now(timezone.utc).isoformat()}
        carpeta = self.ruta(ticket, execution_id)
        _atomico(carpeta / "estado.json", registro)
        _atomico(self.raiz / ticket / "incompleta.json", {"execution_id": execution_id})
        return registro

    def guardar(self, registro: dict, phase: str, *, plan: str | None = None,
                findings: str | None = None) -> dict:
        if phase not in FASES:
            raise ErrorRegistro(f"fase desconocida: {phase}")
        nuevo = {**registro, "phase": phase, "updated_at": datetime.now(timezone.utc).isoformat()}
        fase_anterior = registro.get("phase", "iniciada")
        if phase != fase_anterior and phase not in TRANSICIONES.get(fase_anterior, set()):
            raise ErrorRegistro(f"transición de fase inválida: {registro.get('phase')} → {phase}")
        if plan is not None:
            nuevo["plan"] = plan
        if findings is not None:
            nuevo["findings"] = findings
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
        if (registro.get("schema_version") != SCHEMA_VERSION or registro.get("ticket") != ticket
                or registro.get("execution_id") != execution_id or registro.get("branch") != branch
                or Path(registro.get("worktree", "")).resolve() != Path(worktree).resolve()
                or registro.get("phase") not in FASES):
            raise ErrorRegistro(f"registro incompatible con ticket/rama/worktree actuales: {path}")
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
               findings_path: Path | None = None) -> dict:
    """Confirma una fase desde los contenidos escritos por el agente bajo LOGS."""
    estado_path = Path(estado_path)
    try:
        estado = json.loads(estado_path.read_text(encoding="utf-8"))
        almacen = AlmacenEjecuciones(estado_path.parents[3])
        plan = Path(plan_path).read_text(encoding="utf-8") if plan_path else None
        findings = Path(findings_path).read_text(encoding="utf-8") if findings_path else None
        actualizado = almacen.guardar(estado, phase, plan=plan, findings=findings)
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ErrorRegistro(f"no se pudo confirmar {phase} en {estado_path}: {e}") from e
    return actualizado


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[0] != "checkpoint":
        print("Uso: traspasos.py checkpoint ESTADO FASE [--plan ARCHIVO] [--findings ARCHIVO]", file=sys.stderr)
        return 2
    estado_path, phase = Path(argv[1]), argv[2]
    args = argv[3:]
    plan = findings = None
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
        else:
            print(f"Opción desconocida: {flag}", file=sys.stderr)
            return 2
    try:
        checkpoint(estado_path, phase, plan, findings)
    except ErrorRegistro as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
