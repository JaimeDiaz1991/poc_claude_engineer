const VISTAS_INNOVACION = {
  negocio: "Negocio", tecnica: "Técnica", demo: "Demo y evidencias", decision: "Decisión",
};
let catalogoInnovacion;

function rutaInnovacion(id, vista = "negocio") {
  return `#innovacion/${id}/${vista}`;
}

function enlaceInnovacion(url, texto) {
  return `<a href="${esc(url)}">${esc(texto)}</a>`;
}

function contenidoInnovacion(secciones) {
  return secciones.map(({titulo, texto}) =>
    `<h4>${esc(titulo)}</h4><p>${esc(texto)}</p>`).join("");
}

function evidenciaInnovacion(ficha) {
  const raiz = `/innovacion/${ficha.id}/`;
  const archivos = {
    "encargo.txt": "Encargo original",
    "ajuste.txt": "Comentarios enviados a Qwen3.5",
    "entrega.txt": "Protocolo de entrega de Qwen2.5-Coder",
    "correccion-coder.txt": "Comentarios enviados a Qwen2.5-Coder",
    "index.html": "Código generado",
    "pruebas.cjs": "Pruebas generadas",
    "README.md": "Instrucciones del producto",
    "evidencia.json": "Registro de ejecución y huellas",
    "verificacion.txt": "Resultados de las pruebas",
    "presentacion.md": "Presentación y notas de exposición · 16 min",
    "transcripcion.txt": "Transcripción del vídeo",
    "video.webm": "Archivo del vídeo",
    "subtitulos.vtt": "Subtítulos en español",
  };
  const vinculos = Object.entries(archivos)
    .filter(([nombre]) => ficha.archivos.includes(nombre))
    .map(([nombre, etiqueta]) =>
      `<li>${enlaceInnovacion(raiz + (nombre === "index.html" ? "codigo.txt" : nombre), etiqueta)}</li>`)
    .join("");
  return `${contenidoInnovacion(ficha.demo)}
    ${ficha.archivos.includes("index.html") ?
      `<iframe class="innovacion-demo" title="Demo de ${esc(ficha.titulo)}"
        sandbox="allow-scripts allow-forms" src="${raiz}index.html"></iframe>` :
      '<p class="mut">Demo pendiente de validación.</p>'}
    ${ficha.archivos.includes("video.webm") ?
      `<h4>Recorrido grabado en la Oficina</h4>
       <video class="innovacion-video" controls preload="metadata" aria-label="Vídeo de la demo de ${esc(ficha.ticket)}" src="${raiz}video.webm">
         ${ficha.archivos.includes("subtitulos.vtt") ? `<track default kind="captions" srclang="es" label="Español" src="${raiz}subtitulos.vtt">` : ""}
       </video>` : ""}
    <h4>Artefactos</h4><ul>${vinculos}</ul>`;
}

function decisionesInnovacion(ficha) {
  const filas = ficha.comparativa.map(({motor, tiempo, tokens, resultado}) =>
    `<tr><th scope="row">${esc(motor)}</th><td>${esc(tiempo ?? "No medido")}</td>
      <td>${esc(tokens ?? "No medido")}</td><td>${esc(resultado)}</td></tr>`).join("");
  return `<table class="innovacion-tabla"><caption>Mismo encargo y prueba de aceptación</caption>
    <thead><tr><th scope="col">Motor</th><th scope="col">Tiempo</th>
    <th scope="col">Tokens</th><th scope="col">Resultado</th></tr></thead><tbody>${filas}</tbody></table>
    ${contenidoInnovacion(ficha.decision)}
    <h4>Guion semanal</h4><ol>${ficha.guion.map(paso => `<li>${esc(paso)}</li>`).join("")}</ol>
    ${ficha.archivos.includes("presentacion.md") ?
      `<p>${enlaceInnovacion(`/innovacion/${ficha.id}/presentacion.md`, "Abrir la presentación de 16 minutos")}</p>` : ""}`;
}

