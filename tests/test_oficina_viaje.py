"""ARQ-281: bloque `viaje` de /estado.json."""
import datetime as dt
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import oficina  # noqa: E402

CLAVE = "ARQ-9"
EID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr(oficina.motor_cola, "LOGS", tmp_path)
    return tmp_path


def _json(ruta, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos), encoding="utf-8")


def _checkpoint(logs, fase="planificada", ticket=CLAVE):
    carpeta = logs / "ejecuciones" / CLAVE
    _json(carpeta / "incompleta.json", {"execution_id": EID})
    _json(carpeta / EID / "estado.json",
          {"ticket": ticket, "execution_id": EID, "phase": fase, "plan": "secreto /Users/x"})


def _estado_d(*lineas):
    texto = "\n".join(f"[2026-01-01 10:0{i}:00] {m}" for i, m in enumerate(lineas))
    return oficina.estado_despachador(oficina.parsear_log(texto))


def _trabajando():
    return _estado_d(f"Lanzando agente en /x/repo-worktrees/{CLAVE}",
                     f"Lanzando corrección (vuelta 1) en /x/repo-worktrees/{CLAVE}")


def _consumo(tmp_path, *lineas):
    ruta = tmp_path / "consumo.jsonl"
    ruta.write_bytes(b"\n".join(x if isinstance(x, bytes) else json.dumps(x).encode() for x in lineas))
    return oficina.leer_consumo_seguro(ruta)


def test_en_curso_con_fase_inicio_y_coste(logs):
    _checkpoint(logs)
    registros = _consumo(logs, {"clave": CLAVE, "coste": 0.5, "tope": 1.8}, {"clave": CLAVE, "coste": 0.25},
                         {"clave": "ARQ-1", "coste": 9})
    v = oficina.viaje(_trabajando(), [], *registros)
    assert (v["fase"], v["inicio"]) == ("planificada", "2026-01-01T10:00:00")
    assert (v["coste"], v["tope"], v["sin_contar"], v["correcciones"]) == (0.75, 1.8, True, 1)
    assert "/Users" not in json.dumps(v)


@pytest.mark.parametrize("dano", [b"{roto", b"\xff\xfe", b"[1]", b'{"clave":"ARQ-9","coste":NaN}',
                                  b'{"clave":"ARQ-9","coste":1e999}'])
def test_consumo_corrupto_deja_coste_null(logs, dano):
    registros = _consumo(logs, {"clave": CLAVE, "coste": 0.5}, dano)
    assert oficina.viaje(_trabajando(), [], *registros)["coste"] is None


def test_sin_registros_o_de_otro_ticket_es_null(logs):
    _checkpoint(logs, ticket="ARQ-1")
    v = oficina.viaje(_trabajando(), [], *oficina.leer_consumo_seguro(logs / "no.jsonl"))
    assert v["fase"] is v["coste"] is v["tope"] is v["etapas"] is None


def test_sin_contar_durante_la_validacion(logs):
    lineas = [f"Lanzando agente en /x/repo-worktrees/{CLAVE}", f"PR abierto {CLAVE} https://x/pull/1"]
    assert oficina.viaje(_estado_d(*lineas), [], [], True)["sin_contar"] is False
    validando = _estado_d(*lineas, f"Validando {CLAVE} [tope 0.40 $eq] (log: x)")
    assert oficina.viaje(validando, [], [], True)["sin_contar"] is True


def test_ejecucion_completada_en_esta_pasada(logs):
    carpeta = logs / "ejecuciones" / CLAVE / EID
    base = {"ticket": CLAVE, "execution_id": EID, "phase": "completada"}
    _json(carpeta / "estado.json", {**base, "updated_at": "2026-01-01T12:00:00"})
    assert oficina.viaje(_trabajando(), [], [], False)["fase"] == "completada"
    _json(carpeta / "estado.json", {**base, "updated_at": "2025-12-01T12:00:00"})
    assert oficina.viaje(_trabajando(), [], [], False)["fase"] is None


def test_sin_ticket_en_curso_ultimo_publicado(logs):
    reposo = _estado_d("No hay tickets pendientes")
    assert oficina.viaje(reposo, [], [], True) is None
    for clave, dia in (("ARQ-1", "01"), ("ARQ-2", "02")):
        _json(logs / "trazas" / f"{clave}.json", {
            "ticket": clave, "etapa": "desplegado", "despliegue": "v1.2.3", "spec": "texto /Users/x",
            "historial": [{"etapa": "refinado", "ts": f"2026-01-{dia}T10:00:00"},
                          {"etapa": "desplegado", "ts": f"2026-01-{dia}T11:00:00"}]})
    (logs / "trazas" / "ARQ-3.json").write_text("{roto")
    v = oficina.viaje(reposo, [], [{"clave": "ARQ-2", "coste": 0.3}], True)
    assert (v["clave"], v["en_curso"], v["version"], v["fin"]) == ("ARQ-2", False, "v1.2.3", "2026-01-02T11:00:00")
    assert (v["coste"], v["correcciones"], v["sin_contar"]) == (0.3, 0, False)
    assert "/Users" not in json.dumps(v)


