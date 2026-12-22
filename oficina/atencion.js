function antig(iso){const d=Date.parse(iso);if(!d)return"";const h=(Date.now()-d)/3600000;return h<1?"hace menos de 1 h":h<48?"hace "+Math.floor(h)+" h":"hace "+Math.floor(h/24)+" d"}
function lista(id,titulo,items){
 return `<details id="${id}"><summary id="grupo-${id}">${titulo} <b>${items.length}</b></summary>`+
  (items.length?`<ul tabindex="0" aria-labelledby="grupo-${id}" id="lista-${id}">${items.join("")}</ul>`:`<p class="mut">Nada pendiente</p>`)+"</details>";
}
function falloCI(motivo){return /^(Falló el CI\b|El CI no arrancó\b)/i.test(motivo.replace(/^(?:⛔|⚠️?)\s*/,"").trim())}
function incidencia(x){
 const motivo=(x.motivo||"").replace(/^(?:⛔|⚠️?)\s*/,"").trim();
 let icono="🔒",tipo="Bloqueo",gravedad="Gravedad media";
 if(falloCI(motivo)){
  icono="❌";tipo="Fallo de CI";gravedad="Gravedad alta";
 }else if(/^El revisor (sigue pidiendo cambios|pide cambios|pidió cambios|tiene una petición de cambios vigente)/i.test(motivo)){
  icono="↩";tipo="Cambios solicitados";
 }
 return `<li data-key="${esc(x.clave)}"><b>${esc(x.clave)}</b> <span aria-hidden="true">${icono}</span> <strong>${tipo}</strong> · ${gravedad}
  <span class="mut">· ${esc(antig(x.desde)||"Antigüedad desconocida")}</span><br>${esc(motivo||"Motivo no disponible")}</li>`;
}
function paneles(){
 const a=S.atencion||{bloqueados:[],tallas:[],xl:[],total:0},c=S.cola||{siguiente:null,esperando:[]};
 // Lo que ya está en Atención no se repite como «en espera»
 const enAtencion=new Set([...a.bloqueados,...a.tallas,...a.xl,...(a.humanos||[])].map(x=>x.clave)),
  enEspera=c.esperando.filter(x=>!enAtencion.has(x.clave));
 poner($("prevision"),`<span>Próximo ticket</span><strong>${esc(c.siguiente||"Ninguno elegible")}</strong>
  <a id="prevision-atencion" href="#atencion">${a.total} avisos</a><a id="prevision-cola" href="#cola">${enEspera.length} en espera</a>
  <span class="mut">${esc(c.motivo||"Previsión actual")}</span>`);
 poner($("atencion"),`<h2 id="h-atencion">Necesita tu atención</h2>`+
  lista("bloqueos","Bloqueados",[...a.bloqueados].sort((a,b)=>falloCI(b.motivo||"")-falloCI(a.motivo||"")).map(incidencia))+
  lista("tallas","Tallas por confirmar",a.tallas.map(x=>`<li data-key="${esc(x.clave)}"><b>${esc(x.clave)}</b> ${esc(x.resumen)} <button type="button" data-clave="${esc(x.clave)}" data-talla="${esc(x.talla.toLowerCase())}">Confirmar ${esc(x.talla)} ${esc(x.clave)}</button></li>`))+
  lista("grandes","XL por partir",a.xl.map(x=>`<li data-key="${esc(x.clave)}"><b>${esc(x.clave)}</b> ${esc(x.resumen)}</li>`))+
  lista("humanos","PR a la espera de una persona",(a.humanos||[]).map(x=>`<li data-key="${esc(x.clave)}"><b>${esc(x.clave)}</b> ${x.riesgo?`[riesgo ${esc(x.riesgo)}] `:""}${esc(x.resumen)}</li>`)));
 poner($("cola"),`<h2 id="h-cola">Cola del despachador</h2>`+(S.despachador.motor==="opencode"?"<p>El presupuesto de Claude no limita a opencode. Se mantienen los descansos por fallo.</p>":S.freno?`<p>${esc(S.freno.replace(/^Freno actual: /,"Freno: "))}</p>`:"")+
  `<p>Siguiente: <strong style="font-size:1.25em">${esc(c.siguiente||"ninguno elegible")}</strong></p>`+
  lista("esperas","Tickets en espera",enEspera.map(x=>`<li data-key="${esc(x.clave)}"><b>${esc(x.clave)}</b>: ${x.motivo.startsWith("depende de ")?'<span aria-hidden="true">⏳</span> Espera por dependencia · ':""}${esc(x.motivo)}</li>`))+
  `<p class="mut" style="margin:0;font-size:12px">${esc(c.motivo||"Previsión con los datos actuales. Puede cambiar antes de la siguiente pasada.")}</p>`);
 const titulo=a.total?`(${a.total}) ⚠ Oficina`:"Oficina";if(document.title!==titulo)document.title=titulo;
}
$("atencion").addEventListener("click",e=>{const b=e.target.closest("button[data-clave]");if(!b)return;
 accion(b,async()=>{const r=await enviar("/talla",{clave:b.dataset.clave,talla:b.dataset.talla}).catch(()=>null);
  if(r&&r.ok){huella="";cargar();return true}$("estado").textContent="No se pudo confirmar la talla";return false})});
document.querySelector('nav a[href="#meter"]').addEventListener("click",()=>{$("meter").open=true});
