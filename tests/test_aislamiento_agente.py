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
                    mock.patch.object(d, "comprobar_pytest"), \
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
                    mock.patch.object(d, "comprobar_pytest"), \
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

    def test_worktree_ajeno_que_no_se_puede_copiar_sigue_bloqueando_sin_borrar(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "otra").mkdir()
            with self.assertRaises(d.traspasos.ErrorRegistro):
                self.preparar(tmp, Path(tmp) / "otra")
            self.assertTrue((Path(tmp) / "otra").is_dir())
            self.assertTrue((Path(tmp) / "logs" / "ejecuciones" / "ARQ-9" / "incompleta.json").exists())


class TestWorktreeAjeno(unittest.TestCase):
    """ARQ-313, con git real: registro incompleto que apunta fuera de la raíz actual."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "r"
        self.repo.mkdir()
        entorno = mock.patch.dict(d.os.environ, {
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})
        entorno.start()
        self.addCleanup(entorno.stop)
        self.git("init", "-q", "-b", "main")
        (self.repo / "a.txt").write_text("base\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.viejo = self.tmp / "antigua" / "ARQ-9"
        self.git("worktree", "add", "-qb", "ARQ-9-algo", str(self.viejo))

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True,
                              text=True).stdout.strip()

    def preparar(self, registrado):
        carpeta = self.tmp / "logs" / "ejecuciones" / "ARQ-9"
        (carpeta / ("a" * 16)).mkdir(parents=True)
        self.puntero = carpeta / "incompleta.json"
        self.puntero.write_text(json.dumps({"execution_id": "a" * 16}))
        (carpeta / ("a" * 16) / "estado.json").write_text(json.dumps(
            {"ticket": "ARQ-9", "worktree": str(registrado), "branch": "ARQ-9-algo"}))
        real = d.sh

        def sin_remoto(*args, **kw):
            if args[:2] == ("git", "ls-remote"):
                return ""
            return real(*[("main" if a == "origin/main" else a) for a in args], **kw)

        with mock.patch.object(d, "LOGS", self.tmp / "logs"), \
                mock.patch.object(d, "proyecto_de", return_value=mock.Mock(repo=self.repo)), \
                mock.patch.object(d, "preparar_raiz_worktrees", return_value=self.tmp / "nueva-raiz"), \
                mock.patch.object(d, "git_fetch"), mock.patch.object(d, "rescatar_rama", return_value=True), \
                mock.patch.object(d, "sh", side_effect=sin_remoto):
            return d.preparar_worktree({"clave": "ARQ-9", "resumen": "algo"})

    def test_copia_el_trabajo_sin_commit_y_empieza_de_cero(self):
        (self.viejo / "a.txt").write_text("en el índice\n")
        self.git("add", "a.txt", cwd=self.viejo)
        (self.viejo / "a.txt").write_text("en disco\n")
        (self.viejo / "nuevo.txt").write_text("sin seguir\n")
        ruta, rama = self.preparar(self.viejo)
        self.assertEqual(rama, "ARQ-9-algo")
        self.assertEqual((ruta / "a.txt").read_text(), "base\n")
        self.assertFalse(self.viejo.exists())
        self.assertFalse(self.puntero.exists())
        self.assertEqual(len(list(self.puntero.parent.glob("huerfana-*.json"))), 1)
        copia = self.git("branch", "--list", "rescate/*", "--format=%(refname:short)")
        self.assertEqual(self.git("show", f"{copia}:a.txt"), "en disco")
        self.assertEqual(self.git("show", f"{copia}~1:a.txt"), "en el índice")
        self.assertEqual(self.git("show", f"{copia}:nuevo.txt"), "sin seguir")

    def comprobar_bloqueo(self, registrado):
        with self.assertRaises(d.traspasos.ErrorRegistro):
            self.preparar(registrado)
        self.assertTrue((self.viejo / "nuevo.txt").exists())
        self.assertTrue(self.puntero.exists())

    def test_si_la_copia_falla_no_borra_nada(self):
        (self.viejo / "nuevo.txt").write_text("x")
        self.git("init", "-q", str(self.viejo / "anidado"))
        (self.viejo / "anidado" / "f").write_text("x")
        self.comprobar_bloqueo(self.viejo)

    def test_si_no_se_puede_retirar_no_archiva(self):
        (self.viejo / "nuevo.txt").write_text("x")
        self.git("worktree", "lock", str(self.viejo))
        self.comprobar_bloqueo(self.viejo)

    def test_otra_ruta_dentro_de_la_raiz_actual_sigue_bloqueando(self):
        otra = self.tmp / "nueva-raiz" / "otra"
        otra.parent.mkdir()
        self.git("worktree", "move", str(self.viejo), str(otra))
        self.viejo = otra
        (otra / "nuevo.txt").write_text("x")
        self.comprobar_bloqueo(otra)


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


class TestIntegrarMain(unittest.TestCase):  # ARQ-124
    """Con git de verdad: un PR en conflicto con main no lanza el CI, así que se integra antes de abrirlo."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.origen, self.rama = base / "origen", base / "rama"
        self.git(base, "init", "-q", "-b", "main", str(self.origen))
        self.identidad(self.origen)
        self.cambiar(self.origen, "VERSION", "1.0.0\n", "base")
        self.git(base, "clone", "-q", str(self.origen), str(self.rama))
        self.identidad(self.rama)
        self.git(self.rama, "switch", "-q", "-c", "ARQ-9-algo")

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def identidad(self, repo):
        self.git(repo, "config", "user.name", "t")
        self.git(repo, "config", "user.email", "t@localhost")

    def cambiar(self, repo, fichero, texto, mensaje):
        (repo / fichero).write_text(texto)
        self.git(repo, "add", fichero)
        self.git(repo, "commit", "-qm", mensaje)

    def contiene_main(self):
        return d.sh_resultado("git", "merge-base", "--is-ancestor", "origin/main", "HEAD", cwd=self.rama)[0] == 0

    def test_al_dia_no_crea_commits(self):
        self.cambiar(self.rama, "a.txt", "a", "trabajo")
        antes = self.git(self.rama, "rev-parse", "HEAD")
        d.integrar_main(self.rama)
        self.assertEqual(self.git(self.rama, "rev-parse", "HEAD"), antes)

    def test_desfasada_toma_la_version_de_main(self):
        self.cambiar(self.rama, "a.txt", "a", "trabajo")
        self.cambiar(self.origen, "VERSION", "1.1.0\n", "otra versión")
        d.integrar_main(self.rama)
        self.assertTrue(self.contiene_main())
        self.assertEqual((self.rama / "VERSION").read_text(), "1.1.0\n")
        self.assertEqual((self.rama / "a.txt").read_text(), "a")

    def test_si_solo_choca_version_gana_main(self):
        self.cambiar(self.rama, "a.txt", "a", "trabajo")
        self.cambiar(self.rama, "VERSION", "1.0.1\n", "versión del intento anterior")
        self.cambiar(self.origen, "VERSION", "1.1.0\n", "otra versión")
        d.integrar_main(self.rama)
        self.assertTrue(self.contiene_main())
        self.assertEqual((self.rama / "VERSION").read_text(), "1.1.0\n")
        self.assertEqual(self.git(self.rama, "status", "--porcelain"), "")

    def test_otro_conflicto_aborta_sin_tocar_la_rama(self):
        self.cambiar(self.rama, "a.txt", "mío", "trabajo")
        self.cambiar(self.origen, "a.txt", "de otro", "cambio ajeno")
        antes = self.git(self.rama, "rev-parse", "HEAD")
        with self.assertRaisesRegex(RuntimeError, "no integra con main.*a.txt"):
            d.integrar_main(self.rama)
        self.assertEqual(self.git(self.rama, "rev-parse", "HEAD"), antes)
        self.assertEqual(self.git(self.rama, "status", "--porcelain"), "")

    def verificar(self, corregir):
        """verificar_con_correccion con git real; devuelve las vueltas y lo que vio cada verificación."""
        vueltas, vistos = [], []

        def corregir_fn(t, ruta, hallazgos, vuelta, origen):
            vueltas.append((vuelta, origen, hallazgos))
            corregir(vuelta)

        with mock.patch.object(d, "anotar_estado", lambda *a, **k: None):
            d.verificar_con_correccion({}, self.rama, corregir_fn=corregir_fn,
                                       verificar_fn=lambda r: vistos.append(self.contiene_main()))
        return vueltas, vistos

    def chocar(self):
        self.cambiar(self.rama, "a.txt", "mío\n", "trabajo")
        self.cambiar(self.origen, "a.txt", "de otro\n", "cambio ajeno")

    def test_verificar_integra_main_antes(self):
        self.cambiar(self.rama, "a.txt", "a", "trabajo")
        self.cambiar(self.origen, "b.txt", "b", "cambio ajeno")
        self.assertEqual(self.verificar(self.fail), ([], [True]))

    def test_conflicto_lo_resuelve_el_programador_y_se_verifica(self):
        self.chocar()
        vueltas, vistos = self.verificar(lambda v: self.cambiar(self.rama, "a.txt", "ambos\n", "resuelto"))
        self.assertEqual([(v, o) for v, o, _ in vueltas], [(1, "integración con main")])
        self.assertIn("a.txt", vueltas[0][2])
        self.assertEqual(vistos, [True])

    def test_marcadores_commiteados_cuentan_como_conflicto(self):
        self.chocar()

        def corregir(vuelta):
            if vuelta == 1:
                self.git(self.rama, "commit", "-qam", "con marcadores")
            else:
                self.cambiar(self.rama, "a.txt", "ambos\n", "resuelto")

        vueltas, vistos = self.verificar(corregir)
        self.assertEqual(len(vueltas), 2)
        self.assertEqual(vistos, [True])

    def test_marcadores_de_un_intento_anterior_no_se_cuelan(self):
        self.chocar()
        self.git(self.rama, "fetch", "-q", "origin")
        subprocess.run(["git", "merge", "origin/main"], cwd=self.rama, capture_output=True)
        self.git(self.rama, "commit", "-qam", "con marcadores")
        with self.assertRaisesRegex(RuntimeError, "a.txt(.|\n)*tras 2 vueltas"):
            self.verificar(lambda v: None)

    def test_choca_version_y_otro_solo_se_pide_el_otro(self):
        self.chocar()
        self.cambiar(self.rama, "VERSION", "1.0.1\n", "versión mía")
        self.cambiar(self.origen, "VERSION", "1.1.0\n", "versión de main")

        def corregir(vuelta):
            self.cambiar(self.rama, "a.txt", "ambos\n", "resuelto")

        vueltas, _ = self.verificar(corregir)
        self.assertIn("Ficheros en conflicto: a.txt.", vueltas[0][2])
        self.assertEqual((self.rama / "VERSION").read_text(), "1.1.0\n")

    def test_tope_a_mitad_de_conflicto_aborta_el_merge(self):
        self.chocar()

        def sin_tope(vuelta):
            raise d.ErrorTopeSinLanzar("sin tope")

        with self.assertRaises(d.ErrorTopeSinLanzar):
            self.verificar(sin_tope)
        self.assertEqual(self.git(self.rama, "status", "--porcelain"), "")

    def test_conflicto_sin_resolver_bloquea_y_conserva_los_commits(self):
        self.chocar()
        antes = self.git(self.rama, "rev-parse", "HEAD")
        vueltas = []
        with self.assertRaisesRegex(RuntimeError, "a.txt(.|\n)*tras 2 vueltas"):
            self.verificar(vueltas.append)
        self.assertEqual(vueltas, [1, 2])
        self.assertEqual(self.git(self.rama, "rev-parse", "HEAD"), antes)
        self.assertEqual(self.git(self.rama, "status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
