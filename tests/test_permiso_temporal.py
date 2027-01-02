"""ARQ-433: la autorización temporal en sombra deniega por defecto. Los casos inventados van marcados."""
import copy
import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts" / "poc"))
import permiso_temporal as pt  # noqa: E402

HISTORICO = RAIZ / "tests/fixtures/permiso_temporal_historico.json"  # muestra real
SHA = "a" * 40
AHORA = "2027-01-03T12:00:00Z"
# Sintéticos
PERMISO = {"version": 1, "origen": "propietario", "activado_utc": "2027-01-03T00:00:00Z",
           "fin_utc": "2027-01-06T00:00:00Z", "proyectos": ["ARQ", "BOLO"], "tallas": ["XS", "S"]}
CANDIDATO = {"proyecto": "ARQ", "ticket": "ARQ-900", "pr": 900, "talla": "S", "head_sha": SHA,
             "ticket_propio": True, "pr_propio": True, "ficheros": [["docs/costumbres.md", 20]], "borrados": [],
             "checks": {"sha": SHA, "estados": {"tests": "success", "revision-claude": "success"}},
             "revision": {"sha": SHA, "veredicto": "APROBADO", "independiente": True},
             "aceptacion": {"sha": SHA, "resultado": "ok"}}


def _con(base, **cambios):
    return {**copy.deepcopy(base), **cambios}


def test_candidato_completo_es_elegible_en_sombra_con_evidencia():
    r = pt.evaluar(CANDIDATO, PERMISO, AHORA)
    assert (r["modo"], r["decision"], r["causas"], r["sha"]) == ("sombra", "elegible", [], SHA)
    assert r["evaluado_utc"] and r["vigencia"]["fin_utc"] and r["ambito"]["tallas"] and r["revisor_aprueba"]


@pytest.mark.parametrize("permiso, causa", [
    (None, "ausente"),
    (_con(PERMISO, revocado_utc="2027-01-03T01:00:00Z"), "revocado"),
    (_con(PERMISO, fin_utc=AHORA), "vencido"),  # el instante exacto de fin ya no vale
    (_con(PERMISO, fin_utc="2027-01-06T00:00:01Z"), "duración"),
    (_con(PERMISO, activado_utc="2027-01-04T00:00:00Z"), "aún no activo"),
    (_con(PERMISO, meta_alcanzada_utc=AHORA), "mejora significativa"),
    (_con(PERMISO, autorrenovar=True), "no admitidos"),
    (_con(PERMISO, origen="ticket"), "propietario"),
    (_con(PERMISO, version=True), "versión"),
    (_con(PERMISO, tallas=["XS", "M"]), "ámbito de tallas"),
    (_con(PERMISO, fin_utc="2027-01-06T00:00:00"), "ilegible"),
    ({k: v for k, v in PERMISO.items() if k != "fin_utc"}, "ilegible"),
])
def test_permiso_no_vigente(permiso, causa):
    r = pt.evaluar(CANDIDATO, permiso, AHORA)
    assert r["decision"] == "no_elegible" and causa in "; ".join(r["causas"])


@pytest.mark.parametrize("cambios, causa", [
    ({"head_sha": "b" * 40}, "de otro SHA"),
    ({"head_sha": None}, "falta el SHA"),
    ({"checks": None}, "falta checks"),
    ({"checks": {"sha": SHA, "estados": {"tests": "success"}}}, "faltan checks: revision-claude"),
    ({"checks": {"sha": SHA, "estados": {"tests": "success", "revision-claude": "skipped"}}}, "sin éxito"),
    ({"revision": {"sha": SHA, "veredicto": "CAMBIOS NECESARIOS", "independiente": True}}, "no ha aprobado"),
    ({"revision": {"sha": SHA, "veredicto": "APROBADO"}}, "independiente"),
    ({"aceptacion": {"sha": SHA, "resultado": "sin_comprobar"}}, "aceptación"),
    ({"talla": "M"}, "talla"),
    ({"ticket": "BOLO-1"}, "ticket no es del proyecto"),
    ({"pr_propio": None}, "propios"),
    ({"ficheros": []}, "leer el diff"),
    ({"ficheros": [["data/a.json", 1]], "borrados": ""}, "leer el diff"),
    ({"ficheros": [["data/a.json", 1]], "borrados": {}}, "leer el diff"),
    ({"ficheros": [["data/a.json", 1]], "borrados": "data/a.json"}, "leer el diff"),
    ({"borrados": 5}, "leer el diff"),
    ({"ficheros": [["docs/a.png", -1]]}, "binarios"),
    ({"ficheros": [["docs/a.md", 601]]}, "no acotado"),
])
def test_candidato_no_elegible(cambios, causa):
    r = pt.evaluar(_con(CANDIDATO, **cambios), PERMISO, AHORA)
    assert r["decision"] == "no_elegible" and causa in "; ".join(r["causas"])


