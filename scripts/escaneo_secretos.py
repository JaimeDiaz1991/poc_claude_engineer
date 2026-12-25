#!/usr/bin/env python3
"""Busca secretos y datos personales en los commits de un PR (ARQ-47).

Envuelve a gitleaks para que la salida (los logs de Actions son públicos) no contenga
nunca el valor encontrado: solo regla, fichero, línea y commit.
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

CONFIG = Path(__file__).resolve().with_name("gitleaks.toml")
CON_HALLAZGOS = 10  # distinto de 1, que gitleaks usa para sus propios errores


class ErrorEscaneo(Exception):
    """El escaneo no se ha podido completar: la puerta falla."""


def escanear(repo, base, head, gitleaks="gitleaks"):
    """Devuelve los hallazgos de los commits base..head."""
    repo = Path(repo).resolve()
    if (repo / ".gitleaksignore").exists():
        raise ErrorEscaneo("no se admite .gitleaksignore; las excepciones van en scripts/gitleaks.toml")
    for rev in (base, head):
        orden = ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", "--end-of-options", rev + "^{commit}"]
        if subprocess.run(orden, capture_output=True).returncode:
            raise ErrorEscaneo("no se encuentra el commit base o head (¿checkout sin historial completo?)")
    with tempfile.TemporaryDirectory() as tmp:
        informe = Path(tmp) / "informe.json"
        orden = [
            gitleaks, "git", str(repo), "--config", str(CONFIG), "--redact", "--no-banner", "--no-color",
            "--ignore-gitleaks-allow", "--gitleaks-ignore-path", tmp,
            "--report-format", "json", "--report-path", str(informe), "--exit-code", str(CON_HALLAZGOS),
            # --text: que .gitattributes no oculte ficheros; remerge: lo añadido al resolver conflictos
            f"--log-opts=--text --diff-merges=remerge {base}..{head}",
        ]
        r = subprocess.run(orden, capture_output=True, text=True, errors="replace")
        # gitleaks puede salir con 0 aunque git haya fallado; su stderr no se reproduce
        if r.returncode not in (0, CON_HALLAZGOS) or " ERR " in r.stderr or not informe.is_file():
            raise ErrorEscaneo(f"gitleaks ha fallado (código {r.returncode})")
        hallazgos = json.loads(informe.read_text(encoding="utf-8")) or []
    if r.returncode == CON_HALLAZGOS and not hallazgos:
        raise ErrorEscaneo("gitleaks avisa de hallazgos pero el informe está vacío")
    return hallazgos


def informar(hallazgos):
    """Líneas del informe, sin ningún campo que pueda contener el valor."""
    return [
        f"- {h['RuleID']}: {json.dumps(h['File'])}, línea {h['StartLine']}, commit {h['Commit'][:12]}"
        for h in hallazgos
    ]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", required=True)
    p.add_argument("--head", required=True)
    p.add_argument("--repo", default=".")
    p.add_argument("--gitleaks", default="gitleaks")
    a = p.parse_args(argv)
    try:
        hallazgos = escanear(a.repo, a.base, a.head, a.gitleaks)
    except (ErrorEscaneo, OSError, ValueError) as e:
        print(f"Escaneo de secretos: ERROR: {e}")
        return 2
    if not hallazgos:
        print("Escaneo de secretos y datos personales: sin hallazgos.")
        return 0
    print(f"Escaneo de secretos y datos personales: {len(hallazgos)} hallazgo(s); el valor no se muestra.")
    print("\n".join(informar(hallazgos)))
    print("Quita el dato y reescribe la rama (sigue en el historial). Si era un secreto real, revócalo.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
