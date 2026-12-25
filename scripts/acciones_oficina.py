"""ARQ-339: acciones de una persona desde la Oficina. La primera, aprobar y fusionar un PR en espera.

Base común para las siguientes: comprobar el PR en GitHub, confirmar fuera de la página y dejar registro.
La confirmación es un diálogo nativo del Mac porque los agentes corren en la misma máquina y pueden llamar
a 127.0.0.1: la cabecera X-Oficina frena a otras webs, no a un proceso local.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import despachador as motor
from riesgo import ETIQUETA_HUMANO

CAMPOS = ("number,url,title,state,isDraft,headRefName,headRefOid,baseRefName,isCrossRepository,labels,mergeable,mergeStateStatus,"
          "reviewDecision,reviews,additions,deletions,changedFiles,statusCheckRollup")
CADUCIDAD = 60          # segundos que vale lo consultado en GitHub
ESPERA_DIALOGO = 60     # sin respuesta en este tiempo es que no
BOTON = "Fusionar"
# El texto llega como argumento (argv): nunca se compone AppleScript con datos del PR.
DIALOGO = f"""on run argv
  try
    activate
  end try
  set r to display dialog (item 1 of argv) with title (item 2 of argv) buttons {{"Cancelar", "{BOTON}"}} default button "Cancelar" cancel button "Cancelar" with icon caution giving up after {ESPERA_DIALOGO}
  if gave up of r then return "caducado"
  return button returned of r