async function verInnovacion() {
  const [seccion, id, vista = "negocio"] = location.hash.slice(1).split("/");
  if (seccion !== "innovacion") return;
  const panel = $("innovacion-contenido");
  if (!catalogoInnovacion) {
    panel.textContent = "Cargando los experimentos…";
    catalogoInnovacion = fetch("/innovacion/catalogo.json").then(async respuesta => {
      if (!respuesta.ok) throw new Error("Catálogo no disponible");
      const datos = await respuesta.json();
      if (datos.schema_version !== 1 || !Array.isArray(datos.experimentos)) {
        throw new Error("Versión de catálogo no compatible");
      }
      const listas = ["metricas", "negocio", "tecnica", "flujo", "demo", "archivos", "comparativa", "decision", "guion"];
      if (datos.experimentos.some(ficha => !ficha || typeof ficha.id !== "string" ||
          !/^[a-z][a-z0-9-]{0,39}$/.test(ficha.id) || listas.some(campo => !Array.isArray(ficha[campo])))) {
        throw new Error("Ficha incompleta");
      }
      return datos.experimentos;
    });
  }
  let fichas;
  const hash = location.hash;
  try {
    fichas = await catalogoInnovacion;
  } catch {
    catalogoInnovacion = null;
    if (location.hash === hash) panel.textContent = "No se pudo cargar el catálogo. Vuelve a abrir Innovación para reintentar.";
    return;
  }
  if (location.hash !== hash) return;
  const ficha = fichas.find(item => item.id === id);
  if (!ficha || !Object.hasOwn(VISTAS_INNOVACION, vista)) {
    const historial = fichas.map(item =>
      `<li>${enlaceInnovacion(rutaInnovacion(item.id), `${item.ticket} · ${item.titulo}`)}
         <span class="mut"> · ${esc(item.fecha)} · ${esc(item.estado)}</span></li>`).join("");
    panel.innerHTML = `<div class="panel innovacion-ficha"><h3>Histórico de experimentos</h3>
      ${id ? '<p>La ficha o vista solicitada no existe.</p>' : ''}
      ${historial ? `<ul>${historial}</ul>` : '<p>Todavía no hay experimentos registrados.</p>'}</div>`;
    return;
  }

  const nav = Object.entries(VISTAS_INNOVACION).map(([clave, nombre]) =>
    `<a href="${rutaInnovacion(id, clave)}"${vista === clave ? ' aria-current="page"' : ""}>${nombre}</a>`).join("");
  const metricas = ficha.metricas.map(({titulo, valor}) =>
    `<div><dt>${esc(titulo)}</dt><dd>${esc(valor ?? "No medido")}</dd></div>`).join("");
  const etapas = vista === "tecnica" ?
    `<ol class="innovacion-ruta" aria-label="Flujo de ejecución">${ficha.flujo.map(paso => `<li>${esc(paso)}</li>`).join("")}</ol>` : "";
  const cuerpo = vista === "demo" ? evidenciaInnovacion(ficha) : vista === "decision" ?
    decisionesInnovacion(ficha) : etapas + contenidoInnovacion(ficha[vista]);
  const seguimiento = Number.isSafeInteger(ficha.tracker_issue) && ficha.tracker_issue > 0 ?
    enlaceInnovacion(`https://github.com/JaimeDiaz1991/factory-work-items/issues/${ficha.tracker_issue}`,
      "Seguimiento en el tracker privado") : "";
  panel.innerHTML = `<article class="panel innovacion-ficha">
    ${enlaceInnovacion("#innovacion", "Volver al histórico")}
    <h3>${esc(ficha.ticket)} · ${esc(ficha.titulo)}</h3>
    <p class="mut">${esc(ficha.fecha)} · ${esc(ficha.estado)}</p>
    ${seguimiento ? `<p>${seguimiento}</p>` : ""}
    <dl class="innovacion-metricas">${metricas}</dl>
    <nav class="innovacion-vistas" aria-label="Perspectivas del experimento">${nav}</nav>
    <h4 id="innovacion-perspectiva" tabindex="-1">${VISTAS_INNOVACION[vista]}</h4>
    ${cuerpo}
    </article>`;
  $("innovacion-perspectiva").focus({preventScroll: true});
}

addEventListener("hashchange", verInnovacion);
verInnovacion();
