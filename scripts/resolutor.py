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

# ARQ-427: primera línea de los comentarios con los que el despachador aparta un ticket → etiqueta que puso.
MARCAS_APARTADO = {"⏸️ Aplazado: faltan datos o evidencia.": "aplazado",
                   "⛔ El equipo de agentes no pudo completar este ticket.": "bloqueado"}
CAUSA_DEPENDENCIAS = "dependencias"
_CLAVE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
# El motivo tiene que EMPEZAR por la espera: una clave citada más adelante no basta.
_K = r"[A-Z][A-Z0-9]+-\d+"
_KS = rf"{_K}(?:(?:\s*,\s*|\s+y\s+){_K})*"          # claves unidas por coma o «y», y nada más
_ESPERA = re.compile(r"(?:falta[n]? (?:la |las )?dependencias?|depende[n]? de|bloquead[oa] por|pendiente de|"
                     r"(?:a la )?espera(?:ndo)? (?:de|a))\s+(?:que (?:se )?(?:fusione|publique|termine)n? )?"
                     rf"(?:l[ao]s? tickets? )?{_KS}\s*(?:[.:;\n]|$)(?!\.)", re.I)
# Lista blanca: lo que sigue a la espera solo puede ser una de estas frases, tomadas de motivos reales.
# Una lista de palabras prohibidas deja pasar cualquier otra decisión pendiente.
_FRASES = tuple(re.compile(p, re.I) for p in (
    rf"{_KS} (?:sí )?(?:ya )?están? (?:fusionad|terminad|publicad)[oa]s?\.?",
    rf"[^,;:?]{{1,80}} usa lo que (?:ella|él) cre[ae], y en [^,;:?]{{1,80}} no hay ningún commit de {_K}"
    r"(?: ni mecanismo de [^,;:?]{1,80})?\.?",
    rf"una persona debe fusionar {_KS} y enlazarl[oa]s? como bloqueantes?"
    r"(?:, o decidir sacar [^,;:?]{1,80} de este ticket)?\.?",
    r"conviene resolver a la vez las preguntas de «Contexto»\.?",
))
MAX_MOTIVO = 1500          # el despachador recorta ahí: un motivo tan largo puede haber perdido claves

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
    etiqueta: str = "bloqueado"   # la que quita «devolver»
    claves: tuple = ()     # ARQ-427: dependencias terminadas
    terminadas: str = ""   # ARQ-427: cuándo terminó la última, para medir la espera

    @property
    def huella(self) -> str:
        return f"{self.ticket}|{self.receta}|{self.causa}|{self.evento}"


def motivo_apartado(comentario: str) -> Optional[tuple[str, str]]:
    """(etiqueta, motivo) si el comentario lleva una marca automática de apartado; si no, None."""
    cabecera, _, resto = (comentario or "").strip().partition("\n")
    etiqueta = MARCAS_APARTADO.get(cabecera.strip())
    if not etiqueta:
        return None
    motivo = re.split(r"\n\n(?:Log(?: \(artefacto del run\))?: |Trabajo guardado en |El PR |"
                      r"Para reintentarlo|Cuando esté resuelto)", resto)[0]
    return etiqueta, motivo.strip()


def claves_en_espera(motivo: str, propia: str) -> list[str]:
    """Claves que hay que ver terminadas: todas las que cita un motivo que empieza esperando dependencias.
    Vacío si alguna frase posterior no es reconocida o si el motivo puede estar recortado."""
    motivo = (motivo or "").strip()
    inicio = _ESPERA.match(motivo)
    if len(motivo) >= MAX_MOTIVO or not inicio:
        return []
    for frase in re.split(r"(?<=[.;])\s+|\n+", motivo[inicio.end():].strip()):
        if frase and not any(p.fullmatch(frase) for p in (_ESPERA, *_FRASES)):
            return []
    return [k for k in dict.fromkeys(_CLAVE.findall(motivo)) if k != propia]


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
    pr, reintento, mio, reclamo, estado_local, apartado, espera, dependencias: {clave: fecha fin o None}}. historial: líneas de logs/resolutor.jsonl.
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
        # «aplazado» solo se levanta por dependencias terminadas; el resto de intocables, nunca.
        if etiquetas & (ETIQUETAS_INTOCABLES - {"aplazado"}) or t.get("pr") or t.get("reintento"):
            continue
        if t.get("espera") and t.get("estado") == "por_hacer":
            accion = _por_dependencias(t, etiquetas, devueltos.get(clave, 0), historial)
            if accion and not (accion.receta == "sin_receta" and accion.huella in huellas):
                acciones.append(accion)
            continue
        if "aplazado" in etiquetas:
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


def _por_dependencias(t: dict, etiquetas: set, devueltos: int, historial: list[dict]) -> Optional[Accion]:
    """ARQ-427: None si no se toca. Nunca escala: esperar a otro ticket no es un fallo del motor."""
    clave, etiqueta, evento = t["clave"], t.get("apartado"), t.get("fecha") or ""
    estados = t.get("dependencias") or {}
    otra = {"aplazado", "bloqueado"} - {etiqueta}
    if (not evento or etiqueta not in etiquetas or etiquetas & (otra | {"seguridad"})
            or not all(estados.get(k) is not None for k in t["espera"])):
        return None
    if any(h.get("ticket") == clave and h.get("evento") == evento and h.get("receta") == "devolver"
           and h.get("resultado") == "ok" for h in historial):
        return None
    accion = Accion(clave, "devolver", CAUSA_DEPENDENCIAS, devueltos + 1, evento=evento, etiqueta=etiqueta,
                    claves=tuple(t["espera"]),
                    # Sin todas las fechas no se sabe cuándo terminó la última.
                    terminadas=max(fines) if all(fines := [estados[k] for k in t["espera"]]) else "")
    if accion.intento > MAX_DEVOLUCIONES:
        accion.receta, accion.intento, accion.resultado = "sin_receta", devueltos, "tope agotado"
    return accion


def afectados_de(causa: str, historial: list[dict], acciones: list[Accion], ahora: dt.datetime) -> list[str]:
    """Todos los tickets de una causa en la ventana, para el texto del ticket arregla-motor."""
    claves = {a.ticket for a in acciones if a.receta == "escalar" and a.causa == causa}
    for h in historial:
        fecha = _fecha(h.get("evento") or h.get("fecha"))
        if h.get("causa") == causa and fecha and ahora - fecha <= VENTANA:
            claves.add(h["ticket"])
    return sorted(claves)
