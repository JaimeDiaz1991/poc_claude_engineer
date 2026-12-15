"""ARQ-95: comprobaciones de texto de la plantilla de preview (sin dependencias de YAML)."""
import re
from pathlib import Path

import config_proyecto as cp

PLANTILLA = Path(__file__).resolve().parent.parent / "docs" / "plantillas" / "preview" / "preview.yml"
TEXTO = PLANTILLA.read_text(encoding="utf-8")


def trabajos():
    partes = re.split(r"^  ([a-z0-9]+):\n", TEXTO.split("\njobs:\n")[1], flags=re.M)
    return dict(zip(partes[1::2], partes[2::2]))


def bloques_run():
    """Contenido de cada «run:», en una línea o en bloque."""
    lineas = TEXTO.split("\n")
    for i, linea in enumerate(lineas):
        m = re.match(r"(\s*)(?:- )?run: (.*)", linea)
        if not m:
            continue
        cuerpo = [m[2]]
        if m[2] == "|":
            for sig in lineas[i + 1:]:
                if sig.strip() and len(sig) - len(sig.lstrip()) <= len(m[1]):
                    break
                cuerpo.append(sig)
        yield "\n".join(cuerpo)


def test_jobs_y_borrado_al_cerrar():
    assert set(trabajos()) == {"build", "preview", "e2e", "enlazar", "limpiar"}
    assert "closed" in TEXTO.split("types:")[1].split("\n")[0]
    limpiar = trabajos()["limpiar"]
    assert 'delete --name "$WORKER"' in limpiar
    assert "head.sha" not in limpiar


def test_excluye_forks_y_dependabot():
    for nombre in ("build", "limpiar"):
        assert "head.repo.full_name == github.repository" in trabajos()[nombre]
        assert "dependabot[bot]" in trabajos()[nombre]
    assert "pull_request_target" not in TEXTO


def test_sin_expresiones_ni_volcados_en_run():
    bloques = list(bloques_run())
    assert bloques
    for bloque in bloques:
        assert "${{" not in bloque and "set -x" not in bloque and "CLOUDFLARE" not in bloque
        assert "printenv" not in bloque


def test_secretos_solo_donde_no_corre_codigo_del_pr():
    for nombre in ("build", "e2e", "enlazar"):
        assert "secrets." not in trabajos()[nombre]
    for nombre in ("preview", "limpiar"):
        assert "base.sha" in trabajos()[nombre] and "head.sha" not in trabajos()[nombre]
        assert "npm ci --ignore-scripts" in trabajos()[nombre]


def test_check_preview_y_nombre_del_worker():
    assert "preview" in trabajos() and not re.search(r"^    name:", TEXTO, re.M)
    esperado = cp.url_preview(cp.cargar().proyectos[1], 7)
    numero = "${{ github.event.pull_request.number }}"
    url = re.search(r"^  URL: (\S.*)$", TEXTO, re.M)[1].replace(numero, "7")
    assert url == esperado
    worker = re.search(r"^  WORKER: (\S.*)$", TEXTO, re.M)[1].replace(numero, "7")
    assert esperado.startswith(f"https://{worker}.")
