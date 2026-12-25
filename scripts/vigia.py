#!/usr/bin/env python3
"""Vigía de atascos (ARQ-130, parte de ARQ-121): detección determinista sobre el grafo de bloqueos.

Módulo puro, sin red ni IA. El grafo es un dict {clave: {"estado": str, "bloqueado_por": [claves]}}
(enlaces entrantes de tipo Blocks: A «is blocked by» B).
Detecta: auto-enlaces A→A, ciclos (componentes fuertemente conexas), enlaces a tickets
inexistentes y bloqueos por tickets ya finalizados.

ARQ-131: marca además las cabezas de cadena que el despachador nunca cogerá (y cuántos tickets
retienen) y el motivo del atasco global. Para ello cada nodo admite, opcionalmente,
"etiquetas": [str] y "tipo": str.
ARQ-132: convierte la respuesta de Jira en el grafo y decide las acciones; las ejecuta el despachador.
ARQ-133: prevención (validar_enlace) y dependencias escritas solo en el texto (proponer_enlaces);
ninguna crea enlaces.
"""
from __future__ import annotations

import re

ESTADOS_HECHO = {"finalizada", "done", "listo", "hecho"}
ESTADOS_POR_HACER = {"to do", "tareas por hacer", "por hacer"}
TIPOS_EPICA = {"epic", "épica", "epica"}

# Copia de las constantes del despachador (un test vigila que coincidan)
TALLAS_DESPACHABLES = ("talla-xs", "talla-s", "talla-m", "talla-l")
ETIQUETA_XL = "talla-xl"
PREFIJO_PROPUESTA = "talla-propuesta-"
ETIQUETA_BLOQUEO = "bloqueado"
ETIQUETAS_EN_ESPERA = ("manual", "aplazado")
ETIQUETA_ATASCO = "atasco"

_CLAVE = r"(?-i:[A-Z][A-Z0-9]*-\d+)"
_DEPENDENCIA = re.compile(
    r"\b(?:dependen?\s+de|dependencias?\s*:|bloquead[oa]s?\s+por|blocked\s+by|depends?\s+on|requiere|requires)"
    rf"[ \t:]*({_CLAVE}(?:(?:[ \t]*[,/&]|[ \t]+(?:y|e|and))[ \t]*{_CLAVE})*)",
    re.IGNORECASE,
)
# «no depende de», «ya no está bloqueado por»: hasta una palabra entre la negación y la expresión
_NEGACION = re.compile(r"\b(?:no|not)[ \t]+(?:\w+[ \t]+)?$", re.IGNORECASE)


def _bloqueadores(grafo: dict, clave: str) -> list[str]:
    return list((grafo.get(clave) or {}).get("bloqueado_por") or [])


def _estado(ticket: dict) -> str:
    return (ticket.get("estado") or "").strip().lower()


def _hecho(ticket: dict) -> bool:
    return _estado(ticket) in ESTADOS_HECHO


def _por_hacer(ticket: dict) -> bool:
    return _estado(ticket) in ESTADOS_POR_HACER


def _pendientes(grafo: dict, clave: str) -> list[str]:
    """Bloqueadores que de verdad frenan: existen, no son él mismo y no han terminado."""
    return [b for b in _bloqueadores(grafo, clave) if b != clave and b in grafo and not _hecho(grafo[b])]


def detectar_autoenlaces(grafo: dict) -> list[str]:
    return sorted(k for k in grafo if k in _bloqueadores(grafo, k))


def detectar_ciclos(grafo: dict) -> list[list[str]]:
    """SCC de Tarjan (iterativo) con >1 nodo; ignora auto-enlaces y nodos inexistentes."""
    adj = {k: sorted({b for b in _bloqueadores(grafo, k) if b in grafo and b != k}) for k in grafo}
    indice: dict[str, int] = {}
    bajo: dict[str, int] = {}
    pila: list[str] = []
    en_pila: set[str] = set()
    ciclos: list[list[str]] = []
    contador = 0
    for raiz in sorted(adj):
        if raiz in indice:
            continue
        trabajo = [(raiz, iter(adj[raiz]))]
        indice[raiz] = bajo[raiz] = contador
        contador += 1
        pila.append(raiz)
        en_pila.add(raiz)
        while trabajo:
            nodo, it = trabajo[-1]
            for sig in it:
                if sig not in indice:
                    indice[sig] = bajo[sig] = contador
                    contador += 1
                    pila.append(sig)
                    en_pila.add(sig)
                    trabajo.append((sig, iter(adj[sig])))
                    break
                if sig in en_pila:
                    bajo[nodo] = min(bajo[nodo], indice[sig])
            else:
                trabajo.pop()
                if trabajo:
                    padre = trabajo[-1][0]
                    bajo[padre] = min(bajo[padre], bajo[nodo])
                if bajo[nodo] == indice[nodo]:
                    comp = []
                    while True:
                        x = pila.pop()
                        en_pila.discard(x)
                        comp.append(x)
                        if x == nodo:
                            break
                    if len(comp) > 1:
                        ciclos.append(sorted(comp))
    return sorted(ciclos)


