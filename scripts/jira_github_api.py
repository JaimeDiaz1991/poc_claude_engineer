"""Cliente REST mínimo de GitHub para el importador (ARQ-392). Solo biblioteca estándar."""
import http.client
import json
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
INTENTOS = 6


class ErrorApi(Exception):
    """El mensaje solo lleva método, ruta y código: nunca cabeceras ni cuerpos."""


class Incierto(ErrorApi):
    """Un POST sin respuesta fiable: puede haberse aplicado."""


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    # Rechazar redirecciones evita reenviar Authorization a otro destino
    def redirect_request(self, *args, **kwargs):
        return None


def transporte_urllib(metodo, url, cabeceras, cuerpo):
    peticion = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method=metodo)
    try:
        with urllib.request.build_opener(_SinRedireccion).open(peticion, timeout=60) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


class Cliente:
    def __init__(self, token, transporte=transporte_urllib, dormir=time.sleep, ahora=time.time, pausa=1.0):
        self._token = token
        self.transporte, self.dormir, self.ahora, self.pausa = transporte, dormir, ahora, pausa

    def pedir(self, metodo, ruta, datos=None):
        cabeceras = {"Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json",
                     "User-Agent": "importador-jira-github"}
        cuerpo = None if datos is None else json.dumps(datos).encode()
        if metodo != "GET" and self.pausa:
            self.dormir(self.pausa)
        for intento in range(INTENTOS):
            try:
                estado, resp, contenido = self.transporte(metodo, API + ruta, cabeceras, cuerpo)
            except (OSError, http.client.HTTPException):
                estado, resp, contenido = None, {}, b""
            if estado is not None and 200 <= estado < 300:
                return json.loads(contenido or b"null")
            resp = {k.lower(): v for k, v in resp.items()}
            espera = self._espera(estado, resp, contenido, intento)
            fallo_servidor = estado is None or estado >= 500
            if metodo == "POST" and fallo_servidor:
                raise Incierto(f"{metodo} {ruta}: resultado incierto ({estado})")
            if espera is None or intento == INTENTOS - 1:
                break
            self.dormir(espera)
        raise ErrorApi(f"{metodo} {ruta}: fallo {estado}")

    def _espera(self, estado, resp, contenido, intento):
        """Segundos antes de reintentar, o None si el fallo no es reintentable."""
        limite = "retry-after" in resp or resp.get("x-ratelimit-remaining") == "0"
        if estado == 429 or (estado == 403 and (limite or b"rate limit" in contenido.lower())):
            if "retry-after" in resp:
                return min(int(resp["retry-after"]), 3600)
            if resp.get("x-ratelimit-remaining") == "0" and "x-ratelimit-reset" in resp:
                return min(max(int(resp["x-ratelimit-reset"]) - int(self.ahora()), 1), 3600)
            return min(60 * 2 ** intento, 3600)
        if estado is None or estado >= 500:
            return 2 ** intento
        return None

    def repo(self, repo):
        return self.pedir("GET", f"/repos/{repo}")

    def listar(self, ruta):
        pagina, todo = 1, []
        while True:
            union = "&" if "?" in ruta else "?"
            lote = self.pedir("GET", f"{ruta}{union}per_page=100&page={pagina}")
            todo += lote
            if len(lote) < 100:
                return todo
            pagina += 1
