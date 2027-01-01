"""ARQ-339: acciones de una persona desde la Oficina: aprobar y fusionar un PR en espera y, desde ARQ-342,
aprobar especificaciones y responder decisiones.

Base común para las siguientes: comprobar el PR en GitHub, confirmar fuera de la página y dejar registro.
La confirmación es un diálogo nativo del Mac porque los agentes corren en la misma máquina y pueden llamar
a 127.0.0.1: la cabecera X-Oficina frena a otras webs, no a un proceso local.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import threading
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional

import despachador as motor
import atender_pr
import ordenes_pr
import resolutor
from riesgo import ETIQUETA_HUMANO

CAMPOS = ("number,url,title,state,isDraft,headRefName,headRefOid,baseRefName,isCrossRepository,labels,mergeable,mergeStateStatus,"
          "reviewDecision,reviews,additions,deletions,changedFiles,statusCheckRollup")
CADUCIDAD = 60          # segundos que vale lo consultado en GitHub
ESPERA_DIALOGO = 60     # sin respuesta en este tiempo es que no
BOTON = "Fusionar"
BOTON_RELANZAR = "Relanzar"
MARCA_PUBLICACION = "⚠️ El código ya está en main"  # lo escribe despachador.bloquear
MARCA_INDICACION = "🧑 Indicación para el agente (desde la Oficina):"
MAX_INDICACION = 1000
MAX_ORDEN = 2000
ORDENES_PR = ("cambios", "rechazar")
_PETICION = ordenes_pr.PETICION_OFICINA
RUN_FALLIDO = {"failure", "cancelled", "timed_out", "startup_failure"}
MAX_NOTA = 500
ETIQUETA_DECISION, ETIQUETA_DECIDIDO = "decision", "decidido"
# El texto llega como argumento (argv): nunca se compone AppleScript con datos del PR.
def _dialogo(boton: str) -> str:
    """AppleScript del diálogo; `boton` es siempre un literal del código."""
    return f"""on run argv
  try
    activate
  end try
  set r to display dialog (item 1 of argv) with title (item 2 of argv) buttons {{"Cancelar", "{boton}"}} default button "Cancelar" cancel button "Cancelar" with icon caution giving up after {ESPERA_DIALOGO}
  if gave up of r then return "caducado"
  return button returned of r
