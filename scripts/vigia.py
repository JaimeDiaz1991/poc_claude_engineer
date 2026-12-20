#!/usr/bin/env python3
"""Vigía de atascos (ARQ-130, parte de ARQ-121): detección determinista sobre el grafo de bloqueos.

Módulo puro, sin red ni IA. El grafo es un dict {clave: {"estado": str, "bloqueado_por": [claves]}}
(enlaces entrantes de tipo Blocks: A «is blocked by» B).
Detecta: auto-enlaces A→A, ciclos (componentes fuertemente conexas), enlaces a tickets
inexistentes y bloqueos por tickets ya finalizados.
"""
from __future__ import annotations

ESTADOS_HECHO = {"finalizada", "done", "listo", "hecho"}


def _bloqueadores(grafo: dict, clave: str) -> list[str]:
    return list((grafo.get(clave) or {}).get("bloqueado_por") or [])


def _hecho(ticket: dict) -> bool:
    return (ticket.get("estado") or "").strip().lower() in ESTADOS_HECHO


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


def analizar(grafo: dict) -> dict:
    return {
        "autoenlaces": detectar_autoenlaces(grafo),
        "ciclos": detectar_ciclos(grafo),
        "enlaces_rotos": detectar_enlaces_rotos(grafo),
        "bloqueos_finalizada": detectar_bloqueos_finalizada(grafo),
    }


def hay_problemas(informe: dict) -> bool:
    return any(informe.values())
