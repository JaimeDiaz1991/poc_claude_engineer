// ARQ-352: añadir un proyecto a la factoría y ver qué le falta. Todo texto del servidor pasa por esc() o texto().
const faltan=new Map(); // clave → {comprobado,comprobaciones} o {error}: el repintado cada 5 s no lo pierde
const mirando=new Set();
function filaLocal(k){
 const c=esc(k),f=faltan.get(k);let cuerpo;
 if(!f)cuerpo="<p>Comprobando…</p>";
 else if(f.error)cuerpo=`<p>${esc(f.error)}</p>`;
 else{
  const mal=f.comprobaciones.filter(x=>!x.ok),bien=f.comprobaciones.filter(x=>x.ok);
  cuerpo=(mal.length?`<ul>${mal.map(x=>`<li><strong>✗ Falta ${esc(x.nombre)}</strong><br>${esc(x.arreglo)}</li>`).join("")}</ul>`:"<p>✓ No le falta nada: ya puedes marcarlo.</p>")
   +(bien.length?`<p>✓ Correcto: ${esc(bien.map(x=>x.nombre).join(", "))}</p>`:"")
   +`<p class="nota">Comprobado a las ${esc(new Date(f.comprobado).toLocaleTimeString("es-ES"))}. El resultado vale un minuto.</p>`}
 return`<details id="falta-${c}" data-falta="${c}"><summary>Qué falta en ${c}</summary><div aria-live="polite">${cuerpo}</div><button type="button" data-comprobar="${c}">Volver a comprobar ${c}</button></details>`;
}
function pintarLocales(){poner($("proyectos-locales"),((S&&S.despachador.proyectos||{}).locales||[]).map(filaLocal).join(""))}
async function comprobar(k){
 if(mirando.has(k))return false;
 mirando.add(k);let f={error:"No llego al servidor de la oficina"};
 try{const r=await fetch("/proyectos/"+encodeURIComponent(k)+"/pendiente.json",{cache:"no-store"});let d={};try{d=await r.json()}catch(e){}
  f=r.ok?d:{error:d.error||"No se pudo comprobar ("+r.status+")"}}catch(e){}
 mirando.delete(k);faltan.set(k,f);pintarLocales();return !f.error}
// «toggle» no burbujea: se escucha en captura
$("proyectos-locales").addEventListener("toggle",e=>{const d=e.target;if(d.open&&d.dataset.falta&&!faltan.has(d.dataset.falta))comprobar(d.dataset.falta)},true);
$("proyectos-locales").addEventListener("click",e=>{const b=e.target.closest("button[data-comprobar]");if(b)accion(b,()=>comprobar(b.dataset.comprobar))});
// El servidor se relanza tras el alta: vale cuando el nuevo ya conoce la clave
async function esperarProyecto(k){
 for(const fin=Date.now()+90000;Date.now()<fin;await new Promise(r=>setTimeout(r,500))){
  try{const r=await fetch("/estado.json",{cache:"no-store",signal:AbortSignal.timeout(60000)});
   if(r.ok&&((await r.json()).despachador.proyectos.locales||[]).includes(k))return true}catch(e){}}
 return false}
function decirAlta(mensaje,mal){texto($("alta-estado"),mensaje);atr($("alta-estado"),"class",mal?"mal":"")}
$("alta").addEventListener("submit",e=>{e.preventDefault();
 const boton=$("alta-anadir"),k=$("alta-clave").value.trim().toUpperCase(),repo=$("alta-repo").value.trim();
 if(boton.dataset.estado==="pendiente")return;
 decirAlta("Comprobando. Después, confirma en la ventana que se abre en el Mac (60 segundos).");
 accion(boton,async()=>{
  let r=null,d={};try{r=await enviar("/proyectos/alta",{clave:k,repo})}catch(x){}
  if(r)try{d=await r.json()}catch(x){}
  if(!r||!r.ok){decirAlta(d.error||(r?"No se pudo añadir ("+r.status+")":"No llego al servidor de la oficina: comprueba si el proyecto sale en la lista"),true);return false}
  decirAlta("Añadido. Reiniciando la Oficina…");
  const listo=await esperarProyecto(k);
  huella="";await cargar();
  if(!listo){decirAlta(k+" está guardado, pero la Oficina no ha vuelto: reiníciala a mano",true);return false}
  decirAlta(d.mensaje||k+" añadido, sin marcar");$("alta").reset();
  const falta=$("falta-"+k);if(falta)falta.open=true;
  return true})});
