"""ARQ-268: la documentación está al día con el código, los datos y sus propios enlaces."""
import json
import re
import subprocess
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from xml.etree import ElementTree

import pytest

import config_despachador
import despachador
import diagramas
import documentacion as doc
import traspasos

RAIZ = Path(__file__).resolve().parent.parent
DATOS = json.loads((RAIZ / doc.DATOS).read_text(encoding="utf-8"))
coma = lambda v, n=2: f"{v:.{n}f}".replace(".", ",")


def leer(ruta):
    return (RAIZ / ruta).read_text(encoding="utf-8")


def test_documentacion_al_dia():
    problemas = doc.comprobar()
    assert not problemas, "\n" + "\n".join(problemas)


def test_generacion_determinista():
    assert doc.esperado() == doc.esperado()


@pytest.mark.parametrize("hecho", ["orden_auto", "tickets", "duracion"])
def test_comprobar_detecta_deriva_operativa(monkeypatch, hecho):
    # Otros módulos de tests recargan despachador durante la recogida.
    despachador_activo = doc._despachador()
    if hecho == "orden_auto":
        cargar = config_despachador.cargar

        def invertir_orden(*args, **kwargs):
            config = cargar(*args, **kwargs)
            return replace(config, motores_auto=config.motores_auto[::-1])

        monkeypatch.setattr(config_despachador, "cargar", invertir_orden)
    elif hecho == "tickets":
        monkeypatch.setattr(despachador_activo, "TICKETS_POR_PASADA", despachador_activo.TICKETS_POR_PASADA + 1)
    else:
        monkeypatch.setattr(despachador_activo, "PASADA_MAX", despachador_activo.PASADA_MAX + timedelta(minutes=1))
    assert any(p.startswith(f"{doc.INVENTARIO}: desfasado") for p in doc.comprobar())


# --- Las cifras del texto salen de la instantánea ---
def test_cifras_de_costes():
    texto = leer("docs/costes.md")
    topes = {t.nombre: t.tope for t in despachador.TALLAS.values()}
    for t in DATOS["claude"]["tallas"]:
        fila = [t["talla"], str(t["n"]), str(t["ok"]), coma(t["p25"]), coma(t["mediana"]), coma(t["p75"]),
                coma(topes[t["talla"]]), coma(t["minutos"], 1) + " min"]
        assert "| " + " | ".join(fila) + " |" in texto
    total = sum(f["coste"] for f in DATOS["claude"]["fases"])
    for f in DATOS["claude"]["fases"]:
        assert f"| {f['nombre']} | {f['llamadas']} | {coma(f['coste'])} |" in texto
    assert f"**Construir se lleva el {DATOS['claude']['fases'][0]['coste'] / total * 100:.0f} % del gasto.**" in texto
    ts = DATOS["claude"]["tallas"]
    fallido = sum(t["coste_fallido"] for t in ts) / sum(t["coste_total"] for t in ts) * 100
    assert f"**El {fallido:.0f} % del gasto en construir acabó en ejecuciones fallidas**" in texto
    tk = DATOS["claude"]["tokens"]
    entrada = tk["entrada"] + tk["cache_lectura"] + tk["cache_creacion"]
    assert f"**El {tk['cache_lectura'] / entrada * 100:.0f} % del contexto de entrada se lee de caché.**" in texto
    assert f"{coma(tk['cache_lectura'] / 1e6, 1)} de los {coma(entrada / 1e6, 1)} millones" in texto
    assert f"({DATOS['registros']} registros" in texto
    assert f"hay {DATOS['limites_de_uso']} ejecuciones que toparon" in leer("docs/arquitectura/motores-y-recuperacion.md")


def test_cifras_del_caso_real():
    texto, suma = leer("docs/ejemplos/ARQ-249.md"), 0.0
    for p in DATOS["caso"]["pasos"]:
        suma += p["coste"]
        assert re.search(rf"\| {coma(p['coste'], 4)} \| \**{coma(suma, 4)}\** \|", texto), p["id"]
    assert f"Coste acumulado: {coma(suma)} $eq" in leer("README.md")


def test_topes_citados_en_el_texto():
    from motor_codex import CodexAppServerAdapter
    assert f"tope de {coma(CodexAppServerAdapter.PRESUPUESTO_MAXIMO_USD)} $" in leer("docs/arquitectura/motores-y-recuperacion.md")
    assert f"| Tope por validación | {coma(despachador.TOPE_VALIDACION)} `$eq`" in leer("docs/costes.md")


# --- SVG ---
@pytest.mark.parametrize("ruta", sorted((RAIZ / doc.ASSETS).glob("*.svg")), ids=lambda r: r.name)
def test_svg_valido_y_accesible(ruta):
    raiz = ElementTree.parse(ruta).getroot()
    ns = "{http://www.w3.org/2000/svg}"
    assert raiz.get("role") == "img" and raiz.find(ns + "title").text and raiz.find(ns + "desc").text
    animado = "@keyframes" in ruta.read_text(encoding="utf-8")
    assert animado == ("estatico" not in ruta.name and not ruta.name.startswith("coste-"))


