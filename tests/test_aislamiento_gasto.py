"""ARQ-292: los tests no escriben en el libro de gasto ni en el consumo reales."""
import os
import subprocess
import sys
from pathlib import Path

import gasto

RAIZ = Path(__file__).resolve().parent.parent


def _foto(carpeta):
    return {str(p.relative_to(carpeta)): p.read_bytes() for p in carpeta.rglob("*") if p.is_file()}


def test_la_bateria_no_cambia_la_carpeta_de_despachador_logs(tmp_path):
    (tmp_path / "gasto").mkdir()
    (tmp_path / "gasto" / "2026-W51.jsonl").write_text('{"id": "real"}\n')
    (tmp_path / "consumo.jsonl").write_text('{"clave": "ARQ-1"}\n')
    antes = _foto(tmp_path)
    modulos = ["tests.test_definicion_listo", "tests.test_opencode_motor"]  # los que apuntan gasto
    for orden in (["-m", "unittest", *modulos],
                  ["-m", "pytest", "-q", "-p", "no:cacheprovider", *(m.replace(".", "/") + ".py" for m in modulos)]):
        r = subprocess.run([sys.executable, *orden], cwd=RAIZ, capture_output=True, text=True,
                           env={**os.environ, "DESPACHADOR_LOGS": str(tmp_path)})
        assert _foto(tmp_path) == antes, r.stderr[-2000:]


def test_en_pruebas_no_se_escribe_fuera_de_la_carpeta_temporal(tmp_path, monkeypatch):
    # El actualizador del runtime prueba cada versión desde la carpeta temporal: el repo puede estar dentro.
    monkeypatch.setattr(gasto.tempfile, "gettempdir", lambda: str(tmp_path / "temporal"))
    fuera = tmp_path / "fuera"
    assert gasto.apuntar({"ticket": "XXX-1"}, raiz=fuera) is None
    assert not fuera.exists()


def test_una_anulacion_deja_sin_efecto_el_evento_sin_reescribir(tmp_path):
    prueba = gasto.apuntar({"ticket": "XXX-1", "ts": "2026-12-20T10:00:00"}, raiz=tmp_path)
    real = gasto.apuntar({"ticket": "ARQ-1", "ts": "2026-12-20T11:00:00"}, raiz=tmp_path)
    gasto.apuntar({"origen": "anulacion", "corrige": prueba["id"]}, raiz=tmp_path)
    assert [e["id"] for e in gasto.leer_libro(tmp_path)] == [real["id"]]
    assert len(gasto.leer_libro(tmp_path, bruto=True)) == 3
