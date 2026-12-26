import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import despachador  # noqa: E402
import estimar_coste  # noqa: E402

TEXTO = "Exportar calendario de conciertos en formato iCal"


def _ticket(logs, clave, coste, talla="S", resultado="fusionado", unidad="eq_usd"):
    (logs / "gasto").mkdir(parents=True, exist_ok=True)
    base = {"ticket": clave, "talla": talla, "ts": "2026-12-20T10:00:00"}
    eventos = [dict(base, id=f"{clave}-{i}", origen="ejecucion", unidad=unidad,
                    coste_nativo_micro=int(coste / 2 * 1e6), fuente="total_cost_usd") for i in (1, 2)]
    eventos.append(dict(base, id=f"{clave}-c", origen="cierre", resultado=resultado))
    with open(logs / "gasto" / "2026-W51.jsonl", "a", encoding="utf-8") as f:
        f.writelines(json.dumps(e) + "\n" for e in eventos)
    carpeta = logs / "agentes" / clave
    carpeta.mkdir(parents=True)
    (carpeta / "resultado.json").write_text(json.dumps({"plan": TEXTO}), encoding="utf-8")


def test_propone_talla_coste_y_rango_con_comparables(tmp_path):
    for n, coste in enumerate((0.2, 0.4, 1.0), 1):
        _ticket(tmp_path, f"ARQ-{n}", coste)
    salida = estimar_coste.informe("ARQ-9", TEXTO, tmp_path)
    assert "Talla propuesta: S (3 de 3" in salida
    assert "Coste previsto: 0.40 $eq" in salida
    assert "Rango observado: 0.20–1.00 $eq" in salida
    assert "ARQ-1: talla S" in salida and "comparten: calendario, conciertos" in salida


def test_bastan_dos_comparables_con_costes_distintos(tmp_path):
    _ticket(tmp_path, "ARQ-1", 0.2)
    _ticket(tmp_path, "ARQ-2", 0.9, talla="M")
    salida = estimar_coste.informe("ARQ-9", TEXTO, tmp_path)
    assert "Talla propuesta: M (1 de 2" in salida  # en empate, la mayor
    assert "Coste previsto: 0.55 $eq" in salida
    assert "Rango observado: 0.20–0.90 $eq" in salida


def test_declara_la_falta_de_evidencia_por_dato(tmp_path):
    for n in (1, 2, 3):
        _ticket(tmp_path, f"ARQ-{n}", 0.5, unidad="eq_usd" if n == 1 else "tokens")
    _ticket(tmp_path, "ARQ-4", 0.5, resultado="fallo")
    salida = estimar_coste.informe("ARQ-9", TEXTO, tmp_path)
    assert "Talla propuesta: S" in salida
    assert "Coste previsto: sin evidencia suficiente (1 de 2" in salida
    assert "Rango ($eq): sin evidencia suficiente" in salida
    assert "ARQ-4" not in salida


def test_sin_historico_o_sin_parecido(tmp_path):
    assert "ninguno suficientemente parecido" in estimar_coste.informe("ARQ-9", TEXTO, tmp_path)
    _ticket(tmp_path, "ARQ-1", 0.5)
    assert "ARQ-1" not in estimar_coste.informe("ARQ-9", "Migrar base de datos", tmp_path)


def test_el_despachador_usa_su_historico_y_no_falla_si_no_puede(tmp_path, monkeypatch):
    for n in (1, 2, 3):
        _ticket(tmp_path, f"ARQ-{n}", 0.5)
    monkeypatch.setattr(despachador, "LOGS", tmp_path)
    ticket = {"clave": "ARQ-9", "resumen": TEXTO, "descripcion": None}
    assert "Coste previsto: 0.50 $eq" in despachador.prevision_coste(ticket)
    monkeypatch.setattr(estimar_coste, "historico", lambda logs: 1 / 0)
    monkeypatch.setattr(despachador, "log", lambda *a: None)
    assert "sin evidencia" in despachador.prevision_coste(ticket)
