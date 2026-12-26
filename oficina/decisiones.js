// ARQ-342: especificaciones por aprobar y decisiones. Todo texto de Jira pasa por esc(): nunca es HTML.
const specs=new Map(); // clave → spec leída {id,huella,texto} o {error}: el repintado cada 5 s no la pierde
const enlaceJira=(x,rotulo)=>x.jira?`<a href="${esc(x.jira)}" target="_blank" rel="noopener">${rotulo} ${esc(x.clave)} en Jira</a>`:`<span class="mut">${rotulo} ${esc(x.clave)} en Jira</span>`;
function filaSpec(x,esperas){
 const k=esc(x.clave),s=specs.get(x.clave);
 return `<li data-key="${k}" class="pr">${abrir(x.clave)} ${esc(x.resumen)}<br>
  <details id="spec-${k}" data-spec="${k}"><summary>Especificación de ${k}</summary><pre class="spec">${esc(s?s.texto||s.error:"Leyendo de Jira…")}</pre></details>
  <button type="button" data-aprobar="${k}"${s&&s.huella?"":" disabled"}>Aprobar ${k}</button> ${enlaceJira(x,"Corregir")}${dependencia(x.clave,esperas)}</li>`;
}
function filaDecision(x,esperas){
 const k=esc(x.clave),d=x.decision,cabeza=`<li data-key="${k}" class="pr">${abrir(x.clave)} ${esc(x.resumen)}<br>`;
 if(!d)return `${cabeza}<span class="mut">Falta la sección «DECISIÓN» o está mal formada.</span> ${enlaceJira(x,"Revisar")}${dependencia(x.clave,esperas)}</li>`;
 return `${cabeza}<strong id="pregunta-${k}">${esc(d.pregunta)}</strong><br>
  <label for="nota-${k}">Nota (opcional)</label><br><textarea id="nota-${k}" maxlength="500" rows="2"></textarea><br>
  ${d.opciones.map((o,i)=>`<button type="button" data-decidir="${k}" data-opcion="${i}" data-huella="${esc(d.huella)}" aria-describedby="pregunta-${k}">${esc(o)}${i===d.recomendada?" (recomendada)":""}</button>`).join(" ")}
  ${dependencia(x.clave,esperas)}</li>`;
}
async function leerSpec(k){
 let s={error:"No llego al servidor de la oficina"};
 try{const r=await fetch("/spec/"+encodeURIComponent(k)+".json",{cache:"no-store"}),d=await r.json();s=r.ok?d:{error:d.error||"No se pudo leer la spec"}}catch(e){}
 specs.set(k,s);paneles();
}
// «toggle» no burbujea: se escucha en captura. Cada apertura vuelve a leer la spec vigente.
$("atencion").addEventListener("toggle",e=>{const d=e.target;if(d.dataset&&d.dataset.spec&&d.open)leerSpec(d.dataset.spec)},true);
async function responder(b,ruta,cuerpo){
 avisar("Confirma en la ventana que se abre en el Mac (60 segundos)");
 await accion(b,async()=>{
  let r=null,d={};try{r=await enviar(ruta,cuerpo);d=await r.json()}catch(e){}
  avisar(d.mensaje||d.error||(r?"No se pudo completar ("+r.status+")":"No llego al servidor de la oficina: comprueba el ticket en Jira"));
  const conFoco=document.activeElement===b;
  if(ruta==="/spec"){specs.delete(cuerpo.clave);const det=$("spec-"+cuerpo.clave);if(det)det.open=false}
  huella="";await cargar();
  if(conFoco&&(b.disabled||!b.isConnected))$("prevision-atencion").focus({preventScroll:true});
  return !!(r&&r.ok)})}
$("atencion").addEventListener("click",e=>{const b=e.target.closest("button[data-aprobar],button[data-decidir]");if(!b||b.dataset.estado==="pendiente")return;
 const {aprobar,decidir,opcion}=b.dataset;
 if(aprobar){const s=specs.get(aprobar);if(s&&s.huella)responder(b,"/spec",{clave:aprobar,comentario:s.id,huella:s.huella})}
 else responder(b,"/decidir",{clave:decidir,opcion:Number(opcion),huella:b.dataset.huella,nota:$("nota-"+decidir).value})});
