"""Recogida diaria de artefactos de gasto del repositorio actual."""
import io
import json
import re
import subprocess
import zipfile

import gasto


def gh(ruta, *args):
    return subprocess.check_output(["gh", "api", "repos/{owner}/{repo}/actions/" + ruta, *args], timeout=90)


def recoger(raiz=gasto.RAIZ_REPO / "logs" / "gasto"):
    try:
        vistos = {e.get("id") for e in gasto.leer_libro(raiz, bruto=True) if isinstance(e, dict)}
        paginas = json.loads(gh("artifacts?per_page=100", "--paginate", "--slurp"))
        for pagina in paginas:
            for a in pagina["artifacts"]:
                if a.get("expired") or not re.fullmatch(r"gasto-(revision_pr|nube)-\d+-\d+", a["name"]):
                    continue
                try:
                    datos = gh(f"artifacts/{int(a['id'])}/zip")
                    with zipfile.ZipFile(io.BytesIO(datos)) as z:
                        fusionar(z, raiz, vistos)
                except Exception as exc:
                    gasto.logger.warning("Artefacto de gasto omitido (%s)", type(exc).__name__)
    except Exception as exc:
        gasto.logger.warning("Recogida incompleta (%s)", type(exc).__name__)


def fusionar(z, raiz, vistos):
    for archivo in z.infolist():
        if not re.fullmatch(r"\d{4}-W\d{2}\.jsonl", archivo.filename):
            continue
        if archivo.file_size > 10_000_000:
            gasto.logger.warning("Libro de gasto demasiado grande")
            continue
        for linea in z.read(archivo).splitlines():
            try:
                e = json.loads(linea)
                if e["origen"] not in ("revision_pr", "nube") or not e["ts"] or not isinstance(e["id"], str) or not e["id"]:
                    raise ValueError
                if e["id"] not in vistos and gasto.apuntar(e, raiz=raiz):
                    vistos.add(e["id"])
            except Exception:
                gasto.logger.warning("Evento de gasto ilegible")


if __name__ == "__main__":
    recoger()
