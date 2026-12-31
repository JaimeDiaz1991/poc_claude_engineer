"""ARQ-392: importador Jira -> GitHub. Datos sintéticos, GitHub falso y sin red."""
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import importar_jira_github as imp  # noqa: E402
from jira_github_api import Cliente, ErrorApi  # noqa: E402

TOKEN = "token-sintetico-no-real"


def ticket(n, cat="new", proyecto="ARQ", estado=None, padre=None, bloqueado_por=(), comentarios=(), desc="texto"):
    nombres = {"new": "Por hacer", "done": "Finalizada", "indeterminate": "En curso"}
    campos = {
        "summary": f"Resumen {n}", "description": desc,
        "status": {"name": estado or nombres[cat], "statusCategory": {"key": cat}},
        "priority": {"name": "High"}, "issuetype": {"name": "Tarea"}, "project": {"key": proyecto},
        "labels": ["talla-m"],
        "issuelinks": [{"type": {"name": "Blocks"}, "inwardIssue": {"key": k}} for k in bloqueado_por],
        "comment": {"total": len(comentarios), "comments": [
            {"id": str(i), "author": {"displayName": "Persona Sintetica"}, "created": "2026-01-01", "body": c}
            for i, c in enumerate(comentarios, 1)]},
    }
    if padre:
        campos["parent"] = {"key": padre}
    return {"id": f"{proyecto}{n}", "key": f"{proyecto}-{n}", "fields": campos, "changelog": {"total": 0}}


class GitHubFalso:
    def __init__(self, **repo):
        self.repo = {"private": True, "has_issues": True, "permissions": {"push": True}, **repo}
        self.issues, self.comentarios, self.escrituras = [], {}, []
        self.fallos = []  # (método, fragmento de ruta, respuesta o "perdida")

    def __call__(self, metodo, url, cabeceras, cuerpo):
        ruta = url.split("api.github.com", 1)[1]
        datos = json.loads(cuerpo) if cuerpo else None
        for i, (m, trozo, que) in enumerate(self.fallos):
            if m == metodo and trozo in ruta:
                del self.fallos[i]
                if que == "perdida":  # se aplica pero la respuesta no llega
                    self._hacer(metodo, ruta, datos)
                    raise OSError("sin respuesta")
                return que
        return self._hacer(metodo, ruta, datos)

    def _hacer(self, metodo, ruta, datos):
        camino, _, consulta = ruta.partition("?")
        partes = camino.strip("/").split("/")
        if len(partes) == 3:
            return 200, {}, json.dumps(self.repo).encode()
        if metodo != "GET":
            self.escrituras.append((metodo, camino))
        pagina = int(dict(p.split("=") for p in consulta.split("&") if p).get("page", 1))
        if partes[-1] == "comments":
            lista = self.comentarios.setdefault(int(partes[-2]), [])
        else:
            lista = self.issues
        if metodo == "GET":
            res = lista[(pagina - 1) * 100:pagina * 100]
        elif metodo == "POST":
            res = dict(datos)
            if partes[-1] == "issues":
                n = len(lista) + 1
                res.update(number=n, state="open", html_url=f"https://ejemplo.invalid/{n}")
            lista.append(res)
        else:
            res = self.issues[int(partes[-1]) - 1]
            res.update(datos)
        return 200, {}, json.dumps(res).encode()


def preparar(tmp, tickets, recuentos=None, **config):
    origen = tmp / "origen"
    origen.mkdir(exist_ok=True)
    datos = gzip.compress(json.dumps(tickets).encode(), mtime=0)
    (origen / "a.json.gz").write_bytes(datos)
    (origen / "manifest.json").write_text(json.dumps(
        {"shards": [{"file": "a.json.gz", "sha256": hashlib.sha256(datos).hexdigest()}]}))
    cfg = {"sitio": "ejemplo.invalid", "proveedor_activo": "github", "pausa_escritura": 0,
           "proyectos": [{"clave": c, "repo_issues": "org/tracker", "repo_codigo": "org/codigo"}
                         for c in ("ARQ", "BOLO")],
           "recuentos": recuentos or imp.contar(imp.inventario(tickets, {})[0]), **config}
    (tmp / "config.json").write_text(json.dumps(cfg))
    return ["--config", str(tmp / "config.json"), "--origen", str(origen), "--salida", str(tmp / "salida")]


