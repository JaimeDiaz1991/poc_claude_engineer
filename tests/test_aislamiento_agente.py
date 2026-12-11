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


if __name__ == "__main__":
    unittest.main()
