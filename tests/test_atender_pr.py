"""ARQ-336: poner al día los PR abiertos, con git temporal y gh simulado."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import atender_pr  # noqa: E402
import despachador as d  # noqa: E402

ATENDER_REAL = d.atender_prs_abiertos  # conftest la anula en cada test
FUSIONAR_REAL = d.fusionar_con_puerta


def git(ruta, *args):
    return subprocess.run(["git", *args], cwd=ruta, check=True, capture_output=True, text=True).stdout.strip()


def escribir(ruta, ficheros, mensaje):
    for nombre, texto in ficheros.items():
        (ruta / nombre).write_text(texto)
    git(ruta, "add", "-A")
    git(ruta, "commit", "-m", mensaje)


class Mundo:
    def __init__(self, tmp_path, monkeypatch):
        self.origin, self.repo, self.raiz = tmp_path / "origin.git", tmp_path / "repo", tmp_path / "wt"
        self.raiz.mkdir()
        git(tmp_path, "init", "--bare", "-b", "main", str(self.origin))
        git(tmp_path, "clone", str(self.origin), str(self.repo))
        git(self.repo, "config", "user.email", "a@example.invalid")
        git(self.repo, "config", "user.name", "a")
        git(self.repo, "checkout", "-b", "main")
        escribir(self.repo, {"VERSION": "1.0.0\n", "app.txt": "base\n"}, "base")
        git(self.repo, "push", "origin", "main")
        self.prs, self.checks, self.en_main = [], {}, "success"
        self.gh, self.comentarios, self.correcciones, self.logs = [], [], [], []
        self.real = d.sh_resultado
        real_sh = d.sh

        def sh(*args, **kw):
            if args[0] == "gh" and "/statuses/" in " ".join(args[:3]):
                if self.falla_status == "publicar":
                    raise RuntimeError("HTTP 502")
                campos = dict(a.split("=", 1) for a in args[4::2])
                sha = args[2].rsplit("/", 1)[1]
                self.publicados.append((sha, campos["state"], campos["description"]))
                self.status.setdefault(sha, []).insert(0, campos)
                return ""
            if args[0] == "gh":
                self.gh.append(args)
                return ""
            return real_sh(*args, **kw)

        self.jira, self.rojo, self.review, self.log_check = [], "", False, "boom token=abc123"
        self.status, self.publicados, self.falla_status = {}, [], ""
        monkeypatch.setattr(d, "sh", sh)
        monkeypatch.setattr(d, "jira", lambda *a: self.jira.append(a))
        monkeypatch.setattr(d, "sh_resultado", self.ejecutar)
        monkeypatch.setattr(d, "log", self.logs.append)
        self.estados = []
        monkeypatch.setattr(d, "anotar_estado", lambda t, fase, detalle, *a, **kw: self.estados.append(fase))
        monkeypatch.setattr(d, "comentar", lambda k, t: self.comentarios.append((k, t)))
        monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
        monkeypatch.setattr(d, "preparar_raiz_worktrees", lambda _p: self.raiz)
        monkeypatch.setattr(d, "PROYECTOS", {"ARQ": d.Proyecto("ARQ", self.repo, "", autonomia=2)})

    def ejecutar(self, *args, cwd=None, timeout=120):
        if args[0] != "gh":
            return self.real(*args, cwd=cwd, timeout=timeout)
        self.gh.append(args)
        if args[:3] == ("gh", "pr", "list"):
            return 0, json.dumps(self.prs if "body" in args[-1] else []), ""
        if args[:3] == ("gh", "run", "view"):
            return 0, self.log_check, ""
        if args[:3] == ("gh", "run", "rerun"):
            return 0, "", ""
        if args[:3] == ("gh", "pr", "view"):
            sha = next(p for p in self.prs if p["url"] == args[3]).get("headRefOid", "")
            review = {"state": "CHANGES_REQUESTED", "author": {"login": "bot"}, "commit": {"oid": sha},
                      "body": "falta un caso"}
            return 0, json.dumps({"reviewDecision": "CHANGES_REQUESTED" if self.review else "",
                                  "headRefOid": sha, "reviews": [review] if self.review else []}), ""
        if args[:3] == ("gh", "pr", "checks") and self.rojo:
            return 1, json.dumps([{"name": self.rojo, "bucket": "fail", "startedAt": "2026-12-20T10:00:00Z",
                                   "workflow": d.WORKFLOW_DE_CHECK.get(self.rojo, ""),
                                   "link": "https://github.com/o/r/actions/runs/1/job/2"}]), ""
        if args[:3] == ("gh", "pr", "checks"):
            bucket = self.checks.get(args[3], "pass")
            return 0, json.dumps([{"name": n, "bucket": bucket, "workflow": d.WORKFLOW_DE_CHECK.get(n, ""),
                                   "startedAt": "2026-12-20T10:00:00Z"} for n in d.CHECKS_REQUERIDOS]), ""
        if args[:2] == ("gh", "api") and "/statuses?" in args[2]:
            if self.falla_status == "leer":
                return 1, '{"message": "Bad Gateway"}', "HTTP 502"
            return 0, json.dumps(self.status.get(args[2].split("/commits/")[1].split("/")[0], [])), ""
        if args[:2] == ("gh", "api"):
            return 0, json.dumps({"check_runs": [{"name": n, "conclusion": self.en_main}
                                                 for n in d.CHECKS_REQUERIDOS]}), ""
        raise AssertionError(args)

    def pr(self, numero, ficheros, mergeable="CONFLICTING", **extra):
        rama = f"ARQ-{numero}-algo"
        git(self.repo, "checkout", "-b", rama, "main")
        escribir(self.repo, ficheros, f"ARQ-{numero}: cambio")
        git(self.repo, "push", "origin", rama)
        git(self.repo, "checkout", "main")
        git(self.repo, "branch", "-D", rama)
        datos = {"number": numero, "url": f"https://github.com/o/r/pull/{numero}", "title": f"ARQ-{numero}: x (v1.0.1)",
                 "body": "🤖 Desarrollado por el despachador de agentes.", "headRefName": rama,
                 "baseRefName": "main", "isCrossRepository": False, "mergeable": mergeable,
                 "reviewDecision": "", "autoMergeRequest": None, **extra}
        self.prs.append(datos)
        return datos

    def avanzar_main(self, ficheros):
        escribir(self.repo, ficheros, "main avanza")
        git(self.repo, "push", "origin", "main")

    def punta(self, numero):
        return git(self.origin, "rev-parse", f"ARQ-{numero}-algo")

    def ver(self, numero, fichero):
        return git(self.origin, "show", f"ARQ-{numero}-algo:{fichero}")

    def atender(self, motivo="", resolver=True):
        def corregir(t, ruta, hallazgos, vuelta, origen):
            self.correcciones.append((vuelta, hallazgos))
            if not resolver:
                raise RuntimeError("tests rojos")
            escribir(ruta, {"app.txt": "los dos\n"}, f"{t['clave']}: resuelve")

        atender_pr.atender_prs(d, detalle=lambda k: {"clave": k, "tipo": "Tarea"},
                               puede_modelo=lambda t: motivo, corregir=corregir)


@pytest.fixture
def m(tmp_path, monkeypatch):
    return Mundo(tmp_path, monkeypatch)


def test_rama_en_worktree_activo_se_salta_sin_rescate_y_sin_repetir_aviso(m, monkeypatch, tmp_path):
    pr = m.pr(1, {"app.txt": "rama\n"})
    activo = tmp_path / "worktree-humano"
    git(m.repo, "worktree", "add", "--track", "-b", pr["headRefName"], str(activo),
        f"origin/{pr['headRefName']}")
    (activo / "trabajo-humano.txt").write_text("no tocar\n")

    m.atender()
    m.atender()

    assert (activo / "trabajo-humano.txt").read_text() == "no tocar\n"
    assert not git(m.repo, "branch", "--list", "rescate/*", "--format=%(refname:short)")
    assert sum("espero para atender" in linea for linea in m.logs) == 1
    estado = json.loads((m.repo.parent / "logs" / atender_pr.ESTADO).read_text())
    assert estado[pr["url"]]["worktree_ocupado"] == {
        "rama": pr["headRefName"], "ruta": str(activo), "head": m.punta(1)}

    git(m.repo, "worktree", "remove", "--force", str(activo))
    llamadas = []
    with monkeypatch.context() as contexto:
        contexto.setattr(atender_pr, "_atender", lambda *args: llamadas.append(args[2]["url"]) or False)
        m.atender()
    assert llamadas == [pr["url"]]
    estado = json.loads((m.repo.parent / "logs" / atender_pr.ESTADO).read_text())
    assert not estado[pr["url"]].get("worktree_ocupado")


def test_abrir_worktree_vuelve_a_comprobar_antes_de_rescatar_rama(m, monkeypatch, tmp_path):
    pr = m.pr(1, {"app.txt": "rama\n"})
    activo = tmp_path / "worktree-humano"
    git(m.repo, "worktree", "add", "--track", "-b", pr["headRefName"], str(activo),
        f"origin/{pr['headRefName']}")
    monkeypatch.setattr(d, "rescatar_rama", lambda *a, **k: pytest.fail("no debe crear rescate"))

    with pytest.raises(atender_pr.ErrorWorktreeOcupado, match="ya está en uso"):
        atender_pr._abrir_worktree(d, d.PROYECTOS["ARQ"], "ARQ-1", pr["headRefName"])

    assert git(activo, "branch", "--show-current") == pr["headRefName"]
    assert not git(m.repo, "branch", "--list", "rescate/*", "--format=%(refname:short)")


def test_abrir_worktree_reutiliza_su_propio_worktree_activo(m, tmp_path):
    pr = m.pr(1, {"app.txt": "rama\n"})
    destino = m.raiz / "ARQ-1-pr"
    git(m.repo, "worktree", "add", "--track", "-b", pr["headRefName"], str(destino),
        f"origin/{pr['headRefName']}")
    (destino / "checkpoint.txt").write_text("conservar\n")

    abierto = atender_pr._abrir_worktree(d, d.PROYECTOS["ARQ"], "ARQ-1", pr["headRefName"])

    assert abierto == destino
    assert (destino / "checkpoint.txt").read_text() == "conservar\n"
    assert git(destino, "branch", "--show-current") == pr["headRefName"]


@pytest.mark.parametrize("decision", ["", "REVIEW_REQUIRED"])
def test_solo_version_se_integra_y_sube_sin_modelo(m, decision):
    m.pr(1, {"VERSION": "1.0.1\n", "a.txt": "a\n"}, reviewDecision=decision)
    antes = m.punta(1)
    m.avanzar_main({"VERSION": "1.1.0\n"})
    m.atender()
    assert m.ver(1, "VERSION") == "1.2.0"
    assert m.correcciones == []
    git(m.origin, "merge-base", "--is-ancestor", antes, m.punta(1))  # sin --force
    git(m.origin, "merge-base", "--is-ancestor", "main", m.punta(1))
    assert not any(a[:3] == ("gh", "pr", "merge") for a in m.gh)
    assert any(a[:3] == ("gh", "pr", "edit") and "(v1.2.0)" in a[-1] for a in m.gh)
    assert list(m.raiz.iterdir()) == []


def test_un_pr_por_pasada_primero_el_mas_cercano_a_fusionarse(m):
    m.pr(1, {"VERSION": "1.0.1\n"}, reviewDecision="CHANGES_REQUESTED")
    m.pr(2, {"VERSION": "1.0.1\n", "b.txt": "b\n"})
    antes = m.punta(1), m.punta(2)
    m.avanzar_main({"VERSION": "1.1.0\n"})
    m.atender()
    assert m.punta(1) == antes[0] and m.punta(2) != antes[1]


def test_rojo_arreglado_en_main_se_integra_una_sola_vez(m):
    pr = m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    m.checks[pr["url"]] = "fail"
    m.avanzar_main({"arreglo.txt": "ok\n"})
    m.atender()
    primera = m.punta(1)
    assert m.ver(1, "arreglo.txt") == "ok"
    assert m.correcciones == []
    m.avanzar_main({"otro.txt": "x\n"})
    m.atender()  # sigue rojo tras integrar main: es del diff
    assert m.punta(1) != primera and [v for v, _ in m.correcciones] == [1]


@pytest.mark.parametrize("bucket,en_main", [("pass", "success"), ("fail", "failure"), ("pending", "success")])
def test_no_se_toca(m, bucket, en_main):
    pr = m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    m.checks[pr["url"]], m.en_main = bucket, en_main
    antes = m.punta(1)
    m.avanzar_main({"arreglo.txt": "ok\n"})
    m.atender()
    assert m.punta(1) == antes


@pytest.mark.parametrize("extra", [{"body": "hecho a mano"}, {"isCrossRepository": True},
                                   {"headRefName": "mi-rama"}, {"baseRefName": "otra"}])
def test_no_toca_pr_ajenos(m, extra):
    m.pr(1, {"VERSION": "1.0.1\n"})
    antes = m.punta(1)
    m.prs[0].update(extra)
    m.avanzar_main({"VERSION": "1.1.0\n"})
    m.atender()
    assert m.punta(1) == antes


def test_otro_conflicto_vuelve_al_programador(m):
    m.pr(1, {"app.txt": "rama\n", "VERSION": "1.0.1\n"})
    m.avanzar_main({"app.txt": "main\n", "VERSION": "1.1.0\n"})
    m.atender()
    assert [v for v, _ in m.correcciones] == [1] and "app.txt" in m.correcciones[0][1]
    assert m.ver(1, "app.txt") == "los dos" and m.ver(1, "VERSION") == "1.2.0"


def test_agotadas_dos_vueltas_el_ticket_dice_que_choca(m):
    m.pr(1, {"app.txt": "rama\n"})
    antes = m.punta(1)
    m.avanzar_main({"app.txt": "main\n"})
    for _ in range(4):
        m.atender(resolver=False)
    assert [v for v, _ in m.correcciones] == [1, 2]
    assert len(m.comentarios) == 1 and "app.txt" in m.comentarios[0][1]
    assert m.punta(1) == antes


def test_sin_presupuesto_no_lanza_ni_gasta_intento(m):
    m.pr(1, {"app.txt": "rama\n"})
    m.avanzar_main({"app.txt": "main\n"})
    m.atender(motivo="presupuesto")
    assert m.correcciones == []
    m.atender()
    assert [v for v, _ in m.correcciones] == [1]


def test_con_automerge_sin_confirmar_no_sube(m, monkeypatch):
    m.pr(1, {"VERSION": "1.0.1\n"}, autoMergeRequest={"enabledAt": "x"})
    antes = m.punta(1)
    m.avanzar_main({"VERSION": "1.1.0\n"})
    monkeypatch.setattr(d, "desactivar_automerge", lambda *a: None)
    m.atender()
    assert m.punta(1) == antes


def test_pr_que_siempre_falla_no_tapa_a_los_demas(m):
    m.pr(1, {"app.txt": "rama\n"})
    m.pr(2, {"VERSION": "1.0.1\n"})
    antes = m.punta(2)
    m.avanzar_main({"app.txt": "main\n", "VERSION": "1.1.0\n"})
    m.atender(resolver=False)
    assert m.punta(2) == antes and m.estados[-1] == "bloqueado"
    m.atender(resolver=False)
    assert m.punta(2) != antes


@pytest.mark.parametrize("error", ["tope", "limite"])
def test_tope_agota_y_limite_de_uso_no_gasta_intento(m, error):
    m.pr(1, {"app.txt": "rama\n"})
    m.avanzar_main({"app.txt": "main\n"})
    lanzados = []

    def corregir(*_a):
        lanzados.append(1)
        if error == "tope":
            raise d.ErrorTope("sin tope")
        raise d.ErrorLimiteUso("límite", d.dt.datetime(2026, 12, 25, 12))

    for _ in range(2):
        try:
            atender_pr.atender_prs(d, detalle=lambda k: {"clave": k, "tipo": "Tarea"},
                                   puede_modelo=lambda t: "", corregir=corregir)
        except d.ErrorLimiteUso:
            pass
    assert len(lanzados) == (1 if error == "tope" else 2)
    assert len(m.comentarios) == (1 if error == "tope" else 0)


def enganche(monkeypatch, tmp_path, motor, etiquetas=(), en_pausa=False, cabe=(True, "ok"), talla=None):
    """Ejecuta atender_prs_abiertos real y devuelve (ticket, motivo para no lanzar)."""
    visto = {}
    monkeypatch.setenv("DESPACHADOR_MOTOR", motor)
    monkeypatch.setattr(d, "PAUSA", tmp_path / "pausa")
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "consumo.jsonl")
    monkeypatch.setattr(d, "api", lambda *a, **kw: {"fields": {"labels": list(etiquetas)}})
    monkeypatch.setattr(d, "_detalle_ticket", lambda e, r: {**e, "talla": talla or d.TALLAS["talla-s"],
                                                             "descripcion": "Ficheros: a.py"})
    monkeypatch.setattr(d, "proyecto_de", lambda k: d.Proyecto("ARQ", tmp_path, ""))
    monkeypatch.setattr(d, "cabe", cabe if callable(cabe) else lambda *a, **kw: cabe)
    monkeypatch.setattr(d, "freno_motor", lambda r: "")

    def falso(_d, *, detalle, puede_modelo):
        t = detalle("ARQ-1")
        visto.update(t=t, motivo=puede_modelo(t))

    monkeypatch.setattr(atender_pr, "atender_prs", falso)
    ATENDER_REAL(d.Presupuesto(), d.dt.datetime(2026, 12, 25, 10), en_pausa)
    return visto["t"], visto["motivo"]


@pytest.mark.parametrize("motor", ["claude", "codex"])
def test_enganche_respeta_pausa_y_presupuesto(monkeypatch, tmp_path, motor):
    t, motivo = enganche(monkeypatch, tmp_path, motor)
    assert motivo == "" and "{resultado}" in t["plantilla_hallazgos"]
    assert "pausa" in enganche(monkeypatch, tmp_path, motor, en_pausa=True)[1]
    assert enganche(monkeypatch, tmp_path, motor, cabe=(False, "sin presupuesto"))[1] == "sin presupuesto"


def test_enganche_opencode_solo_tickets_aptos(monkeypatch, tmp_path):
    assert "opencode" in enganche(monkeypatch, tmp_path, "opencode")[1]


def test_enganche_anota_el_limite_de_uso(monkeypatch, tmp_path):
    anotados = []
    monkeypatch.setattr(d, "PAUSA", tmp_path / "pausa")
    monkeypatch.setattr(d, "log", lambda _m: None)
    monkeypatch.setattr(d, "anotar_limite", lambda e, k, a: anotados.append(k))

    def falso(*_a, **_k):
        raise d.ErrorLimiteUso("límite", d.dt.datetime(2026, 12, 25, 12))

    monkeypatch.setattr(atender_pr, "atender_prs", falso)
    ATENDER_REAL(d.Presupuesto(), d.dt.datetime(2026, 12, 25, 10), False)
    assert (tmp_path / "pausa").read_text() == "2026-12-25T12:00" and anotados == ["PR abiertos"]


def test_camino_real_hasta_el_programador(m, monkeypatch, tmp_path):
    m.pr(1, {"app.txt": "rama\n"})
    m.avanzar_main({"app.txt": "main\n"})
    prompts = []

    def lanzar(t, ruta, prompt, talla, tope, log, resultado, **kw):
        prompts.append((prompt, tope))
        escribir(ruta, {"app.txt": "los dos\n"}, "ARQ-1: resuelve")
        resultado.write_text(json.dumps({"resultado": "ok", "resumen": "hecho"}))

    monkeypatch.setitem(sys.modules, "despachador", d)  # otros tests recargan el módulo
    monkeypatch.setenv("DESPACHADOR_MOTOR", "claude")
    monkeypatch.setattr(d, "_ejecutar_motor", lanzar)
    monkeypatch.setattr(d, "verificar", lambda ruta: None)
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    monkeypatch.setattr(d, "ruta_resultado", lambda clave, sufijo="": tmp_path / "resultado.json")
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "consumo.jsonl")
    monkeypatch.setattr(d, "cabe", lambda *a, **kw: (True, "ok"))
    monkeypatch.setattr(d, "api", lambda *a, **kw: {"fields": {"labels": []}})
    monkeypatch.setattr(d, "_detalle_ticket", lambda e, r: {
        **e, "tipo": "Tarea", "resumen": "x", "descripcion": "d", "comentarios": "-", "talla": d.TALLAS["talla-s"]})
    ATENDER_REAL(d.Presupuesto(), d.dt.datetime(2026, 12, 25, 10), False)
    assert len(prompts) == 1 and "app.txt" in prompts[0][0] and prompts[0][1] > 0, m.logs
    assert m.ver(1, "app.txt") == "los dos", m.logs


@pytest.mark.parametrize("check", ["tests", "a11y", "CodeQL", "validacion-aceptacion"])
def test_check_rojo_vuelve_al_programador_dos_veces_y_bloquea(m, monkeypatch, check):
    m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    m.rojo, m.en_main = check, "neutral"
    monkeypatch.setattr(d, "esperar_cabeza", lambda *a: None)
    monkeypatch.setattr(d, "validar", lambda *a: ("ok", ""))
    monkeypatch.setattr(d, "publicar_validacion", lambda *a: None)
    for _ in range(4):
        m.atender(resolver=False)
    assert [v for v, _ in m.correcciones] == [1, 2]
    hallazgos = m.correcciones[0][1]
    assert check in hallazgos and "boom" in hallazgos and "abc123" not in hallazgos
    assert len(m.comentarios) == 1 and check in m.comentarios[0][1] and "actions/runs/1" in m.comentarios[0][1]
    assert d.ETIQUETA_BLOQUEO in m.jira[0] and m.jira[1] == ("issue", "move", "ARQ-1", d.T_POR_HACER)
    assert len(m.jira) == 2


def test_cambios_pedidos_sin_nadie_esperando(m):
    m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE", reviewDecision="CHANGES_REQUESTED", headRefOid="abc")
    m.review = True
    antes = m.punta(1)
    m.atender()
    assert "falta un caso" in m.correcciones[0][1] and m.punta(1) != antes


def test_revision_sin_veredicto_se_relanza_una_vez(m):
    m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE", headRefOid="abc")
    m.rojo = d.CHECK_REVISION
    for _ in range(3):
        m.atender()
    assert sum(a[:3] == ("gh", "run", "rerun") for a in m.gh) == 1
    assert m.correcciones == [] and len(m.comentarios) == 1


def test_los_reintentos_de_validacion_cuentan(m):
    pr = m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    m.rojo, m.en_main = "tests", "neutral"
    atender_pr.validador.guardar_reintento(d.LOGS, "ARQ-1", {"url_pr": pr["url"], "rama": "x", "reintentos": 2})
    m.atender()
    assert m.correcciones == [] and len(m.comentarios) == 1


def test_al_quitar_bloqueado_se_continua_el_pr(m, monkeypatch, tmp_path):
    pr = m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    m.rojo, m.en_main = "tests", "neutral"
    atender_pr._guardar_estado(d, {pr["url"]: {"intentos": 2, "agotado": True}})
    ruta = tmp_path / "ticket"
    git(m.repo, "fetch", "origin")
    git(m.repo, "worktree", "add", "-B", pr["headRefName"], str(ruta), "origin/" + pr["headRefName"])
    hechas = []

    def corregir(t, r, hallazgos, vuelta, origen):
        hechas.append(vuelta)
        escribir(r, {"a.txt": "arreglado\n"}, "ARQ-1: arregla")

    monkeypatch.setattr(d, "corregir_con_programador", corregir)
    monkeypatch.setitem(sys.modules, "despachador", d)  # otros tests recargan el módulo
    with pytest.raises(d.ErrorRevisionHumana, match="pull/1"):
        d.continuar_pr_si_hay({"clave": "ARQ-1", "tipo": "Tarea"}, pr["headRefName"], ruta)
    assert hechas == [1] and m.ver(1, "a.txt") == "arreglado"


def test_rama_suelta_sin_pr_sigue_bloqueando(m, tmp_path):
    pr = m.pr(1, {"a.txt": "a\n"})
    m.prs.clear()
    with pytest.raises(d.ErrorRamaPrevia):
        d.continuar_pr_si_hay({"clave": "ARQ-1"}, pr["headRefName"], m.repo)


def test_extracto_de_validacion_ignora_comentarios_ajenos(m, monkeypatch):
    marca = "La validación de aceptación no se superó. "
    comentarios = [{"body": marca + "propio", "viewerDidAuthor": True},
                   {"body": marca + "ajeno", "viewerDidAuthor": False}]
    monkeypatch.setattr(atender_pr, "_json", lambda *a: {"comments": comentarios})
    texto = atender_pr.extracto(d, d.PROYECTOS["ARQ"], {"url": "u", "clave": "ARQ-1"},
                                {"name": "validacion-aceptacion", "link": ""})
    assert "propio" in texto and "ajeno" not in texto


@pytest.mark.parametrize("agotado,quedan", [(False, 1), (True, 0)])
def test_continuar_solo_reinicia_los_intentos_agotados(m, monkeypatch, agotado, quedan):
    pr = {"url": "u", "clave": "ARQ-1"}
    atender_pr._guardar_estado(d, {"u": {"intentos": 1, "agotado": agotado}})
    monkeypatch.setattr(atender_pr, "_atender", lambda *a: False)
    atender_pr.continuar(d, None, pr, {}, m.repo)
    assert atender_pr.intentos_de(d, "u") == quedan


def test_rojo_tambien_en_main_avisa_una_vez_tras_varias_pasadas(m):
    pr = m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    m.checks[pr["url"]], m.en_main = "fail", "failure"
    m.atender()
    m.atender()
    assert not m.comentarios
    m.atender()
    m.atender()
    assert len(m.comentarios) == 1 and "también falla en main" in m.comentarios[0][1]
    assert not m.correcciones


def test_reintento_de_validacion_muere_con_los_intentos_del_pr_agotados(m, monkeypatch):
    monkeypatch.setitem(sys.modules, "despachador", d)  # otros tests recargan el módulo
    url = "https://github.com/o/r/pull/1"
    datos = {"url_pr": url, "rama": "ARQ-1-x", "pendiente": True, "reintentos": 0}
    assert d.reintento_vivo(datos)
    atender_pr._guardar_estado(d, {url: {"intentos": 2}})
    assert not d.reintento_vivo(datos)
    d.validador.guardar_reintento(d.LOGS, "ARQ-1", datos)
    assert d.liberar_fallos_validacion(leer_issue=lambda _k: pytest.fail("no debe consultar Jira")) == []
    assert not m.jira


def test_validacion_que_sigue_fallando_no_se_queda_colgada(m, monkeypatch):
    """El fallo deja un reintento de ARQ-311 pendiente sin «bloqueado»: el PR debe seguir atendido."""
    pr = m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    m.rojo, m.en_main = "validacion-aceptacion", "neutral"
    monkeypatch.setitem(sys.modules, "despachador", d)  # otros tests recargan el módulo
    monkeypatch.setattr(d, "esperar_cabeza", lambda *a: None)
    monkeypatch.setattr(d, "validar", lambda *a: ("fallo", ""))

    def falla(t, ruta, rama, url, sha):
        d.validador.guardar_reintento(d.LOGS, "ARQ-1", {"url_pr": url, "rama": rama, "reintentos": 0,
                                                       "pendiente": True, "turno": False})
        raise d.ErrorValidacionRechaza("no se superó")

    monkeypatch.setattr(d, "publicar_validacion", falla)
    for n in range(3):
        escribir_vuelta = lambda t, ruta, *a, n=n: (m.correcciones.append(n),
                                                    escribir(ruta, {"a.txt": f"{n}\n"}, "ARQ-1: arregla"))
        atender_pr.atender_prs(d, detalle=lambda k: {"clave": k, "tipo": "Tarea"}, puede_modelo=lambda t: "",
                               corregir=escribir_vuelta)
    assert m.correcciones == [0, 1], m.logs
    assert len(m.comentarios) == 1 and pr["url"] in m.comentarios[0][1]
    assert d.ETIQUETA_BLOQUEO in m.jira[0]


def test_reanuda_validacion_tras_caducar_claude(m, monkeypatch):
    pr = m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    sha = m.punta(1)
    url = pr["url"]
    atender_pr.anotar_registro(d.LOGS, url, sha=sha, validacion="ok")
    monkeypatch.setattr(d, "esperar_cabeza", lambda *a: None)
    monkeypatch.setattr(d, "validar_contra_preview", lambda *a: None)
    resultado = []
    monkeypatch.setattr(d, "publicar_validacion", lambda t, ruta, rama, url, sha: resultado.append(sha))

    def caducada(*args):
        raise d.ErrorAutenticacionClaude(d._SESION_CLAUDE)

    monkeypatch.setattr(d, "validar", caducada)
    with pytest.raises(d.ErrorAutenticacionClaude):
        d.validar_pr({}, m.repo, pr["headRefName"], url, sha, desde_cero=True)
    registro = atender_pr._leer_registro(d.LOGS)[url]
    assert registro["validacion_auth"] and registro["sha"] is None

    m.atender(motivo="Claude no disponible")
    assert not resultado and not m.correcciones and not m.jira
    monkeypatch.setattr(d, "validar", lambda *a: ("ok", []))
    m.atender()
    assert resultado == [sha]
    assert not atender_pr._leer_registro(d.LOGS)[url]["validacion_auth"]
    assert not m.correcciones and not m.jira


def test_validacion_incompleta_no_manda_al_programador(m):  # ARQ-349
    pr = m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    m.rojo, m.en_main = "validacion-aceptacion", "neutral"
    atender_pr.anotar_registro(d.LOGS, pr["url"], validacion_incompleta=True)
    m.atender(resolver=False)
    assert m.correcciones == [] and m.jira == []


def test_incompleta_al_revalidar_tras_corregir_avisa_con_la_lista(m, monkeypatch):  # ARQ-349
    m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    m.rojo, m.en_main = "validacion-aceptacion", "neutral"
    avisos = []
    monkeypatch.setattr(d, "esperar_cabeza", lambda *a: None)
    monkeypatch.setattr(d, "validar", lambda *a: ("error", []))
    monkeypatch.setattr(d, "esperar_humano", lambda t, aviso: avisos.append(aviso))

    def incompleta(*a):
        raise d.ErrorRevisionHumana("Escenarios sin comprobar:\n- tres")

    monkeypatch.setitem(sys.modules, "despachador", d)  # otros tests recargan el módulo
    monkeypatch.setattr(d, "publicar_validacion", incompleta)
    atender_pr.atender_prs(d, detalle=lambda k: {"clave": k, "tipo": "Tarea"}, puede_modelo=lambda t: "",
                           corregir=lambda t, ruta, *a: escribir(ruta, {"a.txt": "b\n"}, "ARQ-1: arregla"))
    assert avisos == ["Escenarios sin comprobar:\n- tres"]


@pytest.mark.parametrize("linea", ["AWS_SECRET_ACCESS_KEY=valorejemplo", "aws_access_key: valorejemplo",
                                   "PRIVATE_KEY=valorejemplo", "GITHUB_TOKEN_CI=valorejemplo"])
def test_extracto_oculta_variables_con_sufijo(linea):
    assert "valorejemplo" not in atender_pr.senales.quitar_secretos(linea)


def test_el_aviso_apaga_el_reintento_de_validacion_pendiente(m):
    pr = {"url": "u", "clave": "ARQ-1"}
    atender_pr.validador.guardar_reintento(d.LOGS, "ARQ-1", {"url_pr": "u", "rama": "x", "reintentos": 0,
                                                             "pendiente": True, "turno": False})
    atender_pr._avisar_agotado(d, {}, pr, "sin tope de gasto")
    previo = atender_pr.validador.leer_reintento(d.LOGS, "ARQ-1")
    assert not previo["pendiente"] and not previo["turno"]


@pytest.mark.parametrize("log", [
    "DATABASE_URL=postgres://admin:S3cretPass@localhost:5432/db",
    "redis://:S3cretPass@cache:6379",
    "git clone https://S3cretPass@github.com/a/b",
    "postgres://admin:S3cr@S3cretPass@db/x",
    "-----BEGIN PRIVATE KEY-----\nS3cretPass+/abc\n-----END PRIVATE KEY-----",
    "job\tpaso -----BEGIN RSA PRIVATE KEY-----\njob\tpaso S3cretPass",
    "S3cretPass+/abc\n-----END OPENSSH PRIVATE KEY-----",
    "PRIVATE_KEY=-----BEGIN PRIVATE KEY-----\\nS3cretPass\\n-----END PRIVATE KEY-----",
])
def test_extracto_oculta_credenciales_en_url_y_claves_pem(log):
    assert "S3cretPass" not in atender_pr.senales.quitar_secretos(log)


def test_quitar_secretos_conserva_las_urls_sin_credenciales():
    texto = "fallo en https://github.com/a/b/actions/runs/1"
    assert atender_pr.senales.quitar_secretos(texto) == texto


# ARQ-323: fusionar los listos, límite de PR abiertos y estado para la Oficina

class Fusion:
    def __init__(self, m, monkeypatch):
        self.m, self.fusiones, self.publicados, self.cerrados = m, [], [], []
        monkeypatch.setattr(d, "fusionar_con_puerta",
                            lambda url, ruta, sha, rama, **kw: self.fusiones.append((url, sha, kw)) or "m" * 40)
        monkeypatch.setattr(d, "fusionar_con_version_propia",
                            lambda t, ruta, rama, url, sha, fusionar, revalidar: fusionar(sha, {}))
        monkeypatch.setattr(d, "_publicar_lo_fusionado", lambda *a: self.publicados.append(a[4]))
        monkeypatch.setattr(d, "cerrar_en_jira", lambda t, v, url: self.cerrados.append(url))

    def listo(self, numero, registrar=True, sha=None, **extra):
        pr = self.m.pr(numero, {f"f{numero}.txt": "a\n"}, mergeable="MERGEABLE", **extra)
        pr["headRefOid"] = self.m.punta(numero)
        self.m.status[pr["headRefOid"]] = _status("success")
        if registrar:
            atender_pr.anotar_registro(d.LOGS, pr["url"], sha=sha or pr["headRefOid"], validacion="ok",
                                       validacion_nota="", veredicto="APROBADO", talla=d.TALLAS["talla-s"].nombre)
        return pr

    def pasada(self, etiquetas=()):
        atender_pr.fusionar_listos(d, detalle=lambda k: {"clave": k, "tipo": "Tarea", "resumen": "x",
                                                         "etiquetas": list(etiquetas)})


@pytest.fixture
def f(m, monkeypatch):
    return Fusion(m, monkeypatch)


def test_listo_se_fusiona_publica_y_cierra_de_uno_en_uno(f):
    uno, _dos = f.listo(1), f.listo(2)
    f.pasada()
    assert [(u, s) for u, s, _ in f.fusiones] == [(uno["url"], uno["headRefOid"])]
    assert f.fusiones[0][2]["con_permiso"] is True
    assert f.publicados == f.cerrados == [uno["url"]]
    assert not any(a[0] == "git" and "--force" in a for a in f.m.gh) and list(f.m.raiz.iterdir()) == []


@pytest.mark.parametrize("con_status_context", [False, True])
def test_arq440_pr462_checks_verdes_status_rojo(f, monkeypatch, con_status_context):
    evidencia = json.loads((Path(__file__).parent / "fixtures" / "arq440-pr462.json").read_text())
    pr = f.listo(evidencia["number"])
    sha = evidencia["headRefOid"]
    pr["headRefOid"] = sha
    # Permiso local simulado para aislar la puerta de aceptación del resto de puertas.
    atender_pr.anotar_registro(d.LOGS, pr["url"], sha=sha)
    atender_pr._guardar_estado(d, {pr["url"]: {"validacion_vista": sha}})
    f.m.status[sha] = evidencia["statuses"]
    checks = [
        {"name": n, "bucket": "pass", "workflow": d.WORKFLOW_DE_CHECK.get(n, ""),
         "startedAt": "2027-01-02T11:50:30Z"} for n in evidencia["checks"]
    ]
    if con_status_context:
        checks.append({"name": atender_pr.validador.CONTEXTO, "bucket": "fail", "workflow": ""})
    monkeypatch.setattr(atender_pr, "_checks", lambda *a: checks)
    preflights_superados = []
    monkeypatch.setattr(atender_pr, "_fusionar", lambda *a: preflights_superados.append(sha) or True)

    f.pasada()

    assert preflights_superados == []
    assert any("validacion-aceptacion" in x and "failure" in x and sha in x for x in f.m.logs)
    assert f.m.publicados == []
    atender_pr.estado_abiertos(d, None)
    fila, = json.loads((d.LOGS / atender_pr.ABIERTOS).read_text())["prs"]
    assert fila["depende_de"] == "despachador"
    assert "listo para fusionar" not in fila["causa"]
    assert all(x in fila["causa"] for x in ("validacion-aceptacion", "failure", sha))

    # Comparación con el comportamiento previo en el mismo escenario.
    monkeypatch.setattr(atender_pr, "_motivo_aceptacion", lambda *a: "")
    f.pasada()
    assert preflights_superados == ([] if con_status_context else [sha])


@pytest.mark.parametrize("estado", [None, "pending", "error", "failure", "ilegible"])
def test_preflight_solo_admite_success_del_sha_actual(f, estado):
    pr = f.listo(1)
    sha = pr["headRefOid"]
    # Ya existe un verde anterior. El estado de la cabeza se consulta incluso si se vio en otra pasada.
    f.m.status["0" * 40] = _status("success")
    atender_pr._guardar_estado(d, {pr["url"]: {"validacion_vista": sha}})
    f.m.status[sha] = _status(estado) if estado not in (None, "ilegible") else []
    f.m.falla_status = "leer" if estado == "ilegible" else ""
    if estado in ("failure", "error"):
        f.m.rojo, f.m.en_main = atender_pr.validador.CONTEXTO, "neutral"

    for _ in range(2):
        f.m.atender(resolver=False)
        f.pasada()

    assert f.fusiones == [] and f.publicados == []
    assert f.m.correcciones == [] and f.m.publicados == []
    assert any("validacion-aceptacion" in x and sha in x for x in f.m.logs)
    fila, = atender_pr.estado_abiertos(d, None)["prs"]
    assert fila["depende_de"] == "despachador"
    assert all(x in fila["causa"] for x in ("validacion-aceptacion", sha))

    f.m.falla_status = ""
    f.m.rojo = ""
    f.m.status[sha] = _status("success")
    fila, = atender_pr.estado_abiertos(d, None)["prs"]
    assert fila["causa"] == "listo para fusionar"


def test_error_publicado_despues_del_ok_local_no_repite_correccion(f, monkeypatch):
    pr = f.listo(1)
    sha = pr["headRefOid"]
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    with pytest.raises(d.ErrorValidacionRechaza):
        d.publicar_validacion({"clave": "ARQ-1", "validacion": "error"}, f.m.repo,
                              pr["headRefName"], pr["url"], sha)
    f.m.rojo, f.m.en_main = atender_pr.validador.CONTEXTO, "neutral"

    for _ in range(2):
        f.m.atender(resolver=False)
        f.pasada()

    assert f.m.publicados == [(sha, "error", "")]
    assert f.m.correcciones == [] and f.fusiones == []


def test_preflight_no_fusiona_si_la_rama_avanza(f):
    pr = f.listo(1)
    anterior = pr["headRefOid"]
    git(f.m.repo, "checkout", "-b", "avance", "origin/ARQ-1-algo")
    escribir(f.m.repo, {"nuevo.txt": "cambio concurrente\n"}, "ARQ-1: avance")
    git(f.m.repo, "push", "origin", "avance:ARQ-1-algo")

    f.pasada()

    assert f.fusiones == [] and f.m.publicados == []
    assert any(anterior in x and f.m.punta(1) in x for x in f.m.logs)


@pytest.mark.parametrize("caso", [
    {"registrar": False}, {"sha": "0" * 40}, {"isDraft": True},
    {"labels": [{"name": "revision-humana"}]}, {"reviewDecision": "CHANGES_REQUESTED"},
    {"autoMergeRequest": {"x": 1}}, {"body": "PR de una persona"}])
def test_no_se_fusiona(f, caso):
    f.listo(1, **caso)
    f.pasada()
    assert f.fusiones == [] and f.publicados == []


@pytest.mark.parametrize("etiqueta", ["manual", "aplazado"])
def test_ticket_apartado_no_se_fusiona(f, etiqueta):
    f.listo(1)
    f.pasada([etiqueta])
    assert f.fusiones == []
    datos = atender_pr.estado_abiertos(d, 0)
    assert datos["cuentan"] == 0 and datos["prs"][0]["depende_de"] == "persona"
    f.pasada()  # quitada la etiqueta, se fusiona
    assert len(f.fusiones) == 1


def test_con_version_en_la_rama_se_comprueba_que_siga_libre(f, monkeypatch):
    versiones = []
    monkeypatch.setattr(d, "fusionar_con_version_propia",
                        lambda t, *a: versiones.append(t.get("version")) or "m" * 40)
    f.listo(1)
    f.pasada()
    assert versiones == ["1.0.0"]


def test_ruta_reservada_espera_a_una_persona_y_no_se_repite(f, monkeypatch):
    monkeypatch.setattr(d.riesgo, "decidir", lambda *a: (False, "ruta reservada"))
    pr = f.listo(1)
    f.pasada()
    f.pasada()
    assert f.fusiones == []
    assert atender_pr._leer_registro(d.LOGS)[pr["url"]]["espera_persona"] == "ruta reservada"
    assert sum("revision-humana" in a and "--add-label" in a for a in f.m.gh) == 1


def test_fallo_al_fusionar_no_cierra_el_pr(m, monkeypatch):
    def falla(*a, **kw):
        raise d.ErrorCI("tests en rojo")

    f = Fusion(m, monkeypatch)
    monkeypatch.setattr(d, "fusionar_con_version_propia", lambda t, ruta, rama, url, sha, fusionar, rev:
                        fusionar(sha, {}))
    monkeypatch.setattr(d, "fusionar_con_puerta", FUSIONAR_REAL)
    monkeypatch.setattr(d, "esperar_fusion", falla)
    pr = f.listo(1)
    f.pasada()
    assert f.publicados == []
    assert not any(a[:3] == ("gh", "pr", "close") or "--delete" in a for a in m.gh)
    assert atender_pr._leer_registro(d.LOGS)[pr["url"]]["espera_persona"]
    assert m.punta(1)


def test_limite_cuenta_solo_lo_que_puede_avanzar_la_factoria(f):
    m = f.m
    for n in (1, 2, 3):
        m.pr(n, {f"c{n}.txt": "a\n"})  # en conflicto
    f.listo(4, registrar=False)  # solo espera a una persona
    m.pr(5, {"e.txt": "a\n"})
    atender_pr._guardar_estado(d, {"https://github.com/o/r/pull/5": {"agotado": True, "intentos": 2}})
    datos = atender_pr.estado_abiertos(d, 3)
    assert datos["cuentan"] == 3 and atender_pr.motivo_freno(datos) == ""
    m.pr(6, {"g.txt": "a\n"})
    motivo = atender_pr.motivo_freno(atender_pr.estado_abiertos(d, 3))
    assert "4 PR abiertos (límite 3)" in motivo and "ARQ-6 #6 conflicto" in motivo
    assert "ARQ-4" not in motivo and "ARQ-5" not in motivo
    filas = {x["clave"]: x for x in json.loads((d.LOGS / "pr-abiertos.json").read_text())["prs"]}
    assert filas["ARQ-4"]["depende_de"] == filas["ARQ-5"]["depende_de"] == "persona"
    assert filas["ARQ-5"]["intentos"] == 2 and filas["ARQ-1"]["depende_de"] == "despachador"
    assert "antiguedad_horas" in filas["ARQ-1"]
    assert atender_pr.motivo_freno(atender_pr.estado_abiertos(d, None)) == ""


# ARQ-379: tras fusionar en main, GitHub responde UNKNOWN mientras recalcula los conflictos

RESERVADO = [{"name": "revision-humana"}]


def test_seis_pr_reservados_con_unknown_tras_fusionar_no_frenan(f):
    for n in range(384, 390):
        f.listo(n, labels=RESERVADO)["mergeable"] = "UNKNOWN"
    esperas = []
    datos = atender_pr.estado_abiertos(d, 3, dormir=esperas.append)
    assert datos["cuentan"] == 0 and atender_pr.motivo_freno(datos) == ""
    assert {x["depende_de"] for x in datos["prs"]} == {"persona"}
    assert esperas == [atender_pr.ESPERA_MERGEABLE] * atender_pr.INTENTOS_MERGEABLE


@pytest.mark.parametrize("calculado,causa", [("MERGEABLE", "listo para fusionar; reservado a una persona"),
                                             ("CONFLICTING", "conflicto con main")])
def test_unknown_se_reconsulta_antes_de_decidir(f, calculado, causa):
    pr = f.listo(1, labels=RESERVADO)
    pr["mergeable"] = "UNKNOWN"
    esperas = []

    def dormir(segundos):
        esperas.append(segundos)
        pr["mergeable"] = calculado

    fila = atender_pr.estado_abiertos(d, 3, dormir=dormir)["prs"][0]
    assert fila["causa"] == causa and len(esperas) == 1


@pytest.mark.parametrize("bucket,labels", [("pending", RESERVADO), ("pass", [])])
def test_unknown_sigue_contando_si_no_es_verde_y_reservado(f, bucket, labels):
    pr = f.listo(1, labels=labels)
    pr["mergeable"] = "UNKNOWN"
    f.m.checks[pr["url"]] = bucket
    datos = atender_pr.estado_abiertos(d, 0, dormir=lambda _s: None)
    assert datos["cuentan"] == 1 and datos["prs"][0]["depende_de"] == "ci"


def test_unknown_nunca_se_fusiona(f):
    f.listo(1)["mergeable"] = "UNKNOWN"
    f.pasada()
    assert f.fusiones == [] and f.publicados == []


def test_con_freno_no_se_coge_ticket(monkeypatch):
    marcas = []
    monkeypatch.setattr(d, "freno_pr_abiertos", lambda _c: "4 PR abiertos")
    monkeypatch.setattr(d, "_marca", lambda *a: marcas.append(a))
    monkeypatch.setattr(d, "siguiente_ticket", lambda *a, **k: pytest.fail("cogió un ticket"))
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, "legacy-opencode", type("A", (), {
        "diagnosticar": lambda _s: d.contrato_motores.DiagnosticoMotor(True, "")})())
    monkeypatch.setattr(d.contrato_motores, "preflight", lambda *a, **k: None)
    assert d.intentar_con_opencode(None, [], None) == 0
    assert marcas == [("espera", "4 PR abiertos")]
    # las tres vías (main, encadenado y opencode) pasan por el freno
    assert Path(d.__file__).read_text(encoding="utf-8").count("frenado = freno_pr_abiertos(config)") == 3


def test_config_max_pr_abiertos(tmp_path):
    import config_despachador as c
    ruta = tmp_path / "despachador.json"
    assert c.cargar(ruta, {}).max_pr_abiertos == 3
    ruta.write_text('{"max_pr_abiertos": null}')
    assert c.cargar(ruta, {}).max_pr_abiertos is None
    ruta.write_text('{"max_pr_abiertos": -1}')
    with pytest.raises(c.ErrorConfig):
        c.cargar(ruta, {})


# --- ARQ-348: integrar main no puede convertir en verde una validación fallida ----------------
def _status(estado, descripcion="1 escenario(s) fallan"):
    return [{"context": "validacion-aceptacion", "state": estado, "description": descripcion}]


def _solo_version(m):
    pr = m.pr(1, {"VERSION": "1.0.1\n", "a.txt": "a\n"})
    antes = m.punta(1)
    m.avanzar_main({"VERSION": "1.1.0\n"})
    return pr, antes


@pytest.mark.parametrize("estado", ["failure", "error"])
def test_al_poner_al_dia_la_cabeza_nueva_conserva_el_rojo(m, estado):
    _, antes = _solo_version(m)
    m.status[antes] = _status(estado)
    m.atender()
    assert m.punta(1) != antes
    assert m.publicados == [(m.punta(1), estado, "1 escenario(s) fallan")]
    assert m.correcciones == []


def test_el_verde_no_se_copia_y_queda_en_el_log(m):
    _, antes = _solo_version(m)
    m.status[antes] = _status("success", "todos los escenarios pasan")
    m.atender()
    assert m.punta(1) != antes and m.publicados == []
    assert any("estaba en verde" in x and "no lo copio" in x for x in m.logs)


def test_sin_status_no_se_publica_nada(m):
    _solo_version(m)
    m.atender()
    assert m.publicados == []


@pytest.mark.parametrize("posterior", [None, "success"])
def test_recupera_el_rojo_perdido_salvo_validacion_posterior(m, posterior):
    m.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE")
    rojo = m.punta(1)
    git(m.repo, "checkout", "-b", "tmp", "origin/ARQ-1-algo")
    escribir(m.repo, {"b.txt": "b\n"}, "ARQ-1: versión")
    medio = git(m.repo, "rev-parse", "HEAD")
    git(m.repo, "push", "origin", "tmp:ARQ-1-algo")
    git(m.repo, "checkout", "main")
    m.avanzar_main({"c.txt": "c\n"})
    git(m.repo, "checkout", "tmp")
    git(m.repo, "merge", "--no-edit", "main")
    git(m.repo, "push", "origin", "tmp:ARQ-1-algo")
    git(m.repo, "checkout", "main")
    m.status[rojo] = _status("failure")
    if posterior:
        m.status[medio] = _status(posterior)
    m.atender()
    m.atender()  # no se repite
    esperado = [] if posterior else [(m.punta(1), "failure", "1 escenario(s) fallan")]
    assert m.publicados == esperado


def test_sin_comprobar_tampoco_se_pierde_al_poner_al_dia(m):  # ARQ-237
    _, antes = _solo_version(m)
    m.status[antes] = _status("pending", "1 escenario(s) sin comprobar")
    m.atender()
    assert m.publicados == [(m.punta(1), "pending", "1 escenario(s) sin comprobar")]


@pytest.mark.parametrize("falla", ["leer", "publicar"])
def test_error_de_status_se_anota_y_el_pr_no_esta_listo(m, falla):
    pr, antes = _solo_version(m)
    m.status[antes] = _status("failure")
    m.falla_status = falla
    m.atender()
    assert any("no pude comprobar o publicar validacion-aceptacion" in x for x in m.logs)
    pr["mergeable"], pr["headRefOid"] = "MERGEABLE", m.punta(1)
    atender_pr.anotar_registro(d.LOGS, pr["url"], sha=pr["headRefOid"])
    fila = atender_pr.estado_abiertos(d, None)["prs"][0]
    assert fila["depende_de"] == "despachador" and "validacion-aceptacion" in fila["causa"]
    atender_pr.fusionar_listos(d, detalle=lambda _k: pytest.fail("no está listo para fusionar"))
    m.falla_status = ""
    m.atender()  # al volver gh, se recupera
    assert m.publicados == [(m.punta(1), "failure", "1 escenario(s) fallan")]


def test_con_conflicto_de_codigo_sin_revalidar_tambien_conserva_el_rojo(m):
    m.pr(1, {"app.txt": "pr\n"})
    antes = m.punta(1)
    m.avanzar_main({"app.txt": "main\n"})
    m.status[antes] = _status("failure")
    m.atender()
    assert len(m.correcciones) == 1
    assert m.publicados == [(m.punta(1), "failure", "1 escenario(s) fallan")]


def test_con_conflicto_y_validacion_en_rojo_se_vuelve_a_validar(m, monkeypatch):  # ARQ-353
    m.pr(1, {"app.txt": "pr\n"})
    antes = m.punta(1)
    m.avanzar_main({"app.txt": "main\n"})
    m.status[antes] = _status("failure")
    m.rojo = "validacion-aceptacion"
    validados = []
    monkeypatch.setitem(sys.modules, "despachador", d)  # otros tests recargan el módulo
    monkeypatch.setattr(d, "esperar_cabeza", lambda *a: None)
    monkeypatch.setattr(d, "validar", lambda t, ruta, sha: validados.append(sha) or ("ok", ""))
    monkeypatch.setattr(d, "publicar_validacion", lambda *a: None)
    m.atender()
    assert len(m.correcciones) == 1
    assert validados == [m.punta(1)] and m.publicados == []


def test_incompleta_en_la_fusion_diferida_avisa_con_la_lista(f, monkeypatch):  # ARQ-349
    pr, avisos = f.listo(1), []
    monkeypatch.setattr(d, "esperar_humano", lambda t, aviso: avisos.append(aviso))

    def fusionar(t, *a):
        t["validacion_incompleta"] = ["tres"]
        raise d.ErrorRevisionHumana("Escenarios sin comprobar:\n- tres")

    monkeypatch.setattr(d, "fusionar_con_version_propia", fusionar)
    f.pasada()
    assert avisos == ["Escenarios sin comprobar:\n- tres"] and f.publicados == []
    assert atender_pr._leer_registro(d.LOGS)[pr["url"]]["espera_persona"] == "validación incompleta"


@pytest.mark.parametrize("ocupada,motivo", [(True, "cuota no verificable"), (True, ""),
                                           (False, "cuota no verificable")])
def test_fusion_listo_solo_consulta_motor_si_recalcula_version(f, monkeypatch, ocupada, motivo):
    pr = f.listo(1)
    recalculos, validados, consultas = [], [], []
    monkeypatch.setattr(d.config_proyecto, "url_preview", lambda *a: None)
    monkeypatch.setattr(d, "desactivar_automerge", lambda *a: {"state": "OPEN", "autoMergeRequest": None})
    monkeypatch.setattr(d, "recalcular_version", lambda *a: recalculos.append(1) or "n" * 40)
    monkeypatch.setattr(d, "validar", lambda t, ruta, sha: (validados.append(sha) or "ok", []))
    monkeypatch.setattr(d, "publicar_validacion", lambda *a: None)
    # Simula la colisión llamando al callback antes de cambiar el SHA.
    def version(t, ruta, rama, url, sha, fusionar, revalidar, *, antes_recalcular):
        if ocupada:
            antes_recalcular()
            sha = d.recalcular_version(t, ruta, rama, url)
            revalidar(sha)
        return fusionar(sha, {})
    monkeypatch.setattr(d, "fusionar_con_version_propia", version)
    def detalle(k):
        return {"clave": k, "tipo": "Tarea", "resumen": "x", "etiquetas": [], "modo_auto": True,
                "motor": "codex", "descripcion": "Criterios de aceptación: funciona"}
    atender_pr.fusionar_listos(d, detalle=detalle, puede_modelo=lambda t: consultas.append(t["motor"]) or motivo)
    assert consultas == (["codex"] if ocupada else [])
    assert bool(recalculos) == bool(validados) == (ocupada and not motivo)
    assert bool(f.fusiones) == (not ocupada or not motivo)
    assert bool(f.publicados) == bool(f.fusiones)
    assert not atender_pr._leer_registro(d.LOGS)[pr["url"]].get("espera_persona")


def test_version_recalculada_no_reutiliza_el_verde_del_sha_anterior(f, monkeypatch):
    pr = f.listo(1)
    nuevo = "1" * 40
    validados = []
    monkeypatch.setattr(d, "validar", lambda t, ruta, sha: (validados.append(sha) or "fallo", []))
    monkeypatch.setattr(d, "anotar_fallo_validacion", lambda *a: "")
    monkeypatch.setattr(d, "anotar_sin_comprobar", lambda *a: None)
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)

    def version(t, ruta, rama, url, sha, fusionar, revalidar):
        revalidar(nuevo)
        return fusionar(nuevo, {})

    monkeypatch.setattr(d, "fusionar_con_version_propia", version)
    f.pasada()

    assert validados == [nuevo]
    assert f.m.status[nuevo][0]["state"] == "failure"
    assert f.m.status[pr["headRefOid"]][0]["state"] == "success"
    assert f.fusiones == [] and f.publicados == []


@pytest.mark.parametrize("libres,esperado", [(("claude",), "claude"), (("codex", "claude"), "codex"),
                                            ((), "codex")])
def test_enganche_auto_releva_motor_retirado(monkeypatch, tmp_path, libres, esperado):
    from types import SimpleNamespace
    monkeypatch.setattr(d, "motor_del_ticket", lambda *a: "opencode")
    monkeypatch.setattr(d, "cargar_config", lambda: SimpleNamespace(motores_auto=("codex", "claude")))
    monkeypatch.setattr(d, "orden_auto", lambda motores, p, *a: (list(motores), p))

    def preparar(motor, p, *a):
        assert motor != "opencode"
        return p, "" if motor in libres else "sin cuota"
    monkeypatch.setattr(d, "preparar_motor_auto", preparar)
    t, motivo = enganche(monkeypatch, tmp_path, "auto")
    assert t["motor"] == esperado and t["modo_auto"]
    assert ("sin cuota" in motivo) == (not libres)


def test_enganche_claude_recalibra_talla_pr_sin_muestras_codex(monkeypatch, tmp_path):
    talla = d.TALLAS["talla-s"]
    contaminada = d.talla_calibrada(talla, [
        {"clave": f"ARQ-{i}", "inicio": f"2026-12-24T0{i}:00:00", "motor": "codex", "talla": "S", "coste": 1.8}
        for i in (1, 2, 3)])
    assert contaminada.coste_medio == 1.8
    vistas = []
    def cabe(t, *args, **kwargs):
        vistas.append(t)
        return True, "ok"
    _, motivo = enganche(monkeypatch, tmp_path, "claude", cabe=cabe, talla=contaminada)
    assert motivo == "" and vistas == [talla]
