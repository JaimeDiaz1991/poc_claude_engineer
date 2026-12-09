#!/usr/bin/env python3
"""Guardarraíles de `.claude/` (CONV-18): política en README, «Skills de terceros».

Lista blanca: lo que no está permitido expresamente es un fallo.
Uso: python3 scripts/revisar_claude.py [repo ...]   (sale con 1 si hay problemas)
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

FUENTES = {"GoogleChrome/modern-web-guidance", "affaan-m/ECC",
           "npm:modern-web-guidance", "npm:ecc-universal"}
MAX_SKILLS = 5
MAX_TOKENS_SKILL = 5_000
MAX_TOKENS_TOTAL = 15_000  # peor caso por ticket: todas las skills cargadas
CLAVES_AJUSTES = {"$schema", "permissions"}
CLAVES_PERMISOS = {"allow", "ask", "deny"}
PERMISO_SEGURO = re.compile(r"Read|Glob|Grep|Skill\([\w.-]+\)")
CLAVES_FRONTMATTER = {"name", "description", "tools", "allowed-tools", "model", "license", "version",
                      "metadata", "origin", "argument-hint", "disable-model-invocation", "user-invocable"}
VERSION_FIJADA = re.compile(r"[0-9a-f]{40}|\d+\.\d+\.\d+")


def ficheros(repo: Path) -> list[Path]:
    """Rutas relativas. En un repo git, lo versionado o versionable (no lo ignorado)."""
    if (repo / ".git").exists():
        salida = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "-co", "--exclude-standard"],
                                capture_output=True, text=True, check=True).stdout
        return [Path(f) for f in salida.split("\0") if f and os.path.lexists(repo / f)]
    return [(Path(base) / n).relative_to(repo)
            for base, dirs, nombres in os.walk(repo)
            for n in nombres + [d for d in dirs if (Path(base) / d).is_symlink()]]


def huella(carpeta: Path) -> str:
    """SHA-256 de los nombres y contenidos de una skill."""
    h = hashlib.sha256()
    repo = carpeta.parents[2]  # <repo>/.claude/skills/<nombre>
    versionables = (repo / f for f in ficheros(repo))  # sin ignorados: igual en el Mac y en CI
    for f in sorted(p for p in versionables if p.is_relative_to(carpeta) and p.is_file()):
        h.update(f.relative_to(carpeta).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def revisar_ajustes(texto: str) -> list[str]:
    try:
        datos = json.loads(texto)
        permisos = datos.get("permissions", {})
        problemas = [f"clave no permitida «{c}»" for c in sorted(set(datos) - CLAVES_AJUSTES)]
        problemas += [f"clave no permitida «permissions.{c}»" for c in sorted(set(permisos) - CLAVES_PERMISOS)]
        problemas += [f"permiso amplio «{p}»" for p in permisos.get("allow", [])
                      if not PERMISO_SEGURO.fullmatch(str(p))]
    except (ValueError, AttributeError, TypeError):
        return ["JSON no válido"]
    return problemas


def revisar_markdown(texto: str, es_agente: bool) -> list[str]:
    problemas = []
    if not es_agente and "!`" in texto:
        problemas.append("ejecuta comandos al cargarse (!`...`)")
    lineas = texto.lstrip("﻿").splitlines()
    if not lineas or lineas[0].strip() != "---":
        return problemas
    clave = None
    for linea in lineas[1:]:
        if linea.rstrip() == "---":  # indentado es texto YAML, no cierra
            return problemas
        if not linea.strip() or linea.startswith("#"):
            continue
        m = re.match(r"([A-Za-z][\w-]*):(.*)$", linea)
        if m:
            clave, valor = m.group(1), m.group(2)
            if clave not in CLAVES_FRONTMATTER:
                problemas.append(f"clave de frontmatter no permitida «{clave}»")
        elif clave and linea[0] in " \t-":
            valor = linea
        else:
            problemas.append(f"frontmatter no reconocido: «{linea.strip()}»")
            continue
        if clave == "allowed-tools":
            for permiso in re.split(r"[,\s]+(?![^()]*\))", valor.strip(" \t-[]")):
                permiso = permiso.strip("\"'[]")
                if permiso and not PERMISO_SEGURO.fullmatch(permiso):
                    problemas.append(f"permiso amplio «{permiso}»")
    return problemas + ["frontmatter sin cerrar"]


def revisar_skills(repo: Path, skills: set[str]) -> list[str]:
    try:
        lock = json.loads((repo / ".claude" / "skills.lock.json").read_text())
    except FileNotFoundError:
        lock = {}
    except ValueError:
        return [".claude/skills.lock.json: JSON no válido"]
    problemas = [f"skills.lock.json: «{n}» no está instalada" for n in sorted(set(lock) - skills)]
    if len(skills) > MAX_SKILLS:
        problemas.append(f"hay {len(skills)} skills (máximo {MAX_SKILLS})")
    total = 0
    for nombre in sorted(skills):
        carpeta = repo / ".claude" / "skills" / nombre
        principal = carpeta / "SKILL.md"
        # Estimación: 4 caracteres por token.
        tokens = len(principal.read_text(errors="replace")) // 4 if principal.is_file() else 0
        total += tokens
        if tokens > MAX_TOKENS_SKILL:
            problemas.append(f"skill «{nombre}»: ~{tokens} tokens (máximo {MAX_TOKENS_SKILL})")
        ficha = lock.get(nombre)
        if not isinstance(ficha, dict):
            problemas.append(f"skill «{nombre}»: no está en skills.lock.json")
            continue
        if ficha.get("fuente") not in FUENTES:
            problemas.append(f"skill «{nombre}»: fuente no oficial «{ficha.get('fuente')}»")
        if not VERSION_FIJADA.fullmatch(str(ficha.get("version"))):
            problemas.append(f"skill «{nombre}»: versión sin fijar (SHA de 40 caracteres o X.Y.Z)")
        if ficha.get("sha256") != huella(carpeta):
            problemas.append(f"skill «{nombre}»: el contenido no coincide con el sha256 revisado")
    if total > MAX_TOKENS_TOTAL:
        problemas.append(f"las skills suman ~{total} tokens (máximo {MAX_TOKENS_TOTAL})")
    return problemas


def revisar(repo: Path, locales: bool = True) -> list[str]:
    """`locales`: revisar también los ajustes de la raíz aunque git los ignore (Claude los carga igual)."""
    problemas, skills = [], set()
    rutas = set(ficheros(repo))
    if locales:
        rutas |= {Path(".claude") / n for n in ("settings.json", "settings.local.json")
                  if (repo / ".claude" / n).is_file()}
    for rel in sorted(rutas):
        partes = [p.lower() for p in rel.parts]
        nombre, ruta = partes[-1], repo / rel
        if nombre == ".mcp.json" or ".claude-plugin" in partes:
            problemas.append(f"{rel}: servidores MCP y plugins no permitidos")
        if ".claude" not in partes:
            continue
        dentro = partes[partes.index(".claude") + 1:]
        if ruta.is_symlink():
            problemas.append(f"{rel}: enlace simbólico no permitido")
            continue
        if dentro[:1] == ["skills"] and len(dentro) > 2:
            if partes[0] != ".claude":
                problemas.append(f"{rel}: las skills solo pueden estar en .claude/skills/ de la raíz")
            else:
                skills.add(rel.parts[2])
        if nombre in ("settings.json", "settings.local.json"):
            hallazgos = revisar_ajustes(ruta.read_text(errors="replace"))
        elif nombre.endswith(".md"):
            hallazgos = revisar_markdown(ruta.read_text(errors="replace"), dentro[:1] == ["agents"])
        else:
            hallazgos = []
        problemas += [f"{rel}: {h}" for h in hallazgos]
    return problemas + revisar_skills(repo, skills)


if __name__ == "__main__":
    fallos = [f"{r}: {p}" for r in sys.argv[1:] or ["."] for p in revisar(Path(r))]
    print("\n".join(fallos) or "Sin problemas")
    sys.exit(1 if fallos else 0)
