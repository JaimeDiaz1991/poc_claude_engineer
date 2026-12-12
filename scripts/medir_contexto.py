#!/usr/bin/env python3
"""ARQ-27: estima los tokens de instrucciones (caracteres / 4) por fichero y por rol.

Es una estimación para comparar antes y después; no bloquea nada."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import config_despachador

SKILLS_POR_ROL = {"principal": (), "planificador": ("search-first",),
                  "programador": ("python-testing",), "revisor": ("security-review", "accessibility")}


def tokens(ruta: Path) -> int:
    return len(ruta.read_text(encoding="utf-8")) // 4 if ruta.is_file() else 0


def por_rol(raiz: Path) -> dict:
    """{rol: (tokens, skills)}. Las skills cuentan como máximo: el agente las lee solo si las necesita."""
    salida = {}
    for rol, skills in SKILLS_POR_ROL.items():
        propio = "scripts/prompt-agente.md" if rol == "principal" else f".claude/agents/{rol}.md"
        rutas = [raiz / "CLAUDE.md", raiz / propio] + [raiz / ".claude" / "skills" / s / "SKILL.md" for s in skills]
        salida[rol] = (sum(map(tokens, rutas)), len(skills))
    return salida


def por_skill(raiz: Path) -> dict:
    """{skill: tokens de su SKILL.md}, de todas las vendorizadas."""
    return {r.parent.name: tokens(r) for r in sorted((raiz / ".claude" / "skills").glob("*/SKILL.md"))}


def avisos(medidas: dict, tallas: dict) -> list[str]:
    salida = []
    for talla, ajuste in tallas.items():
        topes = ajuste.get("contexto", {})
        for rol, (n, skills) in medidas.items():
            if n > topes.get("max_tokens", n):
                salida.append(f"{talla}/{rol}: {n} tokens supera el tope de {topes['max_tokens']}")
            if skills > topes.get("max_skills", skills):
                salida.append(f"{talla}/{rol}: {skills} skills supera el tope de {topes['max_skills']}")
    return salida


def main() -> int:
    raiz = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
    medidas = por_rol(raiz)
    for rol, (n, skills) in medidas.items():
        print(f"{rol}: ~{n} tokens ({skills} skills)")
    for skill, n in por_skill(raiz).items():
        print(f"skill {skill}: ~{n} tokens")
    try:
        config = config_despachador.cargar(raiz / "config" / "despachador.json", os.environ)
    except config_despachador.ErrorConfig as e:
        print(f"Configuración incorrecta: {e}")
        return 1
    for aviso in avisos(medidas, config.tallas):
        print(f"AVISO {aviso}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
