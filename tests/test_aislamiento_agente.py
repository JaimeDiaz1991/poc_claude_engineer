"""ARQ-166: el agente no puede publicar, fusionar ni tocar Jira/Cloudflare."""
import sys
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


class TestPromptCheckpoints(unittest.TestCase):
    def test_prompt_pide_checkpoint_en_cada_paso(self):
        txt = (Path(__file__).resolve().parent.parent / "scripts" / "prompt-agente.md").read_text()
        for fase in ("planificada --plan", "`implementada`", "revisada --findings", "`completada`", "RECHAZA"):
            self.assertIn(fase, txt)


if __name__ == "__main__":
    unittest.main()