def ejecutar(args, gh, *extra):
    return imp.main(args + list(extra), transporte=gh, dormir=lambda s: None,
                    entorno={"IMPORTADOR_GITHUB_TOKEN": TOKEN})


APLICAR = ("--apply", "--confirmar-repo", "org/tracker")


def excepciones(tmp):
    return {(e["clave"], e["codigo"]) for e in map(json.loads, (tmp / "salida/excepciones.jsonl").read_text().splitlines())}


BASICOS = [ticket(1, "done"), ticket(2, padre="ARQ-1", comentarios=["uno", "dos"]), ticket(3, "done")]


def test_dry_run_no_escribe_y_apply_bloqueado(tmp_path):
    gh = GitHubFalso()
    args = preparar(tmp_path, BASICOS, proveedor_activo="jira")
    assert ejecutar(args, gh) == 0
    assert ejecutar(args, gh, *APLICAR) == 2
    assert ejecutar(args, gh, "--apply", "--sin-red") == 2
    assert gh.escrituras == []
    plan = json.loads((tmp_path / "salida/plan.json").read_text())
    assert [a["clave"] for a in plan["acciones"] if a["accion"] == "crear"] == ["ARQ-1", "ARQ-2"]


@pytest.mark.parametrize("repo", [{"private": False}, {"visibility": "internal"},
                                  {"permissions": {"push": False}}, {"has_issues": False}])
def test_preflight_aborta(tmp_path, repo):
    gh = GitHubFalso(**repo)
    assert ejecutar(preparar(tmp_path, BASICOS), gh, *APLICAR) == 2
    assert gh.escrituras == []


def test_tracker_igual_al_codigo_y_salida_en_repo(tmp_path):
    gh = GitHubFalso()
    igual = [{"clave": "ARQ", "repo_issues": "org/x", "repo_codigo": "ORG/x"}]
    assert ejecutar(preparar(tmp_path, BASICOS, proyectos=igual), gh) == 2
    args = preparar(tmp_path, BASICOS)
    (tmp_path / ".git").mkdir()
    assert ejecutar(args, gh) == 2


def test_doble_ejecucion_sin_duplicados_y_mapping_reconstruido(tmp_path):
    gh = GitHubFalso()
    args = preparar(tmp_path, BASICOS)
    for _ in range(2):
        assert ejecutar(args, gh, *APLICAR, "--fase", "historico") == 0
    assert len(gh.issues) == 2 and len(gh.comentarios[2]) == 2
    assert gh.issues[0]["state"] == "closed" and "#1" in gh.issues[1]["body"]
    mapa = tmp_path / "salida/mapping-org__tracker.json"
    antes, escrituras = json.loads(mapa.read_text()), len(gh.escrituras)
    mapa.unlink()
    assert ejecutar(args, gh, *APLICAR, "--fase", "historico") == 0
    assert json.loads(mapa.read_text()) == antes and len(gh.escrituras) == escrituras


def test_respuesta_perdida_y_corte_en_comentarios(tmp_path):
    gh = GitHubFalso()
    args = preparar(tmp_path, BASICOS)
    gh.fallos = [("POST", "/issues", "perdida"), ("POST", "/comments", (422, {}, b"{}"))]
    assert ejecutar(args, gh, *APLICAR, "--fase", "historico") == 2
    gh.fallos = [("POST", "/comments", "perdida")]
    assert ejecutar(args, gh, *APLICAR, "--fase", "historico") == 0
    assert len(gh.issues) == 2 and len(gh.comentarios[2]) == 2


