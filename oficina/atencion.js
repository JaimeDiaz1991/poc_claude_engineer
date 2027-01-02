function antig(iso){const d=Date.parse(iso);if(!d)return"";const h=(Date.now()-d)/3600000;return h<1?"hace menos de 1 h":h<48?"hace "+Math.floor(h)+" h":"hace "+Math.floor(h/24)+" d"}
// ARQ-278: un grupo de la bandeja; «claves» sirve para ordenarlo por lo que desbloquea
function lista(id,titulo,entradas,siguiente,fila){
 return{id,titulo,siguiente,claves:entradas.map(x=>x.clave),filas:entradas.map(fila)};
}
const abrir=c=>`<button type="button" class="abrir" data-abrir="${esc(c)}" aria-haspopup="dialog">${esc(c)}</button>`;
function huellaMotivo(m){
 return m.replace(/^(?:⛔|⚠️?)\s*/,"").split("\n")[0].replace(/https?:\/\/\S+/g,"").replace(/\b[A-Z][A-Z0-9]+-\d+\b/g,"#").replace(/\d+/g,"#").replace(/\s+/g," ").trim().toLowerCase();
}
// Tickets en espera que se liberan si se resuelve alguno del grupo
function desbloquea(g,esperando){
 const de=new Set(g.claves);
 return new Set([...g.claves,...esperando.filter(e=>e.motivo.startsWith("depende de ")&&(e.motivo.match(/[A-Z][A-Z0-9]+-\d+/g)||[]).some(k=>de.has(k))).map(e=>e.clave)]).size;
}
function falloCI(motivo){return /^(Falló el CI\b|El CI no arrancó\b)/i.test(motivo.replace(/^(?:⛔|⚠️?)\s*/,"").trim())}
function tipoDe(x){
 const motivo=(x.motivo||"").replace(/^(?:⛔|⚠️?)\s*/,"").trim();
 if(falloCI(motivo))return["❌","Fallo de CI","Gravedad alta","Revisa el check que falló y quita «bloqueado» para reintentar"];
 if(/^El revisor (sigue pidiendo cambios|pide cambios|pidió cambios|tiene una petición de cambios vigente)/i.test(motivo))
  return["↩","Cambios solicitados","Gravedad media","Resuelve o cierra el PR y quita «bloqueado»"];
 return["🔒","Bloqueo","Gravedad media","Resuelve el motivo y quita la etiqueta «bloqueado»"];
}
function incidencia(x,esperas){
 const motivo=(x.motivo||"").replace(/^(?:⛔|⚠️?)\s*/,"").trim(),[icono,tipo,gravedad]=tipoDe(x);
 return `<li data-key="${esc(x.clave)}">${abrir(x.clave)} <span aria-hidden="true">${icono}</span> <strong>${tipo}</strong> · ${gravedad}
  <span class="mut">· ${esc(antig(x.desde)||"Antigüedad desconocida")}</span><br>${esc(motivo||"Motivo no disponible")}${dependencia(x.clave,esperas)}${botonBloqueo(x)}</li>`;
}
// ARQ-341: el aviso se resuelve aquí; si no se puede, dice por qué.
function botonBloqueo(x){
 const k=esc(x.clave);
 if(x.accion==="relanzar")return `<br><button type="button" class="resolver" data-relanzar="${k}">Relanzar publicación ${k}</button>`;
 if(x.sin_reintento)return `<br><span class="mut">No se puede reintentar. ${esc(x.sin_reintento)}</span>`;
 if(x.accion!=="reintentar")return"";
 return `<br><span class="mut">Intentos hasta ahora: ${x.intentos??"sin dato"}${x.pr_abierta?" · Tiene un PR abierto: se continuará ese PR":""}</span>
  <br><label class="indicacion">Indicación para el agente de ${k} (opcional) <input type="text" maxlength="1000" data-indicacion="${k}"></label>
  <button type="button" class="resolver" data-reintentar="${k}">Reintentar ${k}</button>`;
}
function dependencia(clave,esperas){
 const m=esperas.get(clave);return m?`<br><span aria-hidden="true">⏳</span> <span class="mut">Además ${esc(m)}</span>`:"";
}
// ARQ-339: situación en GitHub de un PR en espera. El motivo va siempre con texto; el icono solo acompaña.
const ICONO_PR={listo:"✅",conflicto:"⚔",rojo:"❌",cambios:"↩",comprobando:"⏳"};
const textoPR=p=>p?`<span aria-hidden="true">${ICONO_PR[p.situacion]||"❔"}</span> ${esc(p.texto)}`:"Consultando GitHub…";
const ordenesEnviadas=new Map();
function filaPR(x,esperas){
 const p=x.pr,riesgo=p?.riesgo||x.riesgo,k=esc(x.clave);
 const enviada=ordenesEnviadas.get(x.clave);
 if(enviada&&(enviada.peticion===p?.peticion||(p?.numero&&enviada.numero!==p.numero)))ordenesEnviadas.delete(x.clave);
 const pendiente=ordenesEnviadas.has(x.clave),orden=pendiente?"pedida":p?.orden;
 const bloqueo=pendiente||p?.orden_bloquea;
 const datos=p?.numero?`data-numero="${esc(p.numero)}" data-commit="${esc(p.commit)}"`:"";
 const botones=p?.ordenable?["cambios","rechazar"].map(a=>` <button type="button" data-orden-pr="${a}" data-ticket="${k}" ${datos}
  aria-haspopup="dialog"${bloqueo?" disabled":""}>${esc(TEXTO_PR[a])} ${k}</button>`).join(""):"";
 return `<li data-key="${k}" class="pr">${abrir(x.clave)} ${esc(x.resumen)}<br><span class="mut">Riesgo ${esc(riesgo||"sin dato")}${p?.numero?` · +${esc(p.mas)} −${esc(p.menos)} líneas en ${esc(p.ficheros)} ficheros · commit ${esc(p.commit.slice(0,7))} · <a href="${esc(p.url)}/files" target="_blank" rel="noopener">Ver los cambios del PR ${esc(p.numero)}</a>`:""}</span>
  <br><span id="pr-${k}">${textoPR(p)}</span>${p?.numero&&p.situacion!=="cerrado"?` <button type="button" class="fusionar" data-fusionar="${k}" ${datos} aria-describedby="pr-${k}"${p.situacion==="listo"&&!bloqueo?"":" disabled"}>Aprobar y fusionar ${k}</button>`:""}${botones}
  ${orden?`<br><span role="status">${esc(TEXTO_PR[orden])}</span>`:""}${dependencia(x.clave,esperas)}</li>`;
}
function bandeja(a,esperando){
 const esperas=new Map([...a.bloqueados,...a.tallas,...a.xl,...(a.humanos||[]),...(a.specs||[]),...(a.decisiones||[])].filter(x=>x.depende?.length).map(x=>[x.clave,"depende de "+x.depende.join(", ")]));
 const todas=[...esperando.filter(e=>!esperas.has(e.clave)),...[...esperas].map(([clave,motivo])=>({clave,motivo}))];
 const motivos=new Map();
 for(const x of a.bloqueados){const k=huellaMotivo(x.motivo||"")||"sin motivo";if(!motivos.has(k))motivos.set(k,[]);motivos.get(k).push(x)}
 const simple=x=>`<li data-key="${esc(x.clave)}">${abrir(x.clave)} ${esc(x.resumen)}${dependencia(x.clave,esperas)}</li>`;
 const grupos=[...[...motivos].map(([k,xs])=>{const[,tipo,,sig]=tipoDe(xs[0]);
   return lista("bloq-"+[...k].reduce((h,c)=>(h*31+c.charCodeAt(0))>>>0,7),`${tipo}: ${esc((xs[0].motivo||"Motivo no disponible").replace(/^(?:⛔|⚠️?)\s*/,"").split("\n")[0].slice(0,90))}`,xs,sig,x=>incidencia(x,esperas))}),
  lista("tallas","Tallas por confirmar",a.tallas,"Confirma la talla para que entre en la cola",x=>`<li data-key="${esc(x.clave)}">${abrir(x.clave)} ${esc(x.resumen)} <button type="button" data-clave="${esc(x.clave)}" data-talla="${esc(x.talla.toLowerCase())}">Confirmar ${esc(x.talla)} ${esc(x.clave)}</button>${dependencia(x.clave,esperas)}</li>`),
  lista("grandes","XL por partir",a.xl,"Parte el ticket en otros más pequeños en Jira",simple),
  lista("humanos","PR a la espera de una persona",a.humanos||[],TEXTO_PR.siguiente,x=>filaPR(x,esperas)),
  lista("specs","Especificaciones por aprobar",a.specs||[],"Abre la especificación y apruébala, o corrígela en Jira",x=>filaSpec(x,esperas)),
  lista("decisiones","Decisiones",a.decisiones||[],"Responde a la pregunta",x=>filaDecision(x,esperas))];
 return grupos.filter(g=>g.claves.length).map(g=>({...g,peso:desbloquea(g,todas)})).sort((x,y)=>y.peso-x.peso||(y.titulo.startsWith("Fallo de CI")-x.titulo.startsWith("Fallo de CI")));
}
// ARQ-428: la cola se está vaciando; con qué rellenarla
function avisoCola(q){
 if(!q)return"";
 const claves=xs=>xs.length?xs.map(x=>x.jira?`<a href="${esc(x.jira)}" target="_blank" rel="noopener">${esc(x.clave)}</a>`:esc(x.clave)).join(", "):"ninguna";
 return`<div class="cola-baja" data-key="cola-baja"><p><strong>Tickets disponibles: ${q.disponibles}</strong></p>
  <ul>${[["Specs por aprobar",q.specs],["Tallas por confirmar",q.tallas],["Ideas por decidir",q.ideas]].map(([t,xs])=>`<li>${t}: ${claves(xs)}</li>`).join("")}</ul></div>`;
}
function paneles(){
 const a=S.atencion||{bloqueados:[],tallas:[],xl:[],total:0},c=S.cola||{siguiente:null,esperando:[]};
 // Lo que ya está en Atención no se repite como «en espera»
 const enAtencion=new Set([...a.bloqueados,...a.tallas,...a.xl,...(a.humanos||[]),...(a.specs||[]),...(a.decisiones||[])].map(x=>x.clave)),
  enEspera=c.esperando.filter(x=>!enAtencion.has(x.clave));
 poner($("prevision"),`<span>Próximo ticket</span><strong>${esc(c.siguiente||"Ninguno elegible")}</strong>
  <a id="prevision-atencion" href="#atencion">${a.total} avisos</a><a id="prevision-cola" href="#cola">${enEspera.length} en espera</a>
  <span class="mut">${esc(c.motivo||"Previsión actual")}</span>`);
 const grupos=bandeja(a,c.esperando);
 $("atencion").classList.toggle("vacia",!grupos.length&&!a.cola);
 poner($("atencion"),`<h2 id="h-atencion">Necesita tu atención</h2>`+avisoCola(a.cola)+
  (grupos.length?grupos.map(g=>`<section class="grupo" id="${g.id}" data-key="${g.id}" aria-labelledby="grupo-${g.id}"><h3 id="grupo-${g.id}" tabindex="-1">${g.titulo} <b>${g.claves.length}</b></h3>
   <p class="siguiente">Siguiente: ${esc(g.siguiente)}${g.peso>g.claves.length?` · desbloquea ${g.peso} tickets`:""}</p><ul id="lista-${g.id}">${g.filas.join("")}</ul></section>`).join(""):a.cola?"":`<p id="nada">🎉 Nada pendiente: no te necesito.</p>`));
 pintarCola();
 const titulo=a.total?`(${a.total}) ⚠ Oficina`:"Oficina";if(document.title!==titulo)document.title=titulo;
}
$("atencion").addEventListener("click",e=>{const b=e.target.closest("button[data-clave]");if(!b)return;
 accion(b,async()=>{const r=await enviar("/talla",{clave:b.dataset.clave,talla:b.dataset.talla}).catch(()=>null);
  if(r&&r.ok){huella="";cargar();return true}
  const d=r?await r.json().catch(()=>({})):{};$("estado").textContent=d.error||"No se pudo confirmar la talla";return false})});
