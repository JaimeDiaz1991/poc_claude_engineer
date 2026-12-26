"""ARQ-319: recetas sin IA para los atascos conocidos. Puro: sin red, disco ni procesos.

El despachador lee Jira y los registros, pasa aquí los datos y ejecuta las acciones que devuelve."""
import datetime as dt
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Optional

MAX_DEVOLUCIONES = 2
TICKETS_PARA_ESCALAR = 3
VENTANA = dt.timedelta(hours=24)
ETIQUETAS_INTOCABLES = {"manual", "revision-humana", "aplazado", "atasco", "arregla-motor"}

# Marca real de tiempo agotado (no vale cualquier «timeout» de un nombre de variable o de un mensaje).
_TIEMPO = re.compile(r"tiempo agotado|timed out|TimeoutExpired|Failed: Timeout|\+ Timeout \+|\bTimeout\s*(?:[>(]|$)", re.I)
_ASERCION = re.compile(r"AssertionError|ERR_ASSERTION|(?:^E?\s*|\s-\s)assert\b", re.M)
_DEL_AGENTE = re.compile(r"\b(claude|opencode|codex|ollama)\b|^\s*el (agente|programador|revisor)", re.I)
_TEST = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*(?:test_\w+\.py|[\w.-]+\.test\.js))")


@dataclass
class Accion:
    ticket: str
    receta: str            # devolver | huerfano | escalar | sin_receta
    causa: Optional[str]
    intento: int = 0
    resultado: str = ""    # solo en sin_receta; las demás lo ponen al ejecutarse
    evento: str = ""       # fecha del bloqueo que la origina (huella y ventana de 24 h)
    motivo: str = ""       # ARQ-320: solo en sin_receta, para diagnosticarlo

    @property
    def huella(self) -> str:
        return f"{self.ticket}|{self.receta}|{self.causa}|{self.evento}"


def parsear_arranque(salida: str) -> Optional[dt.datetime]:
    """Salida de `sysctl -n kern.boottime`: «{ sec = 1766650000, usec = 0 } ...»."""
    m = re.search(r"\bsec\s*=\s*(\d+)", salida or "")
    return dt.datetime.fromtimestamp(int(m.group(1)), dt.timezone.utc) if m else None


def tests_con_tiempo_agotado(motivo: str) -> list[str]:
    """Tests con la marca de tiempo agotado en su misma línea. Vacío si hay aserciones, algún otro test
    falla por otra cosa o es el agente el que agotó el tiempo."""
    motivo = motivo or ""
    if _DEL_AGENTE.search(motivo) or _ASERCION.search(motivo):
        return []
    hallados = set()
    for linea in motivo.splitlines():
        if not _TIEMPO.search(linea):
            if linea.startswith("FAILED "):
                return []
            continue
        hallados.update(t for t in _TEST.findall(linea)
                        if t.endswith(".test.js") or "tests" in PurePosixPath(t).parts)
    return sorted(hallados)


def _toca(diff: list[str], test: str) -> bool:
    nombre = PurePosixPath(test).name
    modulo = nombre.removesuffix(".test.js") if nombre.endswith(".test.js") else nombre[5:-3]
    return any(PurePosixPath(f).name == nombre or PurePosixPath(f).stem == modulo for f in diff)


def clasificar(ticket: dict) -> Optional[str]:
    """Causa de entorno del bloqueo, de una lista cerrada. Ante la duda, None."""
    motivo = ticket.get("motivo") or ""
    if re.match(r"\s*sin conexión con la api", motivo, re.I):
        return "red"
    # sh() agota el tiempo con TimeoutExpired, que no pasa por «Falló `jira…`».
    if re.match(r"\s*Command '\['jira'.*timed out", motivo):
        return "jira"
    if re.match(r"\s*fall[óo] `jira\b", motivo, re.I):
        if re.search(r"(?<![\w-])4\d\d(?![\w-])", motivo):
            return None
        if re.search(r"timed? ?out|connection|conexión|dial tcp|\bEOF\b|(?<![\w-])5\d\d(?![\w-])", motivo, re.I):
            return "jira"
        return None
    if re.match(r"\s*el ci no arranc[óo]", motivo, re.I):
        return "ci_no_arranca"
    tests = tests_con_tiempo_agotado(motivo)
    diff = ticket.get("diff")
    if tests and diff and not any(_toca(diff, t) for t in tests):
        return f"tiempo_test:{tests[0]}"
    return None