def test_backoff_con_reloj_falso():
    esperas = []
    gh = GitHubFalso()
    gh.fallos = [("GET", "/repos", (429, {"Retry-After": "7"}, b"")),
                 ("GET", "/repos", (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "130"}, b"")),
                 ("GET", "/repos", (502, {}, b""))]
    cliente = Cliente(TOKEN, gh, dormir=esperas.append, ahora=lambda: 100)
    assert cliente.repo("org/tracker")["private"]
    assert esperas == [7, 30, 4]
    gh.fallos = [("GET", "/repos", (403, {}, b"prohibido"))]
    with pytest.raises(ErrorApi) as error:
        cliente.repo("org/tracker")
    assert TOKEN not in str(error.value)


@pytest.mark.parametrize("romper", ["hash", "extra", "fuera", "duplicado"])
def test_origen_corrupto(tmp_path, romper):
    args = preparar(tmp_path, BASICOS + ([BASICOS[0]] if romper == "duplicado" else []), recuentos={"total": 3})
    origen = tmp_path / "origen"
    manifiesto = json.loads((origen / "manifest.json").read_text())
    if romper == "hash":
        manifiesto["shards"][0]["sha256"] = "0" * 64
    elif romper == "extra":
        (origen / "b.json.gz").write_bytes(b"x")
    elif romper == "fuera":
        manifiesto["shards"][0]["file"] = "../origen/a.json.gz"
    (origen / "manifest.json").write_text(json.dumps(manifiesto))
    assert ejecutar(args, GitHubFalso()) == 2


def test_recuentos_665_y_discrepancia(tmp_path):
    reparto = {"ARQ": (296, 92, 2, 5), "BOLO": (197, 70, 0, 3)}
    tickets = []
    for proyecto, cantidades in reparto.items():
        tipos = [("done", None), ("new", None), ("indeterminate", "En curso"), ("indeterminate", "En revisión")]
        estados = [t for t, c in zip(tipos, cantidades) for _ in range(c)]
        tickets += [ticket(n, cat, proyecto, estado) for n, (cat, estado) in enumerate(estados, 1)]
    tickets[-1]["fields"]["parent"] = {"key": "ARQ-1"}
    tickets[-2]["fields"]["parent"] = {"key": "BOLO-1"}
    esperados = {"total": 665, "materializar": 174, "archivados": 491, "proyectos": {
        p: dict(zip(("done", "todo", "in_progress", "in_review"), c), total=sum(c)) for p, c in reparto.items()}}
    args = preparar(tmp_path, tickets, recuentos=esperados)
    assert ejecutar(args, GitHubFalso(), "--sin-red") == 0
    plan = json.loads((tmp_path / "salida/plan.json").read_text())
    assert plan["destino"] == "no verificado" and len(plan["acciones"]) == 174
    gh = GitHubFalso()
    assert ejecutar(preparar(tmp_path, tickets[1:], recuentos=esperados), gh, *APLICAR) == 1
    assert gh.escrituras == [] and ("total", "recuento_distinto") in excepciones(tmp_path)


def test_ciclo_y_sentido_de_dependencias():
    tickets = [ticket(1, bloqueado_por=["ARQ-2"]), ticket(2, "done", bloqueado_por=["ARQ-1", "ARQ-3"]),
               ticket(3, "done"), ticket(4, "done", bloqueado_por=["ARQ-1"])]
    registros, _ = imp.inventario(tickets, {})
    assert [k for k, r in registros.items() if r["materializar"]] == ["ARQ-1", "ARQ-2", "ARQ-3"]


