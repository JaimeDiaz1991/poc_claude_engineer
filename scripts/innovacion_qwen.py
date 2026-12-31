#!/usr/bin/env python3
"""Genera los artefactos de ARQ-404 con Qwen Code y Ollama local."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
VERSION = "0.34.0"
MODELO = "qwen3:8b"
OLLAMA = "http://127.0.0.1:11434"
DORADO = RAIZ / "examples/conversor-temperaturas/tickets-dorados/03-web-etiqueta-accesible.json"


def escribir(destino: Path, contenido: str) -> None:
    with tempfile.NamedTemporaryFile(dir=destino.parent, encoding="utf-8", mode="w", delete=False) as fichero:
        temporal = Path(fichero.name)
        fichero.write(contenido)
        fichero.flush()
        os.fsync(fichero.fileno())
    temporal.replace(destino)


def inventario_ollama() -> dict:
    cliente = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with cliente.open(f"{OLLAMA}/api/tags", timeout=5) as respuesta:
        inventario = json.load(respuesta)
    for modelo in inventario.get("models", []):
        if modelo.get("name") == MODELO and modelo.get("details", {}).get("family") == "qwen3":
            return modelo
    raise ValueError(f"El modelo local {MODELO} no está instalado en Ollama.")


def encargo() -> str:
    dorado = json.loads(DORADO.read_text(encoding="utf-8"))
    return f"""Resuelve una adaptación sintética de {dorado['id']}: {dorado['resumen']}.
