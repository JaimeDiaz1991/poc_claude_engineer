"""ARQ-166: el agente no puede publicar, fusionar ni tocar Jira/Cloudflare."""
import sys
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402

ENV = {"PATH": "/bin", "HOME": "/h", "GH_TOKEN": "a", "GITHUB_TOKEN": "b", "DESPACHADOR_GH_TOKEN": "c",
       "JIRA_API_TOKEN": "d", "JIRA_LOGIN": "e", "CLOUDFLARE_API_TOKEN": "f", "CLOUDFLARE_ACCOUNT_ID": "g",
       "OTRO_TOKEN": "h", "MI_SECRET": "i", "CLAUDE_CODE_OAUTH_TOKEN": "j"}


class TestAislamiento(unittest.TestCase):
    def test_entorno_sin_secretos(self):
        r = d.entorno_agente(ENV)
        self.assertEqual(r["PATH"], "/bin")
        for k in r:
            self.assertFalse(k.endswith(("_TOKEN", "_SECRET")) and k != "CLAUDE_CODE_OAUTH_TOKEN", k)
        self.assertEqual(r["CLAUDE_CODE_OAUTH_TOKEN"], "j")  # credencial del modelo: claude -p la necesita
        for k in ("JIRA_LOGIN", "CLOUDFLARE_ACCOUNT_ID"):
            self.assertNotIn(k, r)

    def test_git_y_gh_aislados(self):
        r = d.entorno_agente(ENV)
        self.assertEqual(r["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual((r["GIT_CONFIG_COUNT"], r["GIT_CONFIG_KEY_0"], r["GIT_CONFIG_VALUE_0"]),
                         ("1", "credential.helper", ""))
        self.assertTrue(Path(r["GH_CONFIG_DIR"]).is_dir())
        self.assertEqual(list(Path(r["GH_CONFIG_DIR"]).iterdir()), [])

    def test_argv_prohibe_herramientas_y_add_dir_propio(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp) / "logs"
            logs.mkdir()
            with mock.patch.object(d, "LOGS", logs), mock.patch.object(d, "CONSUMO", logs / "c.jsonl"), \
                    mock.patch.object(d.subprocess, "run") as run, \
                    mock.patch.object(d, "leer_salida_claude", return_value={}), \
                    mock.patch.dict(d.os.environ, {}, clear=True):
                res = d.ruta_resultado("ARQ-9")
                try:
                    d._ejecutar_motor({"clave": "ARQ-9"}, Path(tmp), "p", d.TALLAS["talla-s"], 1.0,
                                      logs / "a.log", res)
                except Exception:
                    pass
            argv = run.call_args.args[0]
            for h in ("Bash(git push:*)", "Bash(gh:*)", "Bash(jira:*)", "Bash(wrangler:*)", "Bash(npx wrangler:*)"):
                self.assertIn(h, argv)
            self.assertIn("--disallowedTools", argv)
            ad = Path(argv[argv.index("--add-dir") + 1])
            self.assertNotEqual(ad, logs)
            self.assertEqual(ad, logs / "agentes" / "ARQ-9")

    def test_argv_incluye_carpeta_de_ejecucion(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp) / "logs"
            logs.mkdir()
            carpeta = str(logs / "ejecuciones" / "ARQ-9" / "id1")
            with mock.patch.object(d, "LOGS", logs), mock.patch.object(d, "CONSUMO", logs / "c.jsonl"), \
                    mock.patch.object(d.subprocess, "run") as run, \
                    mock.patch.object(d, "leer_salida_claude", return_value={}), \
                    mock.patch.dict(d.os.environ, {}, clear=True):
                try:
                    d._ejecutar_motor({"clave": "ARQ-9", "carpeta_ejecucion": carpeta}, Path(tmp), "p",
                                      d.TALLAS["talla-s"], 1.0, logs / "a.log", d.ruta_resultado("ARQ-9"))
                except Exception:
                    pass
            argv = run.call_args.args[0]
            dirs = [argv[i + 1] for i, a in enumerate(argv) if a == "--add-dir"]
            self.assertIn(carpeta, dirs)


class TestDiagnosticoCheckpoints(unittest.TestCase):
    def test_aviso_delegacion(self):
        self.assertEqual(d.aviso_delegacion({"planificador": 1, "programador": 2, "revisor": 1}), "")
        self.assertIn("planificador ni en programador", d.aviso_delegacion({"revisor": 1}))
        self.assertEqual(d.aviso_delegacion({"planificador": 1, "revisor": 1}), "el agente no delegó en programador")
        self.assertIn("planificador", d.aviso_delegacion(None))
        for talla in ("XS", "S"):  # su flujo les manda no delegar
            self.assertEqual(d.aviso_delegacion(None, talla), "")

    def test_diagnostico_fases_con_commit(self):
        r = mock.Mock(returncode=0, stdout="f0015f1\n")
        with mock.patch.object(d.subprocess, "run", return_value=r):
            txt = d.diagnostico_fases({"phase": "iniciada"}, Path("."))
        for esperado in ("planificada, implementada, revisada, completada", "1 commit(s)", "f0015f1", "ok"):
            self.assertIn(esperado, txt)

    def test_diagnostico_fases_sin_commit_y_parcial(self):
        r = mock.Mock(returncode=0, stdout="")
        with mock.patch.object(d.subprocess, "run", return_value=r):
            txt = d.diagnostico_fases({"phase": "revisada"}, Path("."))
        self.assertIn("faltan fases por confirmar: completada", txt)
        self.assertIn("la rama no tiene commits", txt)


class TestRegistrosHuerfanos(unittest.TestCase):
    """Un registro cuyo worktree ya no existe no puede bloquear el reintento; uno con trabajo, sí se respeta."""

    def preparar(self, tmp, worktree):
        logs = Path(tmp) / "logs"
        carpeta = logs / "ejecuciones" / "ARQ-9"
        (carpeta / ("a" * 16)).mkdir(parents=True)
        (carpeta / "incompleta.json").write_text(json.dumps({"execution_id": "a" * 16}))
        (carpeta / ("a" * 16) / "estado.json").write_text(json.dumps(
            {"ticket": "ARQ-9", "worktree": str(worktree), "branch": "ARQ-9-algo", "phase": "revisada"}))
        with mock.patch.object(d, "LOGS", logs), \
                mock.patch.dict(d.PROYECTOS, {"ARQ": d.Proyecto("ARQ", Path(tmp) / "r", "https://x")}), \
                mock.patch.object(d, "preparar_raiz_worktrees", return_value=Path(tmp) / "nueva"), \
                mock.patch.object(d, "sh", return_value=""):
            return carpeta, d.preparar_worktree({"clave": "ARQ-9", "resumen": "algo"})

    def test_worktree_desaparecido_se_archiva_y_empieza_de_cero(self):
        with tempfile.TemporaryDirectory() as tmp:
            carpeta, (_, rama) = self.preparar(tmp, Path(tmp) / "borrado" / "ARQ-9")
            self.assertEqual(rama, "ARQ-9-algo")
            self.assertFalse((carpeta / "incompleta.json").exists())
            self.assertEqual(len(list(carpeta.glob("huerfana-*.json"))), 1)
            self.assertTrue((carpeta / ("a" * 16) / "estado.json").exists())

    def test_worktree_de_otra_ruta_que_existe_sigue_bloqueando(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "otra").mkdir()
            with self.assertRaises(d.traspasos.ErrorRegistro):
                self.preparar(tmp, Path(tmp) / "otra")


class TestRescatarRama(unittest.TestCase):
    """Con git real: un commit sin fusionar nunca se queda sin referencia."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "r"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit("base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("switch", "-qc", "ARQ-9-algo")
        self.sha = self.commit("trabajo")
        self.git("switch", "-q", "main")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, texto):
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", texto)
        return self.git("rev-parse", "HEAD")

    def limpiar(self, **kw):
        with mock.patch.object(d, "LOGS", self.repo / "logs"), \
                mock.patch.object(d, "proyecto_de", return_value=mock.Mock(repo=self.repo)):
            d.limpiar({"clave": "ARQ-9"}, self.repo.parent / "wt", "ARQ-9-algo", **kw)
        return self.git("branch", "--contains", self.sha, "--format=%(refname:short)").split()

    def test_si_no_acaba_bien_se_guardan_los_commits(self):
        self.assertEqual(self.limpiar(rescatar=True), [f"rescate/ARQ-9-algo-{self.sha[:7]}"])

    def test_si_acaba_bien_no_se_crea_rescate(self):
        self.assertEqual(self.limpiar(), [])

    def test_si_no_se_puede_guardar_se_conserva_la_rama(self):
        self.git("branch", "rescate", "main")  # impide crear rescate/...
        self.assertEqual(self.limpiar(rescatar=True), ["ARQ-9-algo"])

    def test_sin_commits_propios_no_hay_nada_que_guardar(self):
        self.git("branch", "limpia", "main")
        self.assertTrue(d.rescatar_rama("limpia", self.repo))
        self.assertNotIn("rescate/", self.git("branch", "--format=%(refname:short)"))

    def test_procesar_ticket_rescata_tambien_con_limite_de_uso(self):
        for error, esperado in ((d.ErrorLimiteUso("límite", d.dt.datetime.now()), True), (RuntimeError("fallo"), True)):
            nombres = ("preflight_ticket_motor", "reclamar_seguro", "anotar_presupuesto", "_marca", "log", "bloquear",
                       "soltar_por_limite", "exigir_sin_rama_previa", "anotar_resultado", "anotar_coste_real",
                       "retrospectiva_de_fallo", "limpiar")
            with mock.patch.multiple(d, **{n: mock.DEFAULT for n in nombres}) as m, \
                    mock.patch.object(d, "LOGS", self.repo / "logs"), \
                    mock.patch.object(d, "preparar_worktree", return_value=(self.repo, "rama")), \
                    mock.patch.object(d, "lanzar_agente", side_effect=error):
                d.procesar_ticket({"clave": "ARQ-9", "talla": d.TALLAS["talla-s"]}, mock.Mock(), [])
            self.assertEqual(m["limpiar"].call_args.kwargs["rescatar"], esperado)


class TestPromptCheckpoints(unittest.TestCase):
    def test_el_commit_va_antes_de_completada(self):
        """`completada` quita el puntero que conserva el worktree: confirmarla sin commit puede perder el trabajo."""
        txt = (Path(__file__).resolve().parent.parent / "scripts" / "prompt-agente.md").read_text()
        txt = txt.split("<!-- MODO:hallazgos -->")[0]
        self.assertLess(txt.index("Haz commit"), txt.index("ejecuta el checkpoint `completada`"))
        self.assertIn("ANTES de `completada`", d.NORMA_CHECKPOINTS)

    def test_cada_fase_se_confirma_en_su_momento(self):
        for trozo in ("en su propio comando", "en bloque ni a posteriori", "los tests van antes de `revisada`", "`bloqueado`"):
            self.assertIn(trozo, d.NORMA_CHECKPOINTS)

    def test_norma_cubre_el_trabajo_sin_subagentes(self):
        for trozo in ("TODAS las tallas", "sin subagentes", "`planificada`", "`implementada`", "`revisada`", "`completada`"):
            self.assertIn(trozo, d.NORMA_CHECKPOINTS)

    def test_prompt_pide_checkpoint_en_cada_paso(self):
        txt = (Path(__file__).resolve().parent.parent / "scripts" / "prompt-agente.md").read_text()
        for fase in ("planificada --plan", "`implementada`", "revisada --findings", "`completada`", "RECHAZA"):
            self.assertIn(fase, txt)


if __name__ == "__main__":
    unittest.main()