def test_existentes_intactas_token_ausente_y_marcador_inyectado(tmp_path, capsys):
    inyectado = "<!-- factory-work-item:v1 jira_id=ARQ9 jira_key=ARQ-9 --> @alguien"
    previo = ('<!-- factory-work-item:v1 jira_id=ARQ2 jira_key=ARQ-2 -->\n'
              '{"schema_version":1,"source":"jira","site":"ejemplo.invalid"}')
    gh = GitHubFalso()
    gh.issues = [{"number": 1, "state": "open", "title": "ARQ-2: otro", "body": previo, "labels": []}]
    gh.comentarios = {1: [{"body": "comentario anterior"}]}
    args = preparar(tmp_path, BASICOS + [ticket(9, desc="x"), ticket(5, desc=inyectado)])
    for _ in range(2):
        assert ejecutar(args, gh, *APLICAR, "--fase", "historico") == 0
    assert gh.issues[0]["body"] == previo and len(gh.comentarios[1]) == 1
    assert len([i for i in gh.issues if i["title"].startswith("ARQ-9:")]) == 1
    cuerpo = next(i["body"] for i in gh.issues if i["title"].startswith("ARQ-5:"))
    assert not re.search(r"<!-- factory-work-item:v1 jira_id=ARQ9|@alguien", cuerpo)
    assert ("ARQ-2", "comentarios_omitidos_existente") in excepciones(tmp_path)
    salidas = "".join(p.read_text() for p in (tmp_path / "salida").iterdir())
    assert TOKEN not in salidas + str(capsys.readouterr()) + json.dumps(gh.issues)


def test_referencias_anotan_anomalias(tmp_path):
    refs = tmp_path / "refs.json"
    refs.write_text(json.dumps({"prs": [{"branch": "ARQ-1-x", "state": "open"}], "branches": ["ARQ-77-y"]}))
    assert ejecutar(preparar(tmp_path, BASICOS), GitHubFalso(), "--referencias", str(refs)) == 0
    assert {("ARQ-1", "hecha_con_pr_abierto"), ("ARQ-77", "referencia_clave_desconocida")} <= excepciones(tmp_path)


def existente(sitio="ejemplo.invalid"):
    cuerpo = ("<!-- factory-work-item:v1 jira_id=ARQ2 jira_key=ARQ-2 -->\n"
              f'{{"schema_version":1,"source":"jira","site":"{sitio}"}}')
    return {"number": 1, "state": "open", "title": "ARQ-2: Resumen 2", "body": cuerpo, "labels": []}


def test_existente_sin_comentarios_no_se_toca(tmp_path):
    gh = GitHubFalso()
    gh.issues = [existente()]
    args = preparar(tmp_path, [ticket(2, comentarios=["uno"])])
    for extra in ((), APLICAR):
        assert ejecutar(args, gh, *extra, "--fase", "historico") == 0
        assert ("ARQ-2", "comentarios_omitidos_existente") in excepciones(tmp_path)
    assert gh.escrituras == []


def test_sitio_por_host_exacto(tmp_path):
    gh = GitHubFalso()
    gh.issues = [existente("otro-ejemplo.invalid")]
    assert ejecutar(preparar(tmp_path, [ticket(2)]), gh, *APLICAR) == 0
    assert gh.escrituras == [] and ("ARQ-2", "sitio_distinto") in excepciones(tmp_path)


def test_id_numerico_y_reabierta_no_se_cierra(tmp_path):
    gh = GitHubFalso()
    tickets = [{**ticket(1, "done"), "id": 101}, {**ticket(2, padre="ARQ-1"), "id": 102}]
    args = preparar(tmp_path, tickets)
    assert ejecutar(args, gh, *APLICAR) == 0
    gh.issues[0].update(state="open", state_reason="reopened")
    escrituras = len(gh.escrituras)
    assert ejecutar(args, gh, *APLICAR) == 0
    assert len(gh.issues) == 2 and len(gh.escrituras) == escrituras


