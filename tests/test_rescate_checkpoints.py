"""ARQ-228: defensa en código de los checkpoints y del rescate de trabajo."""
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402
import traspasos  # noqa: E402

RAMA = "ARQ-9-algo"


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd,
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    origen, repo = tmp_path / "origen.git", tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origen)], check=True)
    subprocess.run(["git", "clone", "-q", str(origen), str(repo)], check=True, capture_output=True)
    git(repo, "config", "user.name", "t")  # el código bajo prueba también crea commits: no depende de la máquina
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "switch", "-q", "-c", "main")
    (repo / "f.txt").write_text("base")
    git(repo, "add", "f.txt")
    git(repo, "commit", "-qm", "base")
    git(repo, "push", "-q", "origin", "main")
    proyecto = mock.Mock(repo=repo)
    raiz = tmp_path / "wt"
    raiz.mkdir()
    with mock.patch.object(d, "LOGS", tmp_path / "logs"), mock.patch.object(d, "proyecto_de", return_value=proyecto), \
            mock.patch.object(d, "preparar_raiz_worktrees", return_value=raiz):
        yield repo


def rama_con_commit(repo, fichero):
    git(repo, "switch", "-q", "-C", RAMA, "main")
    (repo / fichero).write_text(fichero)
    git(repo, "add", fichero)
    git(repo, "commit", "-qm", fichero)
    sha = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-q", "main")
    return sha


def test_preparar_worktree_con_rama_remota_rescata_los_commits_locales(repo):
    remoto = rama_con_commit(repo, "remoto.txt")
    git(repo, "push", "-q", "origin", RAMA)
    local = rama_con_commit(repo, "local.txt")
    t = {"clave": "ARQ-9", "resumen": "algo"}
    ruta, rama = d.preparar_worktree(t)
    assert (rama, git(ruta, "rev-parse", "HEAD")) == (RAMA, remoto)
    assert t["rescates"] == [f"rescate/{RAMA}-{local[:7]}"]
    assert git(repo, "rev-parse", t["rescates"][0]) == local


def test_rescate_imposible_explica_que_hacer(repo):
    rama_con_commit(repo, "local.txt")
    git(repo, "branch", "rescate", "main")
    with pytest.raises(RuntimeError, match=f"git branch copia/{RAMA} {RAMA}.*git branch -D {RAMA}.*bloqueado"):
        d.preparar_worktree({"clave": "ARQ-9", "resumen": "algo"})


def test_limpiar_conserva_cambios_sin_commit_y_el_reintento_los_copia(repo):
    t = {"clave": "ARQ-9", "resumen": "algo"}
    ruta, rama = d.preparar_worktree(t)
    (ruta / "f.txt").write_text("sin commit")
    d.limpiar(t, ruta, rama, rescatar=True)  # sin puntero: registro «completada»
    assert (ruta / "f.txt").read_text() == "sin commit"
    nuevo = {"clave": "ARQ-9", "resumen": "algo"}
    d.preparar_worktree(nuevo)
    assert git(repo, "show", f"{nuevo['rescates'][0]}:f.txt") == "sin commit"


def test_limpiar_retira_el_worktree_sin_cambios_versionados(repo):
    t = {"clave": "ARQ-9", "resumen": "algo"}
    ruta, rama = d.preparar_worktree(t)
    (ruta / "nuevo.txt").write_text("sin seguimiento")
    d.limpiar(t, ruta, rama, rescatar=True)
    assert not ruta.exists()


def test_el_bloqueo_en_jira_nombra_la_rama_rescate(repo, tmp_path):
    sha = rama_con_commit(repo, "local.txt")
    with mock.patch.object(d, "jira"), mock.patch.object(d, "comentar") as comentar, \
            mock.patch.object(d, "anotar_estado"), mock.patch.object(d, "log"):
        d.bloquear({"clave": "ARQ-9", "rama": RAMA}, "fallo", tmp_path / "a.log")
    assert f"rescate/{RAMA}-{sha[:7]}" in comentar.call_args.args[1]


@pytest.mark.parametrize("contrato", [True, False])
def test_no_se_completa_con_cambios_necesarios(tmp_path, contrato):
    almacen = traspasos.AlmacenEjecuciones(tmp_path)
    reg = almacen.iniciar("ARQ-9", RAMA, str(tmp_path))
    reg = almacen.guardar(reg, "planificada", plan="p", validar=contrato)
    reg = almacen.guardar(reg, "implementada")
    reg = almacen.guardar(reg, "revisada", findings="CAMBIOS NECESARIOS")
    with pytest.raises(traspasos.ErrorRegistro):
        almacen.guardar(reg, "completada")


def test_lanzar_agente_usa_el_plan_del_checkpoint(tmp_path):
    fuente = tmp_path / "prompt.md"
    fuente.write_text("ticket {clave}; resultado {resultado}")
    resultado = tmp_path / "resultado.json"
    logs = tmp_path / "logs"

    def motor(t, ruta, *a, **k):
        almacen = traspasos.AlmacenEjecuciones(logs)
        puntero = json.loads((almacen.raiz / "ARQ-9" / "incompleta.json").read_text())
        reg = almacen.leer("ARQ-9", puntero["execution_id"], RAMA, str(ruta))
        reg = almacen.guardar(reg, "planificada", plan="plan del checkpoint")
        reg = almacen.guardar(reg, "implementada")
        reg = almacen.guardar(reg, "revisada", findings="APROBADO")
        almacen.guardar(reg, "completada")
        resultado.write_text(json.dumps({"resultado": "ok", "plan": "otro plan del JSON"}))
        return {"total_cost_usd": 0}

    t = {"clave": "ARQ-9", "rama": RAMA, "tipo": "Task", "resumen": "algo", "descripcion": "",
         "talla": d.TALLAS["talla-s"], "motor": "claude"}
    with mock.patch.object(d, "LOGS", logs), mock.patch.object(d, "exigir_guardarrailes"), \
            mock.patch.object(d, "comentar_info") as comentar, mock.patch.object(d, "_ejecutar_motor", motor):
        datos = d.lanzar_agente(t, tmp_path, resultado, tmp_path / "a.log", plantilla_path=fuente)
    assert datos["plan"] == t["plan"] == "plan del checkpoint"
    assert "plan del checkpoint" in comentar.call_args_list[0].args[1]