Resultado del banco: {dorado['esperado']}. Los únicos datos son temperaturas de ejemplo.
Punto de partida: <input id="valor" type="number" value="0"> sin etiqueta asociada.
Genera un HTML completo, autónomo y en español para convertir Celsius a Fahrenheit.
Incluye <meta name="viewport" content="width=device-width, initial-scale=1"> y un h1 'Conversor de temperatura'.
Usa <label for="valor">Temperatura en Celsius</label>, input#valor, botón Convertir y <output id="resultado">.
El botón activa JS con teclado y ratón. Resultado exacto: 32 °F para 0, 212 °F para 100, -40 °F para -40.
Para un input vacío borra el resultado. Usa una función pura celsiusAFahrenheit(celsius) y úsala desde el botón.
Usa CSS y JS internos. Pon box-sizing: border-box y una tarjeta con max-width y width: 100%; sin desbordamiento en 390 px.
Genera pruebas CommonJS válidas para Node 24, archivo pruebas.cjs. Usa require(), nunca import ni import.meta.
Lee require('node:fs').readFileSync(require('node:path').join(__dirname, 'index.html'), 'utf8').
Prueba con node:test y node:assert/strict que el HTML tiene el label asociado y el elemento output.
Extrae el script interno con una regex y usa node:vm con un contexto que simule document.getElementById para evaluar
celsiusAFahrenheit(0), celsiusAFahrenheit(100) y celsiusAFahrenheit(-40). Sin navegador, DOMParser, jsdom ni dependencias.
Devuelve exactamente dos bloques delimitados por triple comilla invertida, primero html y después javascript.
No uses herramientas. No incluyas disculpas, pasos, explicación, pensamientos ni otros bloques.
/no_think
"""


def leer_eventos(salida: str) -> list[dict]:
    eventos = []
    for linea in salida.splitlines():
        try:
            dato = json.loads(linea)
        except ValueError:
            continue
        if isinstance(dato, dict):
            eventos.append(dato)
    return eventos


def evento_final(eventos: list[dict]) -> dict:
    return next((evento for evento in reversed(eventos) if evento.get("type") == "result"), {})


def extraer(salida: str) -> tuple[dict[str, str], dict]:
    eventos = leer_eventos(salida)
    resultado = evento_final(eventos)
    mensajes = []
    for evento in eventos:
        if evento.get("type") == "assistant":
            contenido = evento.get("message", {}).get("content", [])
            mensajes.extend(item["text"] for item in contenido if item.get("type") == "text")
    texto = resultado.get("result") or "\n".join(mensajes)
    if not isinstance(texto, str) or resultado.get("is_error"):
        raise ValueError("Qwen Code devolvió un resultado de error.")
    bloques = re.findall(r"```(html|javascript|js)\s*\n(.*?)\n```", texto, re.S | re.I)
    if [lenguaje.lower() for lenguaje, _ in bloques] not in (["html", "javascript"], ["html", "js"]):
        raise ValueError("Qwen Code no devolvió los dos artefactos esperados.")
    return {nombre: codigo.strip() + "\n" for nombre, (_, codigo) in zip(("index.html", "pruebas.cjs"), bloques)}, resultado


def uso(resultado: dict) -> tuple[int | None, int | None]:
    datos = resultado.get("usage", {})
    entrada = datos.get("input_tokens")
    salida = datos.get("output_tokens")
    if type(entrada) is int and type(salida) is int and entrada > 0 and salida > 0:
        return entrada, salida
    return None, None


def ejecutar(directorio: Path, *, intento: int = 1) -> dict:
    metricas = {"duracion_segundos": None, "tokens_entrada": None, "tokens_salida": None, "coste_eur": 0}
    informe = {"estado": "bloqueado", "resumen": "", "evidencias": {}, "metricas": metricas,
               "modelo": MODELO, "version_motor": VERSION}
    try:
        qwen = shutil.which("qwen")
        if not qwen:
            raise ValueError("Qwen Code no está en el PATH del despachador.")
        inventario = inventario_ollama()
        with tempfile.TemporaryDirectory(prefix="arq404-qwen-") as temporal:
            raiz = Path(temporal)
            home = raiz / "home"
            home.mkdir()
            entorno = {"HOME": str(home), "USERPROFILE": str(home), "PATH": os.defpath,
                       "LANG": "en_US.UTF-8", "OPENAI_API_KEY": "ollama", "CI": "true"}
            node = shutil.which("node")
            if not node:
                raise ValueError("Node no está en el PATH del despachador.")
            entorno["PATH"] = str(Path(node).parent) + os.pathsep + os.defpath
            opciones = {"env": entorno, "cwd": raiz, "capture_output": True, "text": True}
            version = subprocess.run([qwen, "--version"], timeout=10, **opciones)
            if version.returncode or version.stdout.strip() != VERSION:
                raise ValueError(f"Qwen Code requiere la versión verificada {VERSION}.")
            inicio = time.monotonic()
            try:
                proceso = subprocess.run(
                    [qwen, "--bare", "--telemetry=false", "--chat-recording=false", "--auth-type", "openai",
                     "--openai-base-url", f"{OLLAMA}/v1", "--model", MODELO, "--advisor", "off",
                     "--approval-mode", "plan", "--max-session-turns", "1",
                     "--system-prompt", "Genera código como texto. Responde solo con los dos bloques pedidos.",
                     "--exclude-tools", "read_file", "notebook_edit", "edit", "run_shell_command",
                     "get_goal", "update_goal",
                     "--max-tool-calls", "0", "--max-wall-time", "8m", "--output-format", "stream-json",
                     "-p", encargo()], stdin=subprocess.DEVNULL, timeout=500, **opciones,
                )
            finally:
                metricas["duracion_segundos"] = round(time.monotonic() - inicio, 2)
            escribir(directorio / "qwen-salida.jsonl", proceso.stdout)
            escribir(directorio / "qwen-error.txt", proceso.stderr)
            metricas["tokens_entrada"], metricas["tokens_salida"] = uso(evento_final(leer_eventos(proceso.stdout)))
            if proceso.returncode:
                raise ValueError(f"Qwen Code terminó con código {proceso.returncode}.")
            artefactos, _ = extraer(proceso.stdout)
        for nombre, codigo in artefactos.items():
            escribir(directorio / nombre, codigo)
        huellas = {n: hashlib.sha256(c.encode()).hexdigest() for n, c in artefactos.items()}
        escribir(directorio / "procedencia.json", json.dumps({
            "schema_version": 1, "version_motor": VERSION, "modelo": MODELO, "proveedor": "Ollama local",
            "digest_modelo": inventario.get("digest"), "caso": "dorado-3 (adaptación sintética)",
            "metricas": metricas, "intento": intento, "reintentos_internos": None,
            "sha256": huellas,
        }, ensure_ascii=False, indent=2) + "\n")
        informe.update(
            estado="completado",
            resumen="Qwen Code generó la demo y sus pruebas. Verificación de aceptación pendiente.",
            evidencias={"demo_sha256": huellas["index.html"], "pruebas_sha256": huellas["pruebas.cjs"]},
        )
    except urllib.error.URLError:
        informe["resumen"] = "No se pudo consultar Ollama local en el puerto 11434."
    except subprocess.TimeoutExpired:
        informe["resumen"] = "Qwen Code superó el límite de tiempo de la ejecución local."
    except ValueError as error:
        informe["resumen"] = str(error)
    return informe


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--trabajo", choices=["ARQ-404"], required=True)
    cli.add_argument("--intento", type=int, required=True)
    cli.add_argument("--directorio", type=Path, required=True)
    args = cli.parse_args()
    if args.intento < 1:
        cli.error("El intento debe ser positivo.")
    args.directorio.mkdir(mode=0o700, parents=True, exist_ok=True)
    resultado = ejecutar(args.directorio, intento=args.intento)
    escribir(args.directorio / "resultado.json", json.dumps(resultado, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