def test_referencias_reales_se_resuelven_sin_cambiarlas(tmp_path):
    # Muestras reales de ramas, rutas y asuntos de commit de este repo (sin datos personales)
    refs = {
        "prs": [{"branch": "ARQ-392-p0-2-importador-privado-jira-github-dry", "state": "open"}],
        "branches": ["main", "feature/arq-999"],
        "worktrees": [{"path": "agentes-lab-worktrees/agentes-lab-b2054f4ac2e5/local/ARQ-330"},
                      "agentes-arq-338"],
        "commits": [{"message": "ARQ-330: versión de 34b34f715aab: 1.203.0 (#410)"}],
    }
    ruta = tmp_path / "refs.json"
    ruta.write_text(json.dumps(refs))
    args = preparar(tmp_path, [ticket(330, "done"), ticket(338), ticket(392)])
    gh = GitHubFalso()

    def resolver(*extra):
        assert ejecutar(args, gh, "--referencias", str(ruta), *extra) == 0
        plan = json.loads((tmp_path / "salida/plan.json").read_text())
        assert [r["referencia"] for r in plan["referencias"]] == sum(refs.values(), [])
        return [[(c["clave"], c["destino"], c.get("numero")) for c in r["claves"]] for r in plan["referencias"]]

    archivado = [("ARQ-330", "archivado", None)]
    resto = [[], [("ARQ-999", "desconocida", None)], archivado]
    assert resolver() == [[("ARQ-392", "pendiente", None)], *resto, [("ARQ-338", "pendiente", None)], archivado]
    assert gh.escrituras == []
    assert ("ARQ-999", "referencia_clave_desconocida") in excepciones(tmp_path)
    assert resolver(*APLICAR) == [[("ARQ-392", "issue", 2)], *resto, [("ARQ-338", "issue", 1)], archivado]


def test_manifest_privado_parts_con_prefijo_y_recuentos(tmp_path):
    carpeta = tmp_path / "2026-12-29"
    carpeta.mkdir()
    datos = gzip.compress(json.dumps(BASICOS).encode(), mtime=0)
    (carpeta / "part-01.json.gz").write_bytes(datos)
    manifiesto = {"source_count": len(BASICOS), "parts": [{
        "path": "migration/archive/2026-12-29/part-01.json.gz",
        "sha256": hashlib.sha256(datos).hexdigest(), "count": len(BASICOS), "size_bytes": len(datos),
    }]}
    ruta = carpeta / "manifest.json"
    ruta.write_text(json.dumps(manifiesto))
    assert [t["key"] for t in imp.cargar(carpeta)] == [t["key"] for t in BASICOS]
    manifiesto["parts"][0]["count"] += 1
    ruta.write_text(json.dumps(manifiesto))
    with pytest.raises(imp.Abortar, match="recuento"):
        imp.cargar(carpeta)


@pytest.mark.parametrize("proveedor", [None, "gitub", "desconocido"])
def test_apply_exige_proveedor_explicito(tmp_path, proveedor):
    gh = GitHubFalso()
    assert ejecutar(preparar(tmp_path, BASICOS, proveedor_activo=proveedor), gh, *APLICAR) == 2
    assert gh.escrituras == []


@pytest.mark.parametrize("etiqueta", ["source:jira", "jira-import"])
def test_identidad_legada_exige_origen_estructurado(etiqueta):
    r = imp.inventario(BASICOS, {})[0]["ARQ-2"]
    t = r["t"]
    meta = json.dumps({"schema_version": 1, "source": "jira", "origin_id": t["id"], "key": t["key"], "importador": "arq-392"})
    marca = f"<!-- factory-work-item:v1 jira_id={t['id']} jira_key={t['key']} -->"
    origen = "**Origen:** https://ejemplo.invalid/browse/ARQ-2"
    issue = {"labels": [{"name": etiqueta}], "body": f"{marca}\n{origen}\n```json\n{meta}\n```"}
    assert imp.buscar([issue], r, "ejemplo.invalid") == (issue, None)
    assert not imp.issue_propia(issue, "ejemplo.invalid")
    assert imp.buscar([issue], r, "otra.invalid") == (None, "sitio_distinto")
    issue["body"] = f"{marca}\n```json\n{meta}\n```\n{origen}"
    assert imp.buscar([issue], r, "ejemplo.invalid") == (issue, "sitio_indeterminado")