end run"""

_accion = threading.Lock()     # una sola acción a la vez: el segundo clic no la repite ni abre otro diálogo
_en_curso = ""
_refresco = threading.Lock()
_cache: dict = {"t": 0.0, "datos": {}}


class Rechazo(Exception):
    """La acción no sigue. `estado` es el código HTTP y el mensaje se enseña tal cual."""

    def __init__(self, mensaje: str, estado: int = 409):
        super().__init__(mensaje)
        self.estado = estado


def _limpio(texto, maximo: int = 200) -> str:
    """Una línea sin caracteres de control ni de dirección: un título no puede falsear el diálogo."""
    texto = " ".join("".join(c if c.isprintable() else " " for c in str(texto or "")).split())
    return texto if len(texto) <= maximo else texto[:maximo - 1] + "…"


def _gh(ejecutar: Callable, repo: Path, *args: str):
    try:
        codigo, salida, error = ejecutar("gh", *args, cwd=repo, timeout=30)
        if codigo == 0:
            return json.loads(salida)
    except (OSError, ValueError) as e:
        raise Rechazo("No se pudo consultar GitHub", 502) from e
    # Un repo sin rulesets (404, o 403 si su plan no las incluye) se rige por config/proyecto.json. Otro 403,
    # como el del límite de uso, no dice qué checks se exigen: no se da por bueno.
    if args[0] == "api" and ("HTTP 404" in error or re.search(r"Upgrade to GitHub .*HTTP 403", error, re.S)):
        return []
    raise Rechazo("No se pudo consultar GitHub", 502)


def _requeridos(ejecutar: Callable, proyecto, url: str) -> tuple:
    reglas = _gh(ejecutar, proyecto.repo, "api", f"repos/{motor.repo_de_url_pr(url)}/rules/branches/main")
    exigidos = motor.checks_requeridos_en_reglas(reglas) - {None}
    return tuple(proyecto.checks) + tuple(sorted(exigidos - set(proyecto.checks)))


_BUCKETS = {"SUCCESS": "pass", "SKIPPED": "skipping", "NEUTRAL": "skipping", "CANCELLED": "cancel",
            "FAILURE": "fail", "ERROR": "fail", "TIMED_OUT": "fail", "ACTION_REQUIRED": "fail",
            "STARTUP_FAILURE": "fail"}


def _checks(pr: dict) -> list[dict]:
    """statusCheckRollup con la forma de `gh pr checks`, que es la que entiende clasificar_checks."""
    lista = []
    for c in pr.get("statusCheckRollup") or []:
        terminado = c.get("status") in (None, "COMPLETED")
        fin = str(c.get("conclusion") or c.get("state") or "").upper() if terminado else ""
        lista.append({"name": c.get("name") or c.get("context"), "workflow": c.get("workflowName") or "",
                      "startedAt": c.get("startedAt") or "", "bucket": _BUCKETS.get(fin, "pending")})
    return lista


def evaluar(pr: dict, clave: str, requeridos) -> tuple[str, str]:
    """(situación, explicación). Solo «listo» se puede fusionar."""
    if pr.get("state") != "OPEN":
        return "cerrado", "El PR ya no está abierto"
    if (pr.get("baseRefName") != "main" or pr.get("isCrossRepository") is not False
            or not str(pr.get("headRefName") or "").startswith(clave + "-")):
        return "ajeno", f"El PR no es de una rama de {clave} contra main en su propio repositorio"
    if ETIQUETA_HUMANO not in _etiquetas(pr):
        return "ajeno", f"El PR no lleva la etiqueta «{ETIQUETA_HUMANO}»"
    if pr.get("isDraft"):
        return "borrador", "El PR es un borrador"
    if pr.get("mergeable") == "CONFLICTING":
        return "conflicto", "En conflicto con main"
    # Con 0 aprobaciones exigidas GitHub puede dejar reviewDecision vacío: también se miran las reviews
    if (pr.get("reviewDecision") == "CHANGES_REQUESTED"
            or motor.cambios_pedidos({**pr, "reviewDecision": "CHANGES_REQUESTED"})):
        return "cambios", "El revisor ha pedido cambios"
    estado, problemas = motor.clasificar_checks(_checks(pr), requeridos)
    nombres = ", ".join(_limpio(c["name"], 60) for c in problemas)
    if estado == "fallo":
        return "rojo", f"Check en rojo: {nombres}"
    if estado != "ok":
        return "comprobando", f"Comprobando: falta {nombres}"
    if pr.get("mergeable") != "MERGEABLE":
        return "comprobando", "Comprobando: GitHub está calculando si hay conflictos"
    if pr.get("mergeStateStatus") in ("BLOCKED", "BEHIND"):  # otra regla de main: no ofrecer lo que GitHub rechazará
        return "bloqueado", "GitHub no permite fusionarlo todavía por las reglas de main"
    return "listo", "Listo para fusionar"


def _etiquetas(pr: dict) -> list[str]:
    return [e.get("name") or "" for e in pr.get("labels") or []]


def _riesgo(pr: dict) -> Optional[str]:
    return next((e[7:] for e in _etiquetas(pr) if e.startswith("riesgo-")), None)


def consultar(proyecto, clave: str, numero: int, ejecutar: Callable) -> dict:
    """El PR tal como está ahora en GitHub, con lo que enseña la página. Lanza Rechazo si no se puede saber."""
    pr = _gh(ejecutar, proyecto.repo, "pr", "view", str(numero), "--json", CAMPOS)
    try:
        if pr["number"] != numero or motor.numero_de_url_pr(pr["url"]) != str(numero):
            raise ValueError("otro PR")
        situacion, texto = evaluar(pr, clave, _requeridos(ejecutar, proyecto, pr["url"]))
        return {"numero": numero, "url": pr["url"], "titulo": _limpio(pr["title"]), "commit": pr["headRefOid"],
                "riesgo": _riesgo(pr), "mas": pr.get("additions"), "menos": pr.get("deletions"),
                "ficheros": pr.get("changedFiles"), "situacion": situacion, "texto": texto}
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise Rechazo("GitHub devolvió un PR que no se entiende", 502) from e


def _refrescar(claves: set, proyectos: dict, ejecutar: Callable) -> None:
    desconocido = {"situacion": "desconocido", "texto": "No se pudo consultar GitHub"}
    datos = {k: desconocido for k in claves}
    try:
        for prefijo in {k.rsplit("-", 1)[0] for k in claves} & set(proyectos):
            p = proyectos[prefijo]
            try:
                abiertos = _gh(ejecutar, p.repo, "pr", "list", "--state", "open", "--limit", "200",
                               "--json", "number,headRefName,labels,isCrossRepository")
            except Rechazo:
                continue
            for k in (k for k in claves if k.rsplit("-", 1)[0] == prefijo):
                suyos = [x["number"] for x in abiertos if str(x.get("headRefName")).startswith(k + "-")
                         and not x.get("isCrossRepository") and ETIQUETA_HUMANO in _etiquetas(x)]
                if not suyos:
                    datos[k] = {"situacion": "ajeno", "texto": f"Sin PR abierto con la etiqueta «{ETIQUETA_HUMANO}»"}
                    continue
                try:
                    datos[k] = consultar(p, k, max(suyos), ejecutar)
                except Rechazo:
                    pass
    finally:
        _cache.update(t=time.time(), datos=datos)
        _refresco.release()


def situacion(claves: set, proyectos: Optional[dict] = None, ejecutar: Optional[Callable] = None) -> dict:
    """Lo último que se sabe de cada PR (None: aún no consultado). Refresca aparte: gh tarda y la página no espera."""
    datos = _cache["datos"]
    if claves and (time.time() - _cache["t"] > CADUCIDAD or claves - set(datos)) and _refresco.acquire(blocking=False):
        threading.Thread(target=_refrescar, daemon=True, args=(
            set(claves), motor.TODOS_LOS_PROYECTOS if proyectos is None else proyectos,
            ejecutar or motor.sh_resultado)).start()
    return {k: datos.get(k) for k in claves}


def confirmar(titulo: str, mensaje: str, ejecutar: Callable) -> bool:
    """Diálogo nativo de macOS. Cancelar, cerrar, no contestar o no poder abrirlo es que no."""
    try:
        codigo, salida, _ = ejecutar("osascript", "-e", DIALOGO, mensaje, titulo, timeout=ESPERA_DIALOGO + 15)
    except OSError as e:
        raise Rechazo("No se pudo abrir la confirmación en el Mac; no se ha fusionado", 503) from e
    return codigo == 0 and salida.strip() == BOTON


def _localizar(proyecto, clave: str, numero: int, ejecutar: Callable) -> tuple[str, int]:
    """Clave y número tomados de GitHub: lo que manda el navegador solo se compara, nunca llega a una orden."""
    for x in _gh(ejecutar, proyecto.repo, "pr", "list", "--state", "open", "--limit", "200",
                 "--json", "number,headRefName"):
        if x["number"] == numero:
            m = re.match(r"([A-Z][A-Z0-9]{1,19}-[0-9]{1,9})-", str(x["headRefName"]))
            if not m or m.group(1) != clave:
                raise Rechazo(f"El PR no es de una rama de {clave}")
            return m.group(1), x["number"]
    raise Rechazo("El PR ya no está abierto")


def _exigir_listo(visto: dict, commit: str) -> None:
    if visto["commit"] != commit:
        raise Rechazo("El PR tiene un commit nuevo desde que lo viste: revísalo y vuelve a intentarlo")
    if visto["situacion"] != "listo":
        raise Rechazo(visto["texto"])


def _fusionar(proyecto, clave: str, numero: int, commit: str, ejecutar: Callable) -> None:
    clave, numero = _localizar(proyecto, clave, numero, ejecutar)
    pr = consultar(proyecto, clave, numero, ejecutar)
    _exigir_listo(pr, commit)
    commit = pr["commit"]
    mensaje = (f"Proyecto {proyecto.clave}: ¿aprobar y fusionar el PR {numero} en main?\n\nTicket: {clave}\n"
               f"Título: {pr['titulo']}\nRiesgo: {_limpio(pr['riesgo'], 20) or 'sin dato'}\nCommit: {commit[:7]}\n\n"
               "Si no has pulsado tú el botón de la Oficina, cancela.")
    if not confirmar("Oficina de agentes", mensaje, ejecutar):
        raise Rechazo("Sin confirmar en el Mac: no se ha fusionado")
    ahora = consultar(proyecto, clave, numero, ejecutar)  # pudo cambiar con el diálogo abierto
    _exigir_listo(ahora, commit)
    if ahora["riesgo"] != pr["riesgo"]:
        raise Rechazo("El riesgo del PR ha cambiado mientras confirmabas: revísalo y vuelve a intentarlo")
    codigo, _, _ = ejecutar("gh", "pr", "merge", pr["url"], "--squash", "--match-head-commit", commit,
                            cwd=proyecto.repo, timeout=60)
    if codigo != 0:
        # Un corte de red puede llegar después de la fusión: manda lo que diga GitHub
        try:
            fin = _gh(ejecutar, proyecto.repo, "pr", "view", str(numero), "--json", "state").get("state")
        except Rechazo as e:
            raise Rechazo("No se sabe si se ha fusionado: comprueba el PR en GitHub", 502) from e
        if fin != "MERGED" and codigo == 124:
            raise Rechazo("GitHub no contestó a tiempo: comprueba allí si se ha fusionado", 502)
        if fin != "MERGED":
            raise Rechazo("GitHub no aceptó la fusión: ábrelo allí para ver el motivo", 502)


def ocupada() -> str:
    """El PR de la acción en curso («ARQ-1, PR 12») o «» si no hay ninguna."""
    return _en_curso if _accion.locked() else ""


def fusionar(clave: str, numero: int, commit: str, registro: Path, proyectos: Optional[dict] = None,
             ejecutar: Optional[Callable] = None) -> tuple[int, dict]:
    """Aprobar es fusionar. Devuelve (código HTTP, respuesta) y anota en `registro` el inicio y el resultado."""
    global _en_curso
    proyecto = (motor.TODOS_LOS_PROYECTOS if proyectos is None else proyectos)[clave.rsplit("-", 1)[0]]

    def anotar(resultado: str) -> None:
        registro.parent.mkdir(parents=True, exist_ok=True)
        with registro.open("a", encoding="utf-8") as libro:
            libro.write(json.dumps({"fecha": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                                    "accion": "fusionar", "clave": clave, "pr": numero, "commit": commit,
                                    "resultado": resultado}, ensure_ascii=False) + "\n")

    try:
        anotar("iniciado")  # antes de actuar: sin registro no se fusiona, y un corte también deja rastro
    except OSError:
        return 500, {"error": "No se puede escribir el registro de acciones; no se ha fusionado"}
    estado, mensaje, resultado = 500, "Algo falló: comprueba el PR en GitHub", "error"
    try:
        if not _accion.acquire(blocking=False):
            raise Rechazo(f"Ya hay una acción en curso ({_en_curso}): contesta a su ventana en el Mac")
        try:
            _en_curso = f"{clave}, PR {numero}"
            _fusionar(proyecto, clave, numero, commit, ejecutar or motor.sh_resultado)
        finally:
            _accion.release()
        estado, resultado = 200, "fusionado"
        mensaje = f"PR {numero} fusionado. {clave} se cerrará en la próxima pasada del despachador"
        _cache.update(t=0.0, datos={k: v for k, v in _cache["datos"].items() if k != clave})
    except Rechazo as e:
        estado, mensaje, resultado = e.estado, str(e), f"no fusionado: {e}"
    except Exception:  # noqa: BLE001 - lo inesperado también queda en el registro y se responde
        pass
    try:
        anotar(resultado)
    except OSError:
        mensaje += ". No se pudo anotar el resultado en el registro"
    return estado, {"mensaje": mensaje} if estado == 200 else {"error": mensaje}