def _fecha(texto) -> Optional[dt.datetime]:
    try:
        f = dt.datetime.fromisoformat(str(texto))
    except ValueError:
        return None
    return f if f.tzinfo else f.astimezone()


def planificar(tickets: list[dict], historial: list[dict], ahora: dt.datetime,
               arranque: Optional[dt.datetime], abiertas: frozenset = frozenset()) -> list[Accion]:
    """tickets: {clave, estado ("por_hacer"|"en_curso"), etiquetas, motivo, fecha, diff, causa_consumo,
    pr, reintento, mio, reclamo, estado_local}. historial: líneas de logs/resolutor.jsonl.
    abiertas: causas con un arregla-motor sin cerrar."""
    huellas = {h.get("huella") for h in historial}
    motivos = {t["clave"]: t.get("motivo") or "" for t in tickets}
    devueltos: dict[str, int] = {}
    afectados: dict[str, set] = {}
    escalados = set()
    ya_devueltos = set()
    for h in historial:
        if h.get("receta") == "devolver" and h.get("resultado") == "ok":
            devueltos[h["ticket"]] = devueltos.get(h["ticket"], 0) + 1
            ya_devueltos.add((h.get("ticket"), h.get("causa"), h.get("evento")))
        if h.get("receta") in ("devolver", "escalar", "sin_receta") and h.get("causa"):
            fecha = _fecha(h.get("evento") or h.get("fecha"))
            if fecha and ahora - fecha <= VENTANA:
                afectados.setdefault(h["causa"], set()).add(h["ticket"])
        if h.get("receta") == "escalar" and h.get("resultado") == "ok":
            escalados.add((h.get("ticket"), h.get("causa"), h.get("evento")))

    acciones: list[Accion] = []
    bloqueados: list[Accion] = []
    for t in tickets:
        clave, etiquetas = t["clave"], set(t.get("etiquetas") or ())
        if etiquetas & ETIQUETAS_INTOCABLES or t.get("pr") or t.get("reintento"):
            continue
        if t.get("estado") == "en_curso":
            # En curso + bloqueado es una publicación fallida: no se toca.
            if ("bloqueado" not in etiquetas and t.get("mio") and t.get("estado_local") and arranque
                    and t.get("reclamo") and t["reclamo"] < arranque):
                acciones.append(Accion(clave, "huerfano", "reinicio", 1, evento=arranque.isoformat()))
            continue
        if "bloqueado" not in etiquetas:
            continue
        causa = None if "intentos fallidos seguidos" in (t.get("motivo") or "") else clasificar(t)
        evento = t.get("fecha") or ""
        accion = Accion(clave, "devolver", causa, devueltos.get(clave, 0) + 1, evento=evento)
        if causa:
            fecha = _fecha(evento)
            if fecha and ahora - fecha <= VENTANA:
                afectados.setdefault(causa, set()).add(clave)
        bloqueados.append(accion)

    for a in bloqueados:
        clave_evento = (a.ticket, a.causa, a.evento)
        if a.causa and clave_evento in ya_devueltos:
            continue  # ese bloqueo ya se devolvió: si vuelve a estar bloqueado, lo ha puesto una persona
        if a.causa and clave_evento in escalados:
            continue  # ya está en un arregla-motor: no se reintenta
        if a.causa and (a.causa in abiertas or len(afectados.get(a.causa, ())) >= TICKETS_PARA_ESCALAR):
            a.receta = "escalar"
        elif not a.causa or a.intento > MAX_DEVOLUCIONES:
            a.resultado = "tope agotado" if a.causa else "sin receta"
            a.receta, a.intento = "sin_receta", a.intento - 1
            if a.huella in huellas:
                continue
            a.motivo = motivos.get(a.ticket, "")
        acciones.append(a)
    return acciones


def afectados_de(causa: str, historial: list[dict], acciones: list[Accion], ahora: dt.datetime) -> list[str]:
    """Todos los tickets de una causa en la ventana, para el texto del ticket arregla-motor."""
    claves = {a.ticket for a in acciones if a.receta == "escalar" and a.causa == causa}
    for h in historial:
        fecha = _fecha(h.get("evento") or h.get("fecha"))
        if h.get("causa") == causa and fecha and ahora - fecha <= VENTANA:
            claves.add(h["ticket"])
    return sorted(claves)