@pytest.mark.parametrize("ruta", [
    "scripts/despachador.py", "scripts/riesgo.py", ".github/workflows/ci.yml", "config/proyecto.json",
    "CLAUDE.md", "FACTORY_RULES.md", "scripts/gasto.py", "scripts/rrss.py", "requirements.txt",
    "db/migraciones/1.sql", "data/a.json", "docs/seguridad.md", "scripts/escaneo_secretos.py",
    "scripts/motores.py", "scripts/prompt-agente.md", "docs/publicacion.md", "scripts/poc/permiso_temporal.py",
    "tests/test_permiso_temporal.py", "tests/fixtures/permiso_temporal_historico.json", "x/autorizacion.py",
    "scripts/gitleaks.toml", "scripts/pr_solo_version.py", "plantillas/ci.yml", "scripts/ordenes_pr.py", "tests/test_ci.py",
])
def test_ningun_permiso_abre_rutas_reservadas_ni_a_si_mismo(ruta):
    candidato = _con(CANDIDATO, ficheros=[[ruta, 1]], borrados=[ruta])
    assert pt.evaluar(candidato, PERMISO, AHORA)["decision"] == "no_elegible"


@pytest.mark.parametrize("ruta", [
    "src/auth.py", "src/credenciales.py", "src/login.py", "src/token.py", "src/pagos.py", "src/saludo.py",
    "data/bands/supersubmarina.json", "data/usuarios.csv", "setup.py", "pip.conf", "CONTRIBUTING.md",
    "tests/test_saludo.py", "examples/x/app.js", "docs/datos/consumo.json", "docs/lecciones.md",
])
def test_solo_la_prosa_de_docs_es_elegible_aunque_el_diff_solo_anada(ruta):
    r = pt.evaluar(_con(CANDIDATO, ficheros=[[ruta, 1]], borrados=[]), PERMISO, AHORA)
    assert r["decision"] == "no_elegible"


def test_un_fichero_no_admitido_deniega_todo_el_diff():
    ficheros = [["docs/costumbres.md", 5], ["src/auth.py", 1]]
    r = pt.evaluar(_con(CANDIDATO, ficheros=ficheros), PERMISO, AHORA)
    assert r["decision"] == "no_elegible" and "src/auth.py" in "; ".join(r["causas"])


def test_rutas_del_proyecto_solo_anaden_y_el_candidato_no_las_cambia():
    candidato = _con(CANDIDATO, rutas_altas=[], permiso=PERMISO)
    assert pt.evaluar(candidato, PERMISO, AHORA, ("docs/*",))["decision"] == "no_elegible"
    assert pt.evaluar(candidato, None, AHORA)["decision"] == "no_elegible"


def test_esperas_separadas_y_desconocidas_no_son_cero():
    eventos = {"ci_inicio_utc": "2027-01-03T10:00:00Z", "ci_fin_utc": "2027-01-03T10:05:00Z",
               "aceptacion_inicio_utc": "2027-01-03T10:05:00Z", "aceptacion_fin_utc": "2027-01-03T10:09:00Z",
               "cuota_inicio_utc": "2027-01-03T10:09:00Z", "cuota_fin_utc": "2027-01-03T10:19:00Z",
               "listo_utc": "2027-01-03T10:19:00Z", "fusion_utc": "2027-01-03T11:19:00Z"}
    registros = [{"candidato": CANDIDATO, "evaluado_utc": AHORA, "eventos": eventos},
                 {"candidato": CANDIDATO, "evaluado_utc": AHORA, "eventos": {}}]
    r = pt.informe(registros, PERMISO)
    esperas = r["filas"][0]["esperas"]
    assert [esperas[t] for t in ("ci", "aceptacion", "cuota", "aprobacion")] == [5, 4, 10, 60]
    assert set(r["filas"][1]["esperas"].values()) == {None}
    assert r["evitable"] == {"minutos": 60, "observados": 1, "desconocidos": 1}
    assert pt.informe(registros, None)["evitable"]["minutos"] is None


def test_historico_real_no_inventa_evidencia():
    datos = json.loads(HISTORICO.read_text(encoding="utf-8"))
    r = pt.informe(datos["registros"], datos["permiso"])
    assert {f["ticket"].split("-")[0] for f in r["filas"]} == {"ARQ", "BOLO"}
    assert r["resumen"]["elegibles"]["prs"] == 0 and r["evitable"]["minutos"] is None
    assert r["resumen"]["todos"]["esperas"]["aprobacion"]["minutos"] is None
    assert [f["ticket"] for f in r["filas"] if f["diff_candidato"]] == []