def test_estado_publica_viaje_aunque_consumo_este_corrupto(logs, monkeypatch):
    _checkpoint(logs)
    ahora = dt.datetime(2026, 1, 1, 10, 5)
    (logs / "d.log").write_text(f"[2026-01-01 10:00:00] Lanzando agente en /x/repo-worktrees/{CLAVE}\n")
    (logs / "consumo.jsonl").write_bytes(b"\xff\n[1]\n")
    monkeypatch.setattr(oficina, "LOG", logs / "d.log")
    monkeypatch.setattr(oficina, "CONSUMO", logs / "consumo.jsonl")
    monkeypatch.setattr(oficina, "_semaforo_cacheado", lambda t: None)
    monkeypatch.setattr(oficina, "claves_con_pr_abierta", lambda: None)
    monkeypatch.setitem(oficina._cache, "t", time.time())
    monkeypatch.setitem(oficina._cache, "tickets", [])
    datos = oficina.estado(ahora)
    assert datos["viaje"]["fase"] == "planificada" and datos["viaje"]["coste"] is None


# --- ARQ-276: qué ocurre ahora, con qué motor y si la pasada sigue viva ---
AGENTE = f"Lanzando agente [S, tope 1.80 $eq] en /x/repo-worktrees/{CLAVE} (log: x)"
CORRECCION = f"Lanzando corrección (vuelta 1) en /x/repo-worktrees/{CLAVE}"
VALIDA = f"Validando {CLAVE} con Codex (log: x)"


@pytest.mark.parametrize("lineas, paso, minuto", [
    ([AGENTE], "agente", 1),
    ([AGENTE, VALIDA], "validacion", 2),
    ([AGENTE, VALIDA, CORRECCION], "correccion", 3),
    ([AGENTE, VALIDA, CORRECCION, VALIDA], "validacion", 4),
    ([AGENTE, VALIDA, f"PR abierto {CLAVE} → https://x/pull/1"], "pr", 3),
    ([AGENTE, "PR fusionado: https://x/pull/1 (abc)", "Publicado v1.2.3"], "publicacion", 2),
])
def test_paso_y_desde_cuando(logs, lineas, paso, minuto):
    v = oficina.viaje(_estado_d("Motor: codex (logs/motor)", *lineas), [], [], True)
    assert (v["paso"], v["paso_desde"], v["motor"]) == (paso, f"2026-01-01T10:0{minuto}:00", "codex")
    assert v["limite_min"] == (None if paso in ("pr", "publicacion") else 60)


def test_modelo_solo_de_este_viaje(logs):
    r = {"clave": CLAVE, "coste": 0.1, "motor": "claude", "modelo": "sonnet"}
    d = _estado_d("Motor: claude (logs/motor)", AGENTE)
    assert oficina.viaje(d, [], [{**r, "inicio": "2025-12-31T10:00:00"}], True)["modelo"] is None
    assert oficina.viaje(d, [], [{**r, "inicio": "2026-01-01T10:01:00"}], True)["modelo"] == "sonnet"
    assert oficina.viaje(_estado_d(AGENTE), [], [], True)["motor"] is None


@pytest.mark.parametrize("fin", [
    f"LÍMITE DE USO (desconocido) con {CLAVE}: pausa hasta 2026-01-01 18:02. You've hit your usage limit",
    "Motor: codex (logs/motor)",  # otra pasada tiene el cerrojo: la anterior murió
])
def test_una_pasada_cortada_no_sigue_trabajando(fin):
    assert _estado_d(AGENTE)["modo"] == "trabajando"
    assert _estado_d(AGENTE, fin)["modo"] != "trabajando"


@pytest.mark.parametrize("linea, motivo", [
    ("En pausa por límite de uso hasta 2026-01-01 18:02.", "límite de uso hasta 2026-01-01 18:02"),
    (f"LÍMITE DE USO (5h) con {CLAVE}: pausa hasta 2026-01-01 18:02. x", "límite de uso hasta 2026-01-01 18:02"),
    ("Despachador en pausa manual hasta 2026-01-02 10:44.", "pausa manual hasta 2026-01-02 10:44"),
])
def test_la_pausa_dice_motivo_y_hora(linea, motivo):
    d = _estado_d("No hay tickets pendientes", linea, "Salto 3 tickets con dependencias")
    assert (d["modo"], d["motivo"]) == ("durmiendo", motivo)