$("atencion").addEventListener("click",e=>{const b=e.target.closest("button[data-fusionar]");if(!b||b.dataset.estado==="pendiente")return;
 const {fusionar,numero,commit}=b.dataset;
 avisar("Confirma en la ventana que se abre en el Mac (60 segundos)");
 accion(b,async()=>{
  let r=null,d={};try{r=await enviar("/fusionar",{clave:fusionar,numero:Number(numero),commit});d=await r.json()}catch(e){}
  avisar(d.mensaje||d.error||(r?"No se pudo fusionar ("+r.status+")":"No llego al servidor de la oficina: comprueba el PR en GitHub"));
  const conFoco=document.activeElement===b;huella="";await cargar();
  // el botón se apaga o desaparece si el PR ya no está listo: el foco no se pierde
  if(conFoco&&(b.disabled||!b.isConnected))($("grupo-humanos")||$("prevision-atencion")).focus({preventScroll:true});
  return !!(r&&r.ok)})});

// El formulario vive fuera de #atencion y conserva el PR y el borrador durante el repintado.
const dialogoOrden=$("orden-pr"),campoOrden=$("texto-orden-pr"),estadoOrden=$("estado-orden-pr");
const cancelarOrden=$("cancelar-orden-pr"),enviarOrden=$("enviar-orden-pr");
let ordenAbierta=null,enviandoOrden=false;
function errorOrden(texto){estadoOrden.textContent=texto;campoOrden.ariaInvalid=texto?"true":"false"}
cancelarOrden.textContent=TEXTO_PR.cancelar;
enviarOrden.textContent=TEXTO_PR.enviar;
$("aviso-orden-pr").textContent=TEXTO_PR.aviso+" "+TEXTO_PR.maximo;
cancelarOrden.onclick=()=>dialogoOrden.close();
dialogoOrden.addEventListener("cancel",e=>{if(enviandoOrden)e.preventDefault()});
dialogoOrden.addEventListener("close",()=>{
 const anterior=ordenAbierta?.boton;
 if(anterior?.isConnected&&!anterior.disabled)anterior.focus();
 else ($("grupo-humanos")||$("prevision-atencion")).focus({preventScroll:true});
 ordenAbierta=null;
});
$("atencion").addEventListener("click",e=>{
 const b=e.target.closest("button[data-orden-pr]");
 if(!b||b.disabled||dialogoOrden.open||enviandoOrden)return;
 const {ordenPr,ticket,numero,commit}=b.dataset;
 ordenAbierta={boton:b,accion:ordenPr,cuerpo:{clave:ticket,numero:Number(numero),commit,peticion:crypto.randomUUID()}};
 $("h-orden-pr").textContent=TEXTO_PR[ordenPr]+" "+ticket;
 $("etiqueta-orden-pr").textContent=TEXTO_PR[ordenPr==="rechazar"?"motivo":"texto"];
 errorOrden("");
 campoOrden.value="";
 dialogoOrden.showModal();
});
$("form-orden-pr").addEventListener("submit",async e=>{
 e.preventDefault();
 if(enviandoOrden||!ordenAbierta)return;
 const texto=campoOrden.value;
 if(!texto.trim()||[...texto].length>2000){
  errorOrden(TEXTO_PR.maximo);
  campoOrden.focus();
  return;
 }
 const {accion,cuerpo}=ordenAbierta;
 enviandoOrden=cancelarOrden.disabled=enviarOrden.disabled=campoOrden.readOnly=true;
 errorOrden("");
 estadoOrden.textContent=accion==="rechazar"?TEXTO_PR.ventana:"";
 let r=null,d={};try{r=await enviar("/"+accion,{...cuerpo,texto});d=await r.json()}catch(e){}
 enviandoOrden=cancelarOrden.disabled=enviarOrden.disabled=campoOrden.readOnly=false;
 if(!r?.ok){const fallo=d.error||TEXTO_PR.enviarError;errorOrden(fallo);if(dialogoOrden.open)campoOrden.focus();else avisar(fallo);return}
 ordenesEnviadas.set(cuerpo.clave,cuerpo);
 paneles();
 dialogoOrden.close();
 avisar(d.mensaje||TEXTO_PR.pedida);
 huella="";await cargar();
});
$("atencion").addEventListener("click",e=>{const b=e.target.closest("button[data-reintentar],button[data-relanzar]");if(!b||b.dataset.estado==="pendiente")return;
 const clave=b.dataset.reintentar||b.dataset.relanzar,ruta=b.dataset.reintentar?"/reintentar":"/relanzar",cuerpo={clave};
 const nota=b.dataset.reintentar&&b.parentElement.querySelector("input[data-indicacion]")?.value.trim();
 if(nota)cuerpo.indicacion=nota;
 if(!b.dataset.reintentar)avisar("Confirma en la ventana que se abre en el Mac (60 segundos)");
 accion(b,async()=>{
  let r=null,d={};try{r=await enviar(ruta,cuerpo);d=await r.json()}catch(e){}
  avisar(d.mensaje||d.error||(r?"No se pudo completar ("+r.status+")":"No llego al servidor de la oficina: comprueba Jira y GitHub"));
  const conFoco=document.activeElement===b;huella="";await cargar();
  if(conFoco&&!b.isConnected)$("prevision-atencion").focus({preventScroll:true});
  return !!(r&&r.ok)})});
