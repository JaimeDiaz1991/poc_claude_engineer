import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))


@pytest.fixture(autouse=True)
def sin_cuota_real(tmp_path_factory, monkeypatch):
    """ARQ-142: los tests no leen el logs/cuota.json real (lo escribe la línea de estado de Claude Code)."""
    import despachador
    monkeypatch.setattr(despachador, "CUOTA_REAL", tmp_path_factory.mktemp("cuota") / "cuota.json")
