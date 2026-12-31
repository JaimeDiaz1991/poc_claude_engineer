"""ARQ-274: la Oficina en un Chrome real y sin dependencias (protocolo DevTools por tubería)."""
import base64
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


def _sin_entregas(consulta: str) -> dict:
    return {"periodos": [], "tramos": {}, "desactualizado": False, "consumo_integro": True}


@pytest.fixture
def oficina_en_marcha(monkeypatch):
    escena = {"modo": "trabajando", "caida": False, "posts": []}
    def estado():
        datos = _estado(escena["modo"])
        datos["despachador"]["nitro_aviso"] = escena.get("aviso_nitro")
        return datos

    monkeypatch.setattr(oficina, "estado", estado)
    monkeypatch.setattr(oficina, "entregas", _sin_entregas)  # nunca consulta el Jira real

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

    servidor = oficina.Servidor(("127.0.0.1", 0), Simulada)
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
        assert navegador.js("['salud','saco','prioridad','meter','calendario','sacos','cola','board','eventos']"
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

        # ARQ-277: panel modal, Escape lo cierra y devuelve el foco; Nitro se ve y se quita desde la portada
        assert not navegador.js("document.getElementById('control').open")
        navegador.js("document.getElementById('abrir-control').focus(); document.activeElement.click()")
        assert navegador.js("document.getElementById('control').open")
        assert navegador.js("document.getElementById('control').contains(document.activeElement)")
        for tipo in ("keyDown", "keyUp"):
            navegador.orden("Input.dispatchKeyEvent", type=tipo, key="Escape", code="Escape", windowsVirtualKeyCode=27)
        navegador.espera("!document.getElementById('control').open")
        assert navegador.js("document.activeElement.id") == "abrir-control"
        navegador.js("pintarChips({nitro: true, nitro_restante: 600, pausa_hasta: '18:00'})")
        assert navegador.js("document.querySelector('.chip-nitro').textContent").startswith("Nitro, quedan 10 min")
        assert navegador.js("document.getElementById('pausar').hidden && !document.getElementById('reanudar').hidden")
        navegador.js("document.querySelector('[data-chip=nitro]').click()")
        navegador.espera("document.getElementById('estado').textContent === 'Modo Nitro desactivado'")
        assert escena["posts"][-1] == ("/nitro", "1")

        # ARQ-372: confirma con el texto del servidor; sin él no activa
        navegador.js("window.__avisos = []; window.confirm = t => { window.__avisos.push(t); return false }")
        navegador.espera("document.getElementById('nitro').dataset.estado !== 'pendiente'")  # el chip aún repinta
        navegador.js("document.getElementById('nitro').click()")
        navegador.espera("document.getElementById('aviso').textContent.includes('no se ha activado')")
        assert navegador.js("window.__avisos.length") == 0
        escena["aviso_nitro"] = "Modo Nitro. Se apaga solo a las 3 h."
        navegador.js("document.getElementById('nitro').click()")
        navegador.espera("window.__avisos.length === 1")
        assert navegador.js("window.__avisos[0]") == escena["aviso_nitro"]

        escena["caida"] = True  # un aviso anterior no vale si ya no se puede leer el estado
        navegador.js("document.getElementById('aviso-texto').textContent = ''")
        navegador.js("document.getElementById('nitro').click()")
        navegador.espera("document.getElementById('aviso').textContent.includes('no se ha activado')")
        assert navegador.js("window.__avisos.length") == 1
        escena["caida"] = False
        navegador.js("cargar()")
        navegador.espera("document.getElementById('desconexion').hidden")

        # elegir un motor no envía nada; si el cambio falla, los radios vuelven a lo real
        navegador.js("""const real = window.fetch;
            window.fetch = (u, o) => u === '/motor' ? Promise.reject(new Error('caído')) : real(u, o);
            window.confirm = () => true; document.querySelector('#motor input[value=opencode]').click()""")
        assert navegador.js("document.getElementById('motor').dataset.estado || ''") == ""
        navegador.js("document.getElementById('motor-cambiar').click()")
        navegador.espera("document.getElementById('motor').dataset.estado === 'error'")
        navegador.espera("document.querySelector('#motor input[value=claude]').checked")

        # al quitar el chip que tiene el foco, el foco no se pierde
        navegador.js("pintarChips({nitro: true, nitro_restante: 600}); document.querySelector('[data-chip=nitro]').focus()")
        navegador.js("pintarChips({})")
        assert navegador.js("document.activeElement.id") == "abrir-control"

        escena["caida"] = True
        navegador.js("cargar()")
        navegador.espera("!document.getElementById('desconexion').hidden")
    finally:
        navegador.cerrar()


def test_actualiza_solo_lo_que_cambia(tmp_path, monkeypatch, oficina_en_marcha):
    """ARQ-275: 304 sin cambios de DOM, foco y desplegables, tickets que se mueven y aviso de caída."""
    url, escena = oficina_en_marcha
    fijo = _estado("dormido")
    fijo["atencion"] = {"bloqueados": [], "tallas": [{"clave": "ARQ-2", "resumen": "otra", "talla": "S"}],
                        "xl": [], "total": 1}
    monkeypatch.setattr(oficina, "estado", lambda: json.loads(json.dumps(fijo)))
    navegador = Navegador(tmp_path / "perfil")
    try:
        navegador.orden("Page.navigate", url=url)
        navegador.espera("document.querySelector('#col-por_hacer [data-key=ARQ-1]') !== null")
        navegador.js("cargar()")
        navegador.js("""document.getElementById('tallas').open = true;
            window.boton = document.querySelector('button[data-clave]'); boton.focus();
            window.cambios = []; window.estados = [];
            const real = window.fetch;
            window.fetch = async (...a) => { const r = await real(...a); estados.push(r.status); return r };
            window.ojo = new MutationObserver(m => cambios.push(...m.filter(x =>
                !(x.target.closest ? x.target : x.target.parentElement).closest('#clock'))));
            ojo.observe(document.body, {subtree: true, childList: true, attributes: true, characterData: true})""")
        navegador.js("cargar()")
        assert navegador.js("estados") == [304]
        assert navegador.js("cambios.map(c => c.target.id + ' ' + c.type + ' ' + c.attributeName)") == []

        fijo["tickets"][0]["estado"] = "en_curso"
        fijo["atencion"]["total"] = 2
        navegador.js("cargar()")
        assert navegador.js("document.querySelector('#col-en_curso [data-key=ARQ-1]') !== null")
        assert navegador.js("document.querySelectorAll('.viajero').length") == 1
        assert navegador.js("document.getElementById('tallas').open && document.activeElement === boton")

        navegador.orden("Emulation.setEmulatedMedia",
                        features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        navegador.js("document.querySelectorAll('.viajero').forEach(v => v.remove())")
        fijo["tickets"][0]["estado"] = "revision"
        navegador.js("cargar()")
        assert navegador.js("document.querySelector('#col-revision [data-key=ARQ-1]') !== null")
        assert navegador.js("document.querySelectorAll('.viajero').length") == 0

        navegador.js("boton.click()")
        navegador.espera("boton.dataset.estado === 'hecho'")
        assert navegador.js("document.activeElement === boton")
        assert not navegador.errores

        # dos cambios seguidos de casillas: el segundo no se pierde
        fijo["despachador"]["proyectos"] = {"disponibles": ["ARQ", "BOLO"], "activos": ["ARQ", "BOLO"], "valido": True}
        navegador.js("cargar()")
        navegador.js("""window.enviados = []; const antes = window.fetch;
            window.fetch = (u, o) => { if (u === '/proyectos') enviados.push(o.body); return antes(u, o) };
            const [a, b] = document.querySelectorAll('#proyectos-casillas input'); a.click(); b.click()""")
        navegador.espera("document.getElementById('proyectos').dataset.estado === 'hecho'")
        assert navegador.js("enviados.at(-1)") == '{"proyectos":[]}'

        escena["caida"] = True
        navegador.js("cargar()")
        assert navegador.js("document.getElementById('frescura').textContent").startswith(
            "▲ Sin conexión · último dato: ")
    finally:
        navegador.cerrar()


def test_bandeja_agrupada_buscador_y_detalle(tmp_path, monkeypatch, oficina_en_marcha):
    """ARQ-278: motivos repetidos en un grupo, búsqueda sin peticiones, detalle sin traza y bandeja vacía."""
    url, _ = oficina_en_marcha
    fijo = _estado("dormido")
    fijo["atencion"] = {"bloqueados": [{"clave": f"ARQ-{n}", "resumen": "x", "motivo": f"Falló el CI en el PR {n}",
                                        "desde": "", "depende": ["ARQ-9"] if n == 8 else []} for n in (7, 8)], "tallas": [], "xl": [], "total": 2}
    monkeypatch.setattr(oficina, "estado", lambda: json.loads(json.dumps(fijo)))
    navegador = Navegador(tmp_path / "perfil")
    try:
        navegador.orden("Page.navigate", url=url)
        navegador.espera("document.querySelector('#atencion .grupo') !== null")
        assert navegador.js("[...document.querySelectorAll('#atencion .grupo h3 b')].map(b => b.textContent)") == ["2"]
        assert navegador.js("document.getElementById('atencion').textContent.includes('Además depende de ARQ-9')")
        for filtro, valor in (("f-proyecto", "ARQ"), ("f-talla", "XL")):
            navegador.js(f"{{const s = document.getElementById('{filtro}'); s.value = '{valor}'; s.dispatchEvent(new Event('input'))}}")
        assert navegador.js("document.querySelectorAll('#board .t').length") == 0
        navegador.js("""window.pedidas = 0; const real = window.fetch;
            window.fetch = (...a) => { if (!String(a[0]).includes('estado')) pedidas++; return real(...a) };
            const i = document.getElementById('buscar'); i.value = 'no-existe'; i.dispatchEvent(new Event('input'))""")
        assert navegador.js("document.querySelectorAll('#board .t').length") == 0
        assert navegador.js("pedidas") == 0
        navegador.js("document.querySelector('#atencion [data-abrir]').click()")
        navegador.espera("document.getElementById('dt-cuerpo').textContent.includes('Sin traza')")
        fijo["atencion"] = {"bloqueados": [], "tallas": [], "xl": [], "total": 0}
        navegador.js("cargar()")
        navegador.espera("document.getElementById('nada') !== null")
        assert not navegador.errores
    finally:
        navegador.cerrar()


def test_aprobar_y_fusionar_un_pr_en_espera(tmp_path, monkeypatch, oficina_en_marcha):
    """ARQ-339: solo el PR listo se puede fusionar, con el teclado; el motivo va con texto y cabe en 320 px."""
    url, _ = oficina_en_marcha
    fijo = _estado("dormido")

    def pr(n, situacion, texto):
        return {"clave": f"BOLO-{n}", "resumen": "Título <b>del</b> ticket", "riesgo": "alto", "pr": {
            "numero": n, "url": f"https://github.com/yo/repo/pull/{n}", "titulo": "t", "commit": "a" * 40,
            "riesgo": "alto", "mas": 10, "menos": 2, "ficheros": 3, "situacion": situacion, "texto": texto}}
    fijo["atencion"]["humanos"] = [pr(1, "listo", "Listo para fusionar"), pr(2, "rojo", "Check en rojo: tests"),
                                   {"clave": "BOLO-3", "resumen": "x", "riesgo": None, "pr": None}]
    fijo["atencion"]["total"] = 3
    monkeypatch.setattr(oficina, "estado", lambda: json.loads(json.dumps(fijo)))
    navegador = Navegador(tmp_path / "perfil")
    try:
        navegador.orden("Emulation.setDeviceMetricsOverride", width=320, height=900, deviceScaleFactor=1, mobile=False)
        navegador.orden("Page.navigate", url=url)
        navegador.espera("document.querySelectorAll('[data-fusionar]').length === 2")
        assert navegador.js("[...document.querySelectorAll('[data-fusionar]')].map(b => b.disabled)") == [False, True]
        assert navegador.js("[...document.querySelectorAll('[data-fusionar]')].map(b => "
                            "document.getElementById(b.getAttribute('aria-describedby')).textContent.trim())"
                            ) == ["✅ Listo para fusionar", "❌ Check en rojo: tests"]
        assert "Consultando GitHub" in navegador.js("document.getElementById('atencion').textContent")
        assert navegador.js("document.querySelector('#atencion .pr a').href").endswith("/pull/1/files")
        assert navegador.js("document.getElementById('atencion').scrollWidth <= document.getElementById('atencion').clientWidth")
        if carpeta := os.environ.get("OFICINA_CAPTURAS"):  # solo para mirar la página a mano
            import base64
            for nombre, ancho in (("estrecha", 320), ("ancha", 1200)):
                navegador.orden("Emulation.setDeviceMetricsOverride", width=ancho, height=900, deviceScaleFactor=1, mobile=False)
                navegador.js("document.getElementById('atencion').scrollIntoView()")
                datos = navegador.orden("Page.captureScreenshot", format="png")["data"]
                (Path(carpeta) / f"{nombre}.png").write_bytes(base64.b64decode(datos))

        navegador.js("""window.enviados = []; window.responder = null; const real = window.fetch;
            window.fetch = (u, o) => u !== '/fusionar' ? real(u, o) : (enviados.push(o.body),
                new Promise(r => { responder = (estado, d) => r(new Response(JSON.stringify(d), {status: estado})) }));
            document.querySelector('[data-fusionar="BOLO-1"]').focus()""")

        def intro():
            for tipo in ("keyDown", "keyUp"):
                navegador.orden("Input.dispatchKeyEvent", type=tipo, key="Enter", code="Enter", text="\r",
                                windowsVirtualKeyCode=13)
        intro()
        assert "Confirma en la ventana" in navegador.js("document.getElementById('estado').textContent")
        intro()  # el segundo clic no repite el envío
        assert [json.loads(e) for e in navegador.js("enviados")] == [
            {"clave": "BOLO-1", "numero": 1, "commit": "a" * 40}]
        fijo["atencion"]["humanos"][0] = pr(1, "conflicto", "En conflicto con main")
        navegador.js("responder(409, {error: 'El PR tiene un commit nuevo'})")
        navegador.espera("document.getElementById('estado').textContent === 'El PR tiene un commit nuevo'")
        navegador.espera("document.activeElement.id === 'grupo-humanos'")  # el botón se apagó: el foco no se pierde
        navegador.js("document.querySelector('[data-abrir=\"BOLO-2\"]').click()")
        assert "Check en rojo: tests" in navegador.js("document.getElementById('dt-cuerpo').textContent")
        assert not navegador.errores
    finally:
        navegador.cerrar()


def test_anadir_un_proyecto_y_ver_que_le_falta(tmp_path, monkeypatch, oficina_en_marcha):
    """ARQ-352: formulario con el teclado y en 320 px, error a la vista, casilla sin marcar y chip."""
    url, _ = oficina_en_marcha
    fijo = _estado("dormido")
    proyectos = {"disponibles": ["ARQ", "BOLO"], "activos": ["ARQ", "BOLO"], "locales": [], "aviso": "",
                 "origen": "todos", "valido": True}
    fijo["despachador"]["proyectos"] = proyectos
    monkeypatch.setattr(oficina, "estado", lambda: json.loads(json.dumps(fijo)))
    navegador = Navegador(tmp_path / "perfil")

    def tecla(key, codigo, **extra):
        for tipo in ("keyDown", "keyUp"):
            navegador.orden("Input.dispatchKeyEvent", type=tipo, key=key, code=key, windowsVirtualKeyCode=codigo, **extra)
    try:
        navegador.orden("Emulation.setDeviceMetricsOverride", width=320, height=900, deviceScaleFactor=1, mobile=False)
        navegador.orden("Page.navigate", url=url)
        navegador.espera("document.querySelectorAll('#proyectos-casillas input').length === 2")
        navegador.js("""window.altas = []; window.listas = []; window.responder = null; window.pendientes = 0;
            const real = window.fetch;
            window.fetch = (u, o) => {
                if (u === '/proyectos/alta') { altas.push(o.body);
                    return new Promise(r => { responder = (n, d) => r(new Response(JSON.stringify(d), {status: n})) }) }
                if (u === '/proyectos') listas.push(o.body);
                if (u === '/proyectos/THERMO/pendiente.json') { pendientes++;
                    return Promise.resolve(new Response(JSON.stringify({clave: 'THERMO', comprobado: '2026-12-26T10:00:00+01:00',
                        comprobaciones: [{nombre: 'VERSION', ok: false, arreglo: 'crea <b>VERSION</b>'},
                                         {nombre: 'publicación (ninguna)', ok: true, arreglo: ''}]}))) }
                return real(u, o) };
            document.getElementById('abrir-control').click(); document.getElementById('alta-clave').focus()""")
        assert navegador.js("[...document.querySelectorAll('#alta input')].every(i => i.labels.length === 1)")
        tecla("Enter", 13, text="\r")  # vacío: lo para el navegador
        assert navegador.js("altas") == []
        navegador.orden("Input.insertText", text="thermo")
        tecla("Tab", 9)
        assert navegador.js("document.activeElement.id") == "alta-repo"
        navegador.orden("Input.insertText", text="~/thermo")
        assert navegador.js("document.getElementById('control').scrollWidth <= document.getElementById('control').clientWidth")
        tecla("Enter", 13, text="\r")
        tecla("Enter", 13, text="\r")  # el segundo no repite el envío
        assert [json.loads(a) for a in navegador.js("altas")] == [{"clave": "THERMO", "repo": "~/thermo"}]
        assert "ventana que se abre en el Mac" in navegador.js("document.getElementById('alta-estado').textContent")

        navegador.js("responder(409, {error: 'No existe la carpeta <b>x</b>'})")
        navegador.espera("document.getElementById('alta-anadir').dataset.estado === 'error'")
        assert navegador.js("document.getElementById('alta-estado').textContent") == "No existe la carpeta <b>x</b>"
        assert navegador.js("document.getElementById('alta-repo').value") == "~/thermo"

        tecla("Enter", 13, text="\r")
        navegador.espera("altas.length === 2")
        proyectos.update(disponibles=["ARQ", "BOLO", "THERMO"], locales=["THERMO"])
        navegador.js("responder(200, {mensaje: 'THERMO añadido, sin marcar'})")
        navegador.espera("document.getElementById('alta-estado').textContent === 'THERMO añadido, sin marcar'")
        casillas = "[...document.querySelectorAll('#proyectos-casillas input')].map(i => i.checked)"
        assert navegador.js(casillas) == [True, True, False]
        assert navegador.js("document.querySelector('.chip-proyectos')") is None
        navegador.espera("document.getElementById('falta-THERMO').textContent.includes('crea <b>VERSION</b>')")
        assert navegador.js("document.getElementById('control').scrollWidth <= document.getElementById('control').clientWidth")
        if carpeta := os.environ.get("OFICINA_CAPTURAS"):  # solo para mirar la página a mano
            import base64
            navegador.js("document.getElementById('proyectos').scrollIntoView()")
            datos = navegador.orden("Page.captureScreenshot", format="png")["data"]
            (Path(carpeta) / "alta.png").write_bytes(base64.b64decode(datos))
        navegador.js("document.querySelector('[data-comprobar=THERMO]').focus()")
        tecla("Enter", 13, text="\r")
        navegador.espera("pendientes === 2")
        navegador.js("cargar()")
        assert navegador.js("document.getElementById('falta-THERMO').open && document.activeElement.dataset.comprobar") == "THERMO"

        # «Atender todos» recupera los de siempre y no activa el local
        proyectos.update(activos=["ARQ"], origen="logs/proyectos")
        navegador.js("cargar()")
        assert navegador.js("document.querySelector('.chip-proyectos').textContent").startswith("Solo ARQ")
        navegador.js("document.querySelector('[data-chip=proyectos]').click()")
        navegador.espera("listas.length === 1")
        assert json.loads(navegador.js("listas[0]")) == {"proyectos": ["ARQ", "BOLO"]}
        proyectos.update(activos=["ARQ", "THERMO"])
        navegador.js("cargar()")
        navegador.js("document.querySelector('[data-chip=proyectos]').click()")
        navegador.espera("listas.length === 2")
        assert json.loads(navegador.js("listas[1]")) == {"proyectos": ["ARQ", "BOLO", "THERMO"]}
        assert [e for e in navegador.errores if "409" not in str(e)] == []
    finally:
        navegador.cerrar()


def test_la_vista_de_cola_con_mas_de_140_tickets(tmp_path, oficina_en_marcha, monkeypatch):
    url, _ = oficina_en_marcha
    datos = _estado("dormido")

    def ticket(n, **mas):
        return {"clave": f"{'BOLO' if n % 2 else 'ARQ'}-{n}", "resumen": f"Petición número {n}", "estado": "por_hacer",
                "talla": "S", "etiquetas": [], "bloqueado": False, "creado": "2026-01-02T10:00:00.000+0100", **mas}

    datos["tickets"] = [ticket(n) for n in range(1, 146)]
    datos["tickets"][4]["estado"] = "en_curso"
    datos["cola"] = {"siguiente": "BOLO-9", "motivo": "", "esperando": [
        {"clave": "ARQ-2", "motivo": "depende de ARQ-4"}, {"clave": "ARQ-4", "motivo": "sin talla"},
        {"clave": "ARQ-6", "motivo": "Faltan criterios de aceptación para opencode"},
        {"clave": "ARQ-8", "motivo": "presupuesto agotado"},
        {"clave": "ARQ-10", "motivo": "Fuera de los primeros 100 resultados del despachador"}]}
    datos["tickets"][11].update(bloqueado=True, motivo_bloqueo="⛔ roto")  # ARQ-12
    monkeypatch.setattr(oficina, "estado", lambda: json.loads(json.dumps(datos)))
    navegador = Navegador(tmp_path / "perfil")
    try:
        for ancho, alto in ((390, 844), (949, 905)):
            navegador.orden("Emulation.setDeviceMetricsOverride", width=ancho, height=alto,
                            deviceScaleFactor=1, mobile=ancho < 500)
            navegador.orden("Page.navigate", url="about:blank")
            navegador.orden("Page.navigate", url=url + "#cola")
            navegador.espera("document.querySelector('#cola-grupos li') !== null")
            assert navegador.js("document.documentElement.scrollWidth <= innerWidth")
            assert navegador.js("!document.getElementById('atencion').checkVisibility()")
            assert navegador.js("!document.getElementById('board').checkVisibility()")
            assert navegador.js("document.getElementById('cola-total').textContent") == "145 de 145 tickets"
            assert navegador.js("document.querySelector('#cola-grupos details').id") == "cola-elegibles"
            assert navegador.js("document.querySelector('#cola-elegibles li b').textContent") == "BOLO-9"
            assert navegador.js("document.querySelectorAll('#cola-elegibles li').length") == 20
        for grupo, clave in (("dependencias", "ARQ-2"), ("persona", "ARQ-4"), ("especificacion", "ARQ-6"),
                             ("motor", "ARQ-8"), ("marcha", "BOLO-5"),
                             ("otros", "ARQ-10")):
            assert navegador.js(f"document.querySelector('#cola-{grupo} li b').textContent") == clave
        assert "ARQ-12" in navegador.js("document.getElementById('cola-persona').textContent")
        # todo control tiene nombre y los grupos se abren con teclado sin cerrarse al repintar
        assert navegador.js("[...document.querySelectorAll('#cola input, #cola select')].every(e => e.labels.length)")
        navegador.js("document.querySelector('#cola-motor summary').focus()")
        for tipo in ("keyDown", "keyUp"):
            navegador.orden("Input.dispatchKeyEvent", type=tipo, key="Enter", code="Enter",
                            windowsVirtualKeyCode=13, **({"text": "\r"} if tipo == "keyDown" else {}))
        navegador.espera("document.getElementById('cola-motor').open")
        navegador.js("pintar()")
        assert navegador.js("document.getElementById('cola-motor').open")
        navegador.js("document.querySelector('[data-mas=elegibles]').click()")
        assert navegador.js("document.querySelectorAll('#cola-elegibles li').length") == 40
        assert navegador.js("document.activeElement.closest('#cola-elegibles') !== null")
        for campo, valor in (("cola-proyecto", "ARQ"), ("cola-estado", "por_hacer"), ("cola-buscar", "número 2")):
            navegador.js(f"{{const e = document.getElementById('{campo}'); e.value = '{valor}'; "
                         "e.dispatchEvent(new Event('input'))}")
        assert "Proyecto ARQ · Estado Por hacer" in navegador.js("document.getElementById('cola-activos').textContent")
        assert navegador.js("document.getElementById('cola-total').textContent").endswith("de 145 tickets")
        navegador.js("document.getElementById('cola-limpiar').click()")
        assert navegador.js("document.getElementById('cola-total').textContent") == "145 de 145 tickets"
        navegador.js("location.hash = 'board'")
        navegador.espera("document.activeElement.id === 'board'")
        assert navegador.js("!document.getElementById('atencion').checkVisibility()")
        assert not navegador.errores
    finally:
        navegador.cerrar()


def test_la_vista_de_eventos(tmp_path, oficina_en_marcha, monkeypatch):
    url, _ = oficina_en_marcha
    muestra = (Path(__file__).parent / "datos" / "eventos_despachador.txt").read_text(encoding="utf-8")
    log = tmp_path / "despachador.log"
    log.write_text(muestra * 20 + f"[2026-12-28 23:00:00] PR abierto ARQ-9 → {'x' * 3000}\n", encoding="utf-8")
    monkeypatch.setattr(oficina, "LOG", log)
    filas = "document.querySelectorAll('#eventos-lista li').length"
    navegador = Navegador(tmp_path / "perfil")
    try:
        for ancho, alto in ((390, 844), (949, 905)):
            navegador.orden("Emulation.setDeviceMetricsOverride", width=ancho, height=alto,
                            deviceScaleFactor=1, mobile=ancho < 500)
            navegador.orden("Page.navigate", url="about:blank")
            navegador.orden("Page.navigate", url=url + "#eventos")
            navegador.espera(f"{filas} === 50")
            navegador.js("document.querySelector('#eventos-lista details').open = true")
            assert navegador.js("document.documentElement.scrollWidth <= innerWidth")
            assert navegador.js("!document.getElementById('board').checkVisibility()")
            assert "ARQ-9" in navegador.js("document.querySelector('#eventos-lista li').textContent")
            assert "Última línea" in navegador.js("document.getElementById('eventos-ultima').textContent")
            if os.environ.get("CAPTURAS"):
                png = navegador.orden("Page.captureScreenshot")["data"]
                Path(os.environ["CAPTURAS"], f"eventos-{ancho}.png").write_bytes(base64.b64decode(png))
        navegador.js("document.getElementById('eventos-mas').click()")
        navegador.espera(f"{filas} === 100")
        assert navegador.js("document.querySelector('#eventos-lista details').open")
        assert navegador.js("document.activeElement.tagName") == "SUMMARY"
        navegador.js("const s = document.getElementById('eventos-nivel'); s.value = 'error';"
                     "s.dispatchEvent(new Event('input'))")
        navegador.espera("document.querySelector('#eventos-lista li:not(.error)') === null")
        navegador.js("const q = document.getElementById('eventos-q'); q.value = 'zzz-nada';"
                     "q.dispatchEvent(new Event('input'))")
        navegador.espera("!document.getElementById('eventos-vacio').hidden")
    finally:
        navegador.cerrar()
