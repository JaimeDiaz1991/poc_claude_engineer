// ARQ-406: presentación reproducible de un experimento. Las escenas vienen de `historia` en el catálogo; la última, de su decisión.
const DECISIONES_INNOVACION = {
  adoptar: {nombre: "Adoptado", texto: "Funciona: se incorpora con un ticket aparte."},
  ajustar: {nombre: "Por ajustar", texto: "Promete, pero hace falta otra prueba antes de incorporarlo."},
  descartar: {nombre: "Descartado", texto: "No se incorpora."},
  pendiente: {nombre: "Por decidir", texto: "La recomendación espera el visto bueno de una persona."},
};
let pasePresentacion = null; // {animacion, sonando}: solo puede haber una presentación en marcha

const notaDecision = ({puntos, puntos_nota: nota}) =>
  puntos == null ? "Sin puntuar" : `${puntos} de 25${nota ? ` (${nota})` : ""}`;

const selloDecision = ficha =>
  `<span class="sello sello-${esc(ficha.decision_registro)}">${esc(DECISIONES_INNOVACION[ficha.decision_registro].nombre)}</span>`;

function graficoEscena({pasos, casillas, barras, cifras}) {
  if (pasos) return `<ol class="pase-pasos">${pasos.map((paso, i) => `<li style="--i:${i}">${esc(paso)}</li>`).join("")}</ol>`;
  if (casillas) {
    const {logradas, total, etiqueta, al_final: alFinal} = casillas;
    const lograda = i => alFinal ? i >= total - logradas : i < logradas;
    return `<div class="pase-casillas"><p><strong>${logradas} de ${total}</strong> ${esc(etiqueta)}</p>
      <div aria-hidden="true">${Array.from({length: total}, (_, i) =>
        `<span class="${lograda(i) ? "si" : "no"}" style="--i:${i}">${lograda(i) ? "✓" : "✗"}</span>`).join("")}</div></div>`;
  }
  if (barras) {
    const maximo = Math.max(...barras.valores.map(({valor}) => valor ?? 0)) || 1;
    return `<dl class="pase-barras">${barras.valores.map(({nombre, valor, nota, referencia}, i) =>
      `<div style="--i:${i}"${referencia ? ' class="referencia"' : ""}><dt>${esc(nombre)}</dt><dd>${valor == null ? "" :
        `<span class="barra" aria-hidden="true"><span style="inline-size:${valor / maximo * 100}%"></span></span>`}
        <b>${valor == null ? "No medido" : `${valor.toLocaleString("es-ES", {minimumFractionDigits: 2, maximumFractionDigits: 4})} ${esc(barras.unidad)}`}</b>
        ${nota ? `<small>${esc(nota)}</small>` : ""}</dd></div>`).join("")}</dl>`;
  }
  if (cifras) return `<dl class="pase-cifras">${cifras.map(({valor, etiqueta}, i) =>
    `<div style="--i:${i}"><dt>${esc(etiqueta)}</dt><dd${valor == null ? ' class="sin"' : ""}>${esc(valor ?? "No medido")}</dd></div>`).join("")}</dl>`;
  return "";
}

function escenaDecision(ficha) {
  return `<h5>${esc(ficha.leccion)}</h5>
    <p>${selloDecision(ficha)} ${esc(DECISIONES_INNOVACION[ficha.decision_registro].texto)}</p>
    <dl class="pase-cierre"><div><dt>Valoración</dt><dd>${esc(notaDecision(ficha))}</dd></div>
    <div><dt>Siguiente paso</dt><dd>${esc(ficha.siguiente)}</dd></div></dl>`;
}

function pararPresentacion() {
  pasePresentacion?.animacion?.cancel();
  pasePresentacion = null;
}

