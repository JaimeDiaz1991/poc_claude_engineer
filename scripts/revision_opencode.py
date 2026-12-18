"""Validación del fallback de revisión local para el check revision-claude."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional


_MARCA = re.compile(r"(?m)^<!-- revision-(opencode|codex) sha=([0-9a-f]{40}) -->$")
_VEREDICTO = re.compile(r"(?m)^Veredicto: (APROBADO|CAMBIOS NECESARIOS)$")


def cuerpo_comentario(veredicto: str, sha: str, resumen: str, motor: str = "opencode") -> str:
    if veredicto not in ("APROBADO", "CAMBIOS NECESARIOS"):
        raise ValueError("veredicto de revisión local no reconocido")
    if motor not in ("opencode", "codex"):
        raise ValueError("motor de revisión local no reconocido")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("SHA de revisión no válido")
    return f"<!-- revision-{motor} sha={sha} -->\nVeredicto: {veredicto}\n\n{resumen.strip()}"


def evaluar_comentarios(comentarios: Iterable[dict], propietario: str, sha_actual: str) -> tuple[str, str]:
    """Devuelve el veredicto local del propietario para el SHA actual, o un error."""
    candidatos = []
    for comentario in comentarios:
        if not isinstance(comentario, dict):
            continue
        autor = (comentario.get("user") or {}).get("login", "")
        cuerpo = comentario.get("body") or ""
        if not isinstance(autor, str) or not isinstance(cuerpo, str):
            continue
        if autor.casefold() != propietario.casefold():
            continue
        marcas = list(_MARCA.finditer(cuerpo))
        if marcas:
            creado = comentario.get("created_at")
            if not isinstance(creado, str):
                return "", "el comentario local no tiene fecha válida"
            try:
                fecha = datetime.fromisoformat(creado.replace("Z", "+00:00"))
                if fecha.tzinfo is None:
                    return "", "el comentario local no tiene fecha válida"
                fecha = fecha.astimezone(timezone.utc)
            except ValueError:
                return "", "el comentario local no tiene fecha válida"
            candidatos.append((fecha, marcas, cuerpo))
    if not candidatos:
        return "", "no hay comentario de revisión local del propietario"
    _, marcas, cuerpo = max(candidatos, key=lambda candidato: candidato[0])
    if len(marcas) != 1 or marcas[0].group(2) != sha_actual:
        return "", "el comentario local no corresponde al SHA actual"
    veredictos = _VEREDICTO.findall(cuerpo)
    if len(veredictos) != 1:
        return "", "el comentario local no contiene un veredicto único"
    return veredictos[0], ""


def _gh_json(endpoint: str, *, paginar: bool = False,
             ejecutar: Callable = subprocess.run):
    args = ["gh", "api"]
    if paginar:
        args += ["--paginate", "--slurp"]
    args.append(endpoint)
    resultado = ejecutar(args, check=True, capture_output=True, text=True)
    datos = json.loads(resultado.stdout)
    if paginar:
        if datos and isinstance(datos[0], list):
            return [item for pagina in datos for item in pagina]
    return datos


def comprobar(repo: str, pr: str, propietario: str, sha_evento: str,
              gh_json: Callable = _gh_json) -> tuple[str, str]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        return "", "repositorio no válido"
    if not propietario or not pr.isdigit() or not re.fullmatch(r"[0-9a-f]{40}", sha_evento):
        return "", "propietario, pull request o SHA no válido"
    base = f"repos/{repo}"
    try:
        pull = gh_json(f"{base}/pulls/{pr}")
        if not isinstance(pull, dict) or not isinstance(pull.get("head"), dict):
            return "", "respuesta de GitHub inválida para el PR"
        if pull["head"].get("sha") != sha_evento:
            return "", "el SHA del evento ya no es la cabeza actual del PR"
        comentarios = gh_json(f"{base}/issues/{pr}/comments?per_page=100", paginar=True)
        if not isinstance(comentarios, list):
            return "", "respuesta de GitHub inválida para los comentarios del PR"
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError) as error:
        return "", f"no se pudieron consultar los comentarios del PR: {error}"
    return evaluar_comentarios(comentarios, propietario, sha_evento)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    veredicto, motivo = comprobar(args.repo, args.pr, args.owner, args.sha)
    if veredicto == "APROBADO":
        mensaje = f"Revisión local aprobada por {args.owner} para el SHA actual {args.sha}."
        print(f"::notice::{mensaje}")
        titulo = "## Fallback de revisión local: APROBADO"
        codigo = 0
    else:
        mensaje = motivo or f"Revisión local OpenCode: {veredicto}."
        print(f"::error::{mensaje}")
        titulo = f"## Fallback de revisión local: {veredicto or 'RECHAZADO'}"
        codigo = 1
    resumen = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumen:
        with open(resumen, "a", encoding="utf-8") as salida:
            salida.write(f"{titulo}\n\n{mensaje}\n")
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
