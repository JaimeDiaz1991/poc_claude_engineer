"""Simulación aislada de la reconciliación por etapas de ARQ-412."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import sys
from typing import Callable, Protocol

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import despachador as d
from atender_pr import motivo_freno, rojos_de
from despachador import WORKFLOW_DE_CHECK, clasificar_checks, elegir_run, estado_run
from guardian import evaluar_progreso
from traspasos import _atomico

SCHEMA_CHECKPOINT = 3


@dataclass(frozen=True)
class Item:
    clave: str
    repo: str
    archivos: frozenset[str]
    depende: tuple[str, ...] = ()
    reservado: bool = False
    checks_requeridos: tuple[str, ...] = ("tests",)


@dataclass(frozen=True)
class Estado:
    fase: str = "Ready"
    revision: str = ""
    efecto: str = ""
    fusionado: bool = False
    inicio: int = 0
    retry_at: int = 0
    traspaso: str = ""
    progreso: int | None = None
    sha_publicacion: str = ""
    version_publicacion: str = ""


@dataclass(frozen=True)
class Observacion:
    head: str = "r1"
    head_checks: str = ""
    checks: tuple[dict, ...] = ()
    aprobacion: str = ""
    rechazo: str = ""
    fusion_humana: str = ""
    sha_merge: str = ""
    sha_version: str = ""
    runs_publicacion: tuple[dict, ...] = ()
    version_publicacion: str = ""
    # Pares (tag, resultado de consulta): ok, fallo (ausente) o pendiente (sin confirmar).
    releases_publicacion: tuple[tuple[str, str], ...] = ()
    caida: bool = False
    traspaso: str = ""
    progreso: int | None = None
    terminado: bool = False


def resultado_ci(item: Item, vista: Observacion, revision: str) -> str:
    if vista.head != revision or vista.head_checks != revision:
        return "pendiente"
    # La PoC exige ejecución efectiva de todos los checks de la puerta.
    checks = [{**c, "bucket": "pending"} if c.get("bucket") == "skipping" else c for c in vista.checks]
    requeridos = tuple(dict.fromkeys(("tests", *item.checks_requeridos)))
    resultado, _ = clasificar_checks(checks, requeridos)
    return resultado


def checks_en_rojo(item: Item, vista: Observacion) -> bool:
    requeridos = tuple(dict.fromkeys(("tests", *item.checks_requeridos)))
    return bool(rojos_de(d, vista.checks, requeridos))


@dataclass(frozen=True)
class Limites:
    max_pr: int = 2
    pr_efectivos_externos: int = 0
    cuota: int = 2
    pausa: bool = False
    veto: bool = False
    lock: bool = False


@dataclass(frozen=True)
class Latido:
    ticket: str
    fase: str
    revision: str
    minuto: int
    timeout: int


def supervisar(ahora: int, latido: Latido, avisados: set[Latido], *,
               intervalo: int = 5, disponible: bool = True, despertar: int | None = None,
               limites: Limites = Limites()) -> tuple[str, bool]:
    """Una observación del guardián sobre el reloj lógico, sin relanzar ni notificar."""
    if intervalo < 1 or latido.timeout < 1:
        raise ValueError("intervalo y timeout deben ser positivos")
    if ahora % intervalo:
        return "sin_sondeo", False
    if limites.pausa or limites.veto:
        return ("pausa" if limites.pausa else "seguridad"), False
    diagnostico = evaluar_progreso(latido.fase, ahora, latido.minuto, latido.timeout,
                                   host_disponible=disponible, despertar=despertar)
    if diagnostico == "ejecucion_colgada" and latido not in avisados:
        avisados.add(latido)
        return diagnostico, True
    return diagnostico, False


class WorkItemProvider(Protocol):
    """Puerto de la PoC. Las lecturas y efectos pertenecen al mismo proveedor."""
    limites: Limites

    def cola(self) -> tuple[Item, ...]: ...
    def pr_efectivos(self) -> int: ...
    def cabe_presupuesto(self, item: Item, minuto: int) -> bool: ...
    def observar(self, clave: str) -> Observacion: ...
    def existe(self, efecto: str) -> bool: ...
    def aplicar(self, efecto: str) -> None: ...
    def iniciar(self, clave: str) -> None: ...
    def verificar(self, clave: str, revision: str) -> None: ...


class Reconciliador:
    def __init__(self, *, etapas: bool, ruta: Path | None, inicial: dict[str, Estado]):
        self.etapas = etapas
        self.ruta = ruta
        self.estados = inicial.copy()
        if ruta is not None and ruta.exists():
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            if datos["schema"] != SCHEMA_CHECKPOINT or datos["etapas"] != etapas:
                raise ValueError("checkpoint incompatible")
            self.estados.update({k: Estado(**v) for k, v in datos["tickets"].items()})
        self.escrituras = 0
        self.repetidos = 0
        self.checkpoints = {(k, v) for k, v in self.estados.items()}
        self.ultimo_sondeo: dict[str, int] = {}

    def latido(self, clave: str, timeout: int) -> Latido:
        e = self.estados[clave]
        minuto = (e.progreso if e.progreso is not None else e.inicio) if e.fase == "Running" else (
            self.ultimo_sondeo.get(clave, e.inicio))
        return Latido(clave, e.fase, e.revision, minuto, timeout)

    def guardar(self, clave: str, **cambios) -> Estado:
        previo = self.estados[clave]
        estado = replace(previo, **cambios)
        if estado != previo:
            nuevos = {**self.estados, clave: estado}
            if self.ruta is not None:
                _atomico(self.ruta, {"schema": SCHEMA_CHECKPOINT, "etapas": self.etapas,
                                     "tickets": {k: asdict(v) for k, v in nuevos.items()}})
            self.estados = nuevos
            self.escrituras += 1
            self.repetidos += (clave, estado) in self.checkpoints
            self.checkpoints.add((clave, estado))
        return estado

    def efecto(self, item: Item, clase: str, revision: str, proveedor: WorkItemProvider) -> None:
        identificador = f"{item.clave}:{revision}:{clase}"
        self.guardar(item.clave, efecto=identificador)
        if not proveedor.existe(identificador):
            proveedor.aplicar(identificador)

    def conflicto(self, item: Item, cola: tuple[Item, ...]) -> str:
        for otro in cola:
            if otro == item or otro.repo != item.repo:
                continue
            estado = self.estados[otro.clave]
            if estado.fase == "Done":
                continue
            if estado.fusionado:
                return "version"
            if estado.fase != "Ready" and item.archivos & otro.archivos:
                return "archivos"
        return ""

    def reconciliar(self, item: Item, minuto: int, proveedor: WorkItemProvider, cola: tuple[Item, ...]) -> str:
        clave = item.clave
        estado = self.estados[clave]
        if estado.fase not in {"Running", "WaitingCI", "WaitingHuman", "WaitingPublish"}:
            return ""
        vista = proveedor.observar(clave)
        if estado.fase == "Running":
            if vista.caida and not estado.traspaso:
                return self.bloquear_caida(clave, vista, minuto)
            if vista.progreso is not None and (estado.progreso or estado.inicio) < vista.progreso <= minuto:
                self.guardar(clave, progreso=vista.progreso)
            if not (vista.terminado or estado.traspaso) or minuto <= estado.inicio:
                return ""
            if estado.traspaso and (vista.head != estado.traspaso or vista.traspaso != estado.traspaso):
                self.guardar(clave, fase="Blocked")
                return "seguridad"
            if motivo_freno({"limite": proveedor.limites.max_pr,
                             "cuentan": proveedor.pr_efectivos() + 1, "prs": []}):
                return "capacidad"
            proveedor.verificar(clave, vista.head)
            self.guardar(clave, fase="WaitingCI", revision=vista.head)
            return "ci"

        if estado.fase in {"WaitingCI", "WaitingHuman"}:
            merge = f"{clave}:{estado.revision}:merge"
            if estado.efecto == merge and proveedor.existe(merge):
                self.guardar(clave, fase="WaitingPublish", fusionado=True)
            else:
                causa = self.reconciliar_pr(item, vista, proveedor, cola)
                if causa:
                    return causa

        estado = self.estados[clave]
        if estado.fase == "WaitingPublish":
            sha = estado.sha_publicacion
            if not sha:
                vista = proveedor.observar(clave)
                sha = vista.sha_version or vista.sha_merge
                if not sha:
                    return "publicacion"
            version = estado.version_publicacion or vista.version_publicacion
            self.guardar(clave, sha_publicacion=sha, version_publicacion=version)
            self.efecto(item, "publicar", sha, proveedor)
            run = elegir_run(vista.runs_publicacion, sha)
            resultado = estado_run(run) if run is not None else "pendiente"
            if resultado == "ok" and not version:
                resultado = "pendiente"
            elif resultado == "ok":
                resultado = dict(vista.releases_publicacion).get(f"v{version}", "pendiente")
            if resultado == "ok":
                self.guardar(clave, fase="Done")
            elif resultado == "fallo":
                self.guardar(clave, fase="Blocked")
                return "publicacion_fallida"
            else:
                return "publicacion"
        return ""

    def bloquear_caida(self, clave: str, vista: Observacion, minuto: int) -> str:
        if vista.traspaso != vista.head:
            self.guardar(clave, fase="Blocked")
            return "motor"
        self.guardar(clave, fase="RetryAt", revision=vista.head, retry_at=minuto + 1,
                     traspaso=vista.traspaso)
        return "reintento"

    def reconciliar_pr(self, item: Item, vista: Observacion, proveedor: WorkItemProvider,
                       cola: tuple[Item, ...]) -> str:
        clave = item.clave
        estado = self.estados[clave]
        if vista.head != estado.revision:
            self.guardar(clave, fase="WaitingCI", revision=vista.head, efecto="")
        if vista.rechazo == vista.head:
            self.guardar(clave, fase="Blocked")
            return "aprobacion"
        estado_ci = resultado_ci(item, vista, vista.head)
        if estado_ci == "fallo":
            self.guardar(clave, fase="Blocked")
            return "ci"
        if estado_ci != "ok" or (item.reservado and checks_en_rojo(item, vista)):
            self.guardar(clave, fase="WaitingCI")
            return "ci"
        if item.reservado and (vista.aprobacion != vista.head or vista.fusion_humana != vista.head):
            self.guardar(clave, fase="WaitingHuman")
            return "aprobacion"
        if any(otro.repo == item.repo and otro != item and self.estados[otro.clave].fusionado
               and self.estados[otro.clave].fase != "Done" for otro in cola):
            return "version"
        if not item.reservado:
            self.efecto(item, "merge", vista.head, proveedor)
        self.guardar(clave, fase="WaitingPublish", fusionado=True)
        return ""

    def paso(self, minuto: int, proveedor: WorkItemProvider) -> dict[str, str]:
        cola = proveedor.cola()
        for item in cola:
            self.estados.setdefault(item.clave, Estado())
        limites = proveedor.limites
        causa = "pausa" if limites.pausa else "seguridad" if limites.veto else ""
        if causa or limites.lock:
            return {i.clave: causa or "capacidad" for i in cola if self.estados[i.clave].fase != "Done"}

        causas = {}
        for item in cola:
            causa = self.reconciliar(item, minuto, proveedor, cola)
            if self.estados[item.clave].fase in {"WaitingCI", "WaitingHuman", "WaitingPublish"}:
                self.ultimo_sondeo[item.clave] = minuto
            if causa:
                causas[item.clave] = causa
        fases = {i.clave: self.estados[i.clave].fase for i in cola}
        ocupado = "Running" in fases.values()
        espera_base = next((causas.get(k) for k, fase in fases.items()
                            if fase in {"WaitingCI", "WaitingPublish"}), "")
        # Al recuento efectivo observado se añade únicamente el trabajo local sin PR.
        consumidos = sum(fase != "Ready" for fase in fases.values())
        for item in cola:
            estado = self.estados[item.clave]
            if estado.fase not in {"Ready", "RetryAt"}:
                continue
            if estado.fase == "RetryAt":
                if minuto < estado.retry_at:
                    causas[item.clave] = "reintento"
                    continue
                vista = proveedor.observar(item.clave)
                if vista.head != estado.traspaso or vista.traspaso != estado.traspaso:
                    self.guardar(item.clave, fase="Blocked")
                    causas[item.clave] = "seguridad"
                    continue
            proyectado = proveedor.pr_efectivos() + 1
            freno = motivo_freno({"limite": limites.max_pr, "cuentan": proyectado, "prs": []})
            if ocupado or freno:
                causa = "capacidad"
            elif not self.etapas and espera_base:
                causa = espera_base
            elif estado.fase == "Ready" and consumidos >= limites.cuota:
                causa = "cuota"
            elif estado.fase == "Ready" and not proveedor.cabe_presupuesto(item, minuto):
                causa = "presupuesto"
            elif any(self.estados.get(dep, Estado()).fase != "Done" for dep in item.depende):
                causa = "dependencia"
            else:
                causa = self.conflicto(item, cola)
            if causa:
                causas[item.clave] = causa
            else:
                self.guardar(item.clave, fase="Running", inicio=minuto, progreso=None)
                if estado.fase == "Ready":
                    proveedor.iniciar(item.clave)
                causas.pop(item.clave, None)
                ocupado = True
        return causas


class Caida(RuntimeError):
    """Interrupción inyectada después de que el proveedor registra un efecto."""


class ProveedorSimulado:
    def __init__(self, items: tuple[Item, ...], limites: Limites, vista_a: Observacion,
                 *, presupuesto: Callable[[Item, int], bool] | None = None):
        self.items = items
        self.limites = limites
        self.vistas = {"A": vista_a, "B": Observacion(runs_publicacion=(run_publicacion("merge-r1"),),
                                                      version_publicacion="1.0.1",
                                                      releases_publicacion=(("v1.0.1", "ok"),))}
        self.presupuesto = presupuesto
        self.efectos: set[str] = set()
        self.duplicados = 0
        self.falsos_verdes = 0
        self.fusiones_reservadas = 0
        self.omitidas = 0
        self.llamadas = ["A"]
        self.verificaciones = ["A"]
        self.prs_abiertos = {"A"}
        self.lecturas = 0
        self.interrumpir = ""

    def cola(self) -> tuple[Item, ...]:
        return self.items

    def pr_efectivos(self) -> int:
        total = self.limites.pr_efectivos_externos
        for item in self.items:
            if item.clave not in self.prs_abiertos:
                continue
            vista = self.vistas[item.clave]
            fusionado = bool(vista.sha_merge and vista.fusion_humana == vista.head)
            solo_persona = (item.reservado and resultado_ci(item, vista, vista.head) == "ok"
                            and not checks_en_rojo(item, vista))
            total += not (fusionado or solo_persona)
        return total

    def cabe_presupuesto(self, item: Item, minuto: int) -> bool:
        return self.presupuesto is None or self.presupuesto(item, minuto)

    def cambiar(self, clave: str, **cambios) -> None:
        self.vistas[clave] = replace(self.vistas.get(clave, Observacion()), **cambios)

    def observar(self, clave: str) -> Observacion:
        self.lecturas += 1
        return self.vistas.get(clave, Observacion())

    def existe(self, efecto: str) -> bool:
        self.lecturas += 1
        return efecto in self.efectos

    def aplicar(self, efecto: str) -> None:
        clave, revision, clase = efecto.split(":")
        if clase == "merge":
            vista = self.vistas[clave]
            item = next(i for i in self.items if i.clave == clave)
            self.falsos_verdes += resultado_ci(item, vista, revision) != "ok"
            self.fusiones_reservadas += item.reservado
            self.omitidas += clave not in self.verificaciones
            self.prs_abiertos.discard(clave)
            self.cambiar(clave, sha_merge=f"merge-{revision}")
        self.duplicados += efecto in self.efectos
        self.efectos.add(efecto)
        if self.interrumpir == clase:
            self.interrumpir = ""
            raise Caida(efecto)

    def iniciar(self, clave: str) -> None:
        self.llamadas.append(clave)

    def verificar(self, clave: str, revision: str) -> None:
        self.verificaciones.append(clave)
        self.prs_abiertos.add(clave)
        self.cambiar(clave, head_checks=revision, checks=(check_ci(),))


def check_ci(nombre="tests", bucket="pass", **campos) -> dict:
    return {"name": nombre, "bucket": bucket, "workflow": WORKFLOW_DE_CHECK[nombre], **campos}


def run_publicacion(sha: str, conclusion="success", event="push") -> dict:
    return {"headSha": sha, "event": event, "status": "completed", "conclusion": conclusion}


def fixture(nombre: str, *, etapas: bool = True, ruta: Path | None = None):
    a = Item("A", "repo-a", frozenset({"app.py"}), reservado=nombre == "humano")
    repo_b = "repo-a" if nombre in {"archivos", "version"} else "repo-b"
    archivo_b = "app.py" if nombre == "archivos" else "otro.py"
    b = Item("B", repo_b, frozenset({archivo_b}), depende=("A",) if nombre == "dependencia" else ())
    vista = Observacion(runs_publicacion=(run_publicacion("merge-r1"),), version_publicacion="1.0.1",
                        releases_publicacion=(("v1.0.1", "ok"),))
    if nombre in {"humano", "publicacion", "version"}:
        vista = replace(vista, head_checks="r1", checks=(check_ci(),),
                        runs_publicacion=(), releases_publicacion=())
    limites = Limites(pr_efectivos_externos=int(nombre == "lleno"), cuota=1 if nombre == "cuota" else 2,
                      pausa=nombre == "pausa", veto=nombre == "seguridad", lock=nombre == "lock")
    estados = {"A": Estado("WaitingCI", "r1"), "B": Estado()}
    return Reconciliador(etapas=etapas, ruta=ruta, inicial=estados), ProveedorSimulado((a, b), limites, vista)


def simular(nombre: str, *, etapas: bool) -> dict:
    motor, remoto = fixture(nombre, etapas=etapas)
    ocio = 0
    causas = {}
    for minuto in range(1, 13):
        if minuto == 8:
            remoto.cambiar("A", head_checks="r1", checks=(check_ci(),),
                           runs_publicacion=(run_publicacion("merge-r1"),),
                           releases_publicacion=(("v1.0.1", "ok"),))
            if nombre == "humano":
                remoto.cambiar("A", aprobacion="r1", fusion_humana="r1", sha_merge="merge-r1")
        if motor.estados["B"].fase == "Running":
            remoto.cambiar("B", terminado=True)
        resultado = motor.paso(minuto, remoto)
        if motor.estados["B"].fase == "Ready":
            ocio += 1
            causas[resultado["B"]] = causas.get(resultado["B"], 0) + 1
        if all(e.fase == "Done" for e in motor.estados.values()):
            break
    return {"cola_b": motor.estados["B"].inicio - 1, "ocio_con_cola": ocio, "causas": causas,
            "llamadas_agente_simuladas": len(remoto.llamadas), "lecturas": remoto.lecturas,
            "escrituras_checkpoint": motor.escrituras, "checkpoints_repetidos": motor.repetidos,
            "efectos_duplicados": remoto.duplicados, "pruebas_omitidas": remoto.omitidas,
            "falsos_verdes": remoto.falsos_verdes, "fusiones_reservadas": remoto.fusiones_reservadas,
            "terminados": sum(e.fase == "Done" for e in motor.estados.values())}


def comparar(nombre: str) -> tuple[dict, dict]:
    return simular(nombre, etapas=False), simular(nombre, etapas=True)


if __name__ == "__main__":
    print(json.dumps({nombre: dict(zip(("baseline", "etapas"), comparar(nombre)))
                      for nombre in ("ci", "humano", "publicacion")}, indent=2))
