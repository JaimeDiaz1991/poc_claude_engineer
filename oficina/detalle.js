// ARQ-278: panel lateral de un ticket. Solo lee; lo desconocido se dice «sin dato».
const ETAPA={refinado:"Refinado",planificado:"Planificado",construyendo:"Construyendo",validando:"Validando",en_pr:"En PR",desplegado:"Desplegado"};
const ESTADO_T={por_hacer:"Por hacer",en_curso:"En curso",revision:"En revisión",hecho:"Finalizada"};
let abierto="";
const enlace=(url,texto)=>url?`<a href="${esc(url)}" target="_blank" rel="noopener">${texto}</a>`:`<span class="mut">${texto}: sin dato</span>`;
function fichaDetalle(clave,d){
 const t=S.tickets.find(x=>x.clave===clave),a=S.atencion||{},esp=(S.cola?.esperando||[]).find(x=>x.clave===clave);
 const b=(a.bloqueados||[]).find(x=>x.clave===clave),espera=(a.humanos||[]).find(x=>x.clave===clave),motivo=b?.motivo||(t?.bloqueado?t.motivo_bloqueo:"");
 const viaje=d===null?"Cargando…":d===false?"No se pudo leer el detalle":d.etapas?`<ol>${d.etapas.map(e=>`<li>${esc(ETAPA[e.etapa]||e.etapa)} <span class="mut">${esc(e.ts.replace("T"," ").slice(0,16))}</span></li>`).join("")}</ol>`:"Sin traza: este ticket no tiene un viaje registrado.";
 return `<p>${esc(t?.resumen||"Resumen: sin dato")}</p><dl>
  <dt>Estado</dt><dd>${esc(ESTADO_T[t?.estado]||"sin dato")}</dd><dt>Talla</dt><dd>${esc(t?.talla||"sin dato")}${t?.talla_propuesta?" (propuesta)":""}</dd>
  <dt>Riesgo</dt><dd>${esc(t?.riesgo||"sin dato")}</dd><dt>Coste</dt><dd>${d&&d.coste!=null?esc(d.coste.toFixed(2))+" $eq":"sin dato"}</dd></dl>
  ${t?.bloqueado||b?`<h3>Motivo del bloqueo</h3><p>${esc(motivo||"sin dato")}</p>`:""}
  ${esp?`<h3>En espera</h3><p>${esc(esp.motivo)}</p>`:""}
  ${espera?`<h3>PR a la espera de una persona</h3><p>${textoPR(espera.pr)}</p>`:""}
  <h3>Viaje</h3>${viaje.startsWith("<")?viaje:`<p>${viaje}</p>`}
  <p>${enlace(d?d.jira:null,"Abrir en Jira")} · ${enlace(d?d.pr:null,"Ver el PR")}</p>`;
}
async function abrirDetalle(clave){
 abierto=clave;const dlg=$("detalle-ticket"),cuerpo=$("dt-cuerpo");
 texto($("h-detalle"),clave);cuerpo.innerHTML=fichaDetalle(clave,null);
 if(!dlg.open)dlg.showModal();
 let d=false;
 try{const r=await fetch(`/ticket/${encodeURIComponent(clave)}.json`);if(r.ok)d=await r.json()}catch(e){}
 if(abierto===clave)cuerpo.innerHTML=fichaDetalle(clave,d);
}
document.addEventListener("click",e=>{const b=e.target.closest("[data-abrir]");if(b&&S)abrirDetalle(b.dataset.abrir)});
