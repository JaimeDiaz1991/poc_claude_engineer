"""ARQ-375: eventos legibles del despachador para la Oficina (solo lectura de `despachador.log`)."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Optional

LINEA = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] (.*)$")
CLAVE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)(?!\d)")
URL = re.compile(r"https://[^\s<>\"'\\)\]]+")
TRAZA = "Traceback (most recent call last)"
LOG_DE_AGENTE = re.compile(r"\s*\(log: [^)]*\)")
RUTA = re.compile(r"/(?:Users|home|private)/\S*?/(?=[^/\s]+(?:\s|$|[:,;)]))")
NIVELES = ("error", "atencion", "actividad", "rutina")
TIPOS = ("trabajo", "bloqueo", "pausa", "motor", "revision", "publicacion", "error", "ciclo")
MAX_ORIGINAL, MAX_RESUMEN, TANDA, MAX_LIMITE = 4000, 180, 50, 5000

# Primera regla que case. El resumen admite los grupos de la expresión; None deja el mensaje recortado.
_REGLAS = [(re.compile(patron), tipo, nivel, resumen) for patron, tipo, nivel, resumen in (
    (r"^BLOQUEADO ([\w-]+): (.*)", "bloqueo", "error", r"\1 se ha bloqueado: \2"),
    (r"^Siguiente ticket: ", "trabajo", "actividad", None),  # el título puede decir «Error»
    (r"^LÍMITE DE USO.*?pausa hasta (\d{4}-\d\d-\d\d \d\d:\d\d)", "pausa", "atencion",
     r"Límite de uso alcanzado: en pausa hasta \1"),
    (r"^APARTADO ([\w-]+) \((\w+)\): (.*)", "bloqueo", "atencion", r"\1 apartado (\2): \3"),
    (r"^Sin motor para ningún ticket: (.*)", "pausa", "atencion", r"Ningún motor puede coger tickets: \1"),
    (r"^Ollama no responde", "motor", "atencion", None),
    (r"^Modo Nitro: ignoro|^Alternancia:", "ciclo", "rutina", None),
    (r"^No pude ", "error", "atencion", None),
    (r"^⚠️", "trabajo", "atencion", None),
    (r"^HECHO ([\w-]+) → (v[\d.]+)", "publicacion", "actividad", r"\1 terminado y publicado en \2"),
    (r"^HECHO ([\w-]+)", "trabajo", "actividad", r"\1 terminado"),
    (r"^Publicado (v[\d.]+)", "publicacion", "actividad", r"Publicada la versión \1"),
    (r"^Salto \d+ tickets con dependencias|^Salto [\w-]+: bloqueado por", "ciclo", "rutina",
     "Tickets saltados porque esperan a otros"),
    (r"^Salto ", "ciclo", "rutina", None),
    (r"^Esperan «spec-ok»: (.*)", "ciclo", "rutina", r"Esperan que se apruebe su especificación: \1"),
    (r"^No hay tickets pendientes", "ciclo", "rutina", "Pasada sin trabajo: no hay tickets pendientes"),
    (r"^(?:No hay tickets|Nada que despachar)", "ciclo", "rutina", None),
    (r"^Vigía:", "ciclo", "rutina", "El vigía revisó los tickets que retienen a otros"),
    (r"^Guardo los commits sin fusionar de ([A-Z][A-Z0-9]+-\d+)", "trabajo", "rutina",
     r"\1: se ha guardado una copia de sus commits sin fusionar"),
    (r"^Fallo transitorio de (\w+).*reintento en (.*)", "error", "atencion",
     r"Fallo pasajero de \1; se reintenta en \2"),
    (r"^En pausa por límite de uso hasta (.*?)\.?$", "pausa", "atencion", r"En pausa por límite de uso hasta \1"),
    (r"^Despachador en pausa manual hasta (.*?)\.?$", "pausa", "atencion", r"Pausa manual hasta \1"),
    (r"^Hay (\d+) tickets, pero espero: (.*)", "pausa", "atencion", r"\1 tickets en espera: \2"),
    (r"^Topes diarios", "pausa", "atencion", "Alcanzado el tope diario de tickets"),
    (r"^Motor auto: (.*límite de uso.*)", "pausa", "atencion", r"Motor automático: \1"),
    (r"^Motor: (\w+)", "motor", "rutina", r"La pasada usa el motor \1"),
    (r"^Motor |^Con opencode|^Codex[: ]|^opencode |Ollama", "motor", "actividad", None),
    (r"👤 Revisión humana|\(revisión humana\)", "revision", "atencion", None),
    (r"^revision-claude falló", "revision", "error", "La revisión externa (revision-claude) falló sin revisar"),
    (r"^PR abierto ([\w-]+)", "revision", "actividad", r"\1: pull request abierto, a la espera de las comprobaciones"),
    (r"^Riesgo de ([\w-]+): (\w+)", "revision", "actividad", r"\1: riesgo \2 para la fusión"),
    (r"^Validando ([\w-]+)", "revision", "actividad", r"Validando \1"),
    (r"^Riesgo |^Permiso de fusión|revision-claude|^Conciliación", "revision", "actividad", None),
    (r"^PR fusionado|^PR de versión|^Publicación|^Sin publicar\.yml|^Job deploy", "publicacion", "actividad", None),
    (r"^Lanzando corrección \(vuelta (\d+)\).*?/([A-Z][A-Z0-9]+-\d+)", "trabajo", "actividad",
     r"Corrigiendo \2 (vuelta \1)"),
    (r"^Lanzando (?:agente|refinado).*?/([A-Z][A-Z0-9]+-\d+)(?:-pr)? ", "trabajo", "actividad",
     r"Un agente empieza a trabajar en \1"),
    (r"^Aviso:|conflictos con main", "bloqueo", "atencion", None),
    (r"^Pasada terminada sin encadenar: (.*?):", "pausa", "atencion", r"No se cogen tickets nuevos: \1"),
    (r"(?i)\berror\b|\bfatal:|ha fallado|\bfallo\b|\bfalló\b", "error", "error", None),
)]


def _resumir(mensaje: str) -> tuple[str, str, str]:
    tipo, nivel, resumen = "trabajo", "actividad", None
    for patron, t, n, plantilla in _REGLAS:
        m = patron.search(mensaje)
        if m:
            tipo, nivel, resumen = t, n, m.expand(plantilla) if plantilla else None
            break
    limpio = RUTA.sub("", LOG_DE_AGENTE.sub("", resumen or mensaje))
    limpio = URL.sub("", limpio).rstrip(" →:(")
    if len(limpio) > MAX_RESUMEN:
        limpio = limpio[:MAX_RESUMEN].rsplit(" ", 1)[0] + "…"
    return tipo, nivel, limpio


def _enlaces(original: str) -> list[dict]:
    enlaces = []
    for url in dict.fromkeys(u.rstrip(".,;:") for u in URL.findall(original)):
        pr = re.search(r"/pull/(\d+)$", url)
        texto = f"PR #{pr[1]}" if pr else "Ejecución en Actions" if "/actions/runs/" in url else "Enlace"
        enlaces.append({"url": url, "texto": texto})
    return enlaces[:5]


def _encadenada(crudo: dict) -> bool:
    """¿La traza que empieza continúa la anterior? Es un solo fallo."""
    return crudo["traza"] and crudo["lineas"][-1].startswith(("During handling of", "The above exception was"))


def parsear(texto: str, proyectos: tuple) -> list[dict]:
    """Del más antiguo al más reciente. Las líneas sin fecha se suman al original del evento anterior;
    cada traza de Python es además un evento de error con la hora del último evento."""
    crudos: list[dict] = []
    for linea in texto.splitlines():
        m = LINEA.match(linea)
        if m:
            crudos.append({"ts": m[1], "msg": m[2], "lineas": [linea], "traza": False})
        elif crudos and linea.startswith(TRAZA) and not _encadenada(crudos[-1]):
            crudos.append({"ts": crudos[-1]["ts"], "msg": linea, "lineas": [linea], "traza": True})
        elif crudos and linea.strip():
            crudos[-1]["lineas"].append(linea)
    eventos = []
    for i, c in enumerate(crudos):
        original = "\n".join(c["lineas"])
        if c["traza"]:
            causa = next((x for x in reversed(c["lineas"]) if re.match(r"[\w.]*([Ee]rror|Exception)\b", x)), "")
            tipo, nivel, resumen = "error", "error", ("Fallo interno del despachador" +
                                                      (f": {causa}" if causa else ""))[:MAX_RESUMEN]
        else:
            tipo, nivel, resumen = _resumir(c["msg"])
        if len(original) > MAX_ORIGINAL:  # de una traza importa el final; de una línea larga, el principio
            original = "…" + original[-MAX_ORIGINAL:] if c["traza"] else original[:MAX_ORIGINAL] + "…"
        claves = list(dict.fromkeys(k for k in CLAVE.findall(c["msg"]) if k.split("-")[0] in proyectos))
        eventos.append({"id": f"{c['ts']}#{i}", "ts": c["ts"].replace(" ", "T"), "tipo": tipo, "nivel": nivel,
                        "resumen": resumen, "claves": claves, "enlaces": _enlaces("\n".join(c["lineas"])),
                        "original": original})
    return eventos


_cache: dict = {"clave": None, "eventos": []}


def cargar(log: Path, proyectos: tuple) -> Optional[list[dict]]:
    """None si no se puede leer el registro. Solo se vuelve a analizar si cambió."""
    try:
        st = log.stat()
        clave = (str(log), st.st_mtime_ns, st.st_size, proyectos)
        if _cache["clave"] != clave:
            _cache.update(eventos=parsear(log.read_text(errors="replace"), proyectos), clave=clave)
    except OSError:
        return None
    return _cache["eventos"]


def consultar(eventos: Optional[list[dict]], filtros: dict, intervalo_s: int, proyectos: tuple,
              ahora: Optional[dt.datetime] = None) -> dict:
    """Los `limite` eventos más recientes que pasan los filtros, y si el registro está al día.
    `nivel` vacío oculta la rutina; `todos` la incluye."""
    ahora = ahora or dt.datetime.now()
    nivel, tipo, proyecto = (filtros.get(k, "") for k in ("nivel", "tipo", "proyecto"))
    ticket, q = filtros.get("ticket", "").strip().upper(), filtros.get("q", "").strip().casefold()
    try:
        limite = min(max(int(filtros.get("limite", TANDA)), 1), MAX_LIMITE)
    except ValueError:
        limite = TANDA

    def pasa(e: dict) -> bool:
        if nivel != "todos" and (e["nivel"] != nivel if nivel else e["nivel"] == "rutina"):
            return False
        if tipo and e["tipo"] != tipo:
            return False
        if proyecto and not any(k.startswith(proyecto + "-") for k in e["claves"]):
            return False
        if ticket and ticket not in e["claves"]:
            return False
        return not q or q in f"{e['resumen']}\n{e['original']}".casefold()

    coinciden = [e for e in reversed(eventos or []) if pasa(e)]
    ultimo = eventos[-1]["ts"] if eventos else None
    antiguedad = int((ahora - dt.datetime.fromisoformat(ultimo)).total_seconds()) if ultimo else None
    return {"legible": eventos is not None, "total": len(eventos or []), "coinciden": len(coinciden),
            "eventos": coinciden[:limite], "ultimo": ultimo, "antiguedad_s": antiguedad,
            "al_dia": antiguedad is not None and antiguedad <= 2 * intervalo_s, "proyectos": list(proyectos)}
