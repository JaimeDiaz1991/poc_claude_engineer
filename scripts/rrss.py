"""Generación opcional y local de borradores RRSS con perfiles externos.

El módulo no se importa desde el despachador. La factoría recibe perfiles, piezas y
fuentes verificadas del producto; no descubre conciertos ni publica por sí sola.
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
import hashlib
from io import StringIO
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Mapping, Protocol
from urllib.parse import urlsplit


class ErrorRRSS(ValueError):
    """Configuración, pieza o entrega incompatible con el contrato RRSS."""


class PublicadorRRSS(Protocol):
    def publicar(self, borrador: Mapping[str, Any], *, idempotency_key: str) -> Mapping[str, Any]: ...


_SLUG = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_SECRETO = re.compile(r"(?i)(?:api[_-]?key|token|password|secret|authorization)\s*[:=]\s*\S+|bearer\s+\S+")
_CLAVES_SECRETAS = ("token", "password", "secret", "api_key", "credential", "authorization")


def _texto(value: Any, campo: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 4000:
        raise ErrorRRSS(f"{campo} debe ser texto no vacío y breve")
    if _SECRETO.search(value):
        raise ErrorRRSS(f"{campo} no puede contener credenciales")
    return value.strip()


def _sin_claves_secretas(value: Any, camino: str = "perfil") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if any(part in str(key).lower().replace("-", "_") for part in _CLAVES_SECRETAS):
                raise ErrorRRSS(f"{camino} contiene un campo de credenciales")
            _sin_claves_secretas(child, f"{camino}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _sin_claves_secretas(child, f"{camino}[{index}]")
    elif isinstance(value, str) and _SECRETO.search(value):
        raise ErrorRRSS(f"{camino} no puede contener credenciales")


def validar_perfil(perfil: Mapping[str, Any]) -> None:
    if not isinstance(perfil, Mapping):
        raise ErrorRRSS("perfil RRSS inválido")
    _sin_claves_secretas(dict(perfil))
    if perfil.get("enabled") is not True:
        raise ErrorRRSS("módulo RRSS desactivado")
    proyecto = _texto(perfil.get("project"), "project")
    if not _SLUG.fullmatch(proyecto):
        raise ErrorRRSS("project debe ser un identificador estable")
    _texto(perfil.get("style"), "style")
    dias = perfil.get("weekdays")
    if (not isinstance(dias, list) or not dias
            or any(type(dia) is not int or dia not in range(7) for dia in dias)):
        raise ErrorRRSS("weekdays debe contener días entre 0 y 6")
    pilares = perfil.get("pillars")
    if (not isinstance(pilares, list) or not pilares
            or any(not isinstance(p, str) or not p.strip() or p.strip()[0] in "=+-@" for p in pilares)):
        raise ErrorRRSS("pillars debe contener textos seguros para CSV")
    fuentes = perfil.get("sources", [])
    if not isinstance(fuentes, list):
        raise ErrorRRSS("sources debe ser una lista de URLs verificadas")
    for source in fuentes:
        url = urlsplit(_texto(source, "source"))
        if url.scheme != "https" or not url.netloc or url.username or url.password:
            raise ErrorRRSS("sources solo admite URLs HTTPS sin credenciales")
    if perfil.get("approval_required", True) is not True:
        raise ErrorRRSS("la aprobación editorial debe seguir siendo obligatoria")


def calendario(perfil: Mapping[str, Any], inicio: date, *, dias: int = 14) -> str:
    validar_perfil(perfil)
    if type(inicio) is not date:
        raise ErrorRRSS("inicio debe ser una fecha local")
    if type(dias) is not int or not 1 <= dias <= 90:
        raise ErrorRRSS("dias debe estar entre 1 y 90")
    stream = StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["fecha", "project", "pilar", "status"])
    pilares = perfil["pillars"]
    index = 0
    for offset in range(dias):
        actual = inicio + timedelta(days=offset)
        if actual.weekday() in perfil["weekdays"]:
            writer.writerow([actual.isoformat(), perfil["project"], pilares[index % len(pilares)], "draft"])
            index += 1
    return stream.getvalue()


def clave_idempotencia(project: str, item_id: str, fecha: date) -> str:
    raw = f"{project}\0{item_id}\0{fecha.isoformat()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _timestamp(segundos: int) -> str:
    horas, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    return f"{horas:02}:{minutos:02}:{segundos:02},000"


def preparar(perfil: Mapping[str, Any], pieza: Mapping[str, Any], fecha: date) -> dict[str, str]:
    validar_perfil(perfil)
    if not isinstance(pieza, Mapping):
        raise ErrorRRSS("pieza RRSS inválida")
    if type(fecha) is not date:
        raise ErrorRRSS("fecha debe ser una fecha local")
    _sin_claves_secretas(dict(pieza), "pieza")
    if not isinstance(pieza, Mapping) or pieza.get("project") != perfil["project"]:
        raise ErrorRRSS("la pieza pertenece a otro proyecto")
    identificador = _texto(pieza.get("id"), "id")
    if not _SLUG.fullmatch(identificador):
        raise ErrorRRSS("id debe ser estable y apto para idempotencia")
    titulo, caption = _texto(pieza.get("title"), "title"), _texto(pieza.get("caption"), "caption")
    fuentes = pieza.get("sources", [])
    if not isinstance(fuentes, list) or any(source not in perfil.get("sources", []) for source in fuentes):
        raise ErrorRRSS("toda fuente de la pieza debe estar declarada por el producto")
    planos = pieza.get("shots")
    if not isinstance(planos, list) or not planos:
        raise ErrorRRSS("shots debe ser una lista no vacía")
    has_stills = any(isinstance(plano, dict) and "still" in plano for plano in planos)
    prompts, subtitulos, motores = [f"# {titulo}\n"], [], [f"# {titulo} · Kit de producción"]
    elapsed = 0
    for index, plano in enumerate(planos, 1):
        if not isinstance(plano, Mapping):
            raise ErrorRRSS(f"plano {index} inválido")
        seconds = plano.get("seconds")
        if type(seconds) is not int or seconds <= 0:
            raise ErrorRRSS(f"duración inválida en plano {index}")
        end = elapsed + seconds
        overlay = _texto(plano.get("overlay"), f"overlay[{index}]")
        if "\n" in overlay or "\r" in overlay:
            raise ErrorRRSS(f"rótulo inválido en plano {index}")
        prompt = _texto(plano.get("prompt"), f"prompt[{index}]")
        sound = _texto(plano.get("sound"), f"sound[{index}]")
        prompts.append(f"## Plano {index} · {elapsed}–{end} s\n\nVertical 9:16, {seconds} s. "
                       f"{_texto(perfil.get('style'), 'style')}\n\n{prompt}\n\nSonido · {sound}\n\nRótulo en edición · {overlay}\n")
        if has_stills:
            still = _texto(plano.get("still"), f"still[{index}]")
            motores.append(f"## Plano {index} · guardar como {index:02}.png\n\n"
                           f"Fotograma vertical 9:16; respeta el estilo de marca. {still}\n")
        subtitulos.append(f"{index}\n{_timestamp(elapsed)} --> {_timestamp(end)}\n{overlay}\n")
        elapsed = end
    borrador = {"project": perfil["project"], "id": identificador, "title": titulo, "caption": caption,
                "status": "draft", "channel": "instagram", "format": "reel"}
    metadata = {"schema_version": 1, "sources": fuentes, "scheduled_date": fecha.isoformat(),
                "approval_required": True,
                "idempotency_key": clave_idempotencia(perfil["project"], identificador, fecha)}
    archivos = {"prompts.md": "\n".join(prompts), "subtitulos.srt": "\n".join(subtitulos),
                "buffer.json": json.dumps(borrador, ensure_ascii=False, indent=2) + "\n",
                "metadata.json": json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
                "calendario.csv": calendario(perfil, fecha)}
    if has_stills:
        archivos["motores.md"] = "\n".join(motores) + "\n"
    return archivos


def entregar(borrador: Mapping[str, Any], metadata: Mapping[str, Any],
             publicador: PublicadorRRSS, *,
             dry_run: bool = True,
             aprobacion: bool = False, coste_estimado_usd: float = 0.0,
             presupuesto_usd: float | None = None) -> dict[str, Any]:
    """El envío queda detrás de dry-run, aprobación y presupuesto explícitos."""
    if not isinstance(borrador, Mapping) or not isinstance(metadata, Mapping):
        raise ErrorRRSS("borrador sin clave de idempotencia")
    try:
        fecha = date.fromisoformat(metadata["scheduled_date"])
        idempotency_key = metadata["idempotency_key"]
        esperada = clave_idempotencia(borrador["project"], borrador["id"], fecha)
    except (KeyError, TypeError, ValueError) as error:
        raise ErrorRRSS("metadata inválida para idempotencia") from error
    if not isinstance(idempotency_key, str) or idempotency_key != esperada:
        raise ErrorRRSS("clave de idempotencia no corresponde al borrador")
    if (isinstance(coste_estimado_usd, bool) or not isinstance(coste_estimado_usd, (int, float))
            or not math.isfinite(coste_estimado_usd) or coste_estimado_usd < 0):
        raise ErrorRRSS("coste estimado inválido")
    if dry_run:
        return {"status": "dry_run", "published": False,
                "idempotency_key": idempotency_key}
    if aprobacion is not True:
        raise ErrorRRSS("falta aprobación humana para publicar")
    if (budget := presupuesto_usd) is None or isinstance(budget, bool) \
            or not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget < coste_estimado_usd:
        raise ErrorRRSS("presupuesto insuficiente o desconocido")
    resultado = publicador.publicar(borrador, idempotency_key=idempotency_key)
    if not isinstance(resultado, Mapping):
        raise ErrorRRSS("respuesta del publicador inválida")
    remote_id = resultado.get("remote_id", resultado.get("id"))
    if not isinstance(remote_id, str) or not remote_id or len(remote_id) > 200 or _SECRETO.search(remote_id):
        raise ErrorRRSS("respuesta del publicador sin identificador seguro")
    return {"status": "published", "published": True, "result": {"remote_id": remote_id},
            "idempotency_key": idempotency_key}


def escribir_paquete(archivos: Mapping[str, str], destino: Path) -> Path:
    """Escritura idempotente en directorio nuevo; nunca pisa contenido anterior."""
    destino = Path(destino)
    if any(Path(nombre).name != nombre or not isinstance(texto, str)
           for nombre, texto in archivos.items()):
        raise ErrorRRSS("nombre o contenido de artefacto inválido")
    if destino.is_symlink():
        raise ErrorRRSS("destino no puede ser un symlink")
    if destino.exists():
        if not destino.is_dir() or any((destino / nombre).is_symlink() for nombre in archivos):
            raise ErrorRRSS("el destino contiene una versión distinta")
        if all((destino / nombre).is_file() and (destino / nombre).read_text(encoding="utf-8") == texto
               for nombre, texto in archivos.items()):
            return destino
        raise ErrorRRSS("ya existe otra versión del borrador; conserva el contenido y usa otra carpeta")
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = Path(tempfile.mkdtemp(prefix=f".{destino.name}.", dir=destino.parent))
    try:
        for nombre, texto in archivos.items():
            with (temporal / nombre).open("w", encoding="utf-8", newline="") as output:
                output.write(texto)
        os.rename(temporal, destino)
    except Exception:
        shutil.rmtree(temporal, ignore_errors=True)
        raise
    return destino
