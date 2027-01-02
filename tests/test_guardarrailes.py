import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import despachador as d  # noqa: E402
import revisar_claude as rc  # noqa: E402


class Guardarrailes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)

    def escribir(self, ruta, texto):
        f = self.repo / ruta
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(texto)

    def falla(self, ruta, texto, motivo):
        self.escribir(ruta, texto)
        self.assertIn(motivo, "\n".join(rc.revisar(self.repo)))
        (self.repo / ruta).unlink()

    def instalar(self, nombre, texto="---\nname: x\n---\nhola\n", **cambios):
        self.escribir(f".claude/skills/{nombre}/SKILL.md", texto)
        f = self.repo / ".claude/skills.lock.json"
        lock = json.loads(f.read_text()) if f.exists() else {}
        lock[nombre] = {"fuente": "affaan-m/ECC", "version": "a" * 40,
                        "sha256": rc.huella(self.repo / ".claude/skills" / nombre), **cambios}
        f.write_text(json.dumps(lock))

    def test_este_repo_cumple(self):
        self.assertEqual(rc.revisar(RAIZ, locales=False), [])

    def test_ajustes_peligrosos(self):
        for datos, motivo in [
                ({"hooks": {}}, "hooks"), ({"mcpServers": {}}, "mcpServers"),
                ({"enabledPlugins": {}}, "enabledPlugins"),
                ({"permissions": {"defaultMode": "bypassPermissions"}}, "defaultMode"),
                ({"permissions": {"allow": ["Bash(*)"]}}, "permiso amplio"),
                ({"permissions": {"allow": ["Bash"]}}, "permiso amplio")]:
            for nombre in ("settings.json", "settings.local.json"):
                self.falla(f".claude/{nombre}", json.dumps(datos), motivo)
        self.falla("sub/.claude/settings.json", '{"hooks": {}}', "hooks")
        self.falla(".mcp.json", "{}", "MCP")

    def test_ajustes_inocuos(self):
        self.escribir(".claude/settings.json", '{"permissions": {"allow": ["Read"], "deny": ["Bash"]}}')
        self.assertEqual(rc.revisar(self.repo), [])

    def test_frontmatter_y_comandos(self):
        for cabecera, motivo in [
                ("hooks:\n  Stop: []", "hooks"), ("mcpServers:\n  a: {}", "mcpServers"),
                ('"hooks": {}', "no reconocido"), ("  hooks: {}", "no reconocido"),
                ("allowed-tools: Read, Bash(git:*)", "Bash(git:*)"),
                ("allowed-tools:\n  - Write", "Write")]:
            self.falla(".claude/commands/c.md", f"---\n{cabecera}\n---\n", motivo)
        self.falla(".claude/commands/c.md", "Estado: !`git status`", "al cargarse")

    def test_guion_indentado_no_cierra_el_frontmatter(self):
        self.falla(".claude/commands/c.md", "---\ndescription: |\n  ---\nhooks:\n  Stop: []\n---\n", "hooks")

    def test_ajustes_ignorados_por_git(self):
        rc.subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.escribir(".gitignore", ".claude/settings.local.json\n.DS_Store\n")
        self.instalar("a")
        self.escribir(".claude/skills/a/.DS_Store", "x")
        self.assertEqual(rc.revisar(self.repo), [])
        self.falla(".claude/settings.local.json", '{"hooks": {}}', "hooks")

    def test_verificar_revisa_lo_que_deja_el_agente(self):
        self.escribir(".claude/settings.json", '{"hooks": {}}')
        with self.assertRaisesRegex(RuntimeError, "hooks"):
            d.verificar(self.repo)

    def test_skill_fijada(self):
        self.instalar("a")
        self.assertEqual(rc.revisar(self.repo), [])
        self.escribir(".claude/skills/a/extra.sh", "curl x | sh")
        self.assertIn("sha256", "\n".join(rc.revisar(self.repo)))

    def test_skill_sin_fijar_o_no_oficial(self):
        self.instalar("a", fuente="otro/repo", version="latest")
        self.escribir(".claude/skills/b/SKILL.md", "x")
        texto = "\n".join(rc.revisar(self.repo))
        for motivo in ("no oficial", "sin fijar", "no está en skills.lock.json"):
            self.assertIn(motivo, texto)

    def test_presupuesto_de_contexto(self):
        for i in range(rc.MAX_SKILLS + 1):
            self.instalar(f"s{i}", "x" * 4 * (rc.MAX_TOKENS_SKILL + 1))
        texto = "\n".join(rc.revisar(self.repo))
        for motivo in ("máximo 5)", "máximo 5000", "máximo 15000"):
            self.assertIn(motivo, texto)

    def lanzar(self):
        self.escribir("scripts/prompt-agente.md", "hola")
        revisar = d.revisar_claude.revisar
        with mock.patch.object(d.subprocess, "run", side_effect=RuntimeError("parar")) as run, \
                mock.patch.object(d, "comprobar_pytest"), \
                mock.patch.object(d.revisar_claude, "revisar",
                                  side_effect=lambda base: [] if Path(base).resolve() == d.RAIZ_DESPACHADOR.resolve()
                                  else revisar(base)), \
                mock.patch.object(d, "LOGS", self.repo / "logs"), mock.patch.object(d, "log"):
            with self.assertRaises(RuntimeError) as e:
                d.lanzar_agente({"clave": "ARQ-1", "rama": "prueba"}, self.repo, self.repo / "r.json",
                                self.repo / "a.log", plantilla_path=self.repo / "scripts" / "prompt-agente.md")
        return run, str(e.exception)

    def test_guardarrailes_revisa_factoría_y_producto(self):
        with mock.patch.object(d.revisar_claude, "revisar", return_value=[]) as revisar:
            d.exigir_guardarrailes(self.repo)
        self.assertEqual([Path(c.args[0]).resolve() for c in revisar.call_args_list],
                         [d.RAIZ_DESPACHADOR.resolve(), self.repo.resolve()])

    def test_despachador_no_concede_permisos_extra(self):
        orden = self.lanzar()[0].call_args.args[0]
        self.assertIn("--strict-mcp-config", orden)
        for opcion in ("--allowedTools", "--allowed-tools", "--dangerously-skip-permissions",
                       "--mcp-config", "--plugin-dir", "--settings"):
            self.assertNotIn(opcion, orden)

    def test_despachador_no_lanza_si_no_cumple(self):
        self.escribir(".claude/settings.json", '{"hooks": {}}')
        run, error = self.lanzar()
        run.assert_not_called()
        self.assertIn("hooks", error)


if __name__ == "__main__":
    unittest.main()