end run"""


DIALOGO = _dialogo(BOTON)

_accion = threading.Lock()     # una sola acción a la vez: el segundo clic no la repite ni abre otro diálogo
_en_curso = ""
_refresco = threading.Lock()
_cache: dict = {"t": 0.0, "datos": {}}
_rechazos: dict[str, tuple[int, Optional[float]]] = {}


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


def _comentarios(proyecto, url: str, ejecutar: Callable) -> list[dict]:
    try:
        return ordenes_pr.de_autorizados(
            ordenes_pr.leer_comentarios(motor, proyecto, url, ejecutar), motor.cargar_config().cuentas_revision)
    except (OSError, RuntimeError, ValueError) as e:
        raise Rechazo("No se pudieron consultar las órdenes en GitHub", 502) from e


def _ordenes_oficina(comentarios: list[dict]) -> dict[str, tuple[int, str]]:
    """Petición → (ID de GitHub, estado). ARQ-338 identifica sus acuses por el ID."""
    ordenes, acuses, terminadas = {}, set(), set()
    for c in comentarios:
        cuerpo = (c.get("body") or "").rstrip()
        if ordenes_pr.MARCA in cuerpo:
            acuses.update(map(int, re.findall(r"<!-- (?:recibida|pendiente):(\d+) -->", cuerpo)))
            terminadas.update(map(int, re.findall(r"<!-- orden:(\d+) -->", cuerpo)))
        elif marca := ordenes_pr.MARCA_OFICINA.search(cuerpo):
            if ordenes_pr.ORDEN.fullmatch(cuerpo.partition("\n")[0].rstrip()):
                ordenes[marca[1]] = c["id"]
    return {p: (i, "terminada" if i in terminadas else "recogida" if i in acuses else "pedida")
            for p, i in ordenes.items()}


def _bloqueo_orden(ordenes: dict) -> bool:
    """Solo mientras está «pedida»: el despachador puede consumir una orden ya recogida sin publicar su marca
    final (límite de uso tras el push, pasada interrumpida, respuesta fallida) y el PR quedaría bloqueado."""
    return any(estado == "pedida" for _, estado in ordenes.values())


def _datos_orden(ordenes: dict) -> dict:
    if not ordenes:
        return {}
    peticion, (_, estado) = max(ordenes.items(), key=lambda entrada: entrada[1][0])
    return {"orden": estado, "peticion": peticion, "orden_bloquea": _bloqueo_orden(ordenes)}


def _es_pr_del_motor(pr: dict, proyecto, clave: str) -> bool:
    return (atender_pr.clave_propia(pr, proyecto.clave) == clave
            and pr.get("isCrossRepository") is False and ETIQUETA_HUMANO in _etiquetas(pr))


def rechazos_en_seguimiento() -> set:
    ahora = time.time()
    return {clave for clave, (_, hasta) in _rechazos.copy().items() if hasta is None or hasta > ahora}


def consultar(proyecto, clave: str, numero: int, ejecutar: Callable) -> dict:
    """El PR tal como está ahora en GitHub, con lo que enseña la página. Lanza Rechazo si no se puede saber."""
    pr = _gh(ejecutar, proyecto.repo, "pr", "view", str(numero), "--json", CAMPOS + ",body")
    try:
        if pr["number"] != numero or motor.numero_de_url_pr(pr["url"]) != str(numero):
            raise ValueError("otro PR")
        situacion, texto = evaluar(pr, clave, _requeridos(ejecutar, proyecto, pr["url"]) if pr["state"] == "OPEN" else ())
        orden = {}
        if _es_pr_del_motor(pr, proyecto, clave):
            try:
                orden = {"ordenable": situacion not in ("cerrado", "ajeno"),
                         **_datos_orden(_ordenes_oficina(_comentarios(proyecto, pr["url"], ejecutar)))}
            except Rechazo:
                orden = {"orden": "desconocida", "orden_bloquea": True}
        return {"numero": numero, "url": pr["url"], "titulo": _limpio(pr["title"]), "commit": pr["headRefOid"],
                "riesgo": _riesgo(pr), "mas": pr.get("additions"), "menos": pr.get("deletions"),
                "ficheros": pr.get("changedFiles"), "situacion": situacion, "texto": texto, **orden}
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
                seguimiento = _rechazos.get(k)
                if seguimiento and seguimiento[1] is not None and seguimiento[1] <= time.time():
                    seguimiento = None
                if not suyos and not seguimiento:
                    datos[k] = {"situacion": "ajeno", "texto": f"Sin PR abierto con la etiqueta «{ETIQUETA_HUMANO}»"}
                    continue
                try:
                    datos[k] = consultar(p, k, max(suyos) if suyos else seguimiento[0], ejecutar)
                    if seguimiento and datos[k]["situacion"] == "cerrado" and seguimiento[1] is None:
                        _rechazos[k] = (seguimiento[0], time.time() + 120)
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


def confirmar(titulo: str, mensaje: str, ejecutar: Callable, boton: str = BOTON,
              hecho: str = "hecho nada") -> bool:
    """Diálogo nativo de macOS. Cancelar, cerrar, no contestar o no poder abrirlo es que no."""
    try:
        codigo, salida, _ = ejecutar("osascript", "-e", _dialogo(boton), mensaje, titulo, timeout=ESPERA_DIALOGO + 15)
    except OSError as e:
        raise Rechazo(f"No se pudo abrir la confirmación en el Mac; no se ha {hecho}", 503) from e
    return codigo == 0 and unicodedata.normalize("NFC", salida.strip()) == boton  # «Añadir» lleva eñe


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
    if visto.get("orden_bloquea"):
        raise Rechazo("Hay una orden en trámite o no se pudo consultar su estado en GitHub")


def _fusionar(proyecto, clave: str, numero: int, commit: str, ejecutar: Callable) -> None:
    clave, numero = _localizar(proyecto, clave, numero, ejecutar)
    pr = consultar(proyecto, clave, numero, ejecutar)
    _exigir_listo(pr, commit)
    commit = pr["commit"]
    mensaje = (f"Proyecto {proyecto.clave}: ¿aprobar y fusionar el PR {numero} en main?\n\nTicket: {clave}\n"
               f"Título: {pr['titulo']}\nRiesgo: {_limpio(pr['riesgo'], 20) or 'sin dato'}\nCommit: {commit[:7]}\n\n"
               + ("La factoría recogió una orden sobre este PR: si está haciendo cambios, quedarán fuera.\n\n"
                  if pr.get("orden") == "recogida" else "")
               + "Si no has pulsado tú el botón de la Oficina, cancela.")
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


@contextmanager
def sin_acciones(motivo: str):
    """Espera a la acción en curso y no deja empezar otra mientras dure el bloque."""
    global _en_curso
    with _accion:
        _en_curso = motivo
        yield


def _anotar(registro: Path, datos: dict, resultado: str) -> None:
    registro.parent.mkdir(parents=True, exist_ok=True)
    with registro.open("a", encoding="utf-8") as libro:
        libro.write(json.dumps({"fecha": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                                **datos, "resultado": resultado}, ensure_ascii=False) + "\n")


def _registrada(registro: Path, datos: dict, en_curso: str, hacer: Callable, hecho: str, mensaje_ok: str,
                negado: str, fallo: str) -> tuple[int, dict]:
    """Una acción a la vez, con su inicio y su resultado en el registro. Devuelve (código HTTP, respuesta)."""
    global _en_curso
    try:
        _anotar(registro, datos, "iniciado")  # antes de actuar: sin registro no se hace, y un corte deja rastro
    except OSError:
        return 500, {"error": f"No se puede escribir el registro de acciones; {negado}"}
    estado, mensaje, resultado = 500, fallo, "error"
    tomado = _accion.acquire(blocking=False)
    try:
        try:
            if not tomado:
                raise Rechazo(f"Ya hay una acción en curso ({_en_curso}): contesta a su ventana en el Mac")
            _en_curso = en_curso
            hacer()
            estado, mensaje, resultado = 200, mensaje_ok, hecho
        except Rechazo as e:
            estado, mensaje, resultado = e.estado, str(e), f"{negado}: {e}"
        except Exception:  # noqa: BLE001 - lo inesperado también queda en el registro y se responde
            pass
        try:
            _anotar(registro, datos, resultado)
        except OSError:
            mensaje += ". No se pudo anotar el resultado en el registro"
    finally:
        if tomado:  # al final: un reinicio no puede colarse antes de anotar el resultado
            _accion.release()
    return estado, {"mensaje": mensaje} if estado == 200 else {"error": mensaje}


def fusionar(clave: str, numero: int, commit: str, registro: Path, proyectos: Optional[dict] = None,
             ejecutar: Optional[Callable] = None) -> tuple[int, dict]:
    """Aprobar es fusionar. Devuelve (código HTTP, respuesta) y anota en `registro` el inicio y el resultado."""
    proyecto = (motor.TODOS_LOS_PROYECTOS if proyectos is None else proyectos)[clave.rsplit("-", 1)[0]]
    estado, res = _registrada(
        registro, {"accion": "fusionar", "clave": clave, "pr": numero, "commit": commit}, f"{clave}, PR {numero}",
        lambda: _fusionar(proyecto, clave, numero, commit, ejecutar or motor.sh_resultado), "fusionado",
        f"PR {numero} fusionado. {clave} se cerrará en la próxima pasada del despachador", "no fusionado",
        "Algo falló: comprueba el PR en GitHub")
    if estado == 200:
        _cache.update(t=0.0, datos={k: v for k, v in _cache["datos"].items() if k != clave})
    return estado, res


def _pr_para_orden(proyecto, clave: str, numero: int, commit: str, repo: str, ejecutar: Callable) -> dict:
    pr = _gh(ejecutar, proyecto.repo, "pr", "view", str(numero), "--json",
             "number,url,title,state,headRefName,headRefOid,baseRefName,isCrossRepository,labels,body")
    if pr.get("number") != numero or pr.get("url", "").casefold() != f"https://github.com/{repo}/pull/{numero}".casefold():
        raise Rechazo("El PR no pertenece al repositorio del proyecto")
    if pr.get("state") != "OPEN":
        raise Rechazo("El PR ya no está abierto")
    if not _es_pr_del_motor(pr, proyecto, clave):
        raise Rechazo(f"El PR no está a la espera de revisión humana para {clave}")
    if pr.get("headRefOid") != commit:
        raise Rechazo("El PR tiene un commit nuevo desde que lo viste: revísalo y vuelve a intentarlo")
    return pr


def texto_orden_valido(texto) -> bool:
    return (isinstance(texto, str) and len(texto) <= MAX_ORDEN
            and bool(texto.strip()) and not re.search(r"[\x00\ud800-\udfff]", texto))


def _publicar_orden(proyecto, clave, numero, commit, accion, texto, peticion, ejecutar):
    repo = _gh(ejecutar, proyecto.repo, "repo", "view", "--json", "nameWithOwner").get("nameWithOwner")
    if not isinstance(repo, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo, re.ASCII):
        raise Rechazo("No se pudo identificar el repositorio del proyecto", 502)
    pr = _pr_para_orden(proyecto, clave, numero, commit, repo, ejecutar)
    usuario = _gh(ejecutar, proyecto.repo, "api", "user")
    login = usuario.get("login") if isinstance(usuario, dict) else None
    if not ordenes_pr.de_autorizados([{"user": login}], motor.cargar_config().cuentas_revision):
        raise Rechazo("La cuenta de GitHub no está autorizada para enviar órdenes al despachador")

    def comprobar() -> bool:
        ordenes = _ordenes_oficina(_comentarios(proyecto, pr["url"], ejecutar))
        if peticion in ordenes:
            return False  # un reintento de la misma petición conserva su comentario
        if _bloqueo_orden(ordenes):
            raise Rechazo("Ya hay una orden en trámite en este PR")
        return True

    if not comprobar():
        return
    if accion == "rechazar":
        mensaje = (f"Proyecto {proyecto.clave}: ¿rechazar el PR {numero}?\n\nTicket: {clave}\n"
                   f"Título: {_limpio(pr['title'])}\nCommit: {commit[:7]}\nMotivo: {_limpio(texto, MAX_ORDEN)}\n\n"
                   "El motivo se publica en GitHub. Si no has pulsado tú el botón de la Oficina, cancela.")
        if not confirmar("Oficina de agentes", mensaje, ejecutar, "Rechazar", "enviado la orden"):
            raise Rechazo("Sin confirmar en el Mac: no se ha enviado la orden")
        if not comprobar():
            return
    _pr_para_orden(proyecto, clave, numero, commit, repo, ejecutar)
    # Los comentarios HTML del usuario se muestran como texto y no pueden suplantar marcas del protocolo.
    literal = texto.strip().replace("\r\n", "\n").replace("\r", "\n").replace("<!--", "&lt;!--")
    cuerpo = f"/{accion} {literal}\n\nCommit visto: `{commit}`\n\n<!-- oficina:{peticion} -->"
    codigo, _, _ = ejecutar("gh", "api", "--method", "POST", f"repos/{repo}/issues/{numero}/comments",
                            "--input", "-", cwd=proyecto.repo, timeout=30, entrada=json.dumps({"body": cuerpo}))
    if codigo != 0:
        raise Rechazo("No se pudo confirmar la publicación del comentario en GitHub. Comprueba el PR o reintenta", 502)


def pedir_orden(accion: str, clave: str, numero: int, commit: str, texto: str, peticion: str, registro: Path,
                proyectos: Optional[dict] = None, ejecutar: Optional[Callable] = None) -> tuple[int, dict]:
    if accion not in ORDENES_PR or not texto_orden_valido(texto) or not _PETICION.fullmatch(peticion):
        return 400, {"error": "Escribe un texto de entre 1 y 2.000 caracteres"}
    proyecto = (motor.TODOS_LOS_PROYECTOS if proyectos is None else proyectos).get(clave.rsplit("-", 1)[0])
    if proyecto is None:
        return 400, {"error": "El proyecto no está configurado"}
    estado, res = _registrada(
        registro, {"accion": accion, "clave": clave, "pr": numero, "commit": commit, "peticion": peticion},
        f"{clave}, PR {numero}",
        lambda: _publicar_orden(proyecto, clave, numero, commit, accion, texto, peticion, ejecutar or motor.sh_resultado),
        "pedido", "Orden enviada a GitHub. La factoría la atenderá en una próxima pasada",
        "orden sin confirmar", "No se pudo enviar la orden. Comprueba el PR en GitHub")
    if estado == 200:
        if accion == "rechazar":
            _rechazos[clave] = (numero, None)
        _cache.update(t=0.0, datos=_cache["datos"])
    return estado, res


# --- ARQ-342: especificaciones por aprobar y decisiones ----------------------------------------

_RE_TITULO = re.compile(r"^\s*(?:#{1,6}\s*|h[1-6]\.\s*)?\*{0,2}DECISI[ÓO]N\*{0,2}\s*:?\s*$", re.I)
_RE_ENCABEZADO = re.compile(r"^\s*(?:#{1,6}\s|h[1-6]\.\s)")
_RE_OPCION = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+(.*\S)\s*$")
_ILEGIBLE = "\x00"   # marca lo que no se sabe representar: esa sección no ofrece botones
_RE_RECOMENDADA = re.compile(r"\s*\((?:opción\s+)?recomendada\)\s*\.?$", re.I)


def _plano(nodo) -> str:
    """Descripción de Jira como texto: en ADF conserva las viñetas y marca los encabezados."""
    if isinstance(nodo, str):
        return nodo
    if not isinstance(nodo, dict):
        return ""
    if nodo.get("type") == "text":
        return nodo.get("text", "")
    if nodo.get("type") == "hardBreak":
        return "\n"
    tipo, attrs = nodo.get("type"), nodo.get("attrs") or {}
    if tipo in ("inlineCard", "blockCard", "embedCard"):
        return str(attrs.get("url") or _ILEGIBLE)
    if tipo in ("mention", "status", "emoji"):
        return str(attrs.get("text") or attrs.get("shortName") or _ILEGIBLE)
    if tipo == "rule":
        return "## "
    if tipo not in ("doc", "paragraph", "codeBlock", "heading", "bulletList", "orderedList", "listItem",
                    "blockquote", "panel", "expand"):
        return _ILEGIBLE  # fechas, adjuntos, tablas y lo que Jira añada
    hijos = [_plano(h) for h in nodo.get("content") or []]
    if tipo == "listItem" and any(h.get("type") in ("bulletList", "orderedList") for h in nodo.get("content") or []):
        hijos.append(_ILEGIBLE)  # una sublista no son más opciones
    if tipo in ("paragraph", "codeBlock"):
        return "".join(hijos)
    if tipo == "heading":
        return "## " + "".join(hijos)
    if tipo == "listItem":
        # Mayús+Intro o un segundo párrafo siguen siendo la misma opción: una viñeta, una línea
        return "- " + " ".join(" ".join(hijos).split())
    return "\n".join(hijos)


def leer_decision(descripcion) -> Optional[dict]:
    """La sección «DECISIÓN»: pregunta, de 2 a 4 opciones y una recomendada. None si falta o está mal formada."""
    lineas = _plano(descripcion).splitlines()
    inicios = [i for i, linea in enumerate(lineas) if _RE_TITULO.match(linea)]
    if len(inicios) != 1:
        return None
    pregunta, opciones = [], []
    resto = iter(lineas[inicios[0] + 1:])
    for linea in resto:
        if not linea.strip():
            continue
        if _RE_ENCABEZADO.match(linea):
            break
        if _ILEGIBLE in linea or linea.strip() in ("-", "*", "•"):
            return None
        if opciones and re.match(r"\s+(?:[-*•]|\*{2})\s", linea):
            return None  # sublista en texto plano
        m = _RE_OPCION.match(linea)
        if m:
            opciones.append(m.group(1))
        elif opciones:
            # más viñetas tras un texto suelto: la lista quedaría cortada, mejor ningún botón
            for otra in resto:
                if _RE_ENCABEZADO.match(otra):
                    break
                if _RE_OPCION.match(otra):
                    return None
            break
        else:
            pregunta.append(linea.strip())
    recomendadas = [i for i, o in enumerate(opciones) if _RE_RECOMENDADA.search(o)]
    opciones = [_RE_RECOMENDADA.sub("", o).strip() for o in opciones]
    if (not pregunta or not 2 <= len(opciones) <= 4 or len(recomendadas) != 1
            or not all(opciones) or len(set(opciones)) != len(opciones)):
        return None
    datos = {"pregunta": " ".join(pregunta), "opciones": opciones, "recomendada": recomendadas[0]}
    datos["huella"] = hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()
    return datos


def _jira(api: Callable, metodo: str, ruta: str, cuerpo: Optional[dict] = None, params: Optional[dict] = None):
    try:
        return api(metodo, ruta, cuerpo, params)
    except Exception as e:  # noqa: BLE001 - red, credenciales o respuesta ilegible
        raise Rechazo("Jira no responde o rechazó la petición", 502) from e


def _ficha(api: Callable, clave: str, version: int) -> dict:
    campos = "labels,description,comment,status"
    return _jira(api, "GET", f"/rest/api/{version}/issue/{clave}", params={"fields": campos})["fields"]


def _exigir_abierto(campos: dict) -> None:
    if ((campos.get("status") or {}).get("statusCategory") or {}).get("key") == "done":
        raise Rechazo("El ticket ya está terminado")


def _spec(api: Callable, campos: dict) -> Optional[dict]:
    """La spec vigente: el comentario propio más reciente que empieza por la marca (como el despachador)."""
    yo = _jira(api, "GET", "/rest/api/2/myself")["accountId"]
    for c in reversed((campos.get("comment") or {}).get("comments") or []):
        cuerpo = str(c.get("body") or "").strip()
        if (c.get("author") or {}).get("accountId") == yo and cuerpo.startswith(motor.MARCA_SPEC):
            return {"id": str(c.get("id")), "texto": cuerpo[:motor.MAX_SPEC],
                    "huella": hashlib.sha256(cuerpo.encode()).hexdigest()}
    return None


def leer_spec(clave: str, api: Callable) -> dict:
    spec = _spec(api, _ficha(api, clave, 2))
    if not spec:
        raise Rechazo("No hay ninguna spec propuesta por el despachador en este ticket", 404)
    return spec


def _exigir_spec(api: Callable, clave: str, comentario: str, huella: str) -> None:
    campos = _ficha(api, clave, 2)
    _exigir_abierto(campos)
    etiquetas = campos.get("labels") or []
    if motor.ETIQUETA_SPEC_OK in etiquetas:
        raise Rechazo("La spec ya estaba aprobada")
    if motor.ETIQUETA_SPEC_PROPUESTA not in etiquetas:
        raise Rechazo("El ticket ya no espera la aprobación de una spec")
    spec = _spec(api, campos)
    if not spec or (spec["id"], spec["huella"]) != (comentario, huella):
        raise Rechazo("La spec ha cambiado desde que la viste: vuelve a abrirla y revísala")


def aprobar_spec(clave: str, comentario: str, huella: str, registro: Path, api: Callable,
                 ejecutar: Optional[Callable] = None) -> tuple[int, dict]:
    def hacer() -> None:
        _exigir_spec(api, clave, comentario, huella)
        mensaje = (f"¿Aprobar la spec de {clave} y añadir «{motor.ETIQUETA_SPEC_OK}»?\n\n"
                   "Si no has pulsado tú el botón de la Oficina, cancela.")
        if not confirmar("Oficina de agentes", mensaje, ejecutar or motor.sh_resultado, "Aprobar"):
            raise Rechazo("Sin confirmar en el Mac: no se ha aprobado")
        _exigir_spec(api, clave, comentario, huella)  # pudo cambiar con el diálogo abierto
        _jira(api, "PUT", f"/rest/api/2/issue/{clave}",
              {"update": {"labels": [{"add": motor.ETIQUETA_SPEC_OK}]}})

    return _registrada(registro, {"accion": "aprobar_spec", "clave": clave, "comentario": comentario,
                                  "huella": huella}, f"{clave}, spec", hacer, "aprobada",
                       f"Spec de {clave} aprobada", "no aprobada", "Algo falló: comprueba el ticket en Jira")


def _exigir_decision(api: Callable, clave: str, huella: str) -> dict:
    campos = _ficha(api, clave, 3)
    _exigir_abierto(campos)
    if ETIQUETA_DECISION not in (campos.get("labels") or []):
        raise Rechazo("El ticket ya no espera una decisión")
    decision = leer_decision(campos.get("description"))
    if not decision or decision["huella"] != huella:
        raise Rechazo("La pregunta o las opciones han cambiado desde que las viste: revísalas")
    return decision


def decidir(clave: str, opcion: int, huella: str, nota: str, registro: Path, api: Callable,
            ejecutar: Optional[Callable] = None) -> tuple[int, dict]:
    datos = {"accion": "decidir", "clave": clave, "opcion": opcion, "nota": nota}

    def hacer() -> None:
        decision = _exigir_decision(api, clave, huella)
        if not 0 <= opcion < len(decision["opciones"]):
            raise Rechazo("Esa opción no existe")
        elegida = datos["elegida"] = decision["opciones"][opcion]
        mensaje = (f"{clave}: {_limpio(decision['pregunta'], 300)}\n\nRespuesta: {_limpio(elegida)}\n"
                   f"Nota: {_limpio(nota, MAX_NOTA) or '(sin nota)'}\n\n"
                   "Si no has pulsado tú el botón de la Oficina, cancela.")
        if not confirmar("Oficina de agentes", mensaje, ejecutar or motor.sh_resultado, "Decidir"):
            raise Rechazo("Sin confirmar en el Mac: no se ha decidido")
        _exigir_decision(api, clave, huella)
        texto = f"Decisión: {elegida}" + (f"\n{nota}" if nota else "")
        parrafos = [{"type": "paragraph", "content": [{"type": "text", "text": t}]}
                    for t in texto.split("\n") if t]
        _jira(api, "POST", f"/rest/api/3/issue/{clave}/comment",
              {"body": {"type": "doc", "version": 1, "content": parrafos}})
        try:
            _jira(api, "PUT", f"/rest/api/2/issue/{clave}", {"update": {"labels": [
                {"remove": ETIQUETA_DECISION}, {"add": ETIQUETA_DECIDIDO}]}})
        except Rechazo as e:
            raise Rechazo(f"El comentario está en Jira, pero no se cambiaron las etiquetas: pon "
                          f"«{ETIQUETA_DECIDIDO}» y quita «{ETIQUETA_DECISION}» a mano", 502) from e

    return _registrada(registro, datos, f"{clave}, decisión", hacer, "decidido",
                       f"Decisión de {clave} anotada en Jira", "no decidido",
                       "Algo falló: comprueba el ticket en Jira")


# --- ARQ-341: reintentar un ticket bloqueado y relanzar una publicación fallida ---
def publicacion_fallida(motivo: str) -> bool:
    return str(motivo or "").startswith(MARCA_PUBLICACION)


def motivo_sin_reintento(t: dict, todos: list[dict]) -> str:
    """Por qué no se ofrece «Reintentar» (vacío: se puede). `t` es un ticket de oficina.parsear_tickets."""
    etiquetas = t.get("etiquetas") or []
    if t.get("estado") != "por_hacer":
        return "El ticket no está en «Tareas por hacer»"
    if "bloqueado" not in etiquetas:
        return "El ticket ya no está bloqueado"
    if t.get("epica"):
        return "Es una épica: no se despacha"
    if publicacion_fallida(t.get("motivo_bloqueo")):
        return "El código ya está en main: no vuelve a la cola"
    intocables = sorted(set(etiquetas) & resolutor.ETIQUETAS_INTOCABLES)
    if intocables:
        porque = {"manual": "lo hace una persona", "atasco": "está en un ciclo de bloqueos (despachador.py --atascos)",
                  "aplazado": "está en pausa", "revision-humana": "tiene un PR esperando a una persona",
                  "arregla-motor": "es un arreglo del motor"}
        return "; ".join(f"Lleva «{e}»: {porque.get(e, 'no se toca')}" for e in intocables)
    import oficina  # aquí: oficina importa este módulo
    resto = {**t, "etiquetas": [e for e in etiquetas if e != "bloqueado"]}
    motivo = oficina.motivo_no_elegible(resto, todos)
    return f"El despachador no lo cogería: {motivo}" if motivo else ""


def _rama_y_pr(proyecto, clave: str, ejecutar: Callable) -> str:
    """URL del PR abierto que se continuará («» si no hay rastro). Una rama sin PR volvería a bloquearlo."""
    codigo, salida, _ = ejecutar("git", "ls-remote", "--heads", "origin", f"refs/heads/{clave}-*",
                                 cwd=proyecto.repo, timeout=30)
    if codigo != 0:
        raise Rechazo("No se pudo comprobar si queda una rama remota", 502)
    ramas = [linea.split("refs/heads/", 1)[1] for linea in salida.splitlines() if "refs/heads/" in linea]
    abiertos = _gh(ejecutar, proyecto.repo, "pr", "list", "--state", "open", "--limit", "200",
                   "--json", "url,headRefName,isCrossRepository")
    suyos = {x["headRefName"]: x["url"] for x in abiertos
             if str(x.get("headRefName")).startswith(clave + "-") and not x.get("isCrossRepository")}
    sueltas = [r for r in ramas if r not in suyos]
    if sueltas:
        raise Rechazo(f"Queda la rama remota {_limpio(sueltas[0])} sin PR abierto y el despachador volvería a "
                      "bloquear el ticket. Revísala y bórrala a mano antes de reintentar")
    return next(iter(suyos.values()), "")


def _reintentar(proyecto, clave: str, indicacion: str, jira, ejecutar: Callable) -> str:
    url_pr = _rama_y_pr(proyecto, clave, ejecutar)
    ticket, todos = jira.ticket(clave)  # justo antes de escribir: doble clic o ya cogido
    if motivo := motivo_sin_reintento(ticket, todos):
        raise Rechazo(motivo)
    if indicacion:
        try:
            jira.comentar(clave, f"{MARCA_INDICACION} {indicacion}")
        except Exception as e:  # noqa: BLE001
            raise Rechazo("No se pudo dejar el comentario en Jira; no se ha quitado «bloqueado»", 502) from e
    try:
        jira.desbloquear(clave)
    except Exception as e:  # noqa: BLE001
        raise Rechazo("Jira no dejó quitar «bloqueado»" + (" (el comentario sí ha quedado)" if indicacion else ""),
                      502) from e
    return f"{clave} vuelve a la cola" + (f". Se continuará el PR abierto: {url_pr}" if url_pr else "")


def _run_citado(comentarios: list[str]) -> tuple[str, str]:
    """(repo, id) del run del último aviso de publicación fallida. `comentarios`: del más nuevo al más antiguo."""
    aviso = next((c.strip() for c in comentarios if c.strip().startswith(MARCA_PUBLICACION)), "")
    m = re.search(r"https://github\.com/([\w.-]+/[\w.-]+)/actions/runs/([0-9]+)", aviso)
    if not m:
        raise Rechazo("El aviso de publicación no cita ningún run de Actions: relánzala a mano")
    return m.group(1), m.group(2)


def _workflow_publicacion(proyecto) -> str:
    """El mismo que usa el despachador: publicar.yml o, si no lo hay, ci.yml con job deploy."""
    ruta = Path(proyecto.repo)
    if not motor.publica_en_actions(ruta) and motor.tiene_job_deploy(ruta):
        return motor.ARCHIVO_CI
    return motor.WORKFLOW_PUBLICAR


def _run(proyecto, repo: str, ident: str, ejecutar: Callable) -> dict:
    run = _gh(ejecutar, proyecto.repo, "api", f"repos/{repo}/actions/runs/{ident}")
    if not isinstance(run, dict) or str(run.get("id")) != ident:
        raise Rechazo("GitHub no encuentra ese run")
    workflow = _workflow_publicacion(proyecto)
    if str(run.get("path", "")).split("@")[0] != f".github/workflows/{workflow}":
        raise Rechazo("El run no es del workflow de publicar")
    if workflow == motor.ARCHIVO_CI and run.get("event") != "push":  # solo el push de main despliega
        raise Rechazo("El run no es de un push a main: no publica")
    if run.get("head_branch") != "main" or (run.get("head_repository") or {}).get("full_name") != repo:
        raise Rechazo("El run no es de la rama main de ese repositorio")
    return run


def _exigir_fallido(run: dict) -> None:
    if run.get("status") != "completed":
        raise Rechazo("El run ya está en marcha")
    if run.get("conclusion") not in RUN_FALLIDO:
        raise Rechazo("El run no está fallido: comprueba la publicación y cierra el ticket a mano")


def _ticket_publicacion(clave: str, jira) -> tuple[str, str]:
    ticket, _ = jira.ticket(clave)
    if ticket.get("estado") != "en_curso" or "bloqueado" not in (ticket.get("etiquetas") or []):
        raise Rechazo("El ticket ya no está «En curso» con «bloqueado»")
    return _run_citado(jira.comentarios(clave))


def _relanzar(proyecto, clave: str, jira, ejecutar: Callable, anotado: dict) -> str:
    repo, ident = _ticket_publicacion(clave, jira)
    propio = _gh(ejecutar, proyecto.repo, "repo", "view", "--json", "nameWithOwner").get("nameWithOwner")
    if repo != propio:
        raise Rechazo("El run citado no es del repositorio del ticket")
    run = _run(proyecto, repo, ident, ejecutar)
    _exigir_fallido(run)
    aviso = ""
    workflow = _workflow_publicacion(proyecto)
    solo_push = "&event=push" if workflow == motor.ARCHIVO_CI else ""
    lista = _gh(ejecutar, proyecto.repo, "api",
                f"repos/{repo}/actions/workflows/{workflow}/runs?branch=main{solo_push}&per_page=1")
    ultimo = str(((lista or {}).get("workflow_runs") or [{}])[0].get("id") or "")
    if not ultimo:
        raise Rechazo("No se pudieron consultar los runs de publicación", 502)
    if ultimo != ident:  # relanzar el citado publicaría una versión vieja
        aviso = f"main ha avanzado desde el run citado ({ident}): se relanzará el más reciente.\n"
        ident = ultimo
        run = _run(proyecto, repo, ident, ejecutar)
        _exigir_fallido(run)
    else:
        punta = _gh(ejecutar, proyecto.repo, "api", f"repos/{repo}/commits/main")
        if (punta or {}).get("sha") != run.get("head_sha"):
            aviso = "Aviso: main tiene commits posteriores a este run; publicará la versión de ese commit.\n"
    anotado["run"] = ident
    mensaje = (f"Proyecto {proyecto.clave}: ¿relanzar la publicación en producción?\n\nTicket: {clave}\n"
               f"Run: {ident}\nCommit: {_limpio(run.get('head_sha'), 40)[:7]}\n{aviso}\n"
               "Si no has pulsado tú el botón de la Oficina, cancela.")
    if not confirmar("Oficina de agentes", mensaje, ejecutar, BOTON_RELANZAR, "relanzado"):
        raise Rechazo("Sin confirmar en el Mac: no se ha relanzado")
    _ticket_publicacion(clave, jira)  # pudo cambiar con el diálogo abierto
    _exigir_fallido(_run(proyecto, repo, ident, ejecutar))
    codigo, _, _ = ejecutar("gh", "run", "rerun", ident, "--failed", cwd=proyecto.repo, timeout=60)
    if codigo != 0:
        raise Rechazo("GitHub no confirmó el relanzamiento: compruébalo en Actions", 502)
    return f"Publicación relanzada (run {ident}). Cuando termine bien, cierra {clave} a mano"


def _accion_de_ticket(accion: str, clave: str, registro: Path, extra: dict, hacer: Callable) -> tuple[int, dict]:
    """Una sola acción a la vez, con inicio y resultado en `registro`."""
    global _en_curso

    def anotar(resultado: str) -> None:
        registro.parent.mkdir(parents=True, exist_ok=True)
        with registro.open("a", encoding="utf-8") as libro:
            libro.write(json.dumps({"fecha": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                                    "accion": accion, "clave": clave, **extra, "resultado": resultado},
                                   ensure_ascii=False) + "\n")

    try:
        anotar("iniciado")
    except OSError:
        return 500, {"error": "No se puede escribir el registro de acciones; no se ha hecho nada"}
    estado, mensaje, resultado = 500, "Algo falló: comprueba Jira y GitHub", "error"
    tomado = _accion.acquire(blocking=False)
    try:
        try:
            if not tomado:
                raise Rechazo(f"Ya hay una acción en curso ({_en_curso}): espera a que termine")
            _en_curso = f"{clave}, {accion}"
            estado, mensaje, resultado = 200, hacer(), "hecho"
        except Rechazo as e:
            estado, mensaje, resultado = e.estado, str(e), f"rechazado: {e}"
        except Exception:  # noqa: BLE001 - lo inesperado también queda en el registro y se responde
            pass
        try:
            anotar(resultado)
        except OSError:
            mensaje += ". No se pudo anotar el resultado en el registro"
    finally:
        if tomado:
            _accion.release()
    return estado, {"mensaje": mensaje} if estado == 200 else {"error": mensaje}


def _proyecto(clave: str, proyectos: Optional[dict]):
    return (motor.TODOS_LOS_PROYECTOS if proyectos is None else proyectos)[clave.rsplit("-", 1)[0]]


def reintentar(clave: str, indicacion: str, registro: Path, jira, proyectos: Optional[dict] = None,
               ejecutar: Optional[Callable] = None) -> tuple[int, dict]:
    """Quita «bloqueado» de un ticket en «Tareas por hacer», dejando antes la indicación si la hay."""
    proyecto, indicacion = _proyecto(clave, proyectos), _limpio(indicacion, MAX_INDICACION)
    return _accion_de_ticket("reintentar", clave, registro, {"indicacion": bool(indicacion)},
                       lambda: _reintentar(proyecto, clave, indicacion, jira, ejecutar or motor.sh_resultado))


def relanzar(clave: str, registro: Path, jira, proyectos: Optional[dict] = None,
             ejecutar: Optional[Callable] = None) -> tuple[int, dict]:
    """`gh run rerun --failed` de la publicación fallida, con confirmación en el Mac. No toca Jira."""
    proyecto, anotado = _proyecto(clave, proyectos), {}
    return _accion_de_ticket("relanzar", clave, registro, anotado,
                       lambda: _relanzar(proyecto, clave, jira, ejecutar or motor.sh_resultado, anotado))
