"""ARQ-156: estado actual de cada ticket en `<logs>/<CLAVE>.estado.json`, para que la Oficina lo presente."""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
from pathlib import Path

import senales

MAX_TEXTO = 300


def _ahora() -> dt.datetime:
    return dt.datetime.now().astimezone()


def _limpio(texto):
    """Sin secretos, correos ni ruta personal; en una línea y acotado."""
    if texto is None:
        return None
    # La ruta se sustituye antes: sanear() enmascara cadenas largas y la rompería
    texto = " ".join(str(texto).replace(str(Path.home()), "~").split())
    return senales.sanear(texto)[:MAX_TEXTO]


def vuelta_previa(logs: Path, clave: str) -> int:
    """Vuelta del último estado escrito; 0 si no hay o no se puede leer."""
    try:
        return int(json.loads((logs / f"{clave}.estado.json").read_text(encoding="utf-8"))["vuelta"])
    except Exception:
        return 0


def anotar(logs: Path, t: dict, fase: str, detalle: str, timeout_s: float | None = None,
           motivo: str | None = None, log=print, hasta: dt.datetime | None = None) -> None:
    """Escribe el estado de forma atómica. Nunca lanza: un fallo se registra y el ticket sigue."""
    temporal = None
    try:
        clave = t.get("clave")
        if not clave:
            return
        vuelta = t.get("vueltas", 0)
        marca = (fase, vuelta, detalle, hasta)
        previa = t.get("_estado")
        if previa and previa[0] == marca:  # misma fase: ni el inicio ni el límite se mueven
            _, desde, limite = previa
        else:
            inicio = _ahora()
            desde = inicio.isoformat(timespec="seconds")
            fin = hasta or (inicio + dt.timedelta(seconds=timeout_s) if timeout_s else None)
            limite = fin.isoformat(timespec="seconds") if fin else None
            t["_estado"] = (marca, desde, limite)
        datos = {"fase": fase, "desde": desde, "detalle": _limpio(detalle), "pr": t.get("url_pr"),
                 "vuelta": vuelta, "timeout": limite, "motivo": _limpio(motivo)}
        logs.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=logs, prefix=f".{clave}.",
                                         suffix=".tmp", delete=False) as f:
            temporal = f.name
            json.dump(datos, f, ensure_ascii=False)
        os.replace(temporal, logs / f"{clave}.estado.json")
    except Exception as e:
        log(f"No pude escribir el estado del ticket (se sigue): {e}")
        if temporal:
            try:
                os.unlink(temporal)
            except OSError:
                pass
