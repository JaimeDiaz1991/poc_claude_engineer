"""ARQ-55: config/proyecto.json."""

import copy
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import config_proyecto as cp  # noqa: E402
import despachador as d  # noqa: E402

BASE = {"jira": {"sitio": "https://x.atlassian.net/", "board": "B"},
        "proyectos": [{"clave": "ABC", "repo": ".", "en_actions": True}, {"clave": "XYZ", "repo": "../otro"}]}


def test_config_real_conserva_el_comportamiento():
    todos = d.construir_proyectos(cp.cargar(), {})
    assert list(todos) == ["ARQ", "BOLO"]
    assert todos["ARQ"].repo == d.RAIZ_DESPACHADOR
    assert todos["ARQ"].checks == ("tests",)
    assert todos["BOLO"].repo == d.RAIZ_DESPACHADOR.parent / "bolometro"
    assert todos["BOLO"].checks == ("tests",)
    assert list(d.filtrar_proyectos(todos, {"DESPACHADOR_EN_ACTIONS": "1"})) == ["ARQ"]


def test_ejemplo_valido_y_repo_por_entorno():
    cfg = cp.cargar(RAIZ / "config" / "proyecto.ejemplo.json")
    assert cfg.schema_version == 1
    assert cfg.proyectos[0].checks == ("tests",)
    assert d.construir_proyectos(cfg, {"DESPACHADOR_REPO_ABC": "/tmp/r"})["ABC"].repo == Path("/tmp/r")


def test_checks_adicionales_se_conservan_en_el_runtime():
    datos = copy.deepcopy(BASE)
    datos["proyectos"][0]["checks"] = ["tests", "lint"]
    cfg = cp.validar(datos)
    assert d.construir_proyectos(cfg, {})["ABC"].checks == ("tests", "lint")


def test_schema_version_legado_y_no_compatible():
    assert cp.validar(copy.deepcopy(BASE)).schema_version == 1
    datos = copy.deepcopy(BASE)
    datos["schema_version"] = 2
    with pytest.raises(cp.ErrorProyecto, match="versión no compatible"):
        cp.validar(datos)


@pytest.mark.parametrize("campo,valor,mensaje", [
    ("clave", "abc", "clave de Jira"), ("tests", [], "lista no vacía"), ("tests", ['a "b'], "comillas"),
    ("checks", [], "lista no vacía"), ("checks", ["lint"], "check obligatorio"),
    ("checks", ["tests", "tests"], "no puede repetir"),
    ("publicacion", "ftp", "debe ser una de"), ("web", "http://x", "https"), ("otra", 1, "desconocida"),
    ("clave", "XYZ", "repetidas"),
])
def test_errores_claros(campo, valor, mensaje):
    datos = copy.deepcopy(BASE)
    datos["proyectos"][0][campo] = valor
    with pytest.raises(cp.ErrorProyecto, match=mensaje):
        cp.validar(datos)


def test_fichero_ausente(tmp_path):
    with pytest.raises(cp.ErrorProyecto, match="proyecto.ejemplo.json"):
        cp.cargar(tmp_path / "no.json")


# ARQ-56: bloques del prompt y comandos de verificación por proyecto

def test_bloques_del_prompt_segun_proyecto():
    import despachador as d
    texto = "a\n<!-- BLOQUE:web -->\nsw\n<!-- /BLOQUE:web -->\nb\n"
    assert d.aplicar_bloques(texto, ("web",)) == "a\nsw\nb\n"
    assert d.aplicar_bloques(texto, ()) == "a\nb\n"
    with pytest.raises(RuntimeError):
        d.aplicar_bloques("<!-- BLOQUE:web -->\nsin cierre\n", ("web",))


def test_verificacion_usa_los_comandos_del_proyecto(monkeypatch):
    import dataclasses
    import despachador as d
    arq = dataclasses.replace(d.TODOS_LOS_PROYECTOS["ARQ"], tests=("make check",))
    monkeypatch.setitem(d.TODOS_LOS_PROYECTOS, "ARQ", arq)
    assert d.texto_verificacion("ARQ-1") == "`make check`"
    normas = d.normas_de_consumo(d.TALLAS["talla-xs"], clave="ARQ-1")
    assert "`make check`" in normas and "pytest" not in normas


