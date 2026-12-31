"""ARQ-375: eventos legibles del despachador, con líneas reales anonimizadas."""
import datetime as dt
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import eventos  # noqa: E402

MUESTRA = (RAIZ / "tests" / "datos" / "eventos_despachador.txt").read_text(encoding="utf-8")
PROYECTOS = ("ARQ", "BOLO")


def _consultar(texto=MUESTRA, ahora=None, **filtros):
    return eventos.consultar(eventos.parsear(texto, PROYECTOS), filtros, 600, PROYECTOS, ahora)


def test_clasifica_las_lineas_reales():
    todos = _consultar(nivel="todos", limite="500")["eventos"]
    assert {e["tipo"] for e in todos} == set(eventos.TIPOS)
    assert {e["nivel"] for e in todos} == set(eventos.NIVELES)
    bloqueo = next(e for e in todos if e["tipo"] == "bloqueo")
    assert bloqueo["nivel"] == "error" and bloqueo["claves"][0].startswith("ARQ-")
    assert all(len(e["resumen"]) <= eventos.MAX_RESUMEN + 30 for e in todos)
    assert not any("/Users/" in e["resumen"] or "https://" in e["resumen"] for e in todos)


def test_conserva_original_claves_y_enlaces():
    hecho = next(e for e in _consultar(tipo="publicacion")["eventos"] if e["resumen"].startswith("ARQ"))
    assert hecho["original"].startswith("[") and "HECHO" in hecho["original"]
    assert hecho["enlaces"][0]["texto"].startswith("PR #")
    traza = next(e for e in _consultar(tipo="error")["eventos"] if "Traceback" in e["original"])
    assert traza["resumen"].startswith("Fallo interno") and 'File "' in traza["original"]


def test_la_rutina_solo_sale_si_se_pide():
    assert not any(e["nivel"] == "rutina" for e in _consultar()["eventos"])
    assert _consultar(nivel="todos")["coinciden"] == _consultar()["total"]


def test_filtra_por_nivel_tipo_proyecto_ticket_y_texto():
    assert {e["nivel"] for e in _consultar(nivel="error")["eventos"]} == {"error"}
    assert {e["tipo"] for e in _consultar(tipo="pausa")["eventos"]} == {"pausa"}
    clave = _consultar(tipo="bloqueo")["eventos"][0]["claves"][0]
    assert all(clave in e["claves"] for e in _consultar(ticket=clave.lower())["eventos"])
    assert _consultar(ticket=clave)["coinciden"] >= 1
    assert _consultar(proyecto="BOLO", ticket="ARQ-999999")["coinciden"] == 0
    assert _consultar(q="TRANSITORIO")["coinciden"] >= 1


def test_volumen_mensajes_largos_y_paginacion():
    texto = "".join(f"[2026-12-28 10:00:00] PR abierto ARQ-{n} → {'x' * 9000}\n" for n in range(3000))
    datos = _consultar(texto)
    assert datos["total"] == datos["coinciden"] == 3000 and len(datos["eventos"]) == eventos.TANDA
    assert datos["eventos"][0]["claves"] == ["ARQ-2999"]  # el más reciente primero
    assert len(datos["eventos"][0]["original"]) <= eventos.MAX_ORIGINAL + 1
    assert len(_consultar(texto, limite="100")["eventos"]) == 100
    assert len(_consultar(texto, limite="x")["eventos"]) == eventos.TANDA


def test_frescura_y_registro_sin_datos(tmp_path):
    texto = "[2026-12-28 10:00:00] No hay tickets pendientes.\n"
    assert _consultar(texto, dt.datetime(2026, 12, 28, 10, 15))["al_dia"]
    viejo = _consultar(texto, dt.datetime(2026, 12, 28, 11, 0))
    assert not viejo["al_dia"] and viejo["antiguedad_s"] == 3600
    vacio = _consultar("")
    assert vacio["legible"] and vacio["ultimo"] is None and not vacio["al_dia"]
    assert eventos.cargar(tmp_path / "no-existe.log", PROYECTOS) is None
    assert not eventos.consultar(None, {}, 600, PROYECTOS)["legible"]
    log = tmp_path / "d.log"
    log.write_text(texto)
    assert len(eventos.cargar(log, PROYECTOS)) == 1
    log.write_text(texto * 2)
    assert len(eventos.cargar(log, PROYECTOS)) == 2
    json.dumps(_consultar(texto))


def test_bloqueos_pausas_y_ruido_reales():
    por_inicio = {e["original"].split("] ", 1)[1][:12]: (e["tipo"], e["nivel"])
                  for e in _consultar(nivel="todos", limite="500")["eventos"] if e["original"].startswith("[")}
    for inicio, esperado in (("Siguiente ti", ("trabajo", "actividad")), ("LÍMITE DE US", ("pausa", "atencion")),
                             ("APARTADO ARQ", ("bloqueo", "atencion")), ("Sin motor pa", ("pausa", "atencion")),
                             ("Ollama no re", ("motor", "atencion")), ("Modo Nitro: ", ("ciclo", "rutina")),
                             ("Alternancia:", ("ciclo", "rutina")), ("No pude leer", ("error", "atencion")),
                             ("⚠️ BOLO-189:", ("trabajo", "atencion"))):
        assert por_inicio[inicio] == esperado, inicio


def test_una_traza_encadenada_es_un_solo_error_con_su_causa():
    texto = ("[2026-12-28 10:00:00] Motor: claude (auto)\n"
             "Traceback (most recent call last):\nsocket.gaierror: [Errno 8] nodename nor servname provided\n\n"
             "During handling of the above exception, another exception occurred:\n\n"
             "Traceback (most recent call last):\nurllib.error.URLError: <urlopen error>\n")
    errores = _consultar(texto, tipo="error")["eventos"]
    assert len(errores) == 1 and "URLError" in errores[0]["resumen"]
    sola = texto.split("\nDuring")[0]
    assert "socket.gaierror" in _consultar(sola, tipo="error")["eventos"][0]["resumen"]