def _luminancia(hex_):
    canales = [int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4 for c in canales]
    return .2126 * r + .7152 * g + .0722 * b


@pytest.mark.parametrize("tema", diagramas.TEMAS)
def test_contraste_aa(tema):
    c = diagramas.TEMAS[tema]
    for texto in ("tinta", "suave", "control", "motor", "dato", "persona", "puerta", "externo"):
        for fondo in ("fondo", "tarjeta", "marco"):
            a, b = sorted((_luminancia(c[texto]), _luminancia(c[fondo])), reverse=True)
            assert (a + .05) / (b + .05) >= 4.5, f"{tema}: {texto} sobre {fondo}"
    a, b = sorted((_luminancia(c["agente"]), _luminancia(c["tarjeta"])), reverse=True)
    assert (a + .05) / (b + .05) >= 4.5, f"{tema}: agente"


# --- Comprobaciones ---
def test_detecta_enlaces_anclas_e_imagenes_rotos(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "README.md").write_text(
        "# Título: así\n[ok](#título-así) [no](#nada) [roto](falta.md) [web](https://x.example) `[código](x.md)`\n"
        '<img src="docs/x.svg">\n```\n[bloque](y.md)\n```\n', encoding="utf-8")
    assert doc.problemas_de_enlaces(tmp_path) == ["README.md: no existe el ancla → #nada",
                                                  "README.md: enlace roto → falta.md",
                                                  "README.md: enlace roto → docs/x.svg"]
    assert doc.problemas_de_contenido(tmp_path) == ["README.md: imagen sin texto alternativo"]


def test_detecta_documento_fuera_del_indice(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "README.md").write_text("[a](a.md)")
    (tmp_path / "docs" / "a.md").write_text("a")
    (tmp_path / "docs" / "b.md").write_text("b")
    assert [p for p in doc.problemas_de_contenido(tmp_path) if "índice" in p] == [
        "docs/b.md: no está en el índice; enlázalo desde docs/README.md"]


def test_detecta_svg_peligroso(tmp_path):
    carpeta = tmp_path / doc.ASSETS
    carpeta.mkdir(parents=True)
    (carpeta / "a.svg").write_text("<svg><script/></svg>")
    (carpeta / "b.svg").write_text("<svg><style>@keyframes x{}</style></svg>")
    assert len(doc.problemas_de_svg(tmp_path)) == 2


def test_disparadores_no_confunde_jobs():
    assert doc.disparadores("on:\n  push:\n    branches: [main]\n\n  # nota\n  schedule:\n\njobs:\n  tests:\n") == [
        "push", "schedule"]


# --- Impacto ---
def test_impacto_senala_y_se_satisface():
    pendiente = doc.analizar_impacto(["scripts/motores.py"])
    assert [(a["area"], a["al_dia"]) for a in pendiente] == [("motores", False)]
    assert doc.analizar_impacto(["scripts/motores.py", "docs/despachador.md"])[0]["al_dia"]
    assert doc.analizar_impacto(["tests/test_x.py", "notas/x.md"]) == []


def test_impacto_solo_enlaza_documentos_que_existen():
    for area, (_, docs) in doc.IMPACTO.items():
        for d in docs:
            assert (RAIZ / d).is_file(), f"{area}: {d}"


def test_justificacion_exige_motivo():
    assert doc.RE_NO_APLICA.search("ARQ-1: x\n\nDocs: no aplica — refactor interno")
    assert not doc.RE_NO_APLICA.search("Docs: no aplica — ")
    assert not doc.RE_NO_APLICA.search("Docs: no aplica — \nCo-Authored-By: x")


def test_instrucciones_para_agentes():
    for f in ("CLAUDE.md", "AGENTS.md"):
        assert "documentacion.py impacto" in leer(f) and "documentacion.py generar" in leer(f)


# --- Respaldo de lo que afirma docs/arquitectura/motores-y-recuperacion.md ---
def test_opencode_continua_un_ticket_a_medias_de_claude(tmp_path, monkeypatch):
    ruta = tmp_path / "ARQ-1"
    ruta.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "ARQ-1-x"], cwd=ruta, check=True)
    monkeypatch.setattr(despachador, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(despachador, "preparar_agentes_opencode", lambda carpeta: carpeta)
    almacen = traspasos.AlmacenEjecuciones(tmp_path / "logs")
    almacen.guardar(almacen.iniciar("ARQ-1", "ARQ-1-x", str(ruta)), "planificada", plan="PLAN DE CLAUDE")
    lanzados = []

    def orden(agente, *resto):
        lanzados.append((agente, "PLAN DE CLAUDE" in map(str, resto)))
        raise RuntimeError("fin")

    monkeypatch.setattr(despachador, "orden_opencode", orden)
    with pytest.raises(RuntimeError, match="fin"):
        despachador.lanzar_opencode("prompt", ruta, tmp_path / "agente.log")
    assert lanzados == [("programador", True)]