def test_bloques_mal_declarados():
    import config_proyecto
    datos = {"jira": {"sitio": "https://x.example", "board": "B"},
             "proyectos": [{"clave": "AB", "repo": ".", "bloques": "web"}]}
    with pytest.raises(config_proyecto.ErrorProyecto):
        config_proyecto.validar(datos)


class TestPublicacionEnchufable:
    """ARQ-57: modos ninguna/cloudflare/script y parámetros de Cloudflare."""

    def proyecto(self, **extra):
        return cp.validar({
            "jira": {"sitio": "https://x.atlassian.net", "board": "B"},
            "proyectos": [{"clave": "AB", "repo": ".", **extra}]}).proyectos[0]

    def test_modos(self):
        for dado, modo in (("auto", "cloudflare"), ("ninguna", "ninguna"), ("cloudflare", "cloudflare"),
                           ("script", "script"), ("deploy-ci", "ninguna")):
            salidas = cp.salidas_publicacion(self.proyecto(publicacion=dado))
            assert salidas["modo"] == modo

    def test_parametros_cloudflare(self):
        s = cp.salidas_publicacion(self.proyecto(cloudflare={"worker": "mi-web", "directorio": "dist"}))
        assert (s["worker"], s["directorio"], s["secreto_token"]) == ("mi-web", "dist", "CLOUDFLARE_API_TOKEN")

    def test_rechaza_valores_peligrosos(self):
        for mal in ({"worker": "a b"}, {"directorio": "../x"}, {"directorio": "a\nmodo=script"},
                    {"secreto_token": "GITHUB_TOKEN"}, {"otra": "x"}):
            with pytest.raises(cp.ErrorProyecto):
                self.proyecto(cloudflare=mal)


def test_modo_ninguna_sin_publicar_yml_solo_etiqueta_y_publica_release(tmp_path, monkeypatch):
    """ARQ-57: con «ninguna» no se ejecuta ningún script de publicación."""
    import dataclasses
    llamadas = []
    proyecto = dataclasses.replace(d.TODOS_LOS_PROYECTOS["ARQ"], publicacion="ninguna")
    monkeypatch.setitem(d.TODOS_LOS_PROYECTOS, "ARQ", proyecto)
    monkeypatch.setattr(d, "sh", lambda *a, **k: llamadas.append(a) or "")
    d._publicar_lo_fusionado({"clave": "ARQ-1", "resumen": "r"}, tmp_path, "rama", "1.0.0", "url", "a" * 40)
    assert any(a[:3] == ("gh", "release", "create") for a in llamadas)
    assert not any(str(a[0]).endswith(".sh") for a in llamadas)


class TestPreview:
    """ARQ-95: preview por PR."""

    def proyecto(self, **extra):
        return cp.validar({
            "jira": {"sitio": "https://x.atlassian.net", "board": "B"},
            "proyectos": [{"clave": "AB", "repo": ".", **extra}]}).proyectos[0]

    def test_desactivada_por_defecto(self):
        p = self.proyecto(web="https://w.sub.workers.dev")
        assert p.preview is False
        assert cp.url_preview(p, 3) == ""

    def test_url_del_pr(self):
        p = self.proyecto(web="https://w.sub.workers.dev/", preview=True)
        assert cp.url_preview(p, 12) == "https://w-pr-12.sub.workers.dev"

    @pytest.mark.parametrize("extra", [
        {"preview": "si", "web": "https://w.sub.workers.dev"},
        {"preview": True},
        {"preview": True, "web": "https://ejemplo.com"},
        {"preview": True, "web": "https://w.sub.workers.dev/ruta"},
    ])
    def test_rechaza(self, extra):
        with pytest.raises(cp.ErrorProyecto):
            self.proyecto(**extra)

    def test_config_real(self):
        assert {p.clave: p.preview for p in cp.cargar().proyectos} == {"ARQ": False, "BOLO": True}
