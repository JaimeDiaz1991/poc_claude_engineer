"""Tests de scripts/costes_sesion.py con transcripciones y Jira sintéticos (ARQ-146)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import costes_sesion as cs  # noqa: E402


def turno(ident, hora, salida=100, modelo="claude-sonnet-x"):
    return {"type": "assistant", "entrypoint": "cli", "timestamp": f"2026-01-01T{hora}:00.000Z",
            "message": {"id": ident, "model": modelo,
                        "usage": {"input_tokens": 10, "output_tokens": salida}}}


def escribir(ruta, *datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("\n".join(json.dumps(d) for d in datos) + "\nlinea corrupta\n")


def f(hora):
    return cs._fecha(f"2026-01-01T{hora}:00+0000")


def test_tramos_revision_sigue_abierta():
    cambios = [(f("10:00"), "En curso"), (f("11:00"), "En revisión"), (f("12:00"), "Finalizada"),
               (f("13:00"), "En curso")]
    assert cs.tramos_en_curso(cambios) == [(f("10:00"), f("12:00")), (f("13:00"), None)]


def test_tramos_admite_estados_en_ingles():
    cambios = [(f("10:00"), "In Progress"), (f("11:00"), "In Review"), (f("12:00"), "Done"),
               (f("13:00"), "In Progress"), (f("14:00"), "To Do")]
    assert cs.tramos_en_curso(cambios) == [(f("10:00"), f("12:00")), (f("13:00"), f("14:00"))]


def test_leer_despachador_reconoce_las_tres_formas_de_log(tmp_path):
    for i, nombre in enumerate(("ARQ-1-20260101-100000", "ARQ-2-v2-20260101-100000",
                                "ARQ-3-validacion-20260101-100000")):
        (tmp_path / f"{nombre}.log").write_text(f'{{"session_id": "s{i}"}}')
    (tmp_path / "ARQ-4-otra-20260101-100000.log").write_text('{"session_id": "s9"}')
    sesiones, ventanas = cs.leer_despachador(tmp_path)
    assert sesiones == {"s0", "s1", "s2"}
    assert sorted(ventanas) == ["ARQ-1", "ARQ-2", "ARQ-3"]


def test_total_sesion_acumulado_y_reiniciado():
    assert cs.total_sesion([1.0, 2.0]) == 2.0
    assert cs.total_sesion([1.0, 3.0, 0.5, 1.0]) == 4.0


def test_reparto_cuadra_con_solapes_subagentes_y_duplicados(tmp_path):
    escribir(tmp_path / "s1.jsonl", turno("a", "10:00", 1), turno("a", "10:00", 100),
             turno("b", "10:30"), {"type": "cost-state", "totalCostUSD": 1.000001},
             turno("c", "14:00"))
    escribir(tmp_path / "s1" / "subagents" / "x.jsonl", turno("d", "10:10"), turno("a", "10:00"))
    sesiones = cs.leer_sesiones([tmp_path])
    assert len(sesiones["s1"]["turnos"]) == 4
    tramos = {"ARQ-1": [(f("09:00"), f("11:00"))], "ARQ-2": [(f("10:20"), f("11:00"))]}
    ejecuciones, sin_asignar, total = cs.repartir(sesiones, tramos)
    micro = sum(round(e["usd"] * 1e6) for v in ejecuciones.values() for e in v)
    assert micro + sin_asignar == total
    assert micro == 1000001
    assert sin_asignar > 0  # el turno posterior al total se estima y no tiene ticket
    assert ejecuciones["ARQ-2"][0]["id"] == "sesion-s1-ARQ-2"
    assert ejecuciones["ARQ-2"][0]["tokens"]["salida"] == 50


def test_ventana_del_despachador_no_se_cuenta(tmp_path):
    escribir(tmp_path / "s1.jsonl", turno("a", "10:00"))
    tramos = {"ARQ-1": [(f("09:00"), None)]}
    ejecuciones, sin_asignar, total = cs.repartir(cs.leer_sesiones([tmp_path]), tramos, tramos)
    assert ejecuciones == {} and sin_asignar == total > 0


def test_carpetas_incluye_worktrees(tmp_path):
    for nombre in ("-x-repo", "-x-repo-worktrees-ARQ-1", "-x-otro",
                   "-x--agentes-lab-worktrees-repo-0a1b2c-local-ARQ-1",
                   "-x--agentes-lab-worktrees-otro-0a1b2c-local-ARQ-1",
                   "-x--agentes-lab-worktrees-repo-otro-0a1b2c-local-ARQ-1"):
        (tmp_path / nombre).mkdir()
    assert [c.name for c in cs.carpetas_proyecto(tmp_path, Path("/x/repo"))] == [
        "-x--agentes-lab-worktrees-repo-0a1b2c-local-ARQ-1", "-x-repo", "-x-repo-worktrees-ARQ-1"]


class NoEncontrado(Exception):
    code = 404


class Jira:
    """Api falsa: un ticket cerrado con talla y campos vacíos."""

    def __init__(self):
        self.propiedad, self.escrituras, self.campos = None, 0, {}
        self.nombres = {"c1": "Presupuesto (EUR)", "c2": "Coste real (EUR)",
                        "c3": "Cuota real (%)", "c4": "Tokens"}

    def __call__(self, metodo, ruta, cuerpo=None, params=None):
        if metodo == "PUT":
            self.escrituras += 1
            if ruta.endswith("consumo-agentes"):
                self.propiedad = cuerpo
            else:
                self.campos.update(cuerpo["fields"])
            return None
        if ruta.endswith("/field"):
            return [{"id": i, "name": n} for i, n in self.nombres.items()]
        if ruta.endswith("/search/jql"):
            return {"issues": [{"key": "ARQ-1", "fields": {
                "labels": ["talla-m"], "status": {"statusCategory": {"key": "done"}}}}]}
        if ruta.endswith("/changelog"):
            estado = lambda hora, a: {"created": f"2026-01-01T{hora}:00.000+0000",
                                      "items": [{"field": "status", "toString": a}]}
            return {"isLast": True, "values": [estado("09:00", "En curso"), estado("11:00", "Finalizada")]}
        if ruta.endswith("/editmeta"):
            return {"fields": {i: {"name": n} for i, n in self.nombres.items()}}
        if ruta.endswith("consumo-agentes"):
            if self.propiedad is None:
                raise NoEncontrado()
            return {"value": self.propiedad}
        return {"fields": {"c1": self.campos.get("c1")}}


def test_main_simula_aplica_y_no_duplica(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cs, "_raiz_principal", lambda: Path("/x/repo"))
    monkeypatch.setenv("DESPACHADOR_LOGS", str(tmp_path / "logs"))
    escribir(tmp_path / "-x-repo" / "s1.jsonl", turno("a", "10:00"))
    jira = Jira()
    base = ["--transcripciones", str(tmp_path)]

    assert cs.main(["--recuperar", *base], api=jira) == 0
    assert jira.escrituras == 0 and "ARQ-1" in capsys.readouterr().out

    assert cs.main(["--ticket", "ARQ-1", "--simular", *base], api=jira) == 0
    assert jira.escrituras == 0 and "Simulación" in capsys.readouterr().out

    args = ["--ticket", "ARQ-1", *base]
    assert cs.main(args, api=jira) == 0
    primera = jira.propiedad
    assert cs.main(args, api=jira) == 0
    assert jira.propiedad == primera
    assert list(primera["ejecuciones"]) == ["sesion-s1-ARQ-1"]
    assert set(jira.campos) == {"c1", "c2", "c3", "c4"}


def test_main_devuelve_1_si_no_se_puede_guardar(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "_raiz_principal", lambda: Path("/x/repo"))
    monkeypatch.setenv("DESPACHADOR_LOGS", str(tmp_path / "logs"))
    escribir(tmp_path / "-x-repo" / "s1.jsonl", turno("a", "10:00"))
    jira = Jira()

    def rota(metodo, ruta, cuerpo=None, params=None):
        if metodo == "PUT":
            raise OSError("sin red")
        return jira(metodo, ruta, cuerpo, params)

    assert cs.main(["--ticket", "ARQ-1", "--aplicar", "--transcripciones", str(tmp_path)], api=rota) == 1


def test_main_consulta_tambien_los_proyectos_locales(tmp_path, monkeypatch):
    import config_proyecto
    monkeypatch.setattr(cs, "_raiz_principal", lambda: Path("/x/repo"))
    monkeypatch.setenv("DESPACHADOR_LOGS", str(tmp_path / "logs"))
    config_proyecto.guardar_local(tmp_path / "logs", "THERMO", "/x/thermo", "ninguna")
    escribir(tmp_path / "-x-repo" / "s1.jsonl", turno("a", "10:00"))
    jira, jql = Jira(), []

    def api(metodo, ruta, cuerpo=None, params=None):
        if ruta.endswith("/search/jql"):
            jql.append(params["jql"])
        return jira(metodo, ruta, cuerpo, params)

    assert cs.main(["--recuperar", "--transcripciones", str(tmp_path)], api=api) == 0
    assert jql[0].startswith("project in (ARQ, BOLO, THERMO)")
