// Interfaz: DOM, eventos, instalación y registro del service worker.
import {
  ErrorTemperatura,
  TemperaturaBajoCeroAbsolutoError,
  UnidadDesconocidaError,
  convertir,
} from "./temperatura.js";
import { parsearTemperatura } from "./entrada.js";
import { formatearTemperatura } from "./formato.js";

const $ = (id) => document.getElementById(id);
const formulario = $("formulario");
const valor = $("valor");
const desde = $("desde");
const hacia = $("hacia");
const resultado = $("resultado");
const error = $("error");
const anuncio = $("anuncio");

const RETARDO_ANUNCIO_MS = 300;
let temporizadorAnuncio;

function anunciar(texto) {
  clearTimeout(temporizadorAnuncio);
  temporizadorAnuncio = setTimeout(() => { anuncio.textContent = texto; }, RETARDO_ANUNCIO_MS);
}

function mostrarError(mensaje) {
  resultado.textContent = "";
  error.textContent = mensaje;
  error.hidden = false;
  valor.setAttribute("aria-invalid", "true");
  valor.setAttribute("aria-describedby", "error");
  anunciar(mensaje);
}

function mostrarResultado(texto) {
  error.hidden = true;
  error.textContent = "";
  valor.removeAttribute("aria-invalid");
  valor.removeAttribute("aria-describedby");
  resultado.textContent = texto;
  anunciar(texto);
}

// Mensaje a partir del tipo de error y sus datos; nunca se muestra error.message
function mensajeDeError(e) {
  if (e instanceof TemperaturaBajoCeroAbsolutoError) {
    return `No puede haber una temperatura por debajo del cero absoluto (${formatearTemperatura(e.limite, e.unidad)}).`;
  }
  if (e instanceof UnidadDesconocidaError || !(e instanceof ErrorTemperatura)) {
    console.error(e);
    return "Ha ocurrido un error inesperado.";
  }
  return "El número está fuera de rango.";
}

// Mientras se escribe en el campo, una entrada a medio escribir ("-", "1e-"...) no es error;
// al perder el foco sí lo es.
let editando = false;

function actualizar() {
  const entrada = parsearTemperatura(valor.value);
  if (!entrada.ok) {
    if (entrada.motivo === "vacio" || (entrada.motivo === "incompleto" && editando)) mostrarResultado("");
    else mostrarError("Introduce un número válido, por ejemplo 36,6 o -40.");
    return;
  }
  try {
    mostrarResultado(formatearTemperatura(convertir(entrada.valor, desde.value, hacia.value), hacia.value));
  } catch (e) {
    mostrarError(mensajeDeError(e));
  }
}

formulario.addEventListener("submit", (e) => e.preventDefault());
formulario.addEventListener("input", (e) => {
  if (e.target === valor) editando = true;
  actualizar();
});
formulario.addEventListener("change", actualizar);
valor.addEventListener("focus", () => { editando = true; });
valor.addEventListener("blur", () => {
  editando = false;
  actualizar();
});

// El teclado decimal de iOS no tiene signo menos
$("signo").addEventListener("click", () => {
  const t = valor.value.trimStart();
  valor.value = /^[-−]/.test(t) ? t.slice(1) : `-${t}`;
  valor.focus();
  editando = true; // el foco vuelve al campo: se sigue escribiendo
  actualizar();
});

$("intercambiar").addEventListener("click", () => {
  [desde.value, hacia.value] = [hacia.value, desde.value];
  actualizar();
});

// --- Instalación ---------------------------------------------------------------
// Android/Chrome: el navegador ofrece el aviso y lo mostramos desde un botón propio
let avisoInstalacion = null;
const botonInstalar = $("instalar");

window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  avisoInstalacion = e;
  botonInstalar.hidden = false;
});
botonInstalar.addEventListener("click", async () => {
  if (!avisoInstalacion) return;
  botonInstalar.hidden = true;
  avisoInstalacion.prompt();
  await avisoInstalacion.userChoice;
  avisoInstalacion = null;
});
window.addEventListener("appinstalled", () => { botonInstalar.hidden = true; });

// iOS: no hay aviso automático; ayuda discreta solo si no está ya instalada
const CLAVE_AYUDA = "ayuda-ios-cerrada";
const esIOS = /iphone|ipad|ipod/i.test(navigator.userAgent) ||
  (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

function ayudaCerrada() {
  try { return localStorage.getItem(CLAVE_AYUDA) === "1"; } catch { return false; }
}

if (esIOS && navigator.standalone === false && !ayudaCerrada()) {
  $("ayuda-ios").hidden = false;
}
$("cerrar-ayuda").addEventListener("click", () => {
  $("ayuda-ios").hidden = true;
  try { localStorage.setItem(CLAVE_AYUDA, "1"); } catch { /* modo privado: no se recuerda */ }
});

// --- Service worker --------------------------------------------------------------
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("./sw.js").catch((e) => console.error("Service worker:", e));
  });
}

actualizar();
