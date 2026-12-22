const DIAS_FR=[["lun","Lun"],["mar","Mar"],["mie","Mié"],["jue","Jue"],["vie","Vie"],["sab","Sáb"],["dom","Dom"]];
function filaFranja(f){const dias=f.dias||DIAS_FR.map(x=>x[0]);
 return `<div class="franja" style="margin:4px 0">${DIAS_FR.map(([k,n])=>`<label style="margin-right:6px"><input type="checkbox" class="fr-dia" value="${k}"${dias.includes(k)?" checked":""}> ${n}</label>`).join("")} Desde <input type="time" class="fr-desde" value="${esc(f.desde||"00:00")}" aria-label="Desde"> hasta <input type="text" class="fr-hasta" size="5" pattern="\\d\\d:\\d\\d" value="${esc(f.hasta||"24:00")}" aria-label="Hasta (HH:MM, 24:00 = medianoche)"> <button type="button" class="fr-quitar">Quitar</button></div>`}
const RITMO={"ritmo-intervalo":["intervalo_minutos",[5,10,15,30,60]],"ritmo-descanso":["descanso_minutos",[0,15,30,60,120,240]]};
let ritmoBase=null,ritmoSucio=false,ritmoPrevio="";
function pintarFranjas(p,a){if(!p||!a||ritmoSucio||$("franjas").contains(document.activeElement))return;
 const fijar=(el,html)=>{if(el.pintado!==html){el.pintado=html;el.innerHTML=html}};
 for(const [id,[k,ops]] of Object.entries(RITMO))fijar($(id),[...new Set([...ops,a[k]])].sort((x,y)=>x-y).map(n=>`<option value="${esc(n)}"${n===a[k]?" selected":""}>${esc(n)} min</option>`).join(""));
 fijar($("franjas-filas"),(p.permitidas||[]).map(filaFranja).join(""));ritmoBase=leerRitmo()}
function leerFranjas(){return [...document.querySelectorAll("#franjas-filas .franja")].map(r=>({dias:[...r.querySelectorAll(".fr-dia:checked")].map(i=>i.value),desde:r.querySelector(".fr-desde").value,hasta:r.querySelector(".fr-hasta").value}))}
function leerRitmo(){return {intervalo_minutos:+$("ritmo-intervalo").value,descanso_minutos:+$("ritmo-descanso").value,permitidas:leerFranjas()}}
function cambiosRitmo(){const a=leerRitmo();return JSON.stringify(Object.fromEntries(Object.entries(a).filter(([k,v])=>!ritmoBase||JSON.stringify(v)!==JSON.stringify(ritmoBase[k]))))}
function ritmoCambiado(){ritmoSucio=true;ritmoPrevio="";$("franja-guardar").disabled=true;$("franjas-aviso").textContent="Cambios sin guardar: pide la vista previa."}
async function enviarRitmo(ruta,cuerpo){const r=await fetch(ruta,{method:"POST",headers:{"X-Oficina":"1","Content-Type":"application/json"},body:cuerpo});
 const d=await r.json().catch(()=>({}));if(!r.ok)throw new Error(d.error||r.statusText);return d}
const frasesRitmo=d=>[...d.resumen,...d.vigencia].map(t=>`<div>${esc(t)}</div>`).join("");
$("franja-mas").onclick=()=>{$("franjas-filas").insertAdjacentHTML("beforeend",filaFranja({}))};
$("franjas-filas").onclick=e=>{if(e.target.classList.contains("fr-quitar")){e.target.closest(".franja").remove();ritmoCambiado();$("franja-mas").focus()}};
$("franjas").addEventListener("input",ritmoCambiado);
$("franja-mas").addEventListener("click",ritmoCambiado);
$("ritmo-previa").onclick=()=>{const b=$("ritmo-previa");accion(b,async()=>{const c=cambiosRitmo(),aviso=$("franjas-aviso");
 if(c==="{}"){aviso.textContent="No hay cambios que aplicar.";return true}
 try{const d=await enviarRitmo("/ritmo/previa",c);if(c!==cambiosRitmo())return false;ritmoPrevio=c;aviso.innerHTML=frasesRitmo(d);$("franja-guardar").disabled=false;return true}
 catch(e){aviso.textContent="No válido: "+e.message;return false}})};
$("franja-guardar").onclick=()=>{const b=$("franja-guardar"),c=cambiosRitmo(),aviso=$("franjas-aviso");if(c!==ritmoPrevio)return;
 accion(b,async()=>{
  try{const d=await enviarRitmo("/ritmo",c);ritmoSucio=false;ritmoPrevio="";b.blur();huella="";await cargar();b.disabled=true;aviso.innerHTML="<div>Guardado.</div>"+frasesRitmo(d);return true}
  catch(e){aviso.textContent="No se guardó: "+e.message;return false}})};