function htmlPresentacion(ficha) {
  const momentos = [...ficha.historia.map(({momento}) => momento), "Qué decidimos"];
  return `<section class="pase" aria-label="Presentación de ${esc(ficha.titulo)}">
    <div class="pase-escena" aria-live="polite" aria-atomic="true"></div>
    <ol class="pase-marcas">${momentos.map((momento, i) =>
      `<li><button type="button" data-escena="${i}"><span class="avance" aria-hidden="true"><span></span></span>${esc(momento)}</button></li>`).join("")}</ol>
    <div class="pase-mandos"><button type="button" data-mando="anterior">Anterior</button>
      <button type="button" data-mando="marcha" class="principal">Reproducir</button>
      <button type="button" data-mando="siguiente">Siguiente</button>
      <button type="button" data-mando="completa">Pantalla completa</button></div>
    </section>`;
}

function montarPresentacion(raiz, ficha) {
  const pase = {animacion: null, sonando: false}, total = ficha.historia.length + 1;
  pasePresentacion = pase;
  const escena = raiz.querySelector(".pase-escena"), marcas = [...raiz.querySelectorAll("[data-escena]")];
  const mando = nombre => raiz.querySelector(`[data-mando="${nombre}"]`);
  let actual = 0, terminada = false;

  function rotular() {
    texto(mando("marcha"), pase.sonando ? "Pausar" : terminada ? "Ver otra vez" : "Reproducir");
    atr(escena, "aria-live", pase.sonando ? "off" : "polite"); // en marcha no interrumpe al lector de pantalla
  }
  function ir(n) {
    pase.animacion?.cancel();
    actual = n;
    terminada = false;
    const datos = ficha.historia[n];
    escena.innerHTML = `<p class="pase-momento">${esc(datos ? datos.momento : "Qué decidimos")}</p>` +
      (datos ? `<h5>${esc(datos.titulo)}</h5><p>${esc(datos.texto)}</p>${graficoEscena(datos)}` : escenaDecision(ficha));
    marcas.forEach((marca, i) => {
      marca.classList.toggle("vista", i < n);
      if (i === n) marca.setAttribute("aria-current", "step"); else marca.removeAttribute("aria-current");
    });
    // «aria-disabled» y no «disabled»: el botón conserva el foco al llegar al extremo
    atr(mando("anterior"), "aria-disabled", String(n === 0));
    atr(mando("siguiente"), "aria-disabled", String(n === total - 1));
    const palabras = escena.textContent.trim().split(/\s+/).length;
    // La barra de avance es también el reloj: al acabar, pasa de escena
    pase.animacion = marcas[n].querySelector(".avance > span").animate(
      [{transform: `scaleX(${quieto() ? 1 : 0})`}, {transform: "scaleX(1)"}],
      {duration: Math.max(5000, 2000 + palabras * 330), fill: "both"});
    if (!pase.sonando) pase.animacion.pause();
    pase.animacion.onfinish = () => {
      if (actual < total - 1) return ir(actual + 1);
      pase.sonando = false;
      terminada = true;
      rotular();
    };
    rotular();
  }
  function mover(paso) {
    const destino = actual + paso;
    if (destino >= 0 && destino < total) ir(destino);
  }
  function marcha() {
    pase.sonando = !pase.sonando;
    if (pase.sonando && terminada) return ir(0);
    pase.sonando ? pase.animacion.play() : pase.animacion.pause();
    rotular();
  }
  raiz.addEventListener("click", evento => {
    const boton = evento.target.closest("button");
    if (!boton) return;
    if (boton.dataset.escena) ir(Number(boton.dataset.escena));
    else if (boton.dataset.mando === "anterior") mover(-1);
    else if (boton.dataset.mando === "siguiente") mover(1);
    else if (boton.dataset.mando === "marcha") marcha();
    else if (document.fullscreenElement) document.exitFullscreen();
    else raiz.requestFullscreen().catch(() => avisar("El navegador no permite la pantalla completa"));
  });
  raiz.closest("article").addEventListener("keydown", evento => {
    const paso = {ArrowLeft: -1, ArrowRight: 1}[evento.key];
    if (!paso || evento.altKey || evento.ctrlKey || evento.metaKey || evento.shiftKey) return;
    evento.preventDefault();
    mover(paso);
  });
  raiz.addEventListener("fullscreenchange", () =>
    texto(mando("completa"), document.fullscreenElement ? "Salir de pantalla completa" : "Pantalla completa"));
  mando("completa").hidden = !document.fullscreenEnabled;
  ir(0);
}