def detectar_enlaces_rotos(grafo: dict) -> list[tuple[str, str]]:
    """Pares (ticket, bloqueador) cuyo bloqueador no existe en el grafo."""
    return sorted((k, b) for k in grafo for b in _bloqueadores(grafo, k) if b not in grafo)


def detectar_bloqueos_finalizada(grafo: dict) -> list[tuple[str, str]]:
    """Pares (ticket, bloqueador) con ticket sin terminar y bloqueador ya finalizado."""
    return sorted(
        (k, b)
        for k, t in grafo.items()
        if not _hecho(t)
        for b in _bloqueadores(grafo, k)
        if b in grafo and b != k and _hecho(grafo[b])
    )


def validar_enlace(a: str, b: str, grafo: dict) -> list[str] | None:
    """¿Se puede enlazar «a is blocked by b»? None si sí; si no, el ciclo que cerraría: [a, b, …, a]."""
    if a == b:
        return [a, a]
    anterior = {b: a}
    cola = [b]
    for actual in cola:  # BFS desde b: si llega a a, el enlace cierra un ciclo
        for sig in sorted(_bloqueadores(grafo, actual)):
            if sig == a:
                camino = [a]
                while actual != a:
                    camino.append(actual)
                    actual = anterior[actual]
                return [a, *reversed(camino)]
            if sig not in anterior:
                anterior[sig] = actual
                cola.append(sig)
    return None


def dependencias_en_texto(texto: str) -> list[str]:
    """Claves que el texto declara como dependencia, sin repetir y en orden de aparición."""
    texto = texto or ""
    claves: dict[str, None] = {}
    for m in _DEPENDENCIA.finditer(texto):
        if not _NEGACION.search(texto[:m.start()]):
            claves.update(dict.fromkeys(re.findall(_CLAVE, m.group(1))))
    return list(claves)


def proponer_enlaces(textos: dict, grafo: dict) -> list[tuple[str, str]]:
    """Pares (ticket, bloqueador) escritos solo en el texto. Solo propone: no crea ni toca el grafo.

    textos: {clave: descripción}. Descarta lo ya enlazado, los tickets desconocidos o terminados
    y lo que cerraría un ciclo (contando las propuestas anteriores).
    """
    previsto = {k: {**t, "bloqueado_por": _bloqueadores(grafo, k)} for k, t in grafo.items()}
    propuestas = []
    for clave in sorted(textos):
        if clave not in grafo or _hecho(grafo[clave]):
            continue
        for otro in dependencias_en_texto(textos[clave]):
            if (otro not in grafo or _hecho(grafo[otro]) or otro in previsto[clave]["bloqueado_por"]
                    or validar_enlace(clave, otro, previsto)):
                continue
            previsto[clave]["bloqueado_por"].append(otro)
            propuestas.append((clave, otro))
    return propuestas


def analizar(grafo: dict) -> dict:
    return {
        "autoenlaces": detectar_autoenlaces(grafo),
        "ciclos": detectar_ciclos(grafo),
        "enlaces_rotos": detectar_enlaces_rotos(grafo),
        "bloqueos_finalizada": detectar_bloqueos_finalizada(grafo),
    }


def hay_problemas(informe: dict) -> bool:
    return any(informe.values())


def motivo_inalcanzable(clave: str, ticket: dict, proyectos_despacho=None) -> str | None:
    """Por qué el despachador nunca cogerá el ticket (sin mirar dependencias); None si no hay motivo.

    proyectos_despacho: claves de proyecto que se despachan; None = todos.
    """
    if _hecho(ticket):
        return None
    por_hacer = _por_hacer(ticket)
    etiquetas = set(ticket.get("etiquetas") or ())
    if por_hacer:
        if proyectos_despacho is not None and clave.rsplit("-", 1)[0] not in proyectos_despacho:
            return "proyecto_sin_despacho"
        if (ticket.get("tipo") or "").strip().lower() in TIPOS_EPICA:
            return "epica"
    for etiqueta in (ETIQUETA_BLOQUEO, *ETIQUETAS_EN_ESPERA):
        if etiqueta in etiquetas:
            return etiqueta
    # La talla solo importa para entrar: lo que ya está en marcha no la necesita
    if not por_hacer or etiquetas.intersection(TALLAS_DESPACHABLES):
        return None
    if ETIQUETA_XL in etiquetas:
        return "talla_xl"
    if any(e.startswith(PREFIJO_PROPUESTA) for e in etiquetas):
        return "talla_propuesta"
    return "sin_talla"


def detectar_cabezas(grafo: dict, proyectos_despacho=None) -> list[dict]:
    """Cabezas de cadena inalcanzables, primero las que más tickets retienen (directa o indirectamente)."""
    dependientes: dict[str, list[str]] = {}
    for k, t in grafo.items():
        if not _hecho(t):
            for b in _pendientes(grafo, k):
                dependientes.setdefault(b, []).append(k)
    cabezas = []
    for clave, ticket in grafo.items():
        motivo = motivo_inalcanzable(clave, ticket, proyectos_despacho)
        if motivo is None or _pendientes(grafo, clave):
            continue
        vistos = {clave}
        cola = [clave]
        for actual in cola:  # BFS: la cola crece mientras se recorre
            for sig in dependientes.get(actual, []):
                if sig not in vistos:
                    vistos.add(sig)
                    cola.append(sig)
        retenidos = sorted(vistos - {clave})
        cabezas.append({"clave": clave, "motivo": motivo, "retiene": len(retenidos), "retenidos": retenidos})
    return sorted(cabezas, key=lambda c: (-c["retiene"], c["clave"]))


