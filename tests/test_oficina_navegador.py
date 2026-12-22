"""ARQ-274: la Oficina en un Chrome real y sin dependencias (protocolo DevTools por tubería)."""
import datetime as dt
import fcntl
import json
import os
import select
import shutil
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import oficina  # noqa: E402

CHROME = next((c for c in (shutil.which("google-chrome"), shutil.which("chromium"),
                           "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
               if c and Path(c).exists()), None)
pytestmark = pytest.mark.skipif(CHROME is None or os.name != "posix", reason="sin Chrome")


class Navegador:
    """Cliente mínimo: Chrome lee órdenes por el descriptor 3 y responde por el 4."""

    def __init__(self, perfil: Path):
        entrada, self.escribe = os.pipe()
        self.lee, salida = os.pipe()
        altos = [fcntl.fcntl(fd, fcntl.F_DUPFD, 10) for fd in (entrada, salida)]

        def conectar():
            os.dup2(altos[0], 3)
            os.dup2(altos[1], 4)

        self.proceso = subprocess.Popen(
            [CHROME, "--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-sandbox",
             "--disable-gpu", f"--user-data-dir={perfil}"],
            preexec_fn=conectar, close_fds=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for fd in (entrada, salida, *altos):
            os.close(fd)
        self.resto, self.n, self.errores, self.sesion = b"", 0, [], None
        destino = self.orden("Target.createTarget", url="about:blank")["targetId"]
        self.sesion = self.orden("Target.attachToTarget", targetId=destino, flatten=True)["sessionId"]
        self.orden("Runtime.enable")
        self.orden("Log.enable")

    def _mensaje(self) -> dict:
        while b"\0" not in self.resto:
            assert select.select([self.lee], [], [], 30)[0], "Chrome no responde"
            trozo = os.read(self.lee, 65536)
            assert trozo, "Chrome se ha cerrado"
            self.resto += trozo
        crudo, self.resto = self.resto.split(b"\0", 1)
        return json.loads(crudo)

    def orden(self, metodo: str, **parametros) -> dict:
        self.n += 1
        envio = {"id": self.n, "method": metodo, "params": parametros}
        if self.sesion:
            envio["sessionId"] = self.sesion
        os.write(self.escribe, json.dumps(envio).encode() + b"\0")
        while True:
            m = self._mensaje()
            if m.get("id") == self.n:
                assert "error" not in m, m["error"]
                return m["result"]
            p = m.get("params", {})
            if (m.get("method") == "Runtime.exceptionThrown"
                    or m.get("method") == "Runtime.consoleAPICalled" and p["type"] == "error"
                    or m.get("method") == "Log.entryAdded" and p["entry"]["level"] == "error"):
                self.errores.append(p)

    def js(self, expresion: str):
        r = self.orden("Runtime.evaluate", expression=expresion, returnByValue=True, awaitPromise=True)
        assert "exceptionDetails" not in r, r["exceptionDetails"]
        return r["result"].get("value")

    def espera(self, condicion: str):
        limite = time.monotonic() + 15
        while not self.js(condicion):
            assert time.monotonic() < limite, f"no se cumple: {condicion}; errores: {self.errores}"
            time.sleep(0.05)

    def cerrar(self):
        self.proceso.kill()
        self.proceso.wait()
        os.close(self.escribe)
        os.close(self.lee)


def _estado(modo: str) -> dict:
    ahora = dt.datetime.now()
    trabaja = modo == "trabajando"
    return {
        "despachador": {"modo": modo, "ticket": "ARQ-1" if trabaja else "", "motivo": "", "intervalo": 600,
                        "siguiente": (ahora + dt.timedelta(minutes=8)).isoformat(),
                        "ultima_pasada": ahora.isoformat(), "motor": "claude", "nitro": False,
                        "ritmo": {"intervalo_minutos": 10, "descanso_minutos": 30},
                        "franjas": {"permitidas": [{"dias": ["lun"], "desde": "08:00", "hasta": "24:00"}]}},
        "tickets": [{"clave": "ARQ-1", "resumen": "Ticket <de> ejemplo", "talla": "S",
                     "estado": "en_curso" if trabaja else "por_hacer"}],
        "eventos": [{"ts": ahora.isoformat(), "msg": "evento de ejemplo"}],
        "consumo": "", "cola": {"siguiente": None, "esperando": []}, "atencion": {"bloqueados": [], "tallas": [], "xl": [], "total": 0},
    }


@pytest.fixture
def oficina_en_marcha(monkeypatch):
    escena = {"modo": "trabajando", "caida": False, "posts": []}
    monkeypatch.setattr(oficina, "estado", lambda: _estado(escena["modo"]))

    class Simulada(oficina.Manejador):
        def do_GET(self):  # noqa: N802
            if escena["caida"] and self.path == "/estado.json":
                self.send_error(503)
            else:
                super().do_GET()

        def do_POST(self):  # noqa: N802 — nunca ejecuta la acción real
            escena["posts"].append((self.path, self.headers.get("X-Oficina")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"aviso": "Despertar simulado", "resumen": [], "vigencia": []}')

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Simulada)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{servidor.server_address[1]}/", escena
    servidor.shutdown()
    servidor.server_close()


def test_la_pagina_en_el_navegador(tmp_path, oficina_en_marcha):
    url, escena = oficina_en_marcha
    navegador = Navegador(tmp_path / "perfil")
    try:
        navegador.orden("Page.navigate", url=url)
        navegador.espera("document.getElementById('ticket')?.textContent.includes('ARQ-1')")
        assert navegador.js("document.querySelectorAll('#board .col').length") == 4
        assert navegador.js("['salud','saco','prioridad','meter','calendario','sacos','cola','board','log']"
                            ".every(i => document.getElementById(i))")
        assert navegador.js("getComputedStyle(document.documentElement).getPropertyValue('--agente') !== ''")

        escena["modo"] = "dormido"
        navegador.js("cargar()")
        navegador.espera("document.getElementById('boss').classList.contains('dormido')")

        navegador.js("document.getElementById('despertar').click()")
        navegador.espera("document.getElementById('estado').textContent === 'Despertar simulado'")
        assert escena["posts"] == [("/despertar", "1")]

        # el ritmo lee las franjas pintadas: añadir una y pedir la vista previa envía el cambio
        navegador.js("document.getElementById('franja-mas').click()")
        assert navegador.js("leerRitmo().permitidas.length") == 2
        navegador.js("document.getElementById('ritmo-previa').click()")
        navegador.espera("!document.getElementById('franja-guardar').disabled")
        assert escena["posts"][-1] == ("/ritmo/previa", "1")
        assert not navegador.errores

        escena["caida"] = True
        navegador.js("cargar()")
        navegador.espera("!document.getElementById('desconexion').hidden")
    finally:
        navegador.cerrar()
