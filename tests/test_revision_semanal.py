import datetime as dt
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import revision_semanal as rs  # noqa: E402

INICIO = dt.datetime(2026, 12, 11, 16, 0)
FIN = INICIO + dt.timedelta(days=7)


def reg(clave, hora="10:00:00", dia=14, **campos):
    return {"clave": clave, "inicio": f"2026-12-{dia:02d}T{hora}", "resultado": "ok", "coste": 1.0, **campos}


def linea(clave, motivo, hora="10:30:00", dia=14):
    return f"[2026-12-{dia:02d} {hora}] BLOQUEADO {clave}: {motivo}"


def resumen(registros, log=""):
    return rs.resumir(registros, rs.parsear_bloqueos(log), INICIO, FIN)


@pytest.mark.parametrize("motivo,causa_fallo,esperada", [
    ("El CI no arrancó: no aparece el check", "ci", "CI no arrancó"),
    ("Falló `npm test…` (código 127):", "verificacion", "npm test"),
    ("El agente terminó con código 1. Ver x.log", "motor", "agente código 1"),
    ("Claude: límite de uso alcanzado", None, "límite de uso"),
    ("Command timed out after 600 seconds", None, "timeout"),
    ("texto raro", "tope", "tope de gasto"),
    ("texto raro", "otro", "otros"),
])
def test_clasificar(motivo, causa_fallo, esperada):
    assert rs.clasificar(motivo, causa_fallo) == esperada


def test_bloqueos_agrupados_por_causa():
    log = "\n".join([linea("ARQ-1", "El CI no arrancó"), linea("ARQ-2", "El CI no arrancó"),
                     linea("ARQ-3", "algo"), "BLOQUEADO ARQ-4: sin fecha",
                     linea("ARQ-5", "fuera de semana", dia=30)])
    r = resumen([], log)
    assert r["causas"] == {"CI no arrancó": {"n": 2, "claves": {"ARQ-1", "ARQ-2"}},
                           "otros": {"n": 1, "claves": {"ARQ-3"}}}


def test_causa_estructurada_de_la_ejecucion_bloqueada():
    r = resumen([reg("ARQ-1", resultado="fallo", causa_fallo="tope")], linea("ARQ-1", "algo"))
    assert list(r["causas"]) == ["tope de gasto"]


def test_reintentos_y_coste_perdido():
    regs = [reg("ARQ-1", resultado="fallo", coste=0.5), reg("ARQ-1", "11:00:00", resultado="fallo", coste=0.25),
            reg("ARQ-1", "12:00:00", coste=2.0), reg("ARQ-1", "12:30:00", fase="validacion", resultado=None),
            reg("ARQ-2")]
    r = resumen(regs)
    assert r["reintentos"] == [{"clave": "ARQ-1", "bloqueos": 0, "ejecuciones": 3, "fallidas": 2,
                                "perdido": 0.75}]
    assert r["perdido"] == 0.75


def test_ml_ordenadas_y_e2e():
    regs = [reg("ARQ-1", talla="M", coste=1.0), reg("ARQ-2", talla="L", coste=3.0),
            reg("ARQ-3", talla="S", coste=9.0), reg("ARQ-4", talla="XS", e2e_sin_ejecutar=True)]
    r = resumen(regs)
    assert [c[0] for c in r["caras"]] == ["ARQ-2", "ARQ-1"]
    assert r["e2e"] == ["ARQ-4"]


def test_genera_con_comparacion_y_sin_texto_libre(tmp_path):
    sprints = tmp_path / "sprints"
    sprints.mkdir()
    doc = sprints / "2026-W50.md"
    doc.write_text(f"# Sprint\n\n{rs.sprint.MARCADOR_DIAGNOSTICO}\n", encoding="utf-8")
    log = "\n".join([linea("ARQ-1", "persona@example.com token=abc123"), linea("ARQ-2", "x", dia=7)])
    for _ in range(2):  # idempotente
        ruta = rs.generar([reg("ARQ-1", resultado="fallo")], log, INICIO, tmp_path, sprints)
    md = ruta.read_text(encoding="utf-8")
    assert "- Bloqueos: 1 (+0; antes 1)" in md
    assert "Coste desperdiciado: 1.00 $eq (+1.00; antes 0.00)" in md
    assert "example.com" not in md and "abc123" not in md
    assert doc.read_text(encoding="utf-8").count("## Diagnóstico de arquitectura") == 1


def test_sin_datos(tmp_path):
    md = rs.generar([], "", INICIO, tmp_path, tmp_path).read_text(encoding="utf-8")
    assert "Sin datos." in md and "### Comparación con la semana anterior\nSin datos." in md


def test_job_continua_si_la_revision_falla(tmp_path):
    (tmp_path / "resumen-semanal.sh").write_text((RAIZ / "scripts" / "resumen-semanal.sh").read_text())
    (tmp_path / "informe_consumo.py").write_text("raise SystemExit(3)\n")
    (tmp_path / "sprint.py").write_text("")
    (tmp_path / "revision_semanal.py").write_text("raise SystemExit(1)\n")
    r = subprocess.run(["bash", str(tmp_path / "resumen-semanal.sh")], capture_output=True, text=True)
    assert r.returncode == 3 and "revision_semanal.py falló" in r.stderr