def motivo_atasco(grafo: dict, proyectos_despacho=None) -> dict | None:
    """Por qué no hay nada que despachar: {codigo, desglose}; None si hay algún ticket cogible."""
    desglose: dict[str, int] = {}
    libres: set[str] = set()  # motivos de los tickets sin dependencias pendientes
    for clave, ticket in grafo.items():
        if not _por_hacer(ticket):
            continue
        # El auto-enlace también frena: el despachador no excluye al propio ticket
        if _pendientes(grafo, clave) or clave in _bloqueadores(grafo, clave):
            motivo = "dependencias"
        else:
            motivo = motivo_inalcanzable(clave, ticket, proyectos_despacho)
            if motivo is None:
                return None
            libres.add(motivo)
        desglose[motivo] = desglose.get(motivo, 0) + 1
    if not desglose:
        codigo = "vacio"
    elif not libres:
        codigo = "dependencias"
    elif libres <= {"sin_talla", "talla_propuesta"}:
        codigo = "esperan_talla"
    elif libres <= set(ETIQUETAS_EN_ESPERA):
        codigo = "solo_manuales"
    else:
        codigo = "varios"
    return {"codigo": codigo, "desglose": desglose}


def diagnosticar(grafo: dict, proyectos_despacho=None) -> dict:
    """Informe completo: problemas del grafo (analizar), cabezas inalcanzables y motivo del atasco."""
    return {
        **analizar(grafo),
        "cabezas": detectar_cabezas(grafo, proyectos_despacho),
        "atasco": motivo_atasco(grafo, proyectos_despacho),
    }


def grafo_desde_issues(issues: list[dict]) -> tuple[dict, dict]:
    """(grafo, {(ticket, bloqueador): [id de enlace]}) a partir de la búsqueda de Jira."""
    def estado(campos: dict) -> str:
        e = campos.get("status") or {}
        return "done" if (e.get("statusCategory") or {}).get("key") == "done" else e.get("name") or ""

    grafo: dict = {}
    ids: dict = {}
    externos: dict = {}
    for issue in issues:
        clave, campos = issue["key"], issue["fields"]
        bloqueado_por: list[str] = []
        for enlace in campos.get("issuelinks") or ():
            otro = enlace.get("inwardIssue")
            if (enlace.get("type") or {}).get("name") != "Blocks" or not otro:
                continue
            if otro["key"] not in bloqueado_por:
                bloqueado_por.append(otro["key"])
            ids.setdefault((clave, otro["key"]), []).append(enlace.get("id"))
            externos[otro["key"]] = estado(otro.get("fields") or {})
        grafo[clave] = {"estado": estado(campos), "tipo": (campos.get("issuetype") or {}).get("name") or "",
                        "etiquetas": list(campos.get("labels") or []), "bloqueado_por": bloqueado_por}
    for clave, est in externos.items():
        grafo.setdefault(clave, {"estado": est, "tipo": "", "etiquetas": [], "bloqueado_por": []})
    return grafo, ids


def _despachado(clave: str, proyectos_despacho) -> bool:
    return proyectos_despacho is None or clave.rsplit("-", 1)[0] in proyectos_despacho


def abiertos(grafo: dict, proyectos_despacho=None) -> list[str]:
    return sorted(k for k, t in grafo.items() if not _hecho(t) and _despachado(k, proyectos_despacho))


def plan_acciones(grafo: dict, ids_enlace: dict, proyectos_despacho=None) -> dict:
    """Qué hacer, actuando solo sobre tickets de proyectos despachados."""
    propios = lambda clave: _despachado(clave, proyectos_despacho)
    pares = [(k, k) for k in detectar_autoenlaces(grafo)] + detectar_bloqueos_finalizada(grafo)
    en_ciclo = {k for ciclo in detectar_ciclos(grafo) for k in ciclo}
    etiquetados = {k for k, t in grafo.items() if ETIQUETA_ATASCO in (t.get("etiquetas") or ())}
    # Lo pendiente de otros proyectos sigue frenando, pero no cuenta como «por hacer» para el atasco
    propio = {k: t if propios(k) or _hecho(t) else {**t, "estado": "en curso"} for k, t in grafo.items()}
    return {
        "borrar": [(k, b, i) for k, b in pares if propios(k) for i in ids_enlace.get((k, b), [])],
        "poner": sorted(k for k in en_ciclo - etiquetados if propios(k)),
        "quitar": sorted(k for k in etiquetados - en_ciclo if propios(k)),
        "cabezas": [c for c in detectar_cabezas(grafo, proyectos_despacho)
                    if c["retiene"] >= 1 and propios(c["clave"])],
        "atasco": motivo_atasco(propio, proyectos_despacho),
    }
